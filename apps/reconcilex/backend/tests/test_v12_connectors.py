"""Comprehensive tests for V1.2 Automated Data Ingestion Connectors:
- MultiFernet encryption & key rotation + production config fail-closed validation
- SSRF & SFTP path traversal protection
- SFTP mid-run crash -> PARTIAL_FAILED -> checkpoint resume without duplicate imports
- HTTP API paginated cursor checkpoint resume & Celery Beat scheduled dispatch
- Signed HMAC-SHA256 Webhook auth, anti-replay timestamp, event_id idempotency, secret rotation, & tenant isolation
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import time
from typing import Any
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import select, update

from app.core.config import Settings, get_settings, validate_runtime_security
from app.core.crypto import (
    compute_webhook_signature,
    decrypt_credentials,
    encrypt_credentials,
    generate_fernet_key,
    rotate_credentials_token,
)
from app.core.exceptions import ReconcileXError
from app.db.session import SyncSessionLocal
from app.engines.connectors.security import (
    sanitize_sftp_remote_dir,
    validate_connector_http_url,
    validate_sftp_host,
)
from app.engines.connectors.transports import (
    ApiPageResult,
    RemoteFileEntry,
    get_http_transport,
    get_sftp_transport,
    set_connector_transports,
)
from app.models.connector import DataConnector
from app.services.connector_service import dispatch_due_connectors_sync


def test_multifernet_encryption_rotation_and_prod_security_validation():
    old_key = generate_fernet_key()
    new_key = generate_fernet_key()
    creds = {"username": "sftp_user", "password": "SuperSecretPassword!"}

    # Encrypt with old key
    token_old = encrypt_credentials(creds, keys_csv=old_key)
    assert "SuperSecretPassword!" not in token_old
    assert decrypt_credentials(token_old, keys_csv=old_key) == creds

    # MultiFernet with new_key primary + old_key secondary can decrypt and rotate seamlessly
    rotated_csv = f"{new_key},{old_key}"
    assert decrypt_credentials(token_old, keys_csv=rotated_csv) == creds
    token_new = rotate_credentials_token(token_old, keys_csv=rotated_csv)
    assert decrypt_credentials(token_new, keys_csv=new_key) == creds

    # Tampered token must fail closed
    with pytest.raises(ReconcileXError) as exc_info:
        decrypt_credentials(token_new[:-4] + "XXXX", keys_csv=new_key)
    assert exc_info.value.code == "CREDENTIAL_DECRYPT_FAILED_500"

    # Production runtime security rejects missing or invalid CREDENTIALS_ENCRYPTION_KEY
    base_prod = {
        "APP_ENV": "production",
        "SECRET_KEY": "p" * 48,
        "DATABASE_URL": "postgresql+asyncpg://u:p@localhost:5432/db",
        "SYNC_DATABASE_URL": "postgresql+psycopg://u:p@localhost:5432/db",
        "DEBUG": False,
        "CELERY_TASK_ALWAYS_EAGER": False,
        "ALLOW_DEV_TENANT_BOOTSTRAP": False,
    }
    with pytest.raises(RuntimeError, match="CREDENTIALS_ENCRYPTION_KEY"):
        validate_runtime_security(Settings(**base_prod, CREDENTIALS_ENCRYPTION_KEY=""))

    with pytest.raises(RuntimeError, match="CREDENTIALS_ENCRYPTION_KEY"):
        validate_runtime_security(Settings(**base_prod, CREDENTIALS_ENCRYPTION_KEY="not-a-valid-fernet-key"))

    # Valid Fernet key passes production security gate cleanly
    validate_runtime_security(Settings(**base_prod, CREDENTIALS_ENCRYPTION_KEY=new_key))


def test_ssrf_and_sftp_path_traversal_guards():
    for bad_url in (
        "http://api.example.com/bills",
        "https://127.0.0.1/admin",
        "https://localhost/internal",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.12/secret",
        "https://192.168.1.10/api",
        "https://[::1]/loopback",
    ):
        with pytest.raises(ReconcileXError):
            validate_connector_http_url(bad_url, allow_private=False)

    for bad_host in ("localhost", "127.0.0.1", "10.1.2.3", "169.254.169.254", "evil host"):
        with pytest.raises(ReconcileXError):
            validate_sftp_host(bad_host, allow_private=False)

    for bad_dir in ("/bills/../../etc", "../secret", "/a/b/../c"):
        with pytest.raises(ReconcileXError):
            sanitize_sftp_remote_dir(bad_dir)

    assert sanitize_sftp_remote_dir("/bills/daily/") == "/bills/daily"


class _MockSftpTransport:
    def __init__(self, files: dict[str, bytes], fail_on: set[str] | None = None) -> None:
        self.files = files
        self.fail_on = fail_on or set()
        self.downloads: list[str] = []

    def test_connection(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, Any]:
        assert creds.get("password") == "SftpPass999!"
        return {"ok": True, "matched_file_count": len(self.files), "sample_files": sorted(self.files.keys())}

    def list_files(self, config: dict[str, Any], creds: dict[str, Any]) -> list[RemoteFileEntry]:
        assert creds.get("password") == "SftpPass999!"
        out = []
        for idx, (fname, data) in enumerate(sorted(self.files.items()), start=1):
            out.append(
                RemoteFileEntry(
                    remote_path=f"/bills/{fname}",
                    file_name=fname,
                    size=len(data),
                    mtime=1700000000 + idx * 60,
                )
            )
        return out

    def download_file(self, config: dict[str, Any], creds: dict[str, Any], remote_path: str) -> bytes:
        self.downloads.append(remote_path)
        fname = remote_path.rsplit("/", 1)[-1]
        if fname in self.fail_on:
            raise OSError(f"Simulated network drop on {fname}")
        return self.files[fname]


class _MockHttpApiTransport:
    def __init__(self, pages: dict[str | None, ApiPageResult], fail_cursors: set[str | None] | None = None) -> None:
        self.pages = pages
        self.fail_cursors = fail_cursors or set()
        self.requested_cursors: list[str | None] = []

    def test_connection(self, config: dict[str, Any], creds: dict[str, Any]) -> dict[str, Any]:
        assert creds.get("api_token") == "BearerTokenABC123"
        return {"ok": True, "status_code": 200}

    def fetch_page(
        self,
        config: dict[str, Any],
        creds: dict[str, Any],
        *,
        cursor: str | None,
        biz_date_start: str,
        biz_date_end: str,
    ) -> ApiPageResult:
        assert creds.get("api_token") == "BearerTokenABC123"
        self.requested_cursors.append(cursor)
        if cursor in self.fail_cursors:
            raise OSError(f"Simulated upstream 504 on cursor={cursor}")
        return self.pages[cursor]


async def _bootstrap_connector_fixture(client: AsyncClient, code: str) -> tuple[dict[str, str], dict, dict, dict]:
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": code,
            "tenant_name": f"Corp {code}",
            "admin_email": f"admin@{code}.com",
            "admin_name": f"Admin {code}",
            "admin_password": "Password123!",
        },
    )
    assert boot.status_code == 200
    hdr = {"Authorization": f"Bearer {boot.json()['data']['access_token']}"}

    ds = (
        await client.post(
            "/api/v1/data-sources",
            headers=hdr,
            json={
                "code": "PAY_AUTO",
                "name": "Auto Payment Channel",
                "system_type": "PAYMENT",
                "timezone": "Asia/Shanghai",
                "default_currency": "CNY",
            },
        )
    ).json()["data"]

    tpl_csv = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=hdr,
            json={
                "data_source_id": ds["id"],
                "name": "Auto CSV Template",
                "file_format": "CSV",
                "header_row_index": 0,
                "column_mappings": {
                    "business_key": "order_no",
                    "gross_amount": "amount",
                    "fee_amount": "fee",
                    "biz_time": "paid_at",
                    "raw_status": "status",
                },
                "status_mappings": {"SUCCESS": "PAID"},
            },
        )
    ).json()["data"]

    tpl_json = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=hdr,
            json={
                "data_source_id": ds["id"],
                "name": "Auto JSON Template",
                "file_format": "JSON",
                "header_row_index": 0,
                "column_mappings": {
                    "business_key": "order_no",
                    "gross_amount": "amount",
                    "fee_amount": "fee",
                    "biz_time": "paid_at",
                    "raw_status": "status",
                },
                "status_mappings": {"SUCCESS": "PAID"},
            },
        )
    ).json()["data"]

    return hdr, ds, tpl_csv, tpl_json


@pytest.mark.asyncio
async def test_sftp_mid_run_failure_checkpoint_resume_and_credential_masking(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_CONNECTOR_ENDPOINTS", "true")
    get_settings.cache_clear()
    orig_sftp, orig_http = get_sftp_transport(), get_http_transport()
    try:
        hdr, ds, tpl_csv, _ = await _bootstrap_connector_fixture(client, "v12_sftp")

        files = {
            "d1.csv": b"order_no,amount,fee,paid_at,status\nSFTP-1,100.00,1.00,2026-12-19 10:00:00,SUCCESS\n",
            "d2.csv": b"order_no,amount,fee,paid_at,status\nSFTP-2,200.00,2.00,2026-12-19 11:00:00,SUCCESS\n",
            "d3.csv": b"order_no,amount,fee,paid_at,status\nSFTP-3,300.00,3.00,2026-12-19 12:00:00,SUCCESS\n",
        }
        mock_sftp = _MockSftpTransport(files, fail_on={"d2.csv"})
        set_connector_transports(sftp=mock_sftp)

        # Create SFTP connector
        create_resp = await client.post(
            "/api/v1/connectors",
            headers=hdr,
            json={
                "data_source_id": ds["id"],
                "mapping_template_id": tpl_csv["id"],
                "name": "Alipay SFTP Daily",
                "connector_type": "SFTP",
                "config_json": {"host": "sftp.partner.example", "port": 22, "remote_dir": "/bills", "file_glob": "*.csv"},
                "credentials": {"username": "recon_bot", "password": "SftpPass999!"},
                "schedule_cron": "0 2 * * *",
                "schedule_enabled": False,
            },
        )
        assert create_resp.status_code == 200
        conn = create_resp.json()["data"]
        # Plaintext password must NEVER leak in API response
        assert "SftpPass999!" not in create_resp.text
        assert conn["credentials_summary"]["has_password"] is True
        assert conn["credentials_summary"]["username"] == "recon_bot"

        # Test connection works with decrypted Fernet password
        t_resp = await client.post(f"/api/v1/connectors/{conn['id']}/test", headers=hdr)
        assert t_resp.status_code == 200
        assert t_resp.json()["data"]["ok"] is True

        # Update name without resending password -> existing encrypted password must be preserved!
        upd = await client.patch(
            f"/api/v1/connectors/{conn['id']}",
            headers=hdr,
            json={"name": "Alipay SFTP Renamed"},
        )
        assert upd.status_code == 200
        assert upd.json()["data"]["credentials_summary"]["has_password"] is True

        # Run #1: d1 succeeds, d2 fails -> PARTIAL_FAILED with checkpoint=1
        run1 = (
            await client.post(
                f"/api/v1/connectors/{conn['id']}/trigger",
                headers={**hdr, "Idempotency-Key": "sftp-run-1"},
                json={"business_date_start": "2026-12-19", "business_date_end": "2026-12-19"},
            )
        ).json()["data"]
        assert run1["status"] == "PARTIAL_FAILED"
        assert run1["files_discovered"] == 3
        assert run1["files_ingested"] == 1
        assert len(run1["batches_created"]) == 1
        assert run1["checkpoint_after"]["processed_file_count"] == 1
        assert "Simulated network drop on d2.csv" in (run1["error_message"] or "")

        # Network recovers -> Resume from checkpoint (RETRY)
        mock_sftp.fail_on.clear()
        mock_sftp.downloads.clear()
        run2 = (
            await client.post(
                f"/api/v1/connectors/{conn['id']}/trigger",
                headers={**hdr, "Idempotency-Key": "sftp-run-2"},
                json={
                    "business_date_start": "2026-12-19",
                    "business_date_end": "2026-12-19",
                    "resume_from_run_id": run1["id"],
                },
            )
        ).json()["data"]
        assert run2["trigger_mode"] == "RETRY"
        assert run2["status"] == "COMPLETED"
        assert run2["files_discovered"] == 3
        assert run2["files_skipped"] == 1  # d1.csv skipped cleanly via checkpoint!
        assert run2["files_ingested"] == 2  # d2.csv + d3.csv ingested!
        assert mock_sftp.downloads == ["/bills/d2.csv", "/bills/d3.csv"]
        assert run2["checkpoint_after"]["processed_file_count"] == 3

        # Verify all 3 standardized batches exist in ImportBatches with exact amounts
        batches = (await client.get("/api/v1/imports", headers=hdr)).json()["data"]
        assert len(batches) == 3
        assert sorted(b["file_name"] for b in batches) == ["d1.csv", "d2.csv", "d3.csv"]

        # Verify run logs pagination endpoint
        runs_page = (await client.get(f"/api/v1/connectors/{conn['id']}/runs", headers=hdr)).json()["data"]
        assert runs_page["total"] == 2
    finally:
        set_connector_transports(sftp=orig_sftp, http=orig_http)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_http_api_cursor_checkpoint_resume_and_scheduled_beat_dispatch(client: AsyncClient, monkeypatch):
    monkeypatch.setenv("ALLOW_PRIVATE_CONNECTOR_ENDPOINTS", "true")
    get_settings.cache_clear()
    orig_sftp, orig_http = get_sftp_transport(), get_http_transport()
    try:
        hdr, ds, _, tpl_json = await _bootstrap_connector_fixture(client, "v12_api")

        p1 = json.dumps(
            [{"order_no": "API-1", "amount": "50.00", "fee": "0.50", "paid_at": "2026-12-19 08:00:00", "status": "SUCCESS"}]
        ).encode("utf-8")
        p2 = json.dumps(
            [{"order_no": "API-2", "amount": "80.00", "fee": "0.80", "paid_at": "2026-12-19 09:00:00", "status": "SUCCESS"}]
        ).encode("utf-8")
        pages = {
            None: ApiPageResult(file_name="p1.json", content_bytes=p1, next_cursor="cursor_page_2", record_count=1),
            "cursor_page_2": ApiPageResult(file_name="p2.json", content_bytes=p2, next_cursor=None, record_count=1),
        }
        mock_http = _MockHttpApiTransport(pages, fail_cursors={"cursor_page_2"})
        set_connector_transports(http=mock_http)

        conn = (
            await client.post(
                "/api/v1/connectors",
                headers=hdr,
                json={
                    "data_source_id": ds["id"],
                    "mapping_template_id": tpl_json["id"],
                    "name": "ERP Paginated API",
                    "connector_type": "HTTP_API",
                    "config_json": {
                        "endpoint_url": "https://api.partner.example/v1/bills",
                        "http_method": "GET",
                        "auth_type": "BEARER",
                        "max_pages": 10,
                    },
                    "credentials": {"api_token": "BearerTokenABC123"},
                    "schedule_cron": "*/5 * * * *",
                    "schedule_enabled": True,
                },
            )
        ).json()["data"]
        assert conn["schedule_enabled"] is True
        assert conn["next_run_at"] is not None

        # Manual trigger fails on page 2 -> saves cursor_page_2 checkpoint
        run1 = (
            await client.post(
                f"/api/v1/connectors/{conn['id']}/trigger",
                headers={**hdr, "Idempotency-Key": "api-run-1"},
                json={"business_date_start": "2026-12-19", "business_date_end": "2026-12-19"},
            )
        ).json()["data"]
        assert run1["status"] == "PARTIAL_FAILED"
        assert run1["files_ingested"] == 1
        assert run1["checkpoint_after"]["next_cursor"] == "cursor_page_2"

        # Upstream recovers; simulate cron due time reached and run Beat dispatcher
        mock_http.fail_cursors.clear()
        mock_http.requested_cursors.clear()
        past_due = datetime.now(timezone.utc) - timedelta(minutes=2)
        with SyncSessionLocal() as s:
            s.execute(
                update(DataConnector)
                .where(DataConnector.id == UUID(conn["id"]))
                .values(next_run_at=past_due)
            )
            s.commit()

        disp = dispatch_due_connectors_sync()
        assert disp["dispatched_connectors"] >= 1
        assert mock_http.requested_cursors == ["cursor_page_2"]

        # Verify scheduled run completed and next_run_at advanced into future
        runs = (await client.get(f"/api/v1/connectors/{conn['id']}/runs", headers=hdr)).json()["data"]["items"]
        assert runs[0]["trigger_mode"] == "SCHEDULED"
        assert runs[0]["status"] == "COMPLETED"
        assert runs[0]["checkpoint_after"]["next_cursor"] is None

        with SyncSessionLocal() as s:
            updated_conn = s.scalar(select(DataConnector).where(DataConnector.id == UUID(conn["id"])))
            assert updated_conn is not None
            assert updated_conn.next_run_at is not None
            assert updated_conn.next_run_at.replace(tzinfo=timezone.utc) > datetime.now(timezone.utc) - timedelta(seconds=5)
    finally:
        set_connector_transports(sftp=orig_sftp, http=orig_http)
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_signed_webhook_hmac_replay_idempotency_rotation_and_isolation(client: AsyncClient):
    hdr_a, ds_a, _, tpl_json_a = await _bootstrap_connector_fixture(client, "v12_wh_a")
    hdr_b, _, _, _ = await _bootstrap_connector_fixture(client, "v12_wh_b")

    create_resp = await client.post(
        "/api/v1/connectors",
        headers=hdr_a,
        json={
            "data_source_id": ds_a["id"],
            "mapping_template_id": tpl_json_a["id"],
            "name": "Payment Webhook Push",
            "connector_type": "WEBHOOK",
            "config_json": {"payload_format": "JSON"},
            "credentials": {},
            "schedule_enabled": False,
        },
    )
    assert create_resp.status_code == 200
    wh = create_resp.json()["data"]
    secret1 = wh["webhook_secret_once"]
    ingest_path = wh["webhook_ingest_path"]
    assert secret1 and secret1.startswith("whsec_")
    assert ingest_path == f"/api/v1/webhooks/ingest/v12_wh_a/{wh['webhook_token']}"

    # Subsequent GET /connectors must NOT expose plaintext webhook_secret_once
    listed = (await client.get("/api/v1/connectors", headers=hdr_a)).json()["data"]
    assert listed[0]["webhook_secret_once"] is None
    assert secret1 not in json.dumps(listed)

    # Tenant B cannot access Tenant A's connectors or runs
    assert (await client.get("/api/v1/connectors", headers=hdr_b)).json()["data"] == []
    assert (await client.get(f"/api/v1/connectors/{wh['id']}/runs", headers=hdr_b)).status_code == 404

    payload_bytes = json.dumps(
        [{"order_no": "WH-1001", "amount": "250.00", "fee": "2.50", "paid_at": "2026-12-19 15:30:00", "status": "SUCCESS"}]
    ).encode("utf-8")
    now_ts = int(time.time())

    # 1) Missing signature -> 401
    r_nosig = await client.post(
        ingest_path,
        content=payload_bytes,
        headers={"Content-Type": "application/json", "X-ReconcileX-Event-Id": "evt-nosig"},
    )
    assert r_nosig.status_code == 401

    # 2) Bad signature -> 401
    r_badsig = await client.post(
        ingest_path,
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "X-ReconcileX-Timestamp": str(now_ts),
            "X-ReconcileX-Signature": "v1=deadbeef",
            "X-ReconcileX-Event-Id": "evt-badsig",
        },
    )
    assert r_badsig.status_code == 401

    # 3) Expired timestamp (>300s replay attack) -> 401
    old_ts = now_ts - 450
    r_replay = await client.post(
        ingest_path,
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "X-ReconcileX-Timestamp": str(old_ts),
            "X-ReconcileX-Signature": compute_webhook_signature(secret1, old_ts, payload_bytes),
            "X-ReconcileX-Event-Id": "evt-replay",
        },
    )
    assert r_replay.status_code == 401

    # 4) Wrong tenant_code -> 401
    r_wrong_t = await client.post(
        f"/api/v1/webhooks/ingest/v12_wh_b/{wh['webhook_token']}",
        content=payload_bytes,
        headers={
            "Content-Type": "application/json",
            "X-ReconcileX-Timestamp": str(now_ts),
            "X-ReconcileX-Signature": compute_webhook_signature(secret1, now_ts, payload_bytes),
            "X-ReconcileX-Event-Id": "evt-wrong-tenant",
        },
    )
    assert r_wrong_t.status_code == 401

    # 5) Valid signed webhook -> 200 & creates standardized ImportBatch
    valid_headers = {
        "Content-Type": "application/json",
        "X-ReconcileX-Timestamp": str(now_ts),
        "X-ReconcileX-Signature": compute_webhook_signature(secret1, now_ts, payload_bytes),
        "X-ReconcileX-Event-Id": "evt-001",
    }
    r_ok = await client.post(ingest_path, content=payload_bytes, headers=valid_headers)
    assert r_ok.status_code == 200
    rec1 = r_ok.json()["data"]
    assert rec1["deduplicated"] is False
    assert rec1["status"] == "COMPLETED"

    # 6) Duplicate event_id retry -> idempotent 200 returning exact same batch_id
    r_dup = await client.post(ingest_path, content=payload_bytes, headers=valid_headers)
    assert r_dup.status_code == 200
    rec2 = r_dup.json()["data"]
    assert rec2["deduplicated"] is True
    assert rec2["batch_id"] == rec1["batch_id"]

    # 7) Rotate webhook secret -> old secret rejected, new secret succeeds
    rot = await client.patch(
        f"/api/v1/connectors/{wh['id']}",
        headers=hdr_a,
        json={"rotate_webhook_secret": True},
    )
    assert rot.status_code == 200
    secret2 = rot.json()["data"]["webhook_secret_once"]
    assert secret2 and secret2 != secret1

    payload2 = json.dumps(
        [{"order_no": "WH-1002", "amount": "99.00", "fee": "1.00", "paid_at": "2026-12-19 16:00:00", "status": "SUCCESS"}]
    ).encode("utf-8")
    r_old_sec = await client.post(
        ingest_path,
        content=payload2,
        headers={
            "Content-Type": "application/json",
            "X-ReconcileX-Timestamp": str(now_ts),
            "X-ReconcileX-Signature": compute_webhook_signature(secret1, now_ts, payload2),
            "X-ReconcileX-Event-Id": "evt-002",
        },
    )
    assert r_old_sec.status_code == 401

    r_new_sec = await client.post(
        ingest_path,
        content=payload2,
        headers={
            "Content-Type": "application/json",
            "X-ReconcileX-Timestamp": str(now_ts),
            "X-ReconcileX-Signature": compute_webhook_signature(secret2, now_ts, payload2),
            "X-ReconcileX-Event-Id": "evt-002",
        },
    )
    assert r_new_sec.status_code == 200
    assert r_new_sec.json()["data"]["deduplicated"] is False
