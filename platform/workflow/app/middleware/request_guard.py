"""Request guard middleware: trace_id binding, body size enforcement, and security headers."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings
from app.core.errors import WFErrorCode
from app.core.ids import new_trace_id


class RequestGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        trace_id = (request.headers.get("X-Trace-Id") or "").strip()[:64] or new_trace_id()
        request.state.trace_id = trace_id

        content_length = request.headers.get("content-length")
        max_bytes = get_settings().MAX_REQUEST_BODY_BYTES
        if content_length and content_length.isdigit() and int(content_length) > max_bytes:
            return JSONResponse(
                status_code=413,
                content={
                    "code": WFErrorCode.PAYLOAD_TOO_LARGE,
                    "message": f"Request payload exceeds {max_bytes} bytes limit",
                    "data": None,
                    "trace_id": trace_id,
                },
            )

        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Cache-Control"] = "no-store"
        return response
