# -*- coding: utf-8 -*-
import urllib.request
import urllib.parse
import base64
import xml.etree.ElementTree as ET
from datetime import datetime
from typing import List

# Import Calibre's logging system
import logging

logger = logging.getLogger("calibre_plugins.opds_sync")
logger.setLevel(logging.DEBUG)

try:
    from cache import OPDSCache
except ImportError:
    from .cache import OPDSCache

# Import config to access preferences
from .config import prefs


class OPDSBook:
    """Represents a book from an OPDS feed"""

    def __init__(self):
        self.title = ""
        self.authors = []
        self.summary = ""
        self.links = []
        self.updated = None
        self.id = ""
        self.formats = {}  # format -> download_url


class OPDSClient:
    """Client for interacting with OPDS servers"""

    def __init__(self, base_url: str, username: str = "", password: str = ""):
        self.base_url = base_url.rstrip("/")
        self.username = username
        self.password = password
        self.session = None
        self.cache = OPDSCache()  # Initialize cache
        self.cookies = ""  # Store cookies for session management
        self.cookie_jar = (
            {}
        )  # Dictionary to store individual cookies for better management

        # Load session cookies from configuration if available
        self._load_session_cookies()

    def _load_session_cookies(self):
        """Load session cookies from configuration"""
        try:
            saved_cookies = prefs.get("session_cookies", {})
            logger.debug(f"Loaded saved cookies: {saved_cookies}")

            if saved_cookies:
                self.cookie_jar = saved_cookies
                self._update_cookies_string()
                logger.debug(f"Restored session cookies: {self.cookies}")
        except Exception as e:
            logger.exception(f"Failed to load session cookies: {e}")
            self.cookie_jar = {}
            self.cookies = ""

    def _save_session_cookies(self):
        """Save session cookies to configuration"""
        try:
            prefs["session_cookies"] = self.cookie_jar
            logger.debug(f"Saved session cookies: {self.cookie_jar}")
        except Exception as e:
            logger.exception(f"Failed to save session cookies: {e}")

    def _parse_cookies(self, headers):
        """Parse Set-Cookie headers and update cookie jar

        Args:
            headers: Dictionary of response headers
        """
        if "Set-Cookie" in headers:
            # Handle single cookie header
            cookie_headers = [headers["Set-Cookie"]]
        elif "set-cookie" in headers:
            # Handle lowercase header name
            cookie_headers = [headers["set-cookie"]]
        else:
            # Check for multiple Set-Cookie headers (http.client returns list for multiple headers)
            cookie_headers = []
            for key, value in headers.items():
                if key.lower() == "set-cookie":
                    if isinstance(value, list):
                        cookie_headers.extend(value)
                    else:
                        cookie_headers.append(value)

        logger.debug(f"Raw Set-Cookie headers: {cookie_headers}")

        # Track if any cookies were updated
        cookies_updated = False

        for cookie_header in cookie_headers:
            # Split cookie string into parts
            cookie_parts = cookie_header.split(";")
            if not cookie_parts:
                continue

            # Get cookie name and value (first part)
            name_value = cookie_parts[0].strip()
            if "=" not in name_value:
                continue

            # Extract name and value
            cookie_name, cookie_value = name_value.split("=", 1)
            cookie_name = cookie_name.strip()
            cookie_value = cookie_value.strip()

            # Update cookie jar if value changed
            if (
                cookie_name not in self.cookie_jar
                or self.cookie_jar[cookie_name] != cookie_value
            ):
                self.cookie_jar[cookie_name] = cookie_value
                logger.debug(f"Updated cookie: {cookie_name}={cookie_value}")
                cookies_updated = True

        if cookies_updated:
            # Update the cookies string for direct use in headers
            self._update_cookies_string()
            # Save updated cookies to configuration
            self._save_session_cookies()

    def _update_cookies_string(self):
        """Update the cookies string from the cookie jar"""
        # Format cookies as name1=value1; name2=value2
        self.cookies = "; ".join(
            [f"{name}={value}" for name, value in self.cookie_jar.items()]
        )
        logger.debug(f"Updated cookies string: {self.cookies}")

    def _create_request(self, url: str, use_cookie_auth: bool = False):
        """Create an authenticated request if credentials are provided

        Args:
            url: The URL to request
            use_cookie_auth: Whether to use cookie authentication instead of Basic Auth
        """
        req = urllib.request.Request(url)

        if use_cookie_auth:
            # Use cookie authentication for push operations
            if self.cookies:
                req.add_header("Cookie", self.cookies)
                logger.debug(f"Using cookie authentication for URL: {url}")
        else:
            # Use Basic Auth for pull operations
            if self.username and self.password:
                auth_string = f"{self.username}:{self.password}"
                auth_bytes = auth_string.encode("utf-8")
                auth_encoded = base64.b64encode(auth_bytes).decode("utf-8")
                req.add_header("Authorization", f"Basic {auth_encoded}")
                logger.debug(f"Using Basic Auth for URL: {url}")

        req.add_header("User-Agent", "Calibre OPDS Sync Plugin")
        return req

    def get_catalogs(self, url: str = None) -> List[dict]:
        """Get available catalogs from the OPDS server with caching support - NO RECURSION"""
        current_url = url or self.base_url
        cache_key = f"catalogs_{current_url}"

        # Check cache first
        cached_catalogs = self.cache.get(cache_key)
        if cached_catalogs is not None:
            logger.debug(f"Using cached catalogs for: {current_url}")
            return cached_catalogs

        logger.debug(f"Attempting to get catalogs from: {current_url}")
        try:
            # Pull operation - use Basic Auth
            req = self._create_request(current_url, use_cookie_auth=False)
            logger.debug(f"Created request with headers: {req.headers}")

            with urllib.request.urlopen(req) as response:
                # Handle both HTTP responses and file responses
                if hasattr(response, "status"):
                    logger.debug(f"Response status: {response.status}")
                if hasattr(response, "getheaders"):
                    logger.debug(f"Response headers: {dict(response.getheaders())}")
                content = response.read().decode("utf-8")
                logger.debug(f"Response content length: {len(content)} bytes")
                logger.debug(f"Response content: {content[:1000]}...")

            # Parse the OPDS feed
            root = ET.fromstring(content)
            catalogs = []

            # Log root element information
            logger.debug(f"Root tag: {root.tag}")

            # Define namespaces for proper XML parsing
            ns = {
                "atom": "http://www.w3.org/2005/Atom",
                "opds": "http://opds-spec.org/2010/catalog",
            }

            # Check if this is already a book feed by looking for book-like entries
            has_book_entries = False

            # Get ONLY direct entry children of the feed element, not all descendants
            # This ensures we only parse the actual catalog entries, not nested ones or feed metadata
            entries = root.findall(
                "atom:entry", ns
            )  # No '.' before '//' means only direct children
            logger.debug(f"Found {len(entries)} direct entry elements")

            # Now check each direct entry for catalog links
            for entry in entries:
                # Get title
                title_elem = entry.find("atom:title", ns)
                if title_elem is None:
                    logger.debug("Entry has no title, skipping")
                    continue

                title = title_elem.text or ""
                logger.debug(f"Processing entry: {title}")

                # Get all links in the entry
                links = entry.findall("atom:link", ns)
                logger.debug(f"Found {len(links)} links in entry")

                for link in links:
                    rel = link.get("rel", "")
                    type_attr = link.get("type", "")
                    href = link.get("href", "")
                    logger.debug(
                        f"Entry link: rel='{rel}', type='{type_attr}', href='{href}'"
                    )

                if not links:
                    logger.debug("No links in entry, skipping")
                    continue

                # Check if this entry looks like a book (has acquisition links)
                is_book_entry = False
                for link in links:
                    rel = link.get("rel", "")
                    if "http://opds-spec.org/acquisition" in rel:
                        is_book_entry = True
                        break

                if is_book_entry:
                    has_book_entries = True
                    continue  # Skip book entries when looking for catalogs

                # Check if this entry has a catalog link (application/atom+xml type)
                has_catalog_link = False
                catalog_link = None
                for link in links:
                    type_attr = link.get("type", "")
                    rel = link.get("rel", "")
                    href = link.get("href", "")

                    # Check if this link is a catalog link
                    if type_attr.startswith("application/atom+xml"):
                        has_catalog_link = True
                        catalog_link = link
                        logger.debug(f"Found catalog link (type='{type_attr}'): {href}")
                        break

                # If no catalog link found, skip this entry - it's not a directory
                if not has_catalog_link:
                    logger.debug("No catalog link found in entry, skipping")
                    continue

                href = catalog_link.get("href", "")
                if not href:
                    logger.debug("Link has no href, skipping")
                    continue

                # Make absolute URL if relative
                if href.startswith("http") or href.startswith("https"):
                    # Already absolute URL, use as-is
                    absolute_url = href
                else:
                    # Use urljoin to properly handle relative URLs
                    absolute_url = urllib.parse.urljoin(current_url + "/", href)

                logger.debug(f"Adding catalog: title='{title}', url='{absolute_url}'")

                # Create catalog entry WITHOUT recursive children
                # Children will be loaded dynamically when the user expands the node
                catalog_entry = {
                    "title": title,
                    "url": absolute_url,
                    "children_loaded": False,  # Flag to track if children have been loaded
                    "children": [],
                }

                catalogs.append(catalog_entry)

            logger.debug(f"Total catalogs found: {len(catalogs)}")
            for catalog in catalogs:
                logger.debug(
                    f"Final catalog: {catalog['title']} -> {catalog['url']} (children_loaded: {catalog['children_loaded']})"
                )

            # Cache the result
            self.cache.set(cache_key, catalogs)

            return catalogs

        except Exception as e:
            logger.exception(f"Error getting catalogs: {e}")
            return []

    def get_books(self, catalog_url: str = None) -> List[OPDSBook]:
        """Get books from a catalog with caching support"""
        url = catalog_url or self.base_url
        cache_key = f"books_{url}"

        # Check cache first
        cached_books = self.cache.get(cache_key)
        if cached_books is not None:
            logger.debug(f"Using cached books for: {url}")
            return cached_books

        try:
            # Pull operation - use Basic Auth
            req = self._create_request(url, use_cookie_auth=False)
            with urllib.request.urlopen(req) as response:
                content = response.read().decode("utf-8")

            books = self._parse_opds_feed(content, url)

            # Cache the result
            self.cache.set(cache_key, books)

            return books

        except Exception as e:
            logger.exception(f"Error getting books: {e}")
            return []

    def _parse_opds_feed(self, xml_content: str, base_url: str) -> List[OPDSBook]:
        """Parse OPDS feed XML and extract books"""
        books = []
        root = ET.fromstring(xml_content)

        # Namespace handling
        ns = {
            "atom": "http://www.w3.org/2005/Atom",
            "dc": "http://purl.org/dc/terms/",
            "opds": "http://opds-spec.org/2010/catalog",
        }

        for entry in root.findall(".//atom:entry", ns):
            book = OPDSBook()
            has_acquisition_link = False

            # Title
            title_elem = entry.find("atom:title", ns)
            if title_elem is not None:
                book.title = title_elem.text or ""

            # Authors
            for author in entry.findall("atom:author", ns):
                name_elem = author.find("atom:name", ns)
                if name_elem is not None and name_elem.text:
                    book.authors.append(name_elem.text)

            # Summary/Description
            summary_elem = entry.find("atom:summary", ns)
            if summary_elem is not None:
                book.summary = summary_elem.text or ""

            # ID
            id_elem = entry.find("atom:id", ns)
            if id_elem is not None:
                book.id = id_elem.text or ""

            # Updated date
            updated_elem = entry.find("atom:updated", ns)
            if updated_elem is not None and updated_elem.text:
                try:
                    book.updated = datetime.fromisoformat(
                        updated_elem.text.replace("Z", "+00:00")
                    )
                except:
                    pass

            # Links (including download links)
            for link in entry.findall("atom:link", ns):
                href = link.get("href", "")
                rel = link.get("rel", "")
                type_attr = link.get("type", "")

                # Make relative URLs absolute
                if href and not href.startswith("http"):
                    # Use urljoin to properly handle all relative URLs
                    href = urllib.parse.urljoin(base_url, href)

                book.links.append({"href": href, "rel": rel, "type": type_attr})

                # Check if this is a download link
                if "http://opds-spec.org/acquisition" in rel or "download" in rel:
                    if type_attr:
                        book.formats[type_attr] = href
                        has_acquisition_link = True

            # Only add to books list if it has acquisition links (i.e., it's a real book)
            if has_acquisition_link:
                books.append(book)

        return books

    def download_book(self, url: str, filename: str) -> bool:
        """Download a book file with proper authentication"""
        try:
            # Ensure the URL is absolute
            if not url.startswith("http"):
                # Make relative URL absolute using base_url
                url = urllib.parse.urljoin(self.base_url, url)

            # Pull operation - use Basic Auth
            req = self._create_request(url, use_cookie_auth=False)
            logger.debug(f"Downloading book from: {url}")
            logger.debug(f"Request headers: {req.headers}")

            # Download the file
            with urllib.request.urlopen(req) as response:
                # Check if response is successful
                if response.status >= 200 and response.status < 300:
                    with open(filename, "wb") as f:
                        f.write(response.read())
                    logger.debug(f"成功下载书籍到: {filename}")
                    return True
                else:
                    logger.error(f"下载书籍失败: HTTP {response.status}")
                    return False
        except Exception as e:
            logger.exception(f"下载书籍时出错: {e}")
            return False

    def login(self) -> bool:
        """Login to the OPDS server and save session cookies

        Returns:
            bool: True if login successful, False otherwise
        """
        try:
            logger.debug("Starting login process...")

            # Parse the base URL to get the host and scheme
            from urllib.parse import urlparse

            parsed_base = urlparse(self.base_url)
            netloc = parsed_base.netloc
            scheme = parsed_base.scheme

            import http.client
            import re

            # Step 1: Get initial CSRF token from root page
            logger.debug(
                f"Step 1: Getting initial CSRF token from {scheme}://{netloc}/login"
            )
            conn = (
                http.client.HTTPConnection(netloc)
                if scheme == "http"
                else http.client.HTTPSConnection(netloc)
            )

            # Prepare headers for initial request
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.6668.71 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
            }

            conn.request("GET", "/login", headers=headers)
            response = conn.getresponse()
            content = response.read().decode("utf-8", errors="ignore")

            # Parse initial cookies from login page response
            if hasattr(response, "getheaders"):
                self._parse_cookies(dict(response.getheaders()))

            # Extract CSRF token from the response
            pattern = (
                r'<input\s+type="hidden"\s+name="csrf_token"\s+value="([^"]+)"\s*>'
            )
            match = re.search(pattern, content)

            if not match:
                logger.debug("Step 1 failed: No CSRF token found on login page")
                conn.close()
                return False

            csrf_token = match.group(1)
            logger.debug(f"Step 1 successful: Found initial CSRF token: {csrf_token}")
            conn.close()

            # Step 2: Perform login with username, password and CSRF token
            logger.debug("Step 2: Performing login with credentials...")
            conn = (
                http.client.HTTPConnection(netloc)
                if scheme == "http"
                else http.client.HTTPSConnection(netloc)
            )

            # Prepare login form data
            login_data = {
                "next": "/",
                "csrf_token": csrf_token,
                "username": self.username,
                "password": self.password,
                "remember_me": "on",
                "submit": "",
            }

            # Encode form data
            from urllib.parse import urlencode

            encoded_data = urlencode(login_data)
            logger.debug(f"Login data: {encoded_data}")

            # Prepare login headers with existing cookies if any
            login_headers = {
                "Content-Type": "application/x-www-form-urlencoded",
                "Content-Length": str(len(encoded_data)),
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Origin": f"{scheme}://{netloc}",
                "Referer": f"{scheme}://{netloc}/login",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.6668.71 Safari/537.36",
            }

            # Add existing cookies to login request
            if self.cookies:
                login_headers["Cookie"] = self.cookies
                logger.debug(
                    f"Adding existing cookies to login request: {self.cookies}"
                )

            conn.request("POST", "/login", encoded_data, login_headers)
            response = conn.getresponse()

            # Step 3: Check login response and save cookies
            logger.debug(f"Login response status: {response.status}")

            if hasattr(response, "getheaders"):
                response_headers = dict(response.getheaders())
                logger.debug(f"Login response headers: {response_headers}")

                # Parse and store cookies from login response
                self._parse_cookies(response_headers)

                # Check if session cookie was set (e.g., 'session' cookie)
                if "session" in self.cookie_jar:
                    logger.debug(
                        f"Step 3 successful: Saved session cookie: session={self.cookie_jar['session']}"
                    )
                    conn.close()
                    return True
                else:
                    logger.debug(
                        f"Step 3 failed: No session cookie found in response, cookie jar: {self.cookie_jar}"
                    )
            else:
                logger.debug("Step 3 failed: Response has no getheaders method")

            conn.close()
            return False

        except Exception as e:
            logger.exception(f"Login failed: {e}")
            return False

    def _get_csrf_token(self) -> str:
        """Get CSRF token from the server"""
        try:
            # Parse the base URL to get the host and scheme
            from urllib.parse import urlparse

            parsed_base = urlparse(self.base_url)

            # Import http.client here to avoid NameError
            import http.client

            # Create connection to get CSRF token
            if parsed_base.scheme == "https":
                conn = http.client.HTTPSConnection(parsed_base.netloc)
            else:
                conn = http.client.HTTPConnection(parsed_base.netloc)

            # Create headers dictionary first
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.6668.71 Safari/537.36",
                "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,image/avif,image/webp,*/*;q=0.8",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "Accept-Encoding": "gzip, deflate",
                "Connection": "keep-alive",
                "Upgrade-Insecure-Requests": "1",
            }

            # Add cookies if available for authenticated request
            if self.cookies:
                headers["Cookie"] = self.cookies
                logger.debug(
                    f"Using existing cookies for CSRF token request: {self.cookies}"
                )
            else:
                # Try to login if no cookies available
                logger.debug("No cookies available, attempting to login first...")
                login_success = self.login()
                if not login_success or not self.cookies:
                    logger.error("Login failed, cannot proceed without valid cookies")
                    conn.close()
                    return ""
                headers["Cookie"] = self.cookies
                logger.debug(
                    f"Using cookies from new login for CSRF token request: {self.cookies}"
                )

            # Send request to get main page where CSRF token might be present
            logger.debug("Sending GET request to / to get CSRF token")
            conn.request("GET", "/", headers=headers)
            response = conn.getresponse()

            # Parse any new cookies from response
            if hasattr(response, "getheaders"):
                self._parse_cookies(dict(response.getheaders()))

            # Read response content
            content = response.read().decode("utf-8", errors="ignore")
            conn.close()

            # Extract CSRF token from the HTML content
            import re

            # Look for CSRF token specifically in the form#form-upload's hidden input
            # Pattern to match the exact format from the provided HTML
            pattern = (
                r'<input\s+type="hidden"\s+name="csrf_token"\s+value="([^"]+)"\s*>'
            )
            match = re.search(pattern, content)

            if match:
                csrf_token = match.group(1)
                logger.debug(f"Found CSRF token from form#form-upload: {csrf_token}")
                return csrf_token

            # If not found, try other common patterns as fallback
            fallback_patterns = [
                r'name="csrf_token"\s+value="([^"]+)"',
                r'csrf_token\s*=\s*"([^"]+)"',
                r'_csrf_token\s*=\s*"([^"]+)"',
                r'csrf-token"\s+content="([^"]+)"',
                r'csrf\s*:\s*"([^"]+)"',
            ]

            for fb_pattern in fallback_patterns:
                match = re.search(fb_pattern, content)
                if match:
                    csrf_token = match.group(1)
                    logger.debug(
                        f"Found CSRF token from fallback pattern: {csrf_token}"
                    )
                    return csrf_token

            logger.debug("No CSRF token found in response")
            return ""

        except Exception as e:
            logger.exception(f"获取CSRF token时出错: {e}")
            return ""

    def upload_book(self, file_path: str) -> bool:
        """Upload a book to the OPDS server using standard POST request"""
        try:
            logger.debug(f"Starting upload for file: {file_path}")

            # Parse the base URL to get the host and scheme
            from urllib.parse import urlparse

            parsed_base = urlparse(self.base_url)
            netloc = parsed_base.netloc
            scheme = parsed_base.scheme

            # Use fixed /upload path as requested
            upload_url = f"{scheme}://{netloc}/upload"
            parsed_upload = urlparse(upload_url)

            # Get the file name and extension
            import os

            filename = os.path.basename(file_path)
            logger.debug(f"File name for upload: {filename}")

            # Step 1: Get the latest CSRF token for upload
            logger.debug("Step 1: Getting CSRF token for upload")
            csrf_token = self._get_csrf_token()
            if not csrf_token:
                logger.error("Failed to get CSRF token for upload")
                return False
            logger.debug(f"Step 1 successful: Got CSRF token: {csrf_token}")

            # Step 2: Prepare the multipart/form-data request
            logger.debug("Step 2: Preparing multipart/form-data request")
            import http.client
            import mimetypes

            # Generate a proper boundary like browsers do
            import random

            boundary = "----WebKitFormBoundary" + "".join(
                random.choices(
                    "abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789",
                    k=16,
                )
            )
            logger.debug(f"Generated boundary: {boundary}")

            # Read the file content
            with open(file_path, "rb") as f:
                file_content = f.read()
            logger.debug(f"Read file content, size: {len(file_content)} bytes")

            # Determine the content type
            content_type, _ = mimetypes.guess_type(file_path)
            content_type = content_type or "application/octet-stream"
            logger.debug(f"Detected content type: {content_type}")

            # Create the request body with CSRF token and file data
            body = f"--{boundary}\r\n".encode("utf-8")

            # Add CSRF token field
            csrf_part = (
                f'Content-Disposition: form-data; name="csrf_token"\r\n'
                f"\r\n"
                f"{csrf_token}\r\n"
                f"--{boundary}\r\n"
            ).encode("utf-8")
            body += csrf_part

            # Add file field
            file_part_header = (
                f'Content-Disposition: form-data; name="btn-upload"; filename="{filename}"\r\n'
                f"Content-Type: {content_type}\r\n"
                f"\r\n"
            ).encode("utf-8")
            body += file_part_header
            body += file_content
            body += f"\r\n--{boundary}--\r\n".encode("utf-8")

            logger.debug(f"Prepared request body, total size: {len(body)} bytes")

            # Step 3: Send the upload request
            logger.debug("Step 3: Sending upload request")
            # Create the connection
            conn = (
                http.client.HTTPConnection(netloc)
                if scheme == "http"
                else http.client.HTTPSConnection(netloc)
            )

            # Create the request headers as specified in the example
            headers = {
                "Content-Type": f"multipart/form-data; boundary={boundary}",
                "Content-Length": str(len(body)),
                "X-REQUESTED-WITH": "XMLHttpRequest",
                "Accept-Language": "zh-CN,zh;q=0.9",
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/129.0.6668.71 Safari/537.36",
                "Accept": "*/*",
                "Origin": f"{scheme}://{netloc}",
                "Referer": f"{scheme}://{netloc}/",
                "Accept-Encoding": "gzip, deflate, br",
                "Connection": "keep-alive",
            }

            # Add cookies for session authentication
            if self.cookies:
                headers["Cookie"] = self.cookies
                logger.debug(f"Adding cookies to upload request: {self.cookies}")

            logger.debug(
                f"Sending POST request to {parsed_upload.path} with headers: {headers}"
            )
            conn.request("POST", parsed_upload.path, body, headers)
            response = conn.getresponse()

            # Step 4: Process upload response
            logger.debug(f"Step 4: Processing upload response")
            response_status = response.status
            logger.debug(f"Upload response status: {response_status}")

            # Parse any new cookies from upload response
            if hasattr(response, "getheaders"):
                response_headers = dict(response.getheaders())
                logger.debug(f"Upload response headers: {response_headers}")
                # Use the new cookie parsing method to update cookies
                self._parse_cookies(response_headers)

            # Read response content for debugging
            response_content = response.read().decode("utf-8", errors="ignore")
            logger.debug(f"Upload response content: {response_content}")

            conn.close()

            # Check if upload was successful
            success = 200 <= response_status < 300
            if success:
                logger.debug(f"Upload successful for file: {filename}")
                # Clear cache after successful upload to ensure fresh data on next open
                logger.debug("Clearing cache after successful upload")
                self.cache.clear()
            else:
                logger.error(f"Upload failed with status: {response_status}")

            return success

        except Exception as e:
            logger.exception(f"上传书籍时出错: {e}")
            return False
