"""Request body size guard and X-Trace-Id propagation middleware."""

from __future__ import annotations

from uuid import uuid4

from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.core.config import get_settings
from app.core.errors import AssetXErrorCode


class RequestGuardMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        trace_id = (request.headers.get("X-Trace-Id") or f"assetx-{uuid4().hex[:16]}").strip()[:64]
        request.state.trace_id = trace_id

        max_bytes = max(1024, int(get_settings().MAX_REQUEST_BODY_BYTES))
        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > max_bytes:
                    return JSONResponse(
                        status_code=413,
                        content={
                            "code": AssetXErrorCode.PAYLOAD_TOO_LARGE,
                            "message": f"Request body exceeds limit ({max_bytes} bytes)",
                            "data": None,
                            "trace_id": trace_id,
                        },
                        headers={"X-Trace-Id": trace_id},
                    )
            except ValueError:
                pass

        response = await call_next(request)
        response.headers["X-Trace-Id"] = trace_id
        return response
