import time
import threading
from functools import wraps


class SimpleCache:
    def __init__(self):
        self._cache = {}
        self._lock = threading.Lock()

    def get(self, key, default=None):
        with self._lock:
            if key not in self._cache:
                return default

            val, exp = self._cache[key]
            if exp and time.time() > exp:
                del self._cache[key]  # lazy expire, only cleaned up on read
                return default

            return val

    def set(self, key, value, ttl=None):
        with self._lock:
            exp = time.time() + ttl if ttl else None  # exp = time.time() + ttl
            self._cache[key] = (value, exp)

    def delete(self, key):
        with self._lock:
            self._cache.pop(key, None)

    def clear(self):
        with self._lock:
            self._cache.clear()


    def get_stats(self):
        with self._lock:
            tot = len(self._cache)
            n_exp = 0
            now = time.time()

            for value, expiry in self._cache.values():
                if expiry and now > expiry:
                    n_exp += 1

            return {
                'total_keys': tot,
                'expired_keys': n_exp,
                'active_keys': tot - n_exp
            }



_CACHE_MISS = object()  # bc none can be a real cached value



def cached(ttl=60, key_func=None):
    def decorator(func):
        cch = SimpleCache()


        @wraps(func)
        def wrapper(*args, **kwargs):
            if key_func:
                ck = key_func(*args, **kwargs)
            else:
                ck = f"{func.__name__}:{str(args)}:{str(kwargs)}"  #args have to print the same every time for this to work

            res = cch.get(ck, default=_CACHE_MISS)
            if res is not _CACHE_MISS:
                return res


            res = func(*args, **kwargs)

            cch.set(ck, res, ttl)
            return res

        wrapper.cache = cch
        return wrapper

    return decorator
