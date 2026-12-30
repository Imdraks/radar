"""
Redis caching utilities for performance optimization
"""
import json
import hashlib
from typing import Optional, Any, Callable
from functools import wraps
import redis
from app.core.config import settings

# Initialize Redis connection pool
redis_pool = redis.ConnectionPool.from_url(
    settings.redis_url,
    max_connections=50,
    decode_responses=True,
    socket_connect_timeout=1,
    socket_timeout=1,
)

redis_client = redis.Redis(connection_pool=redis_pool)


def get_cache_key(*args, **kwargs) -> str:
    """Generate a cache key from function arguments"""
    key_data = json.dumps({"args": args, "kwargs": kwargs}, sort_keys=True, default=str)
    return hashlib.md5(key_data.encode()).hexdigest()


def cache_result(prefix: str, ttl: int = 300):
    """
    Decorator to cache function results in Redis
    
    Args:
        prefix: Cache key prefix (e.g., "dashboard", "opportunities")
        ttl: Time to live in seconds (default 5 minutes)
    """
    def decorator(func: Callable):
        @wraps(func)
        def wrapper(*args, **kwargs):
            # Generate cache key
            key = f"cache:{prefix}:{get_cache_key(*args[1:], **kwargs)}"  # Skip 'self' or 'db'
            
            try:
                # Try to get from cache
                cached = redis_client.get(key)
                if cached:
                    return json.loads(cached)
            except Exception:
                pass  # Redis error, continue without cache
            
            # Execute function
            result = func(*args, **kwargs)
            
            try:
                # Store in cache
                redis_client.setex(key, ttl, json.dumps(result, default=str))
            except Exception:
                pass  # Redis error, continue without caching
            
            return result
        return wrapper
    return decorator


def invalidate_cache(prefix: str):
    """Invalidate all cache keys with given prefix"""
    try:
        batch = []
        for key in redis_client.scan_iter(match=f"cache:{prefix}:*", count=200):
            batch.append(key)
            if len(batch) == 200:
                redis_client.delete(*batch)
                batch.clear()
        if batch:
            redis_client.delete(*batch)
    except Exception:
        pass


def cache_get(key: str, *, strict: bool = False) -> Optional[Any]:
    """Get value from cache"""
    try:
        cached = redis_client.get(f"cache:{key}")
        if cached:
            from app.core.credential_cache import decode
            return decode(key, cached)
    except Exception:
        if strict:
            raise
    return None


def cache_set(key: str, value: Any, ttl: int = 300):
    """Set value in cache"""
    try:
        from app.core.credential_cache import encode
        redis_client.setex(f"cache:{key}", ttl, encode(key, value))
    except Exception:
        pass


def cache_replace(key: str, previous: Any, value: Any, ttl: int) -> bool:
    """Update an existing entry only while it still contains the original value."""
    from app.core.credential_cache import decode, encode

    cache_key = f"cache:{key}"
    try:
        with redis_client.pipeline() as transaction:
            transaction.watch(cache_key)
            saved = transaction.get(cache_key)
            if not saved or decode(key, saved) != previous:
                return False
            transaction.multi()
            transaction.setex(cache_key, ttl, encode(key, value))
            transaction.execute()
            return True
    except redis.WatchError:
        return False


def cache_delete(key: str, *, strict: bool = False):
    """Delete value from cache"""
    try:
        redis_client.delete(f"cache:{key}")
    except Exception:
        if strict:
            raise
