"""Simple in-memory cache with TTL support."""

import time
import threading
from functools import wraps


class SimpleCache:
    """Thread-safe in-memory cache with TTL (Time To Live)."""
    
    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()
    
    def get(self, key, default=None):
        """Get cached value if not expired."""
        with self._lock:
            if key not in self._cache:
                return default
            
            value, expiry = self._cache[key]
            if expiry and time.time() > expiry:
                # Expired
                del self._cache[key]
                return default
            
            return value
    
    def set(self, key, value, ttl=None):
        """Set cache value with optional TTL in seconds."""
        with self._lock:
            expiry = time.time() + ttl if ttl else None
            self._cache[key] = (value, expiry)
    
    def delete(self, key):
        """Delete specific key from cache."""
        with self._lock:
            self._cache.pop(key, None)
    
    def clear(self):
        """Clear entire cache."""
        with self._lock:
            self._cache.clear()
    
    def get_stats(self):
        """Get cache statistics."""
        with self._lock:
            total = len(self._cache)
            expired = 0
            now = time.time()
            
            for value, expiry in self._cache.values():
                if expiry and now > expiry:
                    expired += 1
            
            return {
                'total_keys': total,
                'expired_keys': expired,
                'active_keys': total - expired
            }


# Sentinel value for cache misses (to distinguish from None/False/0/[] cached values)
_CACHE_MISS = object()


def cached(ttl=60, key_func=None):
    """
    Decorator for caching function results.
    
    Args:
        ttl: Time to live in seconds (None = no expiry)
        key_func: Function to generate cache key from args (default: str(args))
    """
    def decorator(func):
        cache = SimpleCache()
        
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Generate cache key
            if key_func:
                cache_key = key_func(*args, **kwargs)
            else:
                cache_key = f"{func.__name__}:{str(args)}:{str(kwargs)}"
            
            # Try to get from cache - use sentinel to detect miss
            result = cache.get(cache_key, default=_CACHE_MISS)
            if result is not _CACHE_MISS:
                return result
            
            # Call function and cache result
            result = func(*args, **kwargs)
            cache.set(cache_key, result, ttl)
            return result
        
        # Attach cache object for manual invalidation
        wrapper.cache = cache
        return wrapper
    
    return decorator
