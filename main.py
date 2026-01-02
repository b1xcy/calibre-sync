# -*- coding: utf-8 -*-
import os
import logging
from io import StringIO
from PyQt5.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QPushButton,
    QTableView,
    QLabel,
    QLineEdit,
    QProgressBar,
    Qt,
    QMessageBox,
    QSplitter,
    QTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QWidget,
    QTreeWidget,
    QTreeWidgetItem,
    QScrollArea,
    QCheckBox,
)
from PyQt5.QtCore import QTimer
from PyQt5.QtGui import QFont
from .opds_client import OPDSClient
from .model import OPDSBooksModel
from .config import prefs


# 自定义日志处理器，将日志重定向到QTextEdit
class QTextEditHandler(logging.Handler):
    def __init__(self, text_edit):
        super().__init__()
        self.text_edit = text_edit
        self.buffer = StringIO()
        # 格式化日志消息
        formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        )
        self.setFormatter(formatter)

    def emit(self, record):
        msg = self.format(record)
        # 使用QTimer从任何线程更新GUI
        QTimer.singleShot(0, lambda: self._append_text(msg))

    def _append_text(self, msg):
        # 在访问text_edit对象之前检查它是否仍然存在
        if self.text_edit and hasattr(self.text_edit, "append"):
            try:
                self.text_edit.append(msg)
                # 自动滚动到底部 - 适用于所有PyQt版本的可靠方法
                self.text_edit.ensureCursorVisible()
            except RuntimeError:
                # 如果text_edit对象已被删除，则忽略
                pass

    def close(self):
        """关闭处理器并释放资源"""
        self.text_edit = None
        super().close()


