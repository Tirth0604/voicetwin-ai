from fastapi import HTTPException, Request, status

from app.core.redis import get_redis


def rate_limit(bucket: str, limit: int, window_s: int):
    """Fixed-window limiter keyed by client IP, backed by Redis."""
    async def dep(req: Request) -> None:
        ip = req.client.host if req.client else "unknown"
        key = f"rl:{bucket}:{ip}"
        r = get_redis()
        count = await r.incr(key)
        if count == 1:
            await r.expire(key, window_s)
        if count > limit:
            raise HTTPException(status.HTTP_429_TOO_MANY_REQUESTS, "Rate limit exceeded")
    return dep
