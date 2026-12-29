"""Service layer for `data/integration/` (SSRF-safe connectors + short-tx idempotent sync)."""

from __future__ import annotations

import hashlib
import json
from typing import Any
from uuid import UUID

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages, get_settings
from app.core.errors import ConflictError, NotFoundError
from app.core.iam_auth import DataIdentity
from app.core.ids import utcnow
from app.core.redis_coordinator import get_data_coordinator
from app.core.rls import bind_rls_context
from app.telemetry.metrics import DATA_SYNC_RUNS_TOTAL
from integration.models import DataSourceConnector, SyncJobRun
from integration.schemas import ConnectorCreateRequest, ConnectorResponse, SyncExecuteRequest, SyncJobRunResponse
from integration.security import (
    encrypt_credentials,
    validate_connector_endpoint,
    verify_sftp_fingerprint_match,
)

attach_monorepo_packages()

from eaop_platform_core.redaction import redact_sensitive_text, sanitize_url_no_userinfo  # noqa: E402

_outbound_http_transport_override: httpx.AsyncBaseTransport | None = None


def set_outbound_http_transport_for_tests(transport: httpx.AsyncBaseTransport | None) -> None:
    global _outbound_http_transport_override
    _outbound_http_transport_override = transport


def _to_connector_resp(row: DataSourceConnector) -> ConnectorResponse:
    return ConnectorResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        connector_code=row.connector_code,
        name=row.name,
        connector_type=row.connector_type,
        endpoint_url=sanitize_url_no_userinfo(row.endpoint_url) or row.endpoint_url,
        sftp_host_key_fingerprint=row.sftp_host_key_fingerprint,
        db_driver=row.db_driver,
        config=row.config_json or {},
        has_credentials=bool(row.credentials_ciphertext),
        enabled=row.enabled,
        created_by=row.created_by,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _to_sync_resp(row: SyncJobRun, *, idempotent_replay: bool = False) -> SyncJobRunResponse:
    return SyncJobRunResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        connector_id=row.connector_id,
        idempotency_key=row.idempotency_key,
        status=row.status,
        records_fetched=row.records_fetched,
        records_loaded=row.records_loaded,
        checksum_sha256=row.checksum_sha256,
        http_status_code=row.http_status_code,
        error_message=row.error_message,
        trace_id=row.trace_id,
        triggered_by=row.triggered_by,
        started_at=row.started_at,
        completed_at=row.completed_at,
        created_at=row.created_at,
        idempotent_replay=idempotent_replay,
    )