# 调试窗口类
class DebugWindow(QDialog):
    """显示日志内容的调试窗口"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OPDS同步 调试日志")
        self.setMinimumSize(800, 600)
        self.setGeometry(100, 100, 800, 600)

        # 创建布局
        layout = QVBoxLayout(self)

        # 信息标签
        info_label = QLabel("调试日志输出:", self)
        layout.addWidget(info_label)

        # 创建一个滚动区域来容纳文本编辑
        scroll_area = QScrollArea(self)
        scroll_area.setWidgetResizable(True)

        # 创建用于显示日志的文本编辑
        self.log_text = QTextEdit(self)
        self.log_text.setReadOnly(True)
        self.log_text.setFont(QFont("Courier New", 9))
        # 移除行换行模式设置以避免类型错误
        # 将使用默认的行换行模式

        scroll_area.setWidget(self.log_text)
        layout.addWidget(scroll_area)

        # 清空按钮
        clear_btn = QPushButton("清空日志", self)
        clear_btn.clicked.connect(self.clear_log)
        layout.addWidget(clear_btn)

        # 配置日志记录以使用此窗口
        self.setup_logging()

    def setup_logging(self):
        """设置日志记录以重定向到这个窗口"""
        # 获取插件的根日志记录器
        logger = logging.getLogger("calibre_plugins.opds_sync")

        # 移除任何现有的处理器
        for handler in logger.handlers[:]:
            logger.removeHandler(handler)

        # 添加我们的自定义处理器
        self.handler = QTextEditHandler(self.log_text)
        logger.addHandler(self.handler)

        # 将日志级别设置为DEBUG
        logger.setLevel(logging.DEBUG)

        # 同时记录到控制台作为备份
        console_handler = logging.StreamHandler()
        formatter = logging.Formatter(
            "%(asctime)s - %(name)s - %(levelname)s - %(message)s"
        )
        console_handler.setFormatter(formatter)
        logger.addHandler(console_handler)

    def clear_log(self):
        """清空日志文本"""
        self.log_text.clear()

    def closeEvent(self, event):
        """处理窗口关闭事件以清理资源"""
        # 当窗口关闭时移除日志处理器
        logger = logging.getLogger("calibre_plugins.opds_sync")
        if hasattr(self, "handler"):
            logger.removeHandler(self.handler)
            self.handler.close()
        # 接受事件以关闭窗口
        event.accept()


class MainDialog(QDialog):
    """Main dialog for the OPDS Sync plugin"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("OPDS Sync")
        self.setMinimumSize(800, 600)

        self.client = None
        self.current_catalog = None
        self.books_model = OPDSBooksModel()
        self.catalog_urls = {}  # 初始化目录URL字典
        self.debug_window = None

        self.init_ui()
        self.load_settings()

        # Always check debug window setting when creating dialog
        self._update_debug_window()

    def _update_debug_window(self):
        """根据当前配置更新调试窗口"""
        enable_debug = prefs.get("enable_debug", True)
        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug(f"调试窗口设置: {enable_debug}")

        if enable_debug:
            if not self.debug_window:
                logger.debug("创建并显示调试窗口")
                self.debug_window = DebugWindow(self)
                self.debug_window.show()
            else:
                logger.debug("调试窗口已存在，保持显示")
        else:
            if self.debug_window:
                logger.debug("关闭调试窗口")
                self.debug_window.close()
                self.debug_window = None
            else:
                logger.debug("调试窗口已关闭，保持关闭状态")

    def init_ui(self):
        """Initialize the user interface"""
        main_layout = QVBoxLayout(self)

        # Connection status bar
        status_layout = QHBoxLayout()
        self.status_label = QLabel("未连接", self)
        status_layout.addWidget(self.status_label)
        status_layout.addStretch()

        # Refresh button
        self.refresh_btn = QPushButton("刷新", self)
        self.refresh_btn.clicked.connect(self.refresh_books)
        self.refresh_btn.setEnabled(False)
        status_layout.addWidget(self.refresh_btn)

        main_layout.addLayout(status_layout)

        # Splitter for catalog selection and book list
        splitter = QSplitter(Qt.Horizontal)

        # Left panel - Catalog selection
        left_panel = QVBoxLayout()
        left_widget = QWidget()
        left_widget.setLayout(left_panel)

        # Catalog tree
        catalog_label = QLabel("目录:", self)
        left_panel.addWidget(catalog_label)

        self.catalog_tree = QTreeWidget(self)
        self.catalog_tree.setHeaderLabel("OPDS 目录")
        self.catalog_tree.itemClicked.connect(self.on_catalog_tree_item_clicked)
        # Connect the itemExpanded signal to load children dynamically
        self.catalog_tree.itemExpanded.connect(self.on_catalog_item_expanded)
        left_panel.addWidget(self.catalog_tree)

        # Search box
        search_label = QLabel("搜索:", self)
        left_panel.addWidget(search_label)

        self.search_edit = QLineEdit(self)
        self.search_edit.setPlaceholderText("搜索书籍...")
        self.search_edit.textChanged.connect(self.on_search_changed)
        left_panel.addWidget(self.search_edit)

        # Book details panel
        details_label = QLabel("书籍详情:", self)
        left_panel.addWidget(details_label)

        self.details_text = QTextEdit(self)
        self.details_text.setReadOnly(True)
        self.details_text.setMaximumHeight(200)
        left_panel.addWidget(self.details_text)

        left_panel.addStretch()

        # Right panel - Book list
        right_panel = QVBoxLayout()
        right_widget = QWidget()
        right_widget.setLayout(right_panel)

        # Books table
        self.books_table = QTableView(self)
        self.books_table.setModel(self.books_model)

        # Set column widths
        header = self.books_table.horizontalHeader()
        # 使用更兼容的方式设置列宽
        header.setStretchLastSection(True)
        # 设置前四列为根据内容调整
        for i in range(4):
            header.resizeSection(i, 150)  # 设置初始宽度

        # Enable sorting
        self.books_table.setSortingEnabled(True)

        # Connect selection changed
        self.books_table.selectionModel().selectionChanged.connect(
            self.on_book_selected
        )

        right_panel.addWidget(self.books_table)

        # Add panels to splitter
        splitter.addWidget(left_widget)
        splitter.addWidget(right_widget)
        splitter.setSizes([200, 600])

        main_layout.addWidget(splitter)

        # Progress bar
        self.progress_bar = QProgressBar(self)
        self.progress_bar.setVisible(False)
        main_layout.addWidget(self.progress_bar)

        # Action buttons
        button_layout = QHBoxLayout()

        # Pull selected button
        self.pull_btn = QPushButton("拉取书籍", self)
        self.pull_btn.clicked.connect(self.pull_selected_books)
        self.pull_btn.setEnabled(False)
        button_layout.addWidget(self.pull_btn)

        # Push books button
        self.push_btn = QPushButton("上传书籍", self)
        self.push_btn.clicked.connect(self.push_books)
        button_layout.addWidget(self.push_btn)

        button_layout.addStretch()

        # Close button
        close_btn = QPushButton("关闭", self)
        close_btn.clicked.connect(self.close)
        button_layout.addWidget(close_btn)

        main_layout.addLayout(button_layout)

    def refresh_settings(self):
        """Refresh settings and reconnect to OPDS server"""
        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug("调用refresh_settings方法，重新加载配置")

        # 清除当前连接
        self.client = None
        self.current_catalog = None
        self.catalog_urls = {}

        # 清空目录树
        self.catalog_tree.clear()

        # 禁用按钮
        self.refresh_btn.setEnabled(False)
        self.pull_btn.setEnabled(False)

        # 重新加载配置
        self.load_settings()

    def load_settings(self):
        """Load settings and connect to OPDS server"""
        # 每次调用都从prefs获取最新配置
        url = prefs.get("opds_url", "")
        username = prefs.get("username", "")
        password = prefs.get("password", "")

        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug(f"加载配置，URL: {url}, 用户名: {username}")

        if not url:
            self.status_label.setText("未连接")
            logger.debug("未配置opds_url，显示警告")
            return

        try:
            self.status_label.setText("正在连接...")
            self.client = OPDSClient(url, username, password)

            # Step 1: Login to OPDS server with username and password
            logger.debug("开始登录OPDS服务器")
            login_success = self.client.login()

            if login_success:
                logger.debug("登录成功")
                self.status_label.setText("登录成功")
            else:
                logger.error("登录失败，尝试使用Basic Auth继续")
                self.status_label.setText("登录失败，尝试Basic Auth")

            # Get ONLY top-level catalogs - no recursion
            catalogs = self.client.get_catalogs()

            if catalogs:
                self.catalog_tree.clear()
                # 存储目录URL，以便在用户选择时使用
                self.catalog_urls = {}

                # Add top-level catalogs to tree
                for catalog in catalogs:
                    # Create tree item
                    item = QTreeWidgetItem([catalog["title"]])
                    # Store URL in the item
                    item.setData(0, Qt.UserRole, catalog["url"])
                    # Store whether children are loaded
                    item.setData(
                        0, Qt.UserRole + 1, False
                    )  # UserRole + 1 = children_loaded flag
                    # Add a dummy child to show expand icon (we'll remove it when loading real children)
                    dummy_item = QTreeWidgetItem(["Loading..."])
                    item.addChild(dummy_item)
                    # Add to tree
                    self.catalog_tree.addTopLevelItem(item)
                    # Store in dictionary for quick access
                    self.catalog_urls[catalog["title"]] = catalog["url"]

                self.status_label.setText(f"已连接到 {url}")
                self.refresh_btn.setEnabled(True)

                # Load first catalog if available
                if catalogs:
                    self.current_catalog = catalogs[0]["url"]
                    self.load_books()
            else:
                self.status_label.setText(f"已连接，但在 {url} 未找到目录")

        except Exception as e:
            self.status_label.setText(f"连接失败: {str(e)}")
            logger.exception(f"连接失败: {e}")
            QMessageBox.critical(self, "连接错误", f"无法连接到OPDS服务器:\n{str(e)}")

    def _add_catalogs_to_tree(self, catalogs, parent_item):
        """Recursively add catalogs to the tree"""
        for catalog in catalogs:
            # Create tree item
            item = QTreeWidgetItem([catalog["title"]])
            # Store URL in the item
            item.setData(0, Qt.UserRole, catalog["url"])
            # Store whether children are loaded
            item.setData(
                0, Qt.UserRole + 1, False
            )  # UserRole + 1 = children_loaded flag
            # Add a dummy child to show expand icon
            dummy_item = QTreeWidgetItem(["Loading..."])
            item.addChild(dummy_item)
            # Add to parent item
            parent_item.addChild(item)
            # Store in dictionary for quick access
            self.catalog_urls[catalog["title"]] = catalog["url"]

    def on_catalog_item_expanded(self, item):
        """Handle catalog item expansion - load children dynamically"""
        # Check if children have already been loaded
        children_loaded = item.data(0, Qt.UserRole + 1)

        if not children_loaded:
            # Get the URL for this item
            url = item.data(0, Qt.UserRole)

            if url:
                try:
                    # Update status
                    self.status_label.setText(f"正在加载 {item.text(0)} 的子目录...")

                    # Remove the dummy "Loading..." item
                    item.takeChild(0)

                    # Get child catalogs
                    child_catalogs = self.client.get_catalogs(url)

                    if child_catalogs:
                        # Add child catalogs
                        for catalog in child_catalogs:
                            # Create child item
                            child_item = QTreeWidgetItem([catalog["title"]])
                            # Store URL in the item
                            child_item.setData(0, Qt.UserRole, catalog["url"])
                            # Store whether children are loaded
                            child_item.setData(
                                0, Qt.UserRole + 1, False
                            )  # UserRole + 1 = children_loaded flag
                            # Add a dummy child to show expand icon if needed
                            dummy_child = QTreeWidgetItem(["Loading..."])
                            child_item.addChild(dummy_child)
                            # Add to parent
                            item.addChild(child_item)
                            # Store in dictionary
                            self.catalog_urls[catalog["title"]] = catalog["url"]

                    # Mark children as loaded
                    item.setData(0, Qt.UserRole + 1, True)

                    # Restore status
                    self.status_label.setText(f'已连接到 {prefs.get("opds_url", "")}')

                except Exception as e:
                    # Show error message
                    QMessageBox.warning(
                        self, "加载子目录错误", f"加载子目录失败: {str(e)}"
                    )
                    # Restore the dummy item if loading failed
                    dummy_item = QTreeWidgetItem(["Loading failed - Click to retry"])
                    item.addChild(dummy_item)
                    # Mark children as NOT loaded (so user can retry)
                    item.setData(0, Qt.UserRole + 1, False)

    def load_books(self):
        """Load books from the current catalog"""
        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug(
            f"调用load_books方法，current_catalog: {self.current_catalog}, client: {self.client is not None}"
        )

        if not self.client or not self.current_catalog:
            logger.debug(f"client或current_catalog为空，返回")
            return

        try:
            logger.debug(f"开始加载书籍，设置进度条可见")
            self.progress_bar.setVisible(True)
            self.progress_bar.setRange(0, 0)  # 不确定进度

            logger.debug(f"调用self.client.get_books({self.current_catalog})")
            books = self.client.get_books(self.current_catalog)
            logger.debug(f"get_books返回 {len(books)} 本书籍")

            logger.debug(f"调用self.books_model.setBooks")
            self.books_model.setBooks(books)
            logger.debug(f"setBooks调用完成")

            logger.debug(f"设置status_label为'已从目录加载 {len(books)} 本书籍'")
            self.status_label.setText(f"已从目录加载 {len(books)} 本书籍")

            logger.debug(f"启用拉取按钮")
            # Enable pull button when books are loaded
            self.pull_btn.setEnabled(True)
            logger.debug(f"拉取按钮已启用，当前状态: {self.pull_btn.isEnabled()}")

        except Exception as e:
            logger.exception(f"加载书籍时出错: {e}")
            QMessageBox.warning(self, "加载书籍错误", f"加载书籍失败: {str(e)}")
            self.status_label.setText("加载书籍错误")

        finally:
            logger.debug(f"设置进度条不可见")
            self.progress_bar.setVisible(False)

    def on_catalog_tree_item_clicked(self, item, column):
        """Handle catalog tree item selection"""
        # Get URL from item data
        url = item.data(0, Qt.UserRole)
        if url:
            self.current_catalog = url
            self.load_books()

    def on_search_changed(self, text):
        """Handle search text change"""
        # Implement simple search filtering
        search_text = text.lower()

        # Create a proxy model for filtering
        from PyQt5.QtCore import QSortFilterProxyModel

        # Check if we already have a proxy model
        if not hasattr(self, "proxy_model"):
            self.proxy_model = QSortFilterProxyModel()
            self.proxy_model.setSourceModel(self.books_model)
            self.proxy_model.setFilterKeyColumn(-1)  # Filter all columns
            self.books_table.setModel(self.proxy_model)

        # Set filter
        self.proxy_model.setFilterFixedString(search_text)
        self.proxy_model.setFilterCaseSensitivity(Qt.CaseInsensitive)

    def on_book_selected(self):
        """Handle book selection change"""
        indexes = self.books_table.selectionModel().selectedRows()
        if indexes:
            index = indexes[0]

            # Check if we're using a proxy model
            if hasattr(self, "proxy_model"):
                # Map the index to the source model
                source_index = self.proxy_model.mapToSource(index)
                row = source_index.row()
            else:
                row = index.row()

            book = self.books_model.getBook(row)
            if book:
                # Update details text
                details = f"<b>Title:</b> {book.title}<br>"
                details += f"<b>Authors:</b> {', '.join(book.authors)}<br>"
                details += f"<b>Updated:</b> {book.updated.strftime('%Y-%m-%d %H:%M') if book.updated else 'N/A'}<br>"
                details += f"<b>Summary:</b><br>{book.summary}<br><br>"
                details += f"<b>Available Formats:</b><br>"
                for fmt, url in book.formats.items():
                    details += f"  • {fmt}: {url}<br>"

                self.details_text.setHtml(details)

    def refresh_books(self):
        """Refresh the book list by clearing cache, rechecking configuration, and reloading"""
        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug("调用refresh_books方法，刷新书籍列表")

        # 首先检查当前配置是否仍然有效
        current_url = prefs.get("opds_url", "")
        if (
            self.client
            and hasattr(self.client, "base_url")
            and self.client.base_url != current_url
        ):
            logger.debug(
                f"配置已变更，重新连接。旧URL: {self.client.base_url}, 新URL: {current_url}"
            )
            # 如果配置已变更，重新加载配置
            self.refresh_settings()
            return

        if self.client and self.current_catalog:
            # 清除当前目录的书籍缓存
            cache_key = f"books_{self.current_catalog}"
            self.client.cache.delete(cache_key)
            logger.debug(f"已清除当前目录的书籍缓存: {self.current_catalog}")

        # 重新加载书籍
        self.load_books()

    def pull_selected_books(self):
        """Pull selected books to Calibre library"""
        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug("点击了'拉取书籍'按钮")

        if not self.current_catalog:
            logger.debug("未选择目录，显示警告")
            QMessageBox.warning(self, "未选择目录", "请先选择一个目录")
            return

        # Get all books in current catalog
        logger.debug(f"获取当前目录 {self.current_catalog} 中的所有书籍")
        books = self.client.get_books(self.current_catalog)
        logger.debug(f"获取到 {len(books)} 本书籍")

        if not books:
            logger.debug("当前目录中没有书籍，显示警告")
            QMessageBox.warning(self, "没有书籍", "当前目录中没有书籍")
            return

        # Get parent GUI to access Calibre's library
        parent_gui = self.parent()
        if not parent_gui:
            logger.debug("未找到父GUI，无法访问Calibre库")
            QMessageBox.warning(self, "错误", "无法访问Calibre库")
            return

        db = parent_gui.library_view.model().db

        # Create and show the book selection dialog
        logger.debug(f"创建书籍选择对话框，包含 {len(books)} 本书籍")
        dialog = BookSelectionDialog(
            self, books, parent_gui
        )  # Pass parent_gui instead of db
        result = dialog.exec_()
        logger.debug(f"书籍选择对话框返回值: {result}")

        if result == QDialog.Accepted:
            # Get selected books
            selected_books = dialog.get_selected_books()
            logger.debug(f"获取到 {len(selected_books)} 本选中的书籍")

            if not selected_books:
                logger.debug("未选择任何书籍，显示信息")
                QMessageBox.information(self, "已取消", "未选择任何书籍")
                return

            # Download selected books
            logger.debug(f"开始下载 {len(selected_books)} 本选中的书籍")
            self._download_selected_books(selected_books, parent_gui)
        else:
            logger.debug("用户取消了书籍选择对话框")

    def _download_selected_books(self, books, parent_gui):
        """Download selected books to Calibre library"""
        # Import required modules at the method level for clarity
        logger = logging.getLogger("calibre_plugins.opds_sync")
        import tempfile
        import os

        total = len(books)
        success_count = 0
        failed_count = 0

        db = parent_gui.library_view.model().db

        # Get proper extension from MIME type
        mime_to_ext = {
            "application/epub+zip": ".epub",
            "application/pdf": ".pdf",
            "application/mobi": ".mobi",
            "application/x-mobipocket-ebook": ".mobi",
            "application/azw3": ".azw3",
            "application/x-mobi8-ebook": ".azw3",
        }

        for i, book in enumerate(books):
            self.status_label.setText(f"正在下载 ({i+1}/{total}): {book.title}...")
            self.progress_bar.setVisible(True)
            self.progress_bar.setRange(0, total)
            self.progress_bar.setValue(i)

            try:
                if book.formats:
                    # 再次检查书籍是否已存在，避免重复导入
                    # 准备书籍的唯一标识键
                    book_title = book.title.lower() if book.title else ""
                    book_authors = book.authors or []
                    book_author_key = tuple(sorted([a.lower() for a in book_authors]))

                    # 获取当前库中已存在的书籍
                    current_existing = self._get_existing_books_during_download(
                        parent_gui
                    )

                    # 检查当前书籍是否已存在
                    if (book_title, book_author_key) in current_existing:
                        logger.debug(f"✗ 跳过已存在的书籍: {book.title}")
                        continue

                    # For simplicity, just download the first format for now
                    formats = list(book.formats.keys())
                    format_to_download = formats[0]
                    download_url = book.formats[format_to_download]

                    # Create a temporary file name with correct extension
                    # Default extension to .epub if unknown
                    ext = mime_to_ext.get(format_to_download, ".epub")
                    temp_file = tempfile.NamedTemporaryFile(suffix=ext, delete=False)
                    temp_file.close()

                    # Download the book
                    logger.debug(
                        f"开始下载书籍: {book.title}, URL: {download_url}, 保存到: {temp_file.name}"
                    )
                    success = self.client.download_book(download_url, temp_file.name)

                    if success:
                        logger.debug(
                            f"✓ 下载成功: {book.title}, 文件大小: {os.path.getsize(temp_file.name)} 字节"
                        )
                        # Add to Calibre library using the correct GUI API for Calibre 8.16.2
                        try:
                            # 使用Calibre GUI的正确API来添加书籍，而不是直接使用数据库方法
                            logger.debug(f"使用GUI API导入书籍: {temp_file.name}")

                            # 调用parent_gui的add_books方法，这是添加书籍的正确方式
                            # 在Calibre 8.16.2中，这个方法会处理所有导入逻辑
                            if hasattr(parent_gui, "add_books"):
                                # 这是添加书籍的正确方式
                                added = parent_gui.add_books(
                                    [temp_file.name], add_duplicates=False
                                )
                                logger.debug(f"parent_gui.add_books 返回值: {added}")

                                if added:
                                    logger.debug(f"✓ 导入成功: {book.title}")
                                    success_count += 1
                                else:
                                    logger.debug(
                                        f"✗ 导入失败: {book.title}, GUI add_books 返回 False"
                                    )
                                    failed_count += 1
                            else:
                                # 回退方案：使用Calibre 8.16.2正确的add_books API
                                logger.debug(
                                    "尝试使用Calibre 8.16.2正确的add_books API"
                                )

                                # 获取正确的数据库API实例
                                # 在Calibre 8.16.2中，应该使用new_api
                                main_db = parent_gui.library_view.model().db

                                # 检查是否有new_api属性，这是Calibre 8.16.2中添加书籍的正确方式
                                if hasattr(main_db, "new_api"):
                                    logger.debug("使用new_api添加书籍")

                                    # 使用new_api的add_books方法
                                    from calibre.ebooks.metadata.meta import (
                                        get_metadata,
                                    )

                                    # 获取书籍元数据
                                    with open(temp_file.name, "rb") as f:
                                        mi = get_metadata(f, ext[1:])

                                    # 使用OPDS feed中的title覆盖从文件中提取的标题
                                    # 确保导入成功时使用的是OPDS feed中的title
                                    mi.title = book.title

                                    # 也可以设置其他元数据，如作者
                                    if book.authors:
                                        mi.authors = book.authors

                                    # 准备add_books所需的参数格式
                                    # books应该是一个包含(mi, format_map)元组的列表
                                    books = [(mi, {ext[1:]: temp_file.name})]

                                    # 调用new_api的add_books方法
                                    result = main_db.new_api.add_books(
                                        books, add_duplicates=False
                                    )
                                    logger.debug(f"new_api.add_books 返回值: {result}")

                                    # 处理返回值：(ids, duplicates)
                                    added_ids, duplicates = result

                                    if added_ids and len(added_ids) > 0:
                                        logger.debug(
                                            f"✓ 导入成功: {book.title}, 添加的书籍ID: {added_ids}"
                                        )
                                        success_count += 1
                                    else:
                                        logger.debug(
                                            f"✗ 导入失败: {book.title}, 书籍已存在或添加失败"
                                        )
                                        failed_count += 1
                                else:
                                    # 旧版本回退方案
                                    logger.debug("使用旧版add_books API")

                                    # 直接使用旧版add_books方法
                                    add_result = main_db.add_books(
                                        paths=[temp_file.name],
                                        formats={temp_file.name: ext[1:]},
                                    )

                                    logger.debug(
                                        f"旧版main_db.add_books 返回值: {add_result}"
                                    )

                                    # 处理旧版返回值
                                    if isinstance(add_result, tuple):
                                        added_ids, skipped_count = add_result

                                        if added_ids or skipped_count == 0:
                                            logger.debug(f"✓ 导入成功: {book.title}")
                                            success_count += 1
                                        else:
                                            logger.debug(
                                                f"✗ 导入失败: {book.title}, 跳过数量: {skipped_count}"
                                            )
                                            failed_count += 1
                                    else:
                                        if add_result:
                                            logger.debug(f"✓ 导入成功: {book.title}")
                                            success_count += 1
                                        else:
                                            logger.debug(f"✗ 导入失败: {book.title}")
                                            failed_count += 1
                        except Exception as add_e:
                            logger.exception(
                                f"✗ 导入时发生异常: {book.title}, 错误: {add_e}"
                            )
                            failed_count += 1
                    else:
                        logger.debug(f"✗ 下载失败: {book.title}")
                        failed_count += 1

            except Exception as e:
                failed_count += 1
                logger.exception(f"处理书籍 '{book.title}' 时出错: {e}")
            finally:
                # Clean up
                try:
                    if "temp_file" in locals():
                        os.unlink(temp_file.name)
                except:
                    pass

        self.progress_bar.setVisible(False)
        self.status_label.setText(f'已连接到 {prefs.get("opds_url", "")}')

        # Show results
        QMessageBox.information(
            self, "拉取完成", f"拉取结果: {success_count} 成功, {failed_count} 失败"
        )

        # Refresh Calibre's library view - simplified version without LibraryModel import
        try:
            # Try different refresh methods that work in most Calibre versions
            if hasattr(parent_gui.library_view.model(), "refresh"):
                parent_gui.library_view.model().refresh()
            elif hasattr(parent_gui.library_view, "refresh"):
                parent_gui.library_view.refresh()
            elif hasattr(parent_gui, "refresh_all_views"):
                parent_gui.refresh_all_views()
            # No exception handling needed here - if none of the methods exist, we just skip refreshing
        except Exception:
            # Ignore any refresh errors - better than crashing
            pass

    def _get_existing_books_during_download(self, parent_gui):
        """在下载过程中获取当前库中已存在的书籍，用于再次检查"""
        existing = set()
        logger = logging.getLogger("calibre_plugins.opds_sync")

        try:
            # 使用与BookSelectionDialog相同的逻辑获取已存在的书籍
            db = parent_gui.library_view.model().db

            if hasattr(db, "new_api"):
                # 使用new_api获取所有书籍
                all_book_ids = db.new_api.all_book_ids()
                for book_id in all_book_ids:
                    try:
                        mi = db.new_api.get_metadata(book_id)
                        if mi:
                            title = mi.title.lower() if mi.title else ""
                            authors = mi.authors or []
                            author_key = tuple(sorted([a.lower() for a in authors]))
                            existing.add((title, author_key))
                    except Exception as e:
                        continue

        except Exception as e:
            logger.debug(f"获取已存在书籍时出错: {e}")

        return existing

    def _get_all_local_books(self, parent_gui):
        """获取本地Calibre库中的所有书籍"""
        local_books = []
        logger = logging.getLogger("calibre_plugins.opds_sync")

        try:
            db = parent_gui.library_view.model().db

            if hasattr(db, "new_api"):
                # 使用new_api获取所有书籍
                all_book_ids = db.new_api.all_book_ids()
                logger.debug(f"获取到本地书籍ID: {len(all_book_ids)} 本")

                for book_id in all_book_ids:
                    try:
                        mi = db.new_api.get_metadata(book_id)
                        if mi:
                            # 获取书籍格式
                            formats = db.new_api.formats(book_id)
                            formats_list = list(formats) if formats else []

                            # 获取书籍的绝对路径
                            format_abspaths = {}
                            for fmt in formats_list:
                                fmt_path = db.new_api.format_abspath(book_id, fmt)
                                if fmt_path:
                                    format_abspaths[fmt] = fmt_path

                            # 创建本地书籍字典
                            local_book = {
                                "id": book_id,
                                "title": mi.title,
                                "authors": mi.authors,
                                "formats": format_abspaths,
                                "metadata": mi,
                            }
                            local_books.append(local_book)
                    except Exception as e:
                        logger.debug(f"处理本地书籍ID {book_id} 时出错: {e}")
                        continue

        except Exception as e:
            logger.exception(f"获取本地书籍时出错: {e}")

        logger.debug(f"成功获取本地书籍: {len(local_books)} 本")
        return local_books

    def push_books(self):
        """Push books from Calibre library to OPDS server using all_books interface"""
        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug("点击了'上传书籍'按钮")

        # 首先检查配置是否有效
        opds_url = prefs.get("opds_url", "")
        if not opds_url:
            logger.debug("未配置opds_url，显示警告")
            QMessageBox.warning(
                self, "未配置", "请在首选项 -> 插件 -> OPDS Sync 中配置OPDS URL"
            )
            return

        # 检查client是否存在或配置是否变更
        if not self.client or self.client.base_url != opds_url:
            logger.debug("客户端不存在或配置已变更，重新连接")
            # 重新加载配置和连接
            self.refresh_settings()
            if not self.client:
                logger.debug("重新连接失败")
                return

        # Get the parent GUI to access Calibre's library
        parent_gui = self.parent()
        if not parent_gui:
            logger.debug("未找到父GUI，无法访问Calibre库")
            QMessageBox.warning(self, "错误", "无法访问Calibre库")
            return

        # 使用最新配置的all_books接口
        all_books_url = prefs.get("all_books_url", "")
        if not all_books_url:
            logger.debug("未配置all_books_url，显示警告")
            QMessageBox.warning(
                self, "未配置", "请在首选项 -> 插件 -> OPDS Sync 中配置All Books URL"
            )
            return
        logger.debug(f"使用all_books接口: {all_books_url}")

        try:
            # 设置状态和进度条
            self.status_label.setText(f"正在获取远程书籍列表...")
            self.progress_bar.setVisible(True)
            self.progress_bar.setRange(0, 0)  # 不确定进度

            # 获取远程all_books下的所有书籍
            logger.debug(f"调用self.client.get_books({all_books_url})")
            remote_books = self.client.get_books(all_books_url)
            logger.debug(f"获取到远程书籍: {len(remote_books)} 本")

            # 获取本地所有书籍
            logger.debug("调用self._get_all_local_books")
            local_books = self._get_all_local_books(parent_gui)
            logger.debug(f"获取到本地书籍: {len(local_books)} 本")

            # 创建并显示书籍上传选择对话框
            logger.debug(
                f"创建书籍上传选择对话框，本地书籍: {len(local_books)} 本, 远程书籍: {len(remote_books)} 本"
            )
            dialog = BookUploadSelectionDialog(self, local_books, remote_books)
            result = dialog.exec_()
            logger.debug(f"书籍上传选择对话框返回值: {result}")

            if result == QDialog.Accepted:
                # 获取选中的要上传的书籍
                selected_books = dialog.get_selected_books()
                logger.debug(f"获取到 {len(selected_books)} 本选中的书籍")

                if not selected_books:
                    logger.debug("未选择任何书籍，显示信息")
                    QMessageBox.information(self, "已取消", "未选择任何书籍")
                    return

                # 确认上传
                reply = QMessageBox.question(
                    self,
                    "上传书籍",
                    f"确定要上传 {len(selected_books)} 本书籍到OPDS服务器吗?",
                    QMessageBox.Yes | QMessageBox.No,
                    QMessageBox.Yes,
                )

                if reply == QMessageBox.Yes:
                    # 执行上传操作
                    total = len(selected_books)
                    uploaded_count = 0
                    failed_count = 0

                    for i, book in enumerate(selected_books):
                        self.status_label.setText(
                            f'正在上传 ({i+1}/{total}): {book["title"]}...'
                        )
                        self.progress_bar.setRange(0, total)
                        self.progress_bar.setValue(i)

                        try:
                            if book["formats"]:
                                # For simplicity, just upload the first format
                                format_to_upload = list(book["formats"].keys())[0]
                                file_path = book["formats"][format_to_upload]

                                if file_path:
                                    # Upload the book
                                    logger.debug(
                                        f"调用self.client.upload_book({file_path})"
                                    )
                                    success = self.client.upload_book(file_path)

                                    if success:
                                        logger.debug(f"✓ 上传成功: {book['title']}")
                                        uploaded_count += 1
                                    else:
                                        logger.debug(f"✗ 上传失败: {book['title']}")
                                        failed_count += 1
                                else:
                                    logger.debug(f"✗ 无法获取文件路径: {book['title']}")
                                    failed_count += 1
                            else:
                                logger.debug(f"✗ 没有可用格式: {book['title']}")
                                failed_count += 1

                        except Exception as e:
                            failed_count += 1
                            logger.exception(f"处理书籍 '{book['title']}' 时出错: {e}")

                    # 显示上传结果
                    self.status_label.setText(f'已连接到 {prefs.get("opds_url", "")}')
                    self.progress_bar.setVisible(False)

                    QMessageBox.information(
                        self,
                        "上传完成",
                        f"上传结果: {uploaded_count} 成功, {failed_count} 失败",
                    )

                    # 刷新当前目录的书籍列表，显示新上传的书籍
                    self.load_books()

                    # 清除缓存，确保下次打开时不会再次勾选已上传的书籍
                    if self.client:
                        logger.debug("清除客户端缓存")
                        self.client.cache.clear()

        except Exception as e:
            logger.exception(f"上传书籍时出错: {e}")
            QMessageBox.critical(self, "上传错误", f"上传书籍时出错: {str(e)}")
        finally:
            # 重置状态和进度条
            self.status_label.setText(f'已连接到 {prefs.get("opds_url", "")}')
            self.progress_bar.setVisible(False)


