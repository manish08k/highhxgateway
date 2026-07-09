from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth import extract_api_key_header, resolve_api_key
from app.database import get_db
from app.kafka_producer import usage_producer
from app.proxy import forward_request
from app.rate_limiter import RateLimiter
from app.redis_client import get_redis

router = APIRouter(tags=["gateway"])


def get_rate_limiter() -> RateLimiter:
    return RateLimiter(get_redis(), window_seconds=60)


@router.api_route(
    "/gw/{tenant_slug}/{downstream_path:path}",
    methods=["GET", "POST", "PUT", "PATCH", "DELETE"],
)
async def proxy_endpoint(
    tenant_slug: str,
    downstream_path: str,
    request: Request,
    api_key: str = Depends(extract_api_key_header),
    db: AsyncSession = Depends(get_db),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> Response:
    auth_ctx = await resolve_api_key(db, api_key)

    if auth_ctx.tenant.slug != tenant_slug:
        # The key is valid, but not for this tenant's namespace — treat like
        # any other auth failure rather than leaking which slug is correct.
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or revoked API key")

    allowed, current_count = await limiter.check(
        identity_key=auth_ctx.api_key.id,
        limit_per_window=auth_ctx.api_key.rate_limit_per_minute,
    )
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Rate limit exceeded ({auth_ctx.api_key.rate_limit_per_minute} req/min)",
            headers={"Retry-After": "60"},
        )

    response, latency_ms = await forward_request(request, auth_ctx.tenant.upstream_base_url, downstream_path)

    await usage_producer.publish_usage_event(
        tenant_id=auth_ctx.tenant.id,
        api_key_id=auth_ctx.api_key.id,
        path=downstream_path,
        status_code=response.status_code,
        latency_ms=latency_ms,
    )

    response.headers["X-RateLimit-Limit"] = str(auth_ctx.api_key.rate_limit_per_minute)
    response.headers["X-RateLimit-Remaining"] = str(
        max(0, auth_ctx.api_key.rate_limit_per_minute - current_count)
    )
    return response
