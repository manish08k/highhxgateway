import time

import httpx
from fastapi import HTTPException, Request, Response, status

from app.config import get_settings

settings = get_settings()

# A single shared client (connection pooling) reused across requests.
_client: httpx.AsyncClient | None = None

# Headers that must not be blindly forwarded upstream or back to the caller,
# since they are connection-scoped or would leak internal gateway details.
_HOP_BY_HOP_HEADERS = {
    "connection",
    "keep-alive",
    "proxy-authenticate",
    "proxy-authorization",
    "te",
    "trailers",
    "transfer-encoding",
    "upgrade",
    "host",
    "content-length",
}


def get_http_client() -> httpx.AsyncClient:
    global _client
    if _client is None:
        _client = httpx.AsyncClient(timeout=settings.PROXY_TIMEOUT_SECONDS)
    return _client


async def close_http_client() -> None:
    global _client
    if _client is not None:
        await _client.aclose()
        _client = None


# Headers that belong to the gateway's own auth layer and must never leak
# to the tenant's upstream service — it has no business seeing the
# caller's gateway API key.
_GATEWAY_ONLY_HEADERS = {
    "x-api-key",
}


def _filter_headers(headers: httpx.Headers, extra_strip: set[str] = frozenset()) -> dict[str, str]:
    strip = _HOP_BY_HOP_HEADERS | extra_strip
    return {k: v for k, v in headers.items() if k.lower() not in strip}


async def forward_request(
    request: Request, upstream_base_url: str, downstream_path: str
) -> tuple[Response, int]:
    """Forwards an incoming request to the tenant's upstream service.

    Returns (fastapi_response, latency_ms) so the caller can log usage
    without re-timing the request.
    """
    body = await request.body()
    if len(body) > settings.MAX_REQUEST_BODY_BYTES:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="Request body too large")

    target_url = f"{upstream_base_url.rstrip('/')}/{downstream_path.lstrip('/')}"
    forward_headers = _filter_headers(request.headers, extra_strip=_GATEWAY_ONLY_HEADERS)

    client = get_http_client()
    start = time.perf_counter()
    try:
        upstream_response = await client.request(
            method=request.method,
            url=target_url,
            params=request.query_params,
            headers=forward_headers,
            content=body,
        )
    except httpx.ConnectTimeout as exc:
        raise HTTPException(status_code=status.HTTP_504_GATEWAY_TIMEOUT, detail="Upstream timed out") from exc
    except httpx.ConnectError as exc:
        raise HTTPException(status_code=status.HTTP_502_BAD_GATEWAY, detail="Upstream unreachable") from exc
    latency_ms = int((time.perf_counter() - start) * 1000)

    response = Response(
        content=upstream_response.content,
        status_code=upstream_response.status_code,
        headers=_filter_headers(upstream_response.headers),
        media_type=upstream_response.headers.get("content-type"),
    )
    return response, latency_ms