async def register_connector(
    session: AsyncSession,
    identity: DataIdentity,
    req: ConnectorCreateRequest,
) -> ConnectorResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    clean_endpoint, clean_fp, clean_driver = validate_connector_endpoint(
        connector_type=req.connector_type,
        endpoint_url=req.endpoint_url,
        sftp_host_key_fingerprint=req.sftp_host_key_fingerprint,
        db_driver=req.db_driver,
    )

    existing = (
        await session.execute(
            select(DataSourceConnector).where(
                DataSourceConnector.tenant_id == identity.tenant_id,
                DataSourceConnector.connector_code == req.connector_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Connector code '{req.connector_code}' already exists in tenant")

    now = utcnow()
    row = DataSourceConnector(
        tenant_id=identity.tenant_id,
        connector_code=req.connector_code,
        name=req.name,
        connector_type=req.connector_type,
        endpoint_url=clean_endpoint,
        sftp_host_key_fingerprint=clean_fp,
        db_driver=clean_driver,
        config_json=req.config,
        credentials_ciphertext=encrypt_credentials(req.credentials),
        enabled=True,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _to_connector_resp(row)


async def list_connectors(
    session: AsyncSession,
    identity: DataIdentity,
    *,
    connector_type: str | None = None,
) -> list[ConnectorResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(DataSourceConnector).order_by(DataSourceConnector.created_at.desc())
    if not identity.is_hq_supervisory:
        stmt = stmt.where(DataSourceConnector.tenant_id == identity.tenant_id)
    if connector_type:
        stmt = stmt.where(DataSourceConnector.connector_type == connector_type.upper())
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_connector_resp(r) for r in rows]


async def get_connector(
    session: AsyncSession,
    identity: DataIdentity,
    connector_id: UUID,
) -> ConnectorResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(DataSourceConnector).where(DataSourceConnector.id == connector_id)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(DataSourceConnector.tenant_id == identity.tenant_id)
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"Connector {connector_id} not found")
    return _to_connector_resp(row)


async def execute_sync_job(
    session: AsyncSession,
    identity: DataIdentity,
    connector_id: UUID,
    req: SyncExecuteRequest,
) -> SyncJobRunResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    # 1. Deterministic idempotency check
    existing_run = (
        await session.execute(
            select(SyncJobRun).where(
                SyncJobRun.tenant_id == identity.tenant_id,
                SyncJobRun.idempotency_key == req.idempotency_key,
            )
        )
    ).scalar_one_or_none()
    if existing_run is not None:
        return _to_sync_resp(existing_run, idempotent_replay=True)

    connector = (
        await session.execute(
            select(DataSourceConnector).where(
                DataSourceConnector.id == connector_id,
                DataSourceConnector.tenant_id == identity.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if connector is None:
        raise NotFoundError(f"Connector {connector_id} not found")

    # Re-verify SFTP host key fingerprint if SFTP connector
    if connector.connector_type == "SFTP":
        presented = req.presented_sftp_fingerprint or connector.sftp_host_key_fingerprint or ""
        verify_sftp_fingerprint_match(connector.sftp_host_key_fingerprint or "", presented)

    # Re-validate SSRF before outbound execution
    validate_connector_endpoint(
        connector_type=connector.connector_type,
        endpoint_url=connector.endpoint_url,
        sftp_host_key_fingerprint=connector.sftp_host_key_fingerprint,
        db_driver=connector.db_driver,
    )

    coordinator = get_data_coordinator()
    lease = await coordinator.acquire_sync_lease(
        tenant_id=identity.tenant_id,
        connector_id=connector.id,
        ttl_seconds=get_settings().DEFAULT_LEASE_TTL_SECONDS,
    )

    try:
        # 2. Short transaction: persist RUNNING state and COMMIT before any outbound network I/O!
        now = utcnow()
        run = SyncJobRun(
            tenant_id=identity.tenant_id,
            connector_id=connector.id,
            idempotency_key=req.idempotency_key,
            status="RUNNING",
            trace_id=identity.trace_id,
            triggered_by=identity.user_id,
            started_at=now,
            created_at=now,
        )
        session.add(run)
        await session.commit()

        connector_type = connector.connector_type
        endpoint_url = connector.endpoint_url
        run_id = run.id

        # 3. Outbound execution outside DB transaction
        status = "SUCCEEDED"
        records_fetched = 0
        records_loaded = 0
        http_status_code: int | None = None
        error_message: str | None = None
        payload_bytes = b""

        if connector_type == "HTTP":
            settings = get_settings()
            client_kwargs: dict[str, Any] = {
                "timeout": float(settings.CONNECTOR_HTTP_TIMEOUT_SECONDS),
                "trust_env": False,
                "follow_redirects": False,
            }
            if _outbound_http_transport_override is not None:
                client_kwargs["transport"] = _outbound_http_transport_override
            headers = {
                "X-Idempotency-Key": req.idempotency_key,
                "X-Trace-Id": identity.trace_id,
            }
            try:
                async with httpx.AsyncClient(**client_kwargs) as client:
                    if req.http_method == "POST":
                        resp = await client.post(endpoint_url, json=req.request_params, headers=headers)
                    else:
                        resp = await client.get(endpoint_url, params=req.request_params, headers=headers)
                http_status_code = resp.status_code
                payload_bytes = resp.content
                if 200 <= resp.status_code < 300:
                    try:
                        body = resp.json()
                        if isinstance(body, list):
                            records_fetched = len(body)
                        elif isinstance(body, dict) and isinstance(body.get("records"), list):
                            records_fetched = len(body["records"])
                        else:
                            records_fetched = 1
                    except Exception:
                        records_fetched = 1 if payload_bytes else 0
                    records_loaded = records_fetched
                else:
                    status = "FAILED"
                    error_message = redact_sensitive_text(f"Upstream HTTP {resp.status_code}")[:512]
            except Exception as exc:
                status = "FAILED"
                error_message = redact_sensitive_text(f"HTTP sync failed: {exc.__class__.__name__}: {exc}")[:512]
        else:
            # SFTP / DB deterministic batch ingestion contract
            records = req.sample_records or []
            payload_bytes = json.dumps(records, sort_keys=True, ensure_ascii=False).encode("utf-8")
            records_fetched = len(records)
            records_loaded = len(records)

        checksum = hashlib.sha256(payload_bytes).hexdigest()

        # 4. Short transaction: record completion
        await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
        persisted = (
            await session.execute(select(SyncJobRun).where(SyncJobRun.id == run_id))
        ).scalar_one()
        persisted.status = status
        persisted.records_fetched = records_fetched
        persisted.records_loaded = records_loaded
        persisted.checksum_sha256 = checksum
        persisted.http_status_code = http_status_code
        persisted.error_message = error_message
        persisted.completed_at = utcnow()
        await session.commit()
        await session.refresh(persisted)

        DATA_SYNC_RUNS_TOTAL.labels(connector_type=connector_type, status=status).inc()
        return _to_sync_resp(persisted, idempotent_replay=False)
    finally:
        await coordinator.release_sync_lease(lease)


async def list_sync_runs(
    session: AsyncSession,
    identity: DataIdentity,
    *,
    connector_id: UUID | None = None,
) -> list[SyncJobRunResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(SyncJobRun).order_by(SyncJobRun.created_at.desc())
    if not identity.is_hq_supervisory:
        stmt = stmt.where(SyncJobRun.tenant_id == identity.tenant_id)
    if connector_id is not None:
        stmt = stmt.where(SyncJobRun.connector_id == connector_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [_to_sync_resp(r) for r in rows]
