"""Tests for V1.1.1 production hardening, rule/template lifecycle PATCH APIs, and PG16 analytics overview."""

from __future__ import annotations

import inspect
from unittest.mock import MagicMock, patch

import httpx
import pytest
from httpx import AsyncClient

from app.ai.llm_gateway import OpenAICompatibleProvider, _extract_json_object, _safe_confidence_str, _safe_money_str
from app.core.security import acquire_distributed_lock
from app.tasks import recovery_tasks


def test_recovery_tasks_imports_uuid_for_async_batch_reverify():
    """Regression guard for NameError in execute_batch_reverify_task when batch > 50 items."""
    assert hasattr(recovery_tasks, "UUID")
    src = inspect.getsource(recovery_tasks.execute_batch_reverify_task)
    assert "UUID(tenant_id_str)" in src


def test_distributed_lock_mutual_exclusion_and_release():
    key = "test-hardening-lock-unit"
    with acquire_distributed_lock(key, ttl_seconds=30) as first:
        assert first is True
        with acquire_distributed_lock(key, ttl_seconds=30) as second:
            assert second is False
    # After exit, lock is released and can be acquired again
    with acquire_distributed_lock(key, ttl_seconds=30) as third:
        assert third is True


def test_llm_gateway_json_fence_stripping_safe_coercion_and_retry():
    fenced = 'Here is the analysis:\n```json\n{"root_cause_category":"FEE","confidence_score":"1.5"}\n```'
    parsed = _extract_json_object(fenced)
    assert parsed["root_cause_category"] == "FEE"
    assert _safe_confidence_str("1.5") == "1.0000"
    assert _safe_confidence_str("-0.2") == "0.0000"
    assert _safe_confidence_str("not-a-num") == "0.5000"
    assert _safe_money_str("bad-money") == "0.0000"
    assert _safe_money_str("12.345") == "12.3450"

    # Simulate transient 503 followed by 200 wrapped in markdown JSON fences
    resp_503 = MagicMock(spec=httpx.Response)
    resp_503.status_code = 503

    resp_200 = MagicMock(spec=httpx.Response)
    resp_200.status_code = 200
    resp_200.raise_for_status.return_value = None
    resp_200.json.return_value = {
        "choices": [
            {
                "message": {
                    "content": (
                        "```json\n"
                        '{"root_cause_category":"CHANNEL_FEE","root_cause_summary":"fee",'
                        '"confidence_score":"0.91","cited_record_ids":["r1"],'
                        '"proposed_action_type":"WRITE_OFF_FEE","proposed_adjustment_amount":"6.00",'
                        '"proposed_rationale":"fee match"}\n'
                        "```"
                    )
                }
            }
        ],
        "usage": {"prompt_tokens": 100, "completion_tokens": 40},
    }

    provider = OpenAICompatibleProvider(
        base_url="https://mock.llm.local/v1", api_key="sk-test", model="test-model", max_retries=2
    )
    with patch("app.ai.llm_gateway.httpx.post", side_effect=[resp_503, resp_200]) as mocked_post:
        with patch("app.ai.llm_gateway.time.sleep", return_value=None):
            out = provider.diagnose({"exception_type": "AMOUNT_DIFF"})
    assert mocked_post.call_count == 2
    assert out.root_cause_category == "CHANNEL_FEE"
    assert out.confidence_score == "0.9100"
    assert out.proposed_adjustment_amount == "6.0000"


