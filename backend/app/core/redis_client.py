"""Shared Redis client. Redis is used for rate limits, brokers and mock failure simulation."""
from functools import lru_cache

import redis

from app.core.config import get_settings


@lru_cache
def get_redis() -> redis.Redis:
    settings = get_settings()
    return redis.Redis.from_url(
        settings.redis_url,
        decode_responses=True,
        socket_connect_timeout=1,
        socket_timeout=2,
    )


def ping_redis() -> bool:
    try:
        return bool(get_redis().ping())
    except Exception:
        return False
