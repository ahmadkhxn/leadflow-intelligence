"""Fixed-window rate limiting backed by Redis."""
import time

from fastapi import Request

from app.core.config import get_settings
from app.core.errors import RateLimitError
from app.core.logging import get_logger
from app.core.redis_client import get_redis

logger = get_logger(__name__)


def client_ip(request: Request) -> str:
    """Return the caller IP. Proxy headers are used only when explicitly trusted."""
    settings = get_settings()
    if settings.trust_proxy_headers:
        forwarded = request.headers.get("x-forwarded-for", "")
        if forwarded:
            return forwarded.split(",")[0].strip() or "unknown"
    return request.client.host if request.client else "unknown"


def check_rate_limit(key: str, limit: int | None = None, window_seconds: int = 60) -> None:
    """Count requests per key and window. Fails open if Redis is unavailable."""
    limit = limit if limit is not None else get_settings().auth_rate_limit_per_minute
    if limit <= 0:
        return
    now = int(time.time())
    bucket = f"ratelimit:{key}:{now // window_seconds}"
    try:
        client = get_redis()
        count = client.incr(bucket)
        if count == 1:
            client.expire(bucket, window_seconds + 1)
    except Exception:
        logger.warning("Rate limit store unavailable; allowing request", extra={"extra_fields": {"key": key}})
        return
    if count > limit:
        raise RateLimitError("Too many attempts. Try again shortly.", retry_after=window_seconds - now % window_seconds)
