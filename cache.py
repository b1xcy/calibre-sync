# -*- coding: utf-8 -*-
"""
Cache mechanism for OPDS Sync plugin
"""
import time
from typing import Dict, Any, List

class OPDSCache:
    """Cache for OPDS catalogs and books"""
    
    def __init__(self, cache_timeout: int = 3600):
        """Initialize cache with timeout in seconds"""
        self.cache = {}
        self.cache_timeout = cache_timeout
    
    def get(self, key: str) -> Any:
        """Get item from cache if not expired"""
        if key in self.cache:
            item = self.cache[key]
            if time.time() - item['timestamp'] < self.cache_timeout:
                return item['data']
            # Remove expired item
            del self.cache[key]
        return None
    
    def set(self, key: str, data: Any) -> None:
        """Set item in cache with current timestamp"""
        self.cache[key] = {
            'data': data,
            'timestamp': time.time()
        }
    
    def clear(self) -> None:
        """Clear all cache"""
        self.cache.clear()
    
    def delete(self, key: str) -> None:
        """Delete specific item from cache"""
        if key in self.cache:
            del self.cache[key]
    
    def has(self, key: str) -> bool:
        """Check if item exists in cache and is not expired"""
        return self.get(key) is not None