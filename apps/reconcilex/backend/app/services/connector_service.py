"""Automated data ingestion connector service: SFTP, HTTP API, Signed Webhook, and Cron scheduler."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
import hashlib
import logging
from pathlib import Path
from typing import Any
from uuid import UUID

from app.core.platform_bridge import shared_redact_sensitive_text

from croniter import croniter
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import Session

from app.core.audit import write_audit_log
from app.core.config import get_settings
from app.core.crypto import (
    decrypt_credentials,
    encrypt_credentials,
    generate_webhook_secret,
    generate_webhook_token,
    mask_credentials_summary,
    verify_webhook_signature,
)
from app.core.exceptions import (
    ConflictError,
    DuplicateImportError,
    NotFoundError,
    ReconcileXError,
    UnauthorizedError,
)
from app.core.security import acquire_distributed_lock
from app.core.tenant import (
    apply_async_rls_context,
    apply_sync_rls_context,
    get_tenant_storage_dir,
    tenant_sync_session,
)
from app.core.uuid_utils import generate_uuid7
from app.db.session import SyncSessionLocal
from app.engines.connectors.security import (
    sanitize_sftp_remote_dir,
    validate_connector_http_url,
    validate_sftp_host,
)
from app.engines.connectors.transports import get_http_transport, get_sftp_transport
from app.models.connector import ConnectorCheckpoint, ConnectorRun, DataConnector
from app.models.governance import AuditLog
from app.models.ingestion import DataSource, FieldMappingTemplate, ImportBatch
from app.models.tenant import Tenant
from app.schemas.connector import (
    ConnectorRunResponse,
    ConnectorTestResponse,
    ConnectorTriggerRequest,
    DataConnectorCreate,
    DataConnectorResponse,
    DataConnectorUpdate,
    WebhookIngestReceipt,
)
from app.services.import_service import _safe_raw_filename, upload_and_import_batch
from app.services.standardization_runner import run_batch_standardization_sync

_ALLOWED_CRED_KEYS = frozenset({"username", "password", "private_key", "passphrase", "api_token", "api_key", "webhook_secret"})
logger = logging.getLogger(__name__)


def _compute_next_run(cron_expr: str | None, *, base_time: datetime | None = None) -> datetime | None:
    if not cron_expr or not cron_expr.strip():
        return None
    expr = cron_expr.strip()
    if not croniter.is_valid(expr):
        raise ReconcileXError(
            "INVALID_CRON_422",
            f"Invalid 5-field cron expression: {expr!r} (example: '0 2 * * *')",
            status_code=422,
        )
    now = base_time or datetime.now(timezone.utc)
    nxt = croniter(expr, now).get_next(datetime)
    if nxt.tzinfo is None:
        nxt = nxt.replace(tzinfo=timezone.utc)
    return nxt


def _validate_connector_config(connector_type: str, config: dict[str, Any]) -> dict[str, Any]:
    cfg = dict(config or {})
    if connector_type == "SFTP":
        cfg["host"] = validate_sftp_host(str(cfg.get("host", "")))
        port = int(cfg.get("port", 22))
        if not (1 <= port <= 65535):
            raise ReconcileXError("VALIDATION_422", "SFTP port must be between 1 and 65535", status_code=422)
        cfg["port"] = port
        cfg["remote_dir"] = sanitize_sftp_remote_dir(str(cfg.get("remote_dir", "/")))
        cfg["file_glob"] = str(cfg.get("file_glob", "*.csv")).strip() or "*"
        cfg["date_offset_days"] = int(cfg.get("date_offset_days", 1))
    elif connector_type == "HTTP_API":
        cfg["endpoint_url"] = validate_connector_http_url(str(cfg.get("endpoint_url", "")))
        method = str(cfg.get("http_method", "GET")).upper()
        if method not in ("GET", "POST"):
            raise ReconcileXError("VALIDATION_422", "HTTP_API http_method must be GET or POST", status_code=422)
        cfg["http_method"] = method
        cfg["auth_type"] = str(cfg.get("auth_type", "BEARER")).upper()
        cfg["max_pages"] = max(1, min(int(cfg.get("max_pages", 20)), 100))
        cfg["date_offset_days"] = int(cfg.get("date_offset_days", 1))
    elif connector_type == "WEBHOOK":
        cfg["payload_format"] = str(cfg.get("payload_format", "JSON")).upper()
    return cfg


def _filter_creds(raw: dict[str, Any] | None) -> dict[str, Any]:
    if not raw:
        return {}
    return {
        k: str(v)
        for k, v in raw.items()
        if k in _ALLOWED_CRED_KEYS and v is not None and str(v) != ""
    }


def _serialize_connector(
    conn: DataConnector,
    *,
    tenant_code: str | None = None,
    webhook_secret_once: str | None = None,
) -> DataConnectorResponse:
    creds = decrypt_credentials(conn.credentials_enc) if conn.credentials_enc else {}
    ingest_path = None
    if conn.connector_type == "WEBHOOK" and conn.webhook_token:
        tc = tenant_code or "{tenant_code}"
        ingest_path = f"/api/v1/webhooks/ingest/{tc}/{conn.webhook_token}"
    return DataConnectorResponse(
        id=conn.id,
        tenant_id=conn.tenant_id,
        data_source_id=conn.data_source_id,
        mapping_template_id=conn.mapping_template_id,
        name=conn.name,
        connector_type=conn.connector_type,
        config_json=conn.config_json or {},
        credentials_summary=mask_credentials_summary(creds),
        webhook_token=conn.webhook_token,
        webhook_ingest_path=ingest_path,
        webhook_secret_once=webhook_secret_once,
        schedule_cron=conn.schedule_cron,
        schedule_enabled=conn.schedule_enabled,
        next_run_at=conn.next_run_at,
        last_run_at=conn.last_run_at,
        last_run_status=conn.last_run_status,
        is_active=conn.is_active,
        created_by=conn.created_by,
        created_at=conn.created_at,
        updated_at=conn.updated_at,
    )


async def _get_tenant_code(session: AsyncSession, tenant_id: UUID) -> str | None:
    return await session.scalar(select(Tenant.tenant_code).where(Tenant.id == tenant_id))


async def create_connector(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    payload: DataConnectorCreate,
) -> DataConnectorResponse:
    ds = await session.scalar(
        select(DataSource).where(DataSource.id == payload.data_source_id, DataSource.tenant_id == tenant_id)
    )
    if not ds:
        raise NotFoundError("DataSource not found in current tenant")

    tpl = await session.scalar(
        select(FieldMappingTemplate).where(
            FieldMappingTemplate.id == payload.mapping_template_id,
            FieldMappingTemplate.tenant_id == tenant_id,
            FieldMappingTemplate.data_source_id == ds.id,
        )
    )
    if not tpl:
        raise NotFoundError("Mapping template not found for this data source")

    dup = await session.scalar(
        select(DataConnector).where(
            DataConnector.tenant_id == tenant_id,
            DataConnector.name == payload.name.strip(),
        )
    )
    if dup:
        raise ConflictError(f"Connector name '{payload.name.strip()}' already exists in tenant")

    clean_cfg = _validate_connector_config(payload.connector_type, payload.config_json)
    creds = _filter_creds(payload.credentials)

    webhook_token: str | None = None
    webhook_secret_once: str | None = None
    schedule_cron = payload.schedule_cron.strip() if payload.schedule_cron else None
    schedule_enabled = bool(payload.schedule_enabled)
    next_run_at: datetime | None = None

    if payload.connector_type == "WEBHOOK":
        webhook_token = generate_webhook_token()
        webhook_secret_once = creds.get("webhook_secret") or generate_webhook_secret()
        creds["webhook_secret"] = webhook_secret_once
        schedule_cron = None
        schedule_enabled = False
    else:
        if schedule_enabled and not schedule_cron:
            raise ReconcileXError(
                "VALIDATION_422",
                "schedule_cron is required when schedule_enabled is true",
                status_code=422,
            )
        if schedule_cron:
            next_run_at = _compute_next_run(schedule_cron) if schedule_enabled else None
            if not schedule_enabled:
                # Validate cron syntax even while paused
                _compute_next_run(schedule_cron)

    enc_blob = encrypt_credentials(creds) if creds else None

    conn = DataConnector(
        tenant_id=tenant_id,
        data_source_id=ds.id,
        mapping_template_id=tpl.id,
        name=payload.name.strip(),
        connector_type=payload.connector_type,
        config_json=clean_cfg,
        credentials_enc=enc_blob,
        webhook_token=webhook_token,
        schedule_cron=schedule_cron,
        schedule_enabled=schedule_enabled,
        next_run_at=next_run_at,
        created_by=user_id,
    )
    session.add(conn)
    await session.flush()

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="CONNECTOR_CREATED",
        resource_type="data_connector",
        resource_id=conn.id,
        after_state={
            "name": conn.name,
            "connector_type": conn.connector_type,
            "data_source_code": ds.code,
            "schedule_enabled": conn.schedule_enabled,
            "schedule_cron": conn.schedule_cron,
        },
    )
    await session.commit()
    tc = await _get_tenant_code(session, tenant_id)
    return _serialize_connector(conn, tenant_code=tc, webhook_secret_once=webhook_secret_once)


async def list_connectors(
    session: AsyncSession, *, tenant_id: UUID, include_inactive: bool = False
) -> list[DataConnectorResponse]:
    stmt = select(DataConnector).where(DataConnector.tenant_id == tenant_id)
    if not include_inactive:
        stmt = stmt.where(DataConnector.is_active.is_(True))
    rows = (await session.execute(stmt.order_by(DataConnector.created_at.desc()))).scalars().all()
    tc = await _get_tenant_code(session, tenant_id)
    return [_serialize_connector(r, tenant_code=tc) for r in rows]


async def update_connector(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    connector_id: UUID,
    payload: DataConnectorUpdate,
) -> DataConnectorResponse:
    conn = await session.scalar(
        select(DataConnector).where(DataConnector.tenant_id == tenant_id, DataConnector.id == connector_id)
    )
    if not conn:
        raise NotFoundError("Data connector not found in current tenant")

    before = {
        "name": conn.name,
        "schedule_cron": conn.schedule_cron,
        "schedule_enabled": conn.schedule_enabled,
        "is_active": conn.is_active,
    }

    if payload.name is not None:
        conn.name = payload.name.strip()

    if payload.mapping_template_id is not None:
        tpl = await session.scalar(
            select(FieldMappingTemplate).where(
                FieldMappingTemplate.id == payload.mapping_template_id,
                FieldMappingTemplate.tenant_id == tenant_id,
                FieldMappingTemplate.data_source_id == conn.data_source_id,
            )
        )
        if not tpl:
            raise NotFoundError("Mapping template not found for this connector's data source")
        conn.mapping_template_id = tpl.id

    if payload.config_json is not None:
        merged_cfg = {**(conn.config_json or {}), **payload.config_json}
        conn.config_json = _validate_connector_config(conn.connector_type, merged_cfg)

    webhook_secret_once: str | None = None
    existing_creds = decrypt_credentials(conn.credentials_enc) if conn.credentials_enc else {}
    creds_changed = False
    if payload.credentials:
        new_parts = _filter_creds(payload.credentials)
        if new_parts:
            existing_creds.update(new_parts)
            creds_changed = True
    if payload.rotate_webhook_secret and conn.connector_type == "WEBHOOK":
        webhook_secret_once = generate_webhook_secret()
        existing_creds["webhook_secret"] = webhook_secret_once
        creds_changed = True
    if creds_changed:
        conn.credentials_enc = encrypt_credentials(existing_creds)

    if conn.connector_type != "WEBHOOK":
        if payload.schedule_cron is not None:
            conn.schedule_cron = payload.schedule_cron.strip() or None
        if payload.schedule_enabled is not None:
            conn.schedule_enabled = payload.schedule_enabled
        if conn.schedule_enabled:
            if not conn.schedule_cron:
                raise ReconcileXError(
                    "VALIDATION_422",
                    "schedule_cron is required when schedule_enabled is true",
                    status_code=422,
                )
            conn.next_run_at = _compute_next_run(conn.schedule_cron)
        else:
            if conn.schedule_cron:
                _compute_next_run(conn.schedule_cron)
            conn.next_run_at = None

    if payload.is_active is not None:
        conn.is_active = payload.is_active
        if not conn.is_active:
            conn.schedule_enabled = False
            conn.next_run_at = None

    await session.flush()
    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="CONNECTOR_UPDATED",
        resource_type="data_connector",
        resource_id=conn.id,
        before_state=before,
        after_state={
            "name": conn.name,
            "schedule_cron": conn.schedule_cron,
            "schedule_enabled": conn.schedule_enabled,
            "is_active": conn.is_active,
            "credentials_rotated": creds_changed,
        },
    )
    await session.commit()
    tc = await _get_tenant_code(session, tenant_id)
    return _serialize_connector(conn, tenant_code=tc, webhook_secret_once=webhook_secret_once)


async def test_connector(
    session: AsyncSession, *, tenant_id: UUID, connector_id: UUID
) -> ConnectorTestResponse:
    conn = await session.scalar(
        select(DataConnector).where(DataConnector.tenant_id == tenant_id, DataConnector.id == connector_id)
    )
    if not conn:
        raise NotFoundError("Data connector not found in current tenant")

    creds = decrypt_credentials(conn.credentials_enc) if conn.credentials_enc else {}
    if conn.connector_type == "WEBHOOK":
        tc = await _get_tenant_code(session, tenant_id)
        return ConnectorTestResponse(
            ok=True,
            connector_type="WEBHOOK",
            detail={
                "ingest_path": f"/api/v1/webhooks/ingest/{tc}/{conn.webhook_token}",
                "signature_header": "X-ReconcileX-Signature: v1=HMAC_SHA256(secret, '{timestamp}.{sha256(body)}')",
                "timestamp_header": "X-ReconcileX-Timestamp",
                "event_id_header": "X-ReconcileX-Event-Id",
                "credentials_summary": mask_credentials_summary(creds),
            },
        )

    try:
        if conn.connector_type == "SFTP":
            detail = await asyncio.to_thread(get_sftp_transport().test_connection, conn.config_json or {}, creds)
        else:
            detail = await asyncio.to_thread(get_http_transport().test_connection, conn.config_json or {}, creds)
        return ConnectorTestResponse(ok=bool(detail.get("ok", True)), connector_type=conn.connector_type, detail=detail)
    except ReconcileXError:
        raise
    except Exception as exc:
        return ConnectorTestResponse(
            ok=False,
            connector_type=conn.connector_type,
            detail={"error": str(exc)},
        )


def _ingest_fetched_bytes_sync(
    session: Session,
    *,
    tenant_id: UUID,
    owner_user_id: UUID,
    ds: DataSource,
    tpl: FieldMappingTemplate,
    business_date_start: date,
    business_date_end: date,
    file_name: str,
    file_bytes: bytes,
    idempotency_key: str,
    connector_id: UUID,
    task_id: str,
) -> tuple[UUID, bool]:
    """Ingest bytes fetched by a connector via the canonical SHA-256 + standardization runner."""
    apply_sync_rls_context(session, tenant_id)
    file_sha256 = hashlib.sha256(file_bytes).hexdigest()

    existing_active = session.scalar(
        select(ImportBatch).where(
            ImportBatch.tenant_id == tenant_id,
            ImportBatch.data_source_id == ds.id,
            ImportBatch.file_sha256 == file_sha256,
            ImportBatch.status != "SUPERSEDED",
        )
    )
    if existing_active is not None:
        return existing_active.id, True

    batch_id = generate_uuid7()
    batch_dir = get_tenant_storage_dir(tenant_id, "imports", str(batch_id))
    display_name = Path(file_name).name or "connector_pull.csv"
    raw_internal_name = (
        "raw_upload.dat"
        if display_name.lower().endswith(".parquet")
        else _safe_raw_filename(display_name, tpl.file_format)
    )
    raw_file_path = batch_dir / raw_internal_name
    raw_file_path.write_bytes(file_bytes)

    mapping_snapshot = {
        "template_id": str(tpl.id),
        "template_name": tpl.name,
        "version": tpl.version,
        "file_format": tpl.file_format,
        "header_row_index": tpl.header_row_index,
        "column_mappings": tpl.column_mappings,
        "status_mappings": tpl.status_mappings,
        "sign_rules": tpl.sign_rules,
    }

    batch = ImportBatch(
        id=batch_id,
        tenant_id=tenant_id,
        data_source_id=ds.id,
        mapping_template_id=tpl.id,
        mapping_snapshot=mapping_snapshot,
        business_date_start=business_date_start,
        business_date_end=business_date_end,
        file_name=display_name,
        file_storage_path=str(raw_file_path),
        file_sha256=file_sha256,
        idempotency_key=idempotency_key[:128],
        status="UPLOADED",
        created_by=owner_user_id,
    )
    session.add(batch)
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_type="SYSTEM",
            actor_id=f"connector:{connector_id}",
            action="IMPORT_BATCH_UPLOADED",
            resource_type="import_batch",
            resource_id=batch_id,
            after_state={
                "file_name": display_name,
                "file_sha256": file_sha256,
                "data_source_code": ds.code,
                "connector_id": str(connector_id),
            },
            trace_id=task_id,
        )
    )
    session.commit()

    run_batch_standardization_sync(
        session,
        tenant_id=tenant_id,
        batch_id=batch_id,
        task_id=task_id,
        actor_id=f"connector:{connector_id}",
    )
    return batch_id, False


def _upsert_checkpoint_sync(
    session: Session,
    *,
    tenant_id: UUID,
    connector_id: UUID,
    cursor_type: str,
    cursor_key: str,
    cursor_state: dict[str, Any],
    run_id: UUID,
) -> ConnectorCheckpoint:
    cp = session.scalar(
        select(ConnectorCheckpoint).where(
            ConnectorCheckpoint.tenant_id == tenant_id,
            ConnectorCheckpoint.connector_id == connector_id,
            ConnectorCheckpoint.cursor_type == cursor_type,
            ConnectorCheckpoint.cursor_key == cursor_key,
        )
    )
    now = datetime.now(timezone.utc)
    if cp is None:
        cp = ConnectorCheckpoint(
            tenant_id=tenant_id,
            connector_id=connector_id,
            cursor_type=cursor_type,
            cursor_key=cursor_key,
            cursor_state=cursor_state,
            last_run_id=run_id,
        )
        session.add(cp)
    else:
        cp.cursor_state = cursor_state
        cp.last_run_id = run_id
        cp.updated_at = now
    return cp


def execute_connector_run_sync(
    session: Session,
    *,
    tenant_id: UUID,
    run_id: UUID,
    task_id: str,
    business_date_start: date | None = None,
    business_date_end: date | None = None,
) -> dict[str, Any]:
    """Execute a pull connector run (SFTP / HTTP_API) with per-file/per-page checkpoint commits."""
    apply_sync_rls_context(session, tenant_id)
    run = session.scalar(
        select(ConnectorRun).where(ConnectorRun.tenant_id == tenant_id, ConnectorRun.id == run_id)
    )
    if not run:
        return {"run_id": str(run_id), "skipped": True, "reason": "not_found"}

    with acquire_distributed_lock(f"connector:{tenant_id}:{run.connector_id}", ttl_seconds=600) as acquired:
        if not acquired:
            return {"run_id": str(run_id), "skipped": True, "reason": "lock_held"}
        return _execute_connector_run_locked(
            session,
            tenant_id=tenant_id,
            run_id=run_id,
            task_id=task_id,
            business_date_start=business_date_start,
            business_date_end=business_date_end,
        )


def _execute_connector_run_locked(
    session: Session,
    *,
    tenant_id: UUID,
    run_id: UUID,
    task_id: str,
    business_date_start: date | None,
    business_date_end: date | None,
) -> dict[str, Any]:
    apply_sync_rls_context(session, tenant_id)
    now = datetime.now(timezone.utc)
    cas = session.execute(
        update(ConnectorRun)
        .where(
            ConnectorRun.id == run_id,
            ConnectorRun.tenant_id == tenant_id,
            ConnectorRun.status.in_(("PENDING", "FAILED", "PARTIAL_FAILED")),
        )
        .values(status="RUNNING", started_at=now, error_message=None)
    )
    if cas.rowcount == 0:
        session.rollback()
        return {"run_id": str(run_id), "skipped": True, "reason": "not_runnable_status"}
    session.commit()

    apply_sync_rls_context(session, tenant_id)
    run = session.scalar(
        select(ConnectorRun).where(ConnectorRun.tenant_id == tenant_id, ConnectorRun.id == run_id)
    )
    conn = session.scalar(
        select(DataConnector).where(DataConnector.tenant_id == tenant_id, DataConnector.id == run.connector_id)
    )
    ds = session.scalar(
        select(DataSource).where(DataSource.tenant_id == tenant_id, DataSource.id == conn.data_source_id)
    )
    tpl = session.scalar(
        select(FieldMappingTemplate).where(
            FieldMappingTemplate.tenant_id == tenant_id, FieldMappingTemplate.id == conn.mapping_template_id
        )
    )
    if not run or not conn or not ds or not tpl:
        raise RuntimeError("Connector run dependencies missing")

    cfg = conn.config_json or {}
    creds = decrypt_credentials(conn.credentials_enc) if conn.credentials_enc else {}
    offset_days = int(cfg.get("date_offset_days", 1))
    default_biz = date.today() - timedelta(days=offset_days)
    biz_start = business_date_start or default_biz
    biz_end = business_date_end or biz_start

    batches_created: list[str] = list(run.batches_created or [])
    discovered = 0
    ingested = 0
    skipped = 0
    err_msg: str | None = None
    cp_before: dict[str, Any] = {}
    cp_after: dict[str, Any] = {}

    try:
        if conn.connector_type == "SFTP":
            existing_cps = (
                session.execute(
                    select(ConnectorCheckpoint).where(
                        ConnectorCheckpoint.tenant_id == tenant_id,
                        ConnectorCheckpoint.connector_id == conn.id,
                        ConnectorCheckpoint.cursor_type == "SFTP_FILE",
                    )
                )
                .scalars()
                .all()
            )
            cp_map = {c.cursor_key: c.cursor_state or {} for c in existing_cps}
            cp_before = {"processed_file_count": len(cp_map)}

            transport = get_sftp_transport()
            entries = transport.list_files(cfg, creds)
            discovered = len(entries)

            for entry in entries:
                prev = cp_map.get(entry.remote_path)
                if prev and int(prev.get("size", -1)) == entry.size and int(prev.get("mtime", -1)) == entry.mtime:
                    skipped += 1
                    continue

                raw_bytes = transport.download_file(cfg, creds, entry.remote_path)
                file_sha = hashlib.sha256(raw_bytes).hexdigest()
                idem = f"sftp:{conn.id}:{file_sha[:24]}"
                batch_id, was_dup = _ingest_fetched_bytes_sync(
                    session,
                    tenant_id=tenant_id,
                    owner_user_id=run.triggered_by or conn.created_by,
                    ds=ds,
                    tpl=tpl,
                    business_date_start=biz_start,
                    business_date_end=biz_end,
                    file_name=entry.file_name,
                    file_bytes=raw_bytes,
                    idempotency_key=idem,
                    connector_id=conn.id,
                    task_id=task_id,
                )
                if was_dup:
                    skipped += 1
                else:
                    ingested += 1
                    batches_created.append(str(batch_id))

                # Commit checkpoint immediately after each file so mid-run crashes resume cleanly
                apply_sync_rls_context(session, tenant_id)
                _upsert_checkpoint_sync(
                    session,
                    tenant_id=tenant_id,
                    connector_id=conn.id,
                    cursor_type="SFTP_FILE",
                    cursor_key=entry.remote_path,
                    cursor_state={
                        "size": entry.size,
                        "mtime": entry.mtime,
                        "file_sha256": file_sha,
                        "batch_id": str(batch_id),
                    },
                    run_id=run.id,
                )
                cp_map[entry.remote_path] = {"size": entry.size, "mtime": entry.mtime}
                session.commit()

            cp_after = {"processed_file_count": len(cp_map)}

        elif conn.connector_type == "HTTP_API":
            existing_cp = session.scalar(
                select(ConnectorCheckpoint).where(
                    ConnectorCheckpoint.tenant_id == tenant_id,
                    ConnectorCheckpoint.connector_id == conn.id,
                    ConnectorCheckpoint.cursor_type == "API_CURSOR",
                    ConnectorCheckpoint.cursor_key == "default",
                )
            )
            cur_state = dict(existing_cp.cursor_state) if existing_cp and existing_cp.cursor_state else {}
            cp_before = dict(cur_state)
            cursor: str | None = cur_state.get("next_cursor")
            max_pages = max(1, min(int(cfg.get("max_pages", 20)), 100))

            transport = get_http_transport()
            pages_done = 0
            for page_idx in range(max_pages):
                page_res = transport.fetch_page(
                    cfg,
                    creds,
                    cursor=cursor,
                    biz_date_start=biz_start.isoformat(),
                    biz_date_end=biz_end.isoformat(),
                )
                discovered += 1
                if page_res.record_count > 0 and page_res.content_bytes:
                    file_sha = hashlib.sha256(page_res.content_bytes).hexdigest()
                    idem = f"api:{conn.id}:{file_sha[:24]}"
                    batch_id, was_dup = _ingest_fetched_bytes_sync(
                        session,
                        tenant_id=tenant_id,
                        owner_user_id=run.triggered_by or conn.created_by,
                        ds=ds,
                        tpl=tpl,
                        business_date_start=biz_start,
                        business_date_end=biz_end,
                        file_name=page_res.file_name,
                        file_bytes=page_res.content_bytes,
                        idempotency_key=idem,
                        connector_id=conn.id,
                        task_id=task_id,
                    )
                    if was_dup:
                        skipped += 1
                    else:
                        ingested += 1
                        batches_created.append(str(batch_id))
                else:
                    skipped += 1

                pages_done += 1
                cursor = page_res.next_cursor
                new_state = {
                    "next_cursor": cursor,
                    "last_biz_date_end": biz_end.isoformat(),
                    "last_page_index": page_idx + 1,
                    "completed_cycle": cursor is None,
                }
                apply_sync_rls_context(session, tenant_id)
                _upsert_checkpoint_sync(
                    session,
                    tenant_id=tenant_id,
                    connector_id=conn.id,
                    cursor_type="API_CURSOR",
                    cursor_key="default",
                    cursor_state=new_state,
                    run_id=run.id,
                )
                session.commit()
                cp_after = new_state
                if not cursor:
                    break
        else:
            raise ReconcileXError("VALIDATION_422", "WEBHOOK connectors are push-only and cannot be pulled", 422)

        final_status = "COMPLETED"
    except Exception as exc:
        err_msg = str(exc)
        final_status = "PARTIAL_FAILED" if ingested > 0 else "FAILED"
        if not cp_after:
            # Capture latest persisted checkpoint state after partial failure
            apply_sync_rls_context(session, tenant_id)
            if conn.connector_type == "SFTP":
                cnt = (
                    session.scalar(
                        select(func.count(ConnectorCheckpoint.id)).where(
                            ConnectorCheckpoint.tenant_id == tenant_id,
                            ConnectorCheckpoint.connector_id == conn.id,
                            ConnectorCheckpoint.cursor_type == "SFTP_FILE",
                        )
                    )
                    or 0
                )
                cp_after = {"processed_file_count": int(cnt)}
            else:
                cp_row = session.scalar(
                    select(ConnectorCheckpoint).where(
                        ConnectorCheckpoint.tenant_id == tenant_id,
                        ConnectorCheckpoint.connector_id == conn.id,
                        ConnectorCheckpoint.cursor_type == "API_CURSOR",
                        ConnectorCheckpoint.cursor_key == "default",
                    )
                )
                cp_after = dict(cp_row.cursor_state) if cp_row and cp_row.cursor_state else dict(cp_before)

    finished_at = datetime.now(timezone.utc)
    apply_sync_rls_context(session, tenant_id)
    session.execute(
        update(ConnectorRun)
        .where(ConnectorRun.id == run_id, ConnectorRun.tenant_id == tenant_id)
        .values(
            status=final_status,
            files_discovered=discovered,
            files_ingested=ingested,
            files_skipped=skipped,
            batches_created=batches_created,
            checkpoint_before=cp_before,
            checkpoint_after=cp_after,
            error_message=err_msg,
            finished_at=finished_at,
        )
    )
    session.execute(
        update(DataConnector)
        .where(DataConnector.id == conn.id, DataConnector.tenant_id == tenant_id)
        .values(last_run_at=finished_at, last_run_status=final_status, updated_at=finished_at)
    )
    session.add(
        AuditLog(
            tenant_id=tenant_id,
            actor_type="SYSTEM",
            actor_id=f"connector:{conn.id}",
            action="CONNECTOR_RUN_COMPLETED" if final_status == "COMPLETED" else "CONNECTOR_RUN_FAILED",
            resource_type="connector_run",
            resource_id=run_id,
            after_state={
                "connector_id": str(conn.id),
                "status": final_status,
                "files_discovered": discovered,
                "files_ingested": ingested,
                "files_skipped": skipped,
                "batches_created": batches_created,
                "error_message": err_msg,
            },
            trace_id=task_id,
        )
    )
    session.commit()
    try:
        from app.core.metrics import record_connector_run

        record_connector_run(conn.connector_type, final_status)
    except Exception:
        pass
    return {
        "run_id": str(run_id),
        "status": final_status,
        "files_discovered": discovered,
        "files_ingested": ingested,
        "files_skipped": skipped,
        "batches_created": batches_created,
    }


async def trigger_connector_run(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    user_id: UUID,
    connector_id: UUID,
    payload: ConnectorTriggerRequest,
    idempotency_key: str,
) -> ConnectorRunResponse:
    conn = await session.scalar(
        select(DataConnector).where(DataConnector.tenant_id == tenant_id, DataConnector.id == connector_id)
    )
    if not conn:
        raise NotFoundError("Data connector not found in current tenant")
    if not conn.is_active:
        raise ConflictError("Data connector is inactive")
    if conn.connector_type == "WEBHOOK":
        raise ReconcileXError("VALIDATION_422", "WEBHOOK connectors receive pushes and cannot be pulled", 422)

    existing = await session.scalar(
        select(ConnectorRun).where(
            ConnectorRun.tenant_id == tenant_id,
            ConnectorRun.idempotency_key == idempotency_key,
        )
    )
    if existing is not None:
        return ConnectorRunResponse.model_validate(existing)

    trigger_mode = "RETRY" if payload.resume_from_run_id else "MANUAL"
    run = ConnectorRun(
        tenant_id=tenant_id,
        connector_id=conn.id,
        trigger_mode=trigger_mode,
        idempotency_key=idempotency_key[:128],
        status="PENDING",
        batches_created=[],
        triggered_by=user_id,
    )
    session.add(run)
    await session.flush()

    await write_audit_log(
        session,
        tenant_id=tenant_id,
        action="CONNECTOR_RUN_TRIGGERED",
        resource_type="connector_run",
        resource_id=run.id,
        after_state={"connector_id": str(conn.id), "trigger_mode": trigger_mode},
    )
    await session.commit()

    settings = get_settings()
    if settings.CELERY_TASK_ALWAYS_EAGER:
        def _exec_sync() -> None:
            with SyncSessionLocal() as sync_sess:
                execute_connector_run_sync(
                    sync_sess,
                    tenant_id=tenant_id,
                    run_id=run.id,
                    task_id=f"eager-conn-{run.id}",
                    business_date_start=payload.business_date_start,
                    business_date_end=payload.business_date_end,
                )

        await asyncio.to_thread(_exec_sync)
        await session.refresh(run)
    else:
        from app.tasks.connector_tasks import execute_connector_run_task

        execute_connector_run_task.delay(
            str(tenant_id),
            str(run.id),
            payload.business_date_start.isoformat() if payload.business_date_start else None,
            payload.business_date_end.isoformat() if payload.business_date_end else None,
        )
    return ConnectorRunResponse.model_validate(run)


async def list_connector_runs(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    connector_id: UUID,
    page: int = 1,
    page_size: int = 20,
) -> tuple[list[ConnectorRunResponse], int]:
    conn = await session.scalar(
        select(DataConnector.id).where(DataConnector.tenant_id == tenant_id, DataConnector.id == connector_id)
    )
    if not conn:
        raise NotFoundError("Data connector not found in current tenant")

    stmt = select(ConnectorRun).where(
        ConnectorRun.tenant_id == tenant_id,
        ConnectorRun.connector_id == connector_id,
    )
    total = int((await session.scalar(select(func.count()).select_from(stmt.subquery()))) or 0)
    rows = (
        await session.execute(
            stmt.order_by(ConnectorRun.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
    ).scalars().all()
    return [ConnectorRunResponse.model_validate(r) for r in rows], total


async def ingest_signed_webhook(
    session: AsyncSession,
    *,
    tenant_code: str,
    webhook_token: str,
    timestamp_header: str | None,
    signature_header: str | None,
    event_id: str | None,
    file_name: str,
    body_bytes: bytes,
    business_date_start: date | None = None,
    business_date_end: date | None = None,
    client_ip: str | None = None,
    trace_id: str = "webhook",
) -> WebhookIngestReceipt:
    """Authenticate an inbound HMAC-SHA256 webhook under pure PG16 FORCE RLS and ingest payload."""
    if not event_id or not event_id.strip():
        raise ReconcileXError("WEBHOOK_EVENT_ID_REQUIRED_400", "Header 'X-ReconcileX-Event-Id' is required", 400)
    if not body_bytes:
        raise ReconcileXError("EMPTY_BODY_400", "Webhook payload body is empty", 400)

    clean_event_id = event_id.strip()[:128]

    tenant = await session.scalar(
        select(Tenant).where(Tenant.tenant_code == tenant_code.strip(), Tenant.status == "ACTIVE")
    )
    if not tenant:
        raise UnauthorizedError("Invalid webhook target")

    # Bind PostgreSQL FORCE RLS immediately before touching any tenant table
    await apply_async_rls_context(session, tenant.id)

    conn = await session.scalar(
        select(DataConnector).where(
            DataConnector.tenant_id == tenant.id,
            DataConnector.webhook_token == webhook_token,
            DataConnector.connector_type == "WEBHOOK",
            DataConnector.is_active.is_(True),
        )
    )
    if not conn:
        raise UnauthorizedError("Invalid or inactive webhook connector")

    creds = decrypt_credentials(conn.credentials_enc) if conn.credentials_enc else {}
    secret = str(creds.get("webhook_secret") or "")
    if not secret:
        raise UnauthorizedError("Webhook connector secret not configured")

    verify_webhook_signature(
        secret=secret,
        timestamp_header=timestamp_header,
        signature_header=signature_header,
        body_bytes=body_bytes,
    )

    # Event-level idempotency check via connector_checkpoints
    existing_cp = await session.scalar(
        select(ConnectorCheckpoint).where(
            ConnectorCheckpoint.tenant_id == tenant.id,
            ConnectorCheckpoint.connector_id == conn.id,
            ConnectorCheckpoint.cursor_type == "WEBHOOK_EVENT",
            ConnectorCheckpoint.cursor_key == clean_event_id,
        )
    )
    if existing_cp is not None:
        st = existing_cp.cursor_state or {}
        return WebhookIngestReceipt(
            run_id=existing_cp.last_run_id or generate_uuid7(),
            batch_id=UUID(str(st["batch_id"])),
            event_id=clean_event_id,
            deduplicated=True,
            status="DEDUPLICATED",
        )

    today = date.today()
    biz_start = business_date_start or today
    biz_end = business_date_end or biz_start
    now = datetime.now(timezone.utc)

    dedup_file = False
    try:
        batch = await upload_and_import_batch(
            session,
            tenant_id=tenant.id,
            user_id=conn.created_by,
            data_source_id=conn.data_source_id,
            mapping_template_id=conn.mapping_template_id,
            business_date_start=biz_start,
            business_date_end=biz_end,
            file_name=file_name,
            file_bytes=body_bytes,
            idempotency_key=f"wh:{conn.id}:{clean_event_id}"[:128],
            import_mode="NORMAL",
        )
        batch_id = batch.id
        batch_status = batch.status
    except DuplicateImportError as exc:
        dedup_file = True
        batch_id = UUID(str(exc.detail["existing_batch_id"]))
        batch_status = "DEDUPLICATED"

    run = ConnectorRun(
        tenant_id=tenant.id,
        connector_id=conn.id,
        trigger_mode="WEBHOOK",
        idempotency_key=f"whrun:{conn.id}:{clean_event_id}"[:128],
        status="COMPLETED",
        files_discovered=1,
        files_ingested=0 if dedup_file else 1,
        files_skipped=1 if dedup_file else 0,
        batches_created=[] if dedup_file else [str(batch_id)],
        checkpoint_before={"event_id": None},
        checkpoint_after={"event_id": clean_event_id, "batch_id": str(batch_id)},
        started_at=now,
        finished_at=datetime.now(timezone.utc),
    )
    session.add(run)
    await session.flush()

    session.add(
        ConnectorCheckpoint(
            tenant_id=tenant.id,
            connector_id=conn.id,
            cursor_type="WEBHOOK_EVENT",
            cursor_key=clean_event_id,
            cursor_state={"batch_id": str(batch_id), "deduplicated_file": dedup_file},
            last_run_id=run.id,
        )
    )
    conn.last_run_at = datetime.now(timezone.utc)
    conn.last_run_status = "COMPLETED"

    await write_audit_log(
        session,
        tenant_id=tenant.id,
        actor_type="SYSTEM",
        actor_id=f"webhook:{conn.id}",
        action="WEBHOOK_INGESTED",
        resource_type="connector_run",
        resource_id=run.id,
        after_state={
            "connector_id": str(conn.id),
            "event_id": clean_event_id,
            "batch_id": str(batch_id),
            "deduplicated_file": dedup_file,
        },
        trace_id=trace_id,
        client_ip=client_ip,
    )
    await session.commit()
    try:
        from app.core.metrics import record_connector_run

        record_connector_run("WEBHOOK", "COMPLETED")
    except Exception:
        pass

    return WebhookIngestReceipt(
        run_id=run.id,
        batch_id=batch_id,
        event_id=clean_event_id,
        deduplicated=dedup_file,
        status=batch_status,
    )


def dispatch_due_connectors_sync(*, now_utc: datetime | None = None) -> dict[str, int]:
    """Celery Beat periodic scanner dispatching due scheduled SFTP / HTTP_API connectors (RX2-04 isolated)."""
    now = now_utc or datetime.now(timezone.utc)
    with SyncSessionLocal() as list_sess:
        tenants = list_sess.execute(select(Tenant.id).where(Tenant.status == "ACTIVE")).scalars().all()

    dispatched = 0
    failed_tenants = 0
    settings = get_settings()

    for tid in tenants:
        to_enqueue: list[tuple[str, str]] = []
        try:
            with tenant_sync_session(tid, trace_id="beat-connectors", verify_active=False) as session:
                due = (
                    session.execute(
                        select(DataConnector).where(
                            DataConnector.tenant_id == tid,
                            DataConnector.is_active.is_(True),
                            DataConnector.schedule_enabled.is_(True),
                            DataConnector.connector_type.in_(("SFTP", "HTTP_API")),
                            DataConnector.next_run_at.is_not(None),
                            DataConnector.next_run_at <= now,
                        )
                    )
                    .scalars()
                    .all()
                )
                for conn in due:
                    if not conn.schedule_cron:
                        continue
                    old_due = conn.next_run_at
                    nxt = _compute_next_run(conn.schedule_cron, base_time=now)
                    cas = session.execute(
                        update(DataConnector)
                        .where(
                            DataConnector.id == conn.id,
                            DataConnector.tenant_id == tid,
                            DataConnector.next_run_at == old_due,
                        )
                        .values(next_run_at=nxt, updated_at=now)
                    )
                    if cas.rowcount == 0:
                        continue

                    slot_key = f"sched:{conn.id}:{int(old_due.timestamp())}"[:128]
                    existing_run = session.scalar(
                        select(ConnectorRun.id).where(
                            ConnectorRun.tenant_id == tid,
                            ConnectorRun.idempotency_key == slot_key,
                        )
                    )
                    if existing_run is not None:
                        continue

                    run = ConnectorRun(
                        tenant_id=tid,
                        connector_id=conn.id,
                        trigger_mode="SCHEDULED",
                        idempotency_key=slot_key,
                        status="PENDING",
                        batches_created=[],
                    )
                    session.add(run)
                    session.flush()
                    to_enqueue.append((str(tid), str(run.id)))
                    dispatched += 1
                session.commit()
        except Exception as exc:
            failed_tenants += 1
            logger.error(
                "Scheduled connector dispatch failed for tenant %s: %s",
                tid,
                shared_redact_sensitive_text(str(exc)),
            )
            continue

        for tenant_s, run_s in to_enqueue:
            try:
                if settings.CELERY_TASK_ALWAYS_EAGER:
                    with tenant_sync_session(tenant_s, trace_id=f"sched-eager-{run_s}") as exec_sess:
                        execute_connector_run_sync(
                            exec_sess,
                            tenant_id=UUID(tenant_s),
                            run_id=UUID(run_s),
                            task_id=f"sched-eager-{run_s}",
                        )
                else:
                    from app.tasks.connector_tasks import execute_connector_run_task

                    execute_connector_run_task.delay(tenant_s, run_s, None, None)
            except Exception as exc:
                failed_tenants += 1
                logger.error(
                    "Connector run enqueue/exec failed for tenant %s run %s: %s",
                    tenant_s,
                    run_s,
                    shared_redact_sensitive_text(str(exc)),
                )

    return {"dispatched_connectors": dispatched, "failed_tenants": failed_tenants}
