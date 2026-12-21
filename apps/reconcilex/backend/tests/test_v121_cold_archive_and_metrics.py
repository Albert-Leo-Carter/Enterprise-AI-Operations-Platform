"""Tests for V1.2.1 Cold Parquet Archival (ZSTD + DuckDB 0.0000 verify) and Prometheus /metrics."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from uuid import UUID

import pytest
from httpx import AsyncClient
from sqlalchemy import func, select

from app.core.config import get_settings
from app.db.session import SyncSessionLocal
from app.models.ingestion import ImportBatch, StandardizedTransaction


async def _bootstrap_admin(client: AsyncClient, code: str) -> dict[str, str]:
    resp = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": code,
            "tenant_name": f"Tenant {code}",
            "admin_email": f"admin@{code}.local",
            "admin_name": "V121 Admin",
            "admin_password": "StrongPassword!123",
        },
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["data"]["access_token"]
    return {"Authorization": f"Bearer {token}"}


async def _setup_source_and_template(
    client: AsyncClient, headers: dict[str, str], *, code: str, sys_type: str
) -> tuple[str, str]:
    ds_resp = await client.post(
        "/api/v1/data-sources",
        headers=headers,
        json={"code": code, "name": f"DS {code}", "system_type": sys_type},
    )
    assert ds_resp.status_code == 200, ds_resp.text
    ds_id = ds_resp.json()["data"]["id"]

    if sys_type == "ORDER":
        col_map = {
            "business_key": "order_no",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "created_at",
        }
        status_map = {"PAID": "PAID"}
    else:
        col_map = {
            "business_key": "pay_no",
            "parent_business_key": "order_no",
            "gross_amount": "amount",
            "raw_status": "status",
            "biz_time": "paid_at",
        }
        status_map = {"SUCCESS": "PAID"}

    tpl_resp = await client.post(
        "/api/v1/mapping-templates",
        headers=headers,
        json={
            "data_source_id": ds_id,
            "name": f"TPL {code}",
            "file_format": "CSV",
            "header_row_index": 0,
            "column_mappings": col_map,
            "status_mappings": status_map,
        },
    )
    assert tpl_resp.status_code == 200, tpl_resp.text
    return ds_id, tpl_resp.json()["data"]["id"]


@pytest.mark.asyncio
async def test_cold_archive_closed_loop_guard_zstd_verify_and_tamper_detection(
    client: AsyncClient, tmp_path: Path, monkeypatch
):
    archive_dir = tmp_path / "cold_archive_store"
    monkeypatch.setenv("COLD_ARCHIVE_ROOT", str(archive_dir))
    get_settings.cache_clear()

    try:
        headers = await _bootstrap_admin(client, "v121_arch_t1")
        ord_ds, ord_tpl = await _setup_source_and_template(client, headers, code="OMS_A", sys_type="ORDER")
        pay_ds, pay_tpl = await _setup_source_and_template(client, headers, code="PAY_A", sys_type="PAYMENT")

        old_date = (date.today() - timedelta(days=120)).isoformat()
        ord_csv = (
            "order_no,amount,status,created_at\n"
            f"ORD-1,123.4567,PAID,{old_date} 10:00:00\n"
            f"ORD-2,200.0000,PAID,{old_date} 10:05:00\n"
        ).encode("utf-8")
        # Deliberately omit ORD-2 from payment so recon creates an OPEN MISSING_RIGHT exception
        pay_csv_open = (
            "pay_no,order_no,amount,status,paid_at\n"
            f"PAY-1,ORD-1,123.4567,SUCCESS,{old_date} 10:01:00\n"
        ).encode("utf-8")

        up_ord = await client.post(
            "/api/v1/imports/upload",
            headers={**headers, "Idempotency-Key": "arch-ord-1"},
            data={
                "data_source_id": ord_ds,
                "mapping_template_id": ord_tpl,
                "business_date_start": old_date,
                "business_date_end": old_date,
            },
            files={"file": ("ord_old.csv", ord_csv, "text/csv")},
        )
        assert up_ord.status_code == 200, up_ord.text
        ord_batch_id = up_ord.json()["data"]["id"]

        up_pay = await client.post(
            "/api/v1/imports/upload",
            headers={**headers, "Idempotency-Key": "arch-pay-1"},
            data={
                "data_source_id": pay_ds,
                "mapping_template_id": pay_tpl,
                "business_date_start": old_date,
                "business_date_end": old_date,
            },
            files={"file": ("pay_old.csv", pay_csv_open, "text/csv")},
        )
        assert up_pay.status_code == 200, up_pay.text
        pay_batch_id = up_pay.json()["data"]["id"]

        # Create rule and run recon -> produces 1 OPEN exception referencing ord_batch_id & pay_batch_id
        rule_resp = await client.post(
            "/api/v1/reconciliation/rules",
            headers=headers,
            json={
                "name": "Archive Guard Rule",
                "recon_scope": "ORDER_PAYMENT",
                "left_source_id": ord_ds,
                "right_source_id": pay_ds,
                "amount_field": "gross_amount",
                "amount_tolerance": "0.0000",
            },
        )
        assert rule_resp.status_code == 200, rule_resp.text
        rule_id = rule_resp.json()["data"]["id"]

        job_resp = await client.post(
            "/api/v1/reconciliation/jobs",
            headers={**headers, "Idempotency-Key": "arch-job-1"},
            json={
                "rule_id": rule_id,
                "input_batch_ids": {"left": [ord_batch_id], "right": [pay_batch_id]},
                "biz_date_start": old_date,
                "biz_date_end": old_date,
            },
        )
        assert job_resp.status_code == 200, job_resp.text
        assert job_resp.json()["data"]["exception_count"] == 1

        # 1) Closed-loop guard MUST block archival while OPEN exception exists!
        blocked_resp = await client.post(
            "/api/v1/archives/run",
            headers=headers,
            json={"batch_id": ord_batch_id, "dry_run": False},
        )
        assert blocked_resp.status_code == 200, blocked_resp.text
        blocked_data = blocked_resp.json()["data"]
        assert blocked_data["archived"] == 0
        assert blocked_data["skipped"] == 1
        assert blocked_data["details"][0]["reason"] == "unclosed_reconciliation_exceptions"

        # 2) Upload a clean closed batch (zero open exceptions) and test dry_run -> archive -> idempotency -> verify
        ord_clean_csv = (
            "order_no,amount,status,created_at\n"
            f"ORD-CLEAN-1,500.1250,PAID,{old_date} 11:00:00\n"
            f"ORD-CLEAN-2,499.8750,PAID,{old_date} 11:05:00\n"
        ).encode("utf-8")
        up_clean = await client.post(
            "/api/v1/imports/upload",
            headers={**headers, "Idempotency-Key": "arch-clean-1"},
            data={
                "data_source_id": ord_ds,
                "mapping_template_id": ord_tpl,
                "business_date_start": old_date,
                "business_date_end": old_date,
            },
            files={"file": ("ord_clean.csv", ord_clean_csv, "text/csv")},
        )
        assert up_clean.status_code == 200, up_clean.text
        clean_batch_id = up_clean.json()["data"]["id"]

        dry_resp = await client.post(
            "/api/v1/archives/run",
            headers=headers,
            json={"batch_id": clean_batch_id, "dry_run": True},
        )
        assert dry_resp.status_code == 200
        assert dry_resp.json()["data"]["details"][0]["outcome"] == "ELIGIBLE"

        # Real ZSTD archive with prune_hot_files=True (PG ledger rows MUST remain untouched!)
        arch_resp = await client.post(
            "/api/v1/archives/run",
            headers=headers,
            json={"batch_id": clean_batch_id, "dry_run": False, "prune_hot_files": True},
        )
        assert arch_resp.status_code == 200, arch_resp.text
        arch_data = arch_resp.json()["data"]
        assert arch_data["archived"] == 1
        archive_id = arch_data["details"][0]["archive_id"]
        assert arch_data["details"][0]["hot_source_pruned"] is True

        # Verify PG standardized_transactions ledger rows for clean_batch_id are 100% preserved
        with SyncSessionLocal() as s:
            tx_cnt = s.scalar(
                select(func.count(StandardizedTransaction.id)).where(
                    StandardizedTransaction.batch_id == UUID(clean_batch_id)
                )
            )
            batch_row = s.scalar(select(ImportBatch).where(ImportBatch.id == UUID(clean_batch_id)))
            assert tx_cnt == 2
            # Hot working Parquet was pruned safely after VERIFIED
            assert batch_row is not None and not Path(batch_row.parquet_path).exists()

        # Idempotent second run skips already_archived
        idem_resp = await client.post(
            "/api/v1/archives/run",
            headers=headers,
            json={"batch_id": clean_batch_id},
        )
        assert idem_resp.status_code == 200
        assert idem_resp.json()["data"]["skipped"] == 1
        assert idem_resp.json()["data"]["details"][0]["reason"] == "already_archived"

        # List endpoint returns verified record & savings
        list_resp = await client.get("/api/v1/archives", headers=headers)
        assert list_resp.status_code == 200
        list_data = list_resp.json()["data"]
        assert list_data["verified_count"] == 1
        rec = list_data["items"][0]
        assert rec["status"] == "VERIFIED"
        assert rec["compression_codec"] == "zstd"
        assert rec["total_amount"] == "1000.0000"
        archive_uri = rec["archive_uri"]

        # DuckDB on-demand verify succeeds with 0.0000 diff
        ver_resp = await client.post(f"/api/v1/archives/{archive_id}/verify", headers=headers)
        assert ver_resp.status_code == 200
        vdata = ver_resp.json()["data"]
        assert vdata["verified"] is True
        assert vdata["sha256_match"] is True
        assert vdata["row_count_match"] is True
        assert vdata["amount_exact_zero"] is True
        assert vdata["diff_amount"] == "0.0000"

        # Ops health snapshot endpoint requires auth and returns live DB/pool/queue/archive metrics
        unauth_ops = await client.get("/api/v1/archives/ops-health")
        assert unauth_ops.status_code == 401

        ops_resp = await client.get("/api/v1/archives/ops-health", headers=headers)
        assert ops_resp.status_code == 200, ops_resp.text
        ops_data = ops_resp.json()["data"]
        assert ops_data["version"] == "1.2.1"
        assert ops_data["database"] == "ok"
        assert ops_data["metrics_external_isolated"] is True
        assert set(ops_data["celery_queues"].keys()) == {
            "q_ingest",
            "q_reconcile",
            "q_ai_analysis",
            "q_reverify",
        }
        assert ops_data["tenant_archive_summary"]["verified_count"] == 1
        assert ops_data["tenant_archive_summary"]["completed_batches_total"] == 3

        # Tamper detection: corrupt archived file -> verify MUST fail SHA-256 check
        Path(archive_uri).write_bytes(b"corrupted-parquet-bytes")
        tamper_resp = await client.post(f"/api/v1/archives/{archive_id}/verify", headers=headers)
        assert tamper_resp.status_code == 200
        tdata = tamper_resp.json()["data"]
        assert tdata["verified"] is False
        assert tdata["sha256_match"] is False
    finally:
        get_settings.cache_clear()


@pytest.mark.asyncio
async def test_prometheus_metrics_cardinality_and_access_control(client: AsyncClient, monkeypatch):
    # 1) Trigger normal route + 404 random UUID probe to test bounded route labels
    r_live = await client.get("/health/live")
    assert r_live.status_code == 200
    random_probe = "9f8e7d6c-1234-5678-9999-abcdef012345"
    r_404 = await client.get(f"/api/v1/unknown-scanner-path/{random_probe}")
    assert r_404.status_code == 404

    # Default dev/testing mode allows scrape
    m_resp = await client.get("/metrics")
    assert m_resp.status_code == 200
    assert "text/plain" in m_resp.headers["content-type"]
    body = m_resp.text
    assert "reconcilex_http_requests_total" in body
    assert 'route="/health/live"' in body
    assert 'route="__unmatched__"' in body
    assert random_probe not in body, "Raw unmatched URL leaked into Prometheus labels!"
    assert "reconcilex_dependency_up" in body

    # 2) Bearer token auth gate (constant-time comparison)
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "prom-secret-token-2026")
    get_settings.cache_clear()
    try:
        assert (await client.get("/metrics")).status_code == 401
        assert (
            await client.get("/metrics", headers={"Authorization": "Bearer wrong-token"})
        ).status_code == 403
        ok = await client.get("/metrics", headers={"Authorization": "Bearer prom-secret-token-2026"})
        assert ok.status_code == 200
        assert "reconcilex_http_requests_total" in ok.text
    finally:
        monkeypatch.delenv("METRICS_AUTH_TOKEN", raising=False)
        get_settings.cache_clear()

    # 3) Production mode without token rejects X-Forwarded-For proxied traffic
    monkeypatch.setenv("APP_ENV", "production")
    monkeypatch.setenv("METRICS_AUTH_TOKEN", "")
    get_settings.cache_clear()
    try:
        proxied = await client.get("/metrics", headers={"X-Forwarded-For": "203.0.113.42"})
        assert proxied.status_code == 403
    finally:
        monkeypatch.setenv("APP_ENV", "development")
        get_settings.cache_clear()

    # 4) METRICS_ENABLED=false returns 404
    monkeypatch.setenv("METRICS_ENABLED", "false")
    get_settings.cache_clear()
    try:
        disabled = await client.get("/metrics")
        assert disabled.status_code == 404
    finally:
        monkeypatch.setenv("METRICS_ENABLED", "true")
        get_settings.cache_clear()
