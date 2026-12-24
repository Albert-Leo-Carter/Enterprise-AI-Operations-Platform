"""Request tracing and payload size protection middleware."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings
from app.core.errors import GatewayErrorCategory
from app.core.ids import generate_uuid7


class RequestGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        trace_id = (request.headers.get("X-Trace-Id") or f"tr-{generate_uuid7().hex[:16]}").strip()[:64]
        request.state.trace_id = trace_id

        max_bytes = get_settings().MAX_REQUEST_BODY_BYTES
        content_length = request.headers.get("Content-Length")
        if content_length:
            try:
                if int(content_length) > max_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "code": str(GatewayErrorCategory.PAYLOAD_TOO_LARGE),
                            "message": f"Request payload exceeds maximum allowed {max_bytes} bytes",
                            "data": None,
                            "trace_id": trace_id,
                        },
                    )
            except ValueError:
                pass

        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response
