"""Request guard middleware: Trace ID propagation, bounded body size, and latency headers."""

from __future__ import annotations

import time
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from app.core.config import get_settings
from app.core.ids import new_trace_id


class RequestGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next) -> Response:
        started = time.perf_counter()
        trace_id = (request.headers.get("X-Trace-Id") or "").strip()[:64] or new_trace_id()
        request.state.trace_id = trace_id

        content_length = request.headers.get("content-length")
        if content_length:
            try:
                if int(content_length) > get_settings().MAX_REQUEST_BODY_BYTES:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "code": "PAYLOAD_TOO_LARGE",
                            "message": "Request body exceeds maximum allowed size",
                            "data": None,
                            "trace_id": trace_id,
                        },
                    )
            except ValueError:
                pass

        response = await call_next(request)
        elapsed_ms = round((time.perf_counter() - started) * 1000.0, 2)
        response.headers["X-Trace-Id"] = trace_id
        response.headers["X-Response-Time-Ms"] = str(elapsed_ms)
        return response
