"""Trace ID propagation and request size guard middleware."""

from __future__ import annotations

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.errors import AgentErrorCode
from app.core.ids import generate_trace_id

MAX_BODY_BYTES = 1048576  # 1 MiB


class RequestGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        trace_id = (request.headers.get("X-Trace-Id") or generate_trace_id()).strip()[:64]
        request.state.trace_id = trace_id

        content_length = request.headers.get("Content-Length")
        if content_length:
            try:
                if int(content_length) > MAX_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "code": str(AgentErrorCode.VALIDATION_ERROR),
                            "message": f"Request body exceeds {MAX_BODY_BYTES} bytes limit",
                            "data": None,
                            "trace_id": trace_id,
                        },
                    )
            except ValueError:
                pass

        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response