class BookSelectionDialog(QDialog):
    """Dialog for selecting books to pull"""

    def __init__(self, parent, books, parent_gui):
        super().__init__(parent)
        self.setWindowTitle("选择要拉取的书籍")
        self.setMinimumSize(800, 600)

        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug(f"创建BookSelectionDialog，接收到 {len(books)} 本书籍")

        self.books = books
        self.parent_gui = parent_gui
        self.selected_books = []

        # Check existing books in Calibre library
        logger.debug("检查Calibre库中已存在的书籍")
        self.existing_books = self._get_existing_books()
        logger.debug(f"发现 {len(self.existing_books)} 本已存在的书籍")

        # Create UI
        logger.debug("初始化书籍选择对话框UI")
        self.init_ui()

    def _get_existing_books(self):
        """Get existing books from Calibre library"""
        existing = set()
        logger = logging.getLogger("calibre_plugins.opds_sync")
        try:
            # 获取Calibre库中已存在的书籍
            logger.debug("开始获取Calibre库中已存在的书籍")

            # 使用更可靠的方式获取Calibre库中的所有书籍
            # 直接使用数据库API获取所有书籍的标题和作者，避免复杂的模型操作
            if self.parent_gui and hasattr(self.parent_gui, "library_view"):
                db = self.parent_gui.library_view.model().db

                # 检查是否有new_api属性，这是Calibre 8.16.2中获取书籍的正确方式
                if hasattr(db, "new_api"):
                    logger.debug("使用new_api获取书籍列表")

                    try:
                        # 获取所有书籍ID
                        all_book_ids = db.new_api.all_book_ids()
                        logger.debug(f"获取到 {len(all_book_ids)} 本书籍ID")

                        for book_id in all_book_ids:
                            try:
                                # 获取书籍元数据
                                mi = db.new_api.get_metadata(book_id)
                                if mi:
                                    # 创建书籍的唯一标识键（标题+作者）
                                    title = mi.title.lower() if mi.title else ""
                                    authors = mi.authors or []
                                    author_key = tuple(
                                        sorted([a.lower() for a in authors])
                                    )

                                    existing.add((title, author_key))
                            except Exception as e:
                                logger.debug(f"处理书籍ID {book_id} 时出错: {e}")
                                continue
                    except Exception as e:
                        logger.debug(f"使用new_api获取书籍时出错: {e}")
                        # 回退到旧版API
                        self._get_existing_books_old(db, existing, logger)
                else:
                    # 回退到旧版API
                    self._get_existing_books_old(db, existing, logger)

            logger.debug(f"成功获取 {len(existing)} 本已存在书籍的信息")
            return existing

        except Exception as e:
            logger.exception(f"获取Calibre库中的书籍时出错: {e}")
            # 出错时返回空集合，避免影响正常流程
            return existing

    def _get_existing_books_old(self, db, existing, logger):
        """旧版API回退方案"""
        logger.debug("使用旧版API获取书籍列表")

        try:
            # 直接使用库视图模型获取书籍信息
            from PyQt5.QtCore import QModelIndex

            model = self.parent_gui.library_view.model()
            total_books = model.rowCount(QModelIndex())
            logger.debug(f"Calibre库中有 {total_books} 本书籍")

            for i in range(total_books):
                try:
                    # 尝试直接获取书籍标题，避免复杂的元数据操作
                    # 在Calibre 8.16.2中，可能需要使用不同的方法获取书籍信息
                    idx = model.index(i, 0, QModelIndex())

                    # 尝试从索引中获取标题
                    title = idx.data()
                    if title:
                        title = title.lower()

                        # 尝试获取作者信息
                        # 假设作者信息在第二列
                        author_idx = model.index(i, 1, QModelIndex())
                        authors = author_idx.data()
                        if authors:
                            # 处理作者字符串，转换为列表
                            author_list = [a.strip() for a in authors.split(" & ")]
                        else:
                            author_list = []

                        author_key = tuple(sorted([a.lower() for a in author_list]))
                        existing.add((title, author_key))
                except Exception as e:
                    logger.debug(f"处理书籍 {i} 时出错: {e}")
                    continue
        except Exception as e:
            logger.debug(f"使用旧版API获取书籍时出错: {e}")

    def is_book_existing(self, book):
        """Check if book already exists in Calibre library"""
        # Create a unique key for the book using the same logic as _get_existing_books
        title = book.title.lower() if book.title else ""
        # Handle case where book.authors might be empty or None
        authors = book.authors or []
        author_key = tuple(sorted([a.lower() for a in authors]))

        key = (title, author_key)
        return key in self.existing_books

    def init_ui(self):
        """Initialize the UI"""
        layout = QVBoxLayout(self)
        logger = logging.getLogger("calibre_plugins.opds_sync")

        # Info label
        info_label = QLabel(
            "当前目录中的所有书籍（已自动勾选本地库中没有的新书）:", self
        )
        layout.addWidget(info_label)

        # Books table
        self.books_table = QTableWidget(self)
        self.books_table.setColumnCount(4)
        self.books_table.setHorizontalHeaderLabels(["选择", "标题", "作者", "格式"])
        self.books_table.horizontalHeader().setStretchLastSection(True)

        # Set data - show all books
        self.books_table.setRowCount(len(self.books))

        for row, book in enumerate(self.books):
            # Checkbox - default checked if book is not in existing_books
            from PyQt5.QtWidgets import QCheckBox

            checkbox = QCheckBox(self)
            is_existing = self.is_book_existing(book)
            checkbox.setChecked(not is_existing)  # Default checked only if not existing
            self.books_table.setCellWidget(row, 0, checkbox)

            # Title
            title_item = QTableWidgetItem(book.title)
            self.books_table.setItem(row, 1, title_item)

            # Authors
            authors = " & ".join(book.authors) if book.authors else ""
            authors_item = QTableWidgetItem(authors)
            self.books_table.setItem(row, 2, authors_item)

            # Formats
            formats = ", ".join(book.formats.keys())
            formats_item = QTableWidgetItem(formats)
            self.books_table.setItem(row, 3, formats_item)

            # Store book in item data
            title_item.setData(Qt.UserRole, book)

        # Set column widths
        self.books_table.setColumnWidth(0, 60)
        self.books_table.setColumnWidth(1, 300)
        self.books_table.setColumnWidth(2, 200)
        self.books_table.setColumnWidth(3, 150)

        layout.addWidget(self.books_table)

        # Button box
        button_layout = QHBoxLayout()

        select_all_btn = QPushButton("全选", self)
        select_all_btn.clicked.connect(self._select_all)
        button_layout.addWidget(select_all_btn)

        deselect_all_btn = QPushButton("取消全选", self)
        deselect_all_btn.clicked.connect(self._deselect_all)
        button_layout.addWidget(deselect_all_btn)

        button_layout.addStretch()

        cancel_btn = QPushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        button_layout.addWidget(cancel_btn)

        ok_btn = QPushButton("确定", self)
        ok_btn.clicked.connect(self.accept)
        button_layout.addWidget(ok_btn)

        layout.addLayout(button_layout)

    def _select_all(self):
        """Select all books"""
        for row in range(self.books_table.rowCount()):
            checkbox = self.books_table.cellWidget(row, 0)
            if checkbox:
                checkbox.setChecked(True)

    def _deselect_all(self):
        """Deselect all books"""
        for row in range(self.books_table.rowCount()):
            checkbox = self.books_table.cellWidget(row, 0)
            if checkbox:
                checkbox.setChecked(False)

    def get_selected_books(self):
        """Get selected books"""
        selected = []
        import logging

        for row in range(self.books_table.rowCount()):
            checkbox = self.books_table.cellWidget(row, 0)
            if checkbox and checkbox.isChecked():
                title_item = self.books_table.item(row, 1)
                if title_item:
                    book = title_item.data(Qt.UserRole)
                    if book:
                        selected.append(book)
        logging.debug(f"用户选择了 {len(selected)} 本书籍")
        return selected


