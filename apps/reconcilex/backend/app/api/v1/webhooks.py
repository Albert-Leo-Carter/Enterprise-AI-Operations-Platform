from __future__ import annotations

from datetime import date

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.exceptions import ReconcileXError
from app.db.session import get_db_session
from app.schemas.common import ApiResponse
from app.schemas.connector import WebhookIngestReceipt
from app.services import connector_service

router = APIRouter(prefix="/webhooks", tags=["Signed Inbound Webhooks"])


@router.post("/ingest/{tenant_code}/{webhook_token}", response_model=ApiResponse[WebhookIngestReceipt])
async def ingest_signed_webhook_endpoint(
    request: Request,
    tenant_code: str,
    webhook_token: str,
    business_date_start: date | None = Query(default=None),
    business_date_end: date | None = Query(default=None),
    file_name: str | None = Query(default=None),
    x_timestamp: str | None = Header(default=None, alias="X-ReconcileX-Timestamp"),
    x_signature: str | None = Header(default=None, alias="X-ReconcileX-Signature"),
    x_event_id: str | None = Header(default=None, alias="X-ReconcileX-Event-Id"),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[WebhookIngestReceipt]:
    max_bytes = get_settings().MAX_UPLOAD_BYTES
    chunks: list[bytes] = []
    total = 0
    async for chunk in request.stream():
        total += len(chunk)
        if total > max_bytes:
            raise ReconcileXError(
                "FILE_TOO_LARGE_413",
                f"Webhook payload exceeds maximum allowed size ({max_bytes} bytes)",
                status_code=413,
            )
        chunks.append(chunk)
    body_bytes = b"".join(chunks)

    ctype = (request.headers.get("content-type") or "").lower()
    default_ext = ".csv" if "csv" in ctype else ".json"
    resolved_name = file_name or f"webhook_{x_event_id or 'push'}{default_ext}"
    client_ip = request.client.host if request.client else None

    receipt = await connector_service.ingest_signed_webhook(
        session,
        tenant_code=tenant_code,
        webhook_token=webhook_token,
        timestamp_header=x_timestamp,
        signature_header=x_signature,
        event_id=x_event_id,
        file_name=resolved_name,
        body_bytes=body_bytes,
        business_date_start=business_date_start,
        business_date_end=business_date_end,
        client_ip=client_ip,
        trace_id=request.state.trace_id,
    )
    return ApiResponse(data=receipt, trace_id=request.state.trace_id)