@pytest.mark.asyncio
async def test_health_ready_rule_template_patch_and_analytics_overview(client: AsyncClient):
    # 1. Health readiness probe returns dependency details
    health = await client.get("/health/ready")
    assert health.status_code == 200
    hbody = health.json()
    assert hbody["status"] == "ready"
    assert hbody["database"] == "ok"
    assert "redis" in hbody

    # 2. Bootstrap Tenant A & Tenant B
    boot_a = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": "hardening_a",
            "tenant_name": "Hardening Corp A",
            "admin_email": "admin@hard-a.com",
            "admin_name": "Admin A",
            "admin_password": "Password123!",
        },
    )
    assert boot_a.status_code == 200
    hdr_a = {"Authorization": f"Bearer {boot_a.json()['data']['access_token']}"}

    boot_b = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": "hardening_b",
            "tenant_name": "Hardening Corp B",
            "admin_email": "admin@hard-b.com",
            "admin_name": "Admin B",
            "admin_password": "Password123!",
        },
    )
    assert boot_b.status_code == 200
    hdr_b = {"Authorization": f"Bearer {boot_b.json()['data']['access_token']}"}

    # 3. Create ORDER + PAYMENT datasources & mapping templates
    ds_ord = (
        await client.post(
            "/api/v1/data-sources",
            headers=hdr_a,
            json={"code": "ORD_H", "name": "Order H", "system_type": "ORDER", "timezone": "Asia/Shanghai", "default_currency": "CNY"},
        )
    ).json()["data"]
    ds_pay = (
        await client.post(
            "/api/v1/data-sources",
            headers=hdr_a,
            json={"code": "PAY_H", "name": "Pay H", "system_type": "PAYMENT", "timezone": "Asia/Shanghai", "default_currency": "CNY"},
        )
    ).json()["data"]

    tpl_ord = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=hdr_a,
            json={
                "data_source_id": ds_ord["id"],
                "name": "Ord Template",
                "file_format": "CSV",
                "header_row_index": 0,
                "column_mappings": {
                    "business_key": "order_no",
                    "gross_amount": "amount",
                    "biz_time": "paid_at",
                    "raw_status": "status",
                },
                "status_mappings": {"PAID": "PAID"},
            },
        )
    ).json()["data"]
    tpl_pay = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=hdr_a,
            json={
                "data_source_id": ds_pay["id"],
                "name": "Pay Template",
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

    # 4. PATCH mapping template (rename + deactivate + reactivate)
    patch_tpl = await client.patch(
        f"/api/v1/mapping-templates/{tpl_ord['id']}",
        headers=hdr_a,
        json={"name": "Ord Template Renamed", "is_active": False},
    )
    assert patch_tpl.status_code == 200
    assert patch_tpl.json()["data"]["name"] == "Ord Template Renamed"
    assert patch_tpl.json()["data"]["is_active"] is False

    # Hidden by default, visible with include_inactive=true
    active_tpls = (await client.get("/api/v1/mapping-templates", headers=hdr_a)).json()["data"]
    assert all(t["id"] != tpl_ord["id"] for t in active_tpls)
    all_tpls = (
        await client.get("/api/v1/mapping-templates?include_inactive=true", headers=hdr_a)
    ).json()["data"]
    assert any(t["id"] == tpl_ord["id"] for t in all_tpls)

    # Reactivate before import
    await client.patch(
        f"/api/v1/mapping-templates/{tpl_ord['id']}", headers=hdr_a, json={"is_active": True}
    )

    # 5. Create & PATCH reconciliation rule (version bumps on tolerance update)
    rule = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=hdr_a,
            json={
                "name": "Rule H",
                "recon_scope": "ORDER_PAYMENT",
                "left_source_id": ds_ord["id"],
                "right_source_id": ds_pay["id"],
                "amount_field": "net_amount",
                "amount_tolerance": "0.0000",
                "enable_1_to_n": True,
                "enable_n_to_1": True,
                "cross_period_days": 1,
                "carryover_window_days": 14,
            },
        )
    ).json()["data"]
    assert rule["version"] == 1

    patched_rule = await client.patch(
        f"/api/v1/reconciliation/rules/{rule['id']}",
        headers=hdr_a,
        json={"name": "Rule H v2", "amount_tolerance": "0.0100", "carryover_window_days": 30},
    )
    assert patched_rule.status_code == 200
    assert patched_rule.json()["data"]["version"] == 2
    assert patched_rule.json()["data"]["amount_tolerance"] == "0.0100"
    assert patched_rule.json()["data"]["carryover_window_days"] == 30

    # 6. Import two batches and run a reconciliation job (1 exact match + 1 amount diff)
    ord_csv = (
        "order_no,amount,paid_at,status\n"
        "H-ORD-1,100.00,2026-12-19 10:00:00,PAID\n"
        "H-ORD-2,200.00,2026-12-19 11:00:00,PAID\n"
    ).encode("utf-8")
    pay_csv = (
        "order_no,amount,fee,paid_at,status\n"
        "H-ORD-1,100.00,0.00,2026-12-19 10:00:05,SUCCESS\n"
        "H-ORD-2,200.00,6.00,2026-12-19 11:00:05,SUCCESS\n"
    ).encode("utf-8")

    b_ord = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**hdr_a, "Idempotency-Key": "hard-ord-1"},
            data={
                "data_source_id": ds_ord["id"],
                "mapping_template_id": tpl_ord["id"],
                "business_date_start": "2026-12-19",
                "business_date_end": "2026-12-19",
                "import_mode": "NORMAL",
            },
            files={"file": ("ord_h.csv", ord_csv, "text/csv")},
        )
    ).json()["data"]
    b_pay = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**hdr_a, "Idempotency-Key": "hard-pay-1"},
            data={
                "data_source_id": ds_pay["id"],
                "mapping_template_id": tpl_pay["id"],
                "business_date_start": "2026-12-19",
                "business_date_end": "2026-12-19",
                "import_mode": "NORMAL",
            },
            files={"file": ("pay_h.csv", pay_csv, "text/csv")},
        )
    ).json()["data"]

    job_resp = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**hdr_a, "Idempotency-Key": "hard-job-1"},
        json={
            "rule_id": rule["id"],
            "biz_date_start": "2026-12-19",
            "biz_date_end": "2026-12-19",
            "input_batch_ids": {"left": [b_ord["id"]], "right": [b_pay["id"]]},
        },
    )
    assert job_resp.status_code == 200

    # 7. Verify GET /api/v1/analytics/overview exact Decimal aggregation & Tenant B isolation
    ov_a_resp = await client.get("/api/v1/analytics/overview?days=30", headers=hdr_a)
    assert ov_a_resp.status_code == 200
    ov_a = ov_a_resp.json()["data"]
    assert ov_a["engine"] == "postgresql"
    assert ov_a["total_jobs"] == 1
    assert ov_a["total_batches"] == 2
    assert ov_a["completed_batches"] == 2
    assert ov_a["active_sources_by_type"]["ORDER"] == 1
    assert ov_a["active_sources_by_type"]["PAYMENT"] == 1
    assert ov_a["total_matched_amount"] == "100.0000"
    assert ov_a["total_net_diff_amount"] == "6.0000"
    assert ov_a["open_exceptions_count"] == 1
    assert ov_a["overall_match_rate_pct"] == "50.00"
    assert len(ov_a["daily_trend"]) == 1
    assert ov_a["daily_trend"][0]["biz_date"] == "2026-12-19"
    assert len(ov_a["exception_breakdown"]) == 1
    assert ov_a["exception_breakdown"][0]["exception_type"] == "AMOUNT_DIFF"
    assert ov_a["exception_breakdown"][0]["abs_diff_amount"] == "6.0000"
    assert len(ov_a["carryover_aging"]) == 3

    # Tenant B must see strictly zero metrics
    ov_b = (await client.get("/api/v1/analytics/overview?days=30", headers=hdr_b)).json()["data"]
    assert ov_b["total_jobs"] == 0
    assert ov_b["total_batches"] == 0
    assert ov_b["total_matched_amount"] == "0.0000"
    assert ov_b["total_exceptions_count"] == 0

    # Audit logs recorded both RECON_RULE_UPDATED & MAPPING_TEMPLATE_UPDATED
    audits = (
        await client.get("/api/v1/audit-logs?action=RECON_RULE_UPDATED", headers=hdr_a)
    ).json()["data"]["items"]
    assert len(audits) == 1
    assert audits[0]["after_state"]["version"] == 2