class BookUploadSelectionDialog(QDialog):
    """Dialog for selecting books to upload (local books not in remote)"""

    def __init__(self, parent, local_books, remote_books):
        super().__init__(parent)
        self.setWindowTitle("选择要上传的书籍")
        self.setMinimumSize(800, 600)

        logger = logging.getLogger("calibre_plugins.opds_sync")
        logger.debug(
            f"创建书籍上传选择对话框，本地书籍: {len(local_books)} 本, 远程书籍: {len(remote_books)} 本"
        )

        self.local_books = local_books
        self.remote_books = remote_books
        self.selected_books = []

        # 计算要上传的书籍（本地有但远程没有的）
        self.books_to_upload = self._find_books_to_upload()
        logger.debug(f"计算出要上传的书籍: {len(self.books_to_upload)} 本")

        # 创建UI
        self.init_ui()

    def _find_books_to_upload(self):
        """找出本地有但远程没有的书籍"""
        from collections import namedtuple

        # 先处理远程书籍，创建一个集合用于快速查找
        remote_books_set = set()

        for remote_book in self.remote_books:
            # 创建远程书籍的唯一标识（标题+作者）
            title = remote_book.title.lower() if remote_book.title else ""
            authors = remote_book.authors or []
            author_key = tuple(sorted([a.lower() for a in authors]))
            remote_books_set.add((title, author_key))

        # 找出本地有但远程没有的书籍
        books_to_upload = []

        for local_book in self.local_books:
            # 创建本地书籍的唯一标识
            title = local_book["title"].lower() if local_book["title"] else ""
            authors = local_book["authors"] or []
            author_key = tuple(sorted([a.lower() for a in authors]))

            if (title, author_key) not in remote_books_set:
                books_to_upload.append(local_book)

        return books_to_upload

    def init_ui(self):
        """Initialize the UI"""
        layout = QVBoxLayout(self)
        logger = logging.getLogger("calibre_plugins.opds_sync")

        # Info label
        info_label = QLabel("本地有但远程没有的书籍（已自动勾选）:", self)
        layout.addWidget(info_label)

        # Books table
        self.books_table = QTableWidget(self)
        self.books_table.setColumnCount(4)
        self.books_table.setHorizontalHeaderLabels(["选择", "标题", "作者", "格式"])
        self.books_table.horizontalHeader().setStretchLastSection(True)

        # Set data
        self.books_table.setRowCount(len(self.books_to_upload))

        for row, book in enumerate(self.books_to_upload):
            # Checkbox - default checked
            checkbox = QCheckBox(self)
            checkbox.setChecked(True)
            self.books_table.setCellWidget(row, 0, checkbox)

            # Title
            title_item = QTableWidgetItem(book["title"])
            self.books_table.setItem(row, 1, title_item)

            # Authors
            authors = " & ".join(book["authors"]) if book["authors"] else ""
            authors_item = QTableWidgetItem(authors)
            self.books_table.setItem(row, 2, authors_item)

            # Formats
            formats = ", ".join(book["formats"]) if book["formats"] else ""
            formats_item = QTableWidgetItem(formats)
            self.books_table.setItem(row, 3, formats_item)

            # Store book in item data
            title_item.setData(Qt.UserRole, book)

        # Set column widths
        self.books_table.setColumnWidth(0, 60)
        self.books_table.setColumnWidth(1, 300)
        self.books_table.setColumnWidth(2, 200)
        self.books_table.setColumnWidth(3, 150)

        layout.addWidget(self.books_table)

        # Button box
        button_layout = QHBoxLayout()

        select_all_btn = QPushButton("全选", self)
        select_all_btn.clicked.connect(self._select_all)
        button_layout.addWidget(select_all_btn)

        deselect_all_btn = QPushButton("取消全选", self)
        deselect_all_btn.clicked.connect(self._deselect_all)
        button_layout.addWidget(deselect_all_btn)

        button_layout.addStretch()

        cancel_btn = QPushButton("取消", self)
        cancel_btn.clicked.connect(self.reject)
        button_layout.addWidget(cancel_btn)

        ok_btn = QPushButton("确定", self)
        ok_btn.clicked.connect(self.accept)
        button_layout.addWidget(ok_btn)

        layout.addLayout(button_layout)

    def _select_all(self):
        """Select all books"""
        for row in range(self.books_table.rowCount()):
            checkbox = self.books_table.cellWidget(row, 0)
            if checkbox:
                checkbox.setChecked(True)

    def _deselect_all(self):
        """Deselect all books"""
        for row in range(self.books_table.rowCount()):
            checkbox = self.books_table.cellWidget(row, 0)
            if checkbox:
                checkbox.setChecked(False)

    def get_selected_books(self):
        """Get selected books to upload"""
        selected = []
        import logging

        for row in range(self.books_table.rowCount()):
            checkbox = self.books_table.cellWidget(row, 0)
            if checkbox and checkbox.isChecked():
                title_item = self.books_table.item(row, 1)
                if title_item:
                    book = title_item.data(Qt.UserRole)
                    if book:
                        selected.append(book)
        logging.debug(f"用户选择了 {len(selected)} 本书籍进行上传")
        return selected
