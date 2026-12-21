"""Regression tests for verified security vulnerabilities and correctness bugs."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch
from uuid import uuid4

import pytest
from sqlalchemy import select

from app.ai.tools import query_related_transactions_by_key
from app.core.audit import _normalize_client_ip
from app.engines.reconciler.engine import (
    ReconRuleConfig,
    ReconTxRecord,
    run_reconciliation,
    validate_match_key_config,
)
from app.engines.standardizer.pipeline import standardize_file
from app.models.governance import TaskCheckpoint
from app.models.ingestion import DataSource, FieldMappingTemplate, ImportBatch
from app.models.reconciliation import ReconciliationJob, ReconciliationRule
from app.models.tenant import Tenant, User
from app.db.session import SyncSessionLocal
from app.tasks.recovery_tasks import recover_stalled_tasks


def _tx(
    key: str,
    amt: str,
    *,
    parent: str | None = None,
    ext: str | None = None,
    status: str = "PAID",
    sys_t: str = "ORDER",
    dup_flag: str = "NONE",
) -> ReconTxRecord:
    return ReconTxRecord(
        id=uuid4(),
        business_key=key,
        parent_business_key=parent,
        external_ref_key=ext,
        trans_type="SALE",
        amount=Decimal(amt),
        standard_status=status,
        biz_time=datetime(2026, 12, 15, 10, 0, tzinfo=timezone.utc),
        biz_date=date(2026, 12, 15),
        counterparty_id="SHOP_A",
        duplicate_flag=dup_flag,
        system_type=sys_t,
    )


def test_duckdb_sqli_blocked_by_match_key_allowlist():
    with pytest.raises(ValueError, match="Invalid join column"):
        validate_match_key_config({"s1_left_key": "amount::VARCHAR"})

    with pytest.raises(ValueError, match="Unsupported match_key_config keys"):
        validate_match_key_config({"unknown_key": "business_key"})

    malicious_rule = ReconRuleConfig(
        recon_scope="ORDER_PAYMENT",
        match_key_config={"s1_left_key": "business_key, ''), '') FROM u_left_s1; --"},
    )
    with pytest.raises(ValueError, match="Invalid join column"):
        run_reconciliation([_tx("O1", "10.0000")], [_tx("P1", "10.0000", parent="O1")], malicious_rule)


def test_three_way_preserves_ghost_erp_amount_diff_and_cancelled_shipped():
    rule = ReconRuleConfig(recon_scope="THREE_WAY")

    # 1. Ghost ERP shipment (NO Order, NO Payment) -> MISSING_LEFT preserved under third tx_ids
    res_ghost = run_reconciliation(
        [_tx("O1", "100.0000")],
        [_tx("P1", "100.0000", parent="O1", sys_t="PAYMENT")],
        rule,
        third_records=[
            _tx("ERP-1", "100.0000", parent="O1", status="SHIPPED", sys_t="ERP"),
            _tx("ERP-GHOST", "999.0000", parent=None, status="SHIPPED", sys_t="ERP"),
        ],
    )
    ghost_excs = [e for e in res_ghost.exceptions if e.primary_business_key == "ERP-GHOST"]
    assert len(ghost_excs) == 1
    assert ghost_excs[0].exception_type == "MISSING_LEFT"
    assert ghost_excs[0].diff_amount == Decimal("-999.0000")
    assert len(ghost_excs[0].related_tx_ids["third"]) == 1
    assert ghost_excs[0].related_tx_ids["right"] == []
    assert res_ghost.net_diff_amount == Decimal("-999.0000")

    # 2. Order(100)==Pay(100) vs ERP(80) -> Order<->ERP AMOUNT_DIFF preserved (match_id=None)
    res_amt = run_reconciliation(
        [_tx("O2", "100.0000")],
        [_tx("P2", "100.0000", parent="O2", sys_t="PAYMENT")],
        rule,
        third_records=[_tx("ERP-2", "80.0000", parent="O2", status="SHIPPED", sys_t="ERP")],
    )
    oe_amt_excs = [e for e in res_amt.exceptions if e.primary_business_key == "O2" and e.exception_type == "AMOUNT_DIFF"]
    assert len(oe_amt_excs) == 1
    assert oe_amt_excs[0].match_id is None
    assert oe_amt_excs[0].diff_amount == Decimal("20.0000")
    assert oe_amt_excs[0].diff_detail.get("scope") == "ORDER_ERP"
    assert res_amt.net_diff_amount == Decimal("20.0000")

    # 3. Cancelled Order + Paid Payment + Shipped ERP -> S6 flags critical cancellation fulfillment
    res_cancel = run_reconciliation(
        [_tx("O3", "320.0000", status="CANCELLED")],
        [_tx("P3", "320.0000", parent="O3", status="PAID", sys_t="PAYMENT")],
        rule,
        third_records=[_tx("ERP-3", "320.0000", parent="O3", status="SHIPPED", sys_t="ERP")],
    )
    s6_excs = [e for e in res_cancel.exceptions if e.exception_type == "THREE_WAY_MISMATCH"]
    assert len(s6_excs) == 1
    assert s6_excs[0].diff_detail["risk_pattern"] == "ORDER_CANCELLED_OR_REFUNDED_BUT_ERP_SHIPPED"
    assert s6_excs[0].severity == "CRITICAL"


def test_pg_readonly_tool_uses_isolated_session_without_poisoning_caller():
    caller_sess = MagicMock()
    mock_bind = MagicMock()
    mock_bind.dialect.name = "postgresql"
    caller_sess.get_bind.return_value = mock_bind

    ro_sess = MagicMock()
    ro_sess.info = {}
    ro_sess.get_bind.return_value = mock_bind
    ro_sess.__enter__.return_value = ro_sess
    ro_sess.execute.return_value.scalars.return_value.all.return_value = []

    with patch("app.ai.tools.Session", return_value=ro_sess) as mock_session_cls:
        out = query_related_transactions_by_key(caller_sess, tenant_id=uuid4(), key="ORD-1")
        assert out == []
        mock_session_cls.assert_called_once_with(bind=mock_bind, future=True)
        executed_sql = [str(call.args[0]) for call in ro_sess.execute.call_args_list]
        assert any("transaction_read_only = on" in sql for sql in executed_sql)
        ro_sess.rollback.assert_called_once()
        # Caller write session must NEVER receive SET LOCAL transaction_read_only = on
        caller_sess.execute.assert_not_called()


def test_normalize_client_ip_guards_pg_inet():
    assert _normalize_client_ip("192.168.1.10") == "192.168.1.10"
    assert _normalize_client_ip("2001:db8::1") == "2001:db8::1"
    assert _normalize_client_ip("testclient") is None
    assert _normalize_client_ip("  ") is None
    assert _normalize_client_ip(None) is None


def test_standardize_file_enforces_max_import_rows_before_oom():
    csv_bytes = (
        "k,a,s,ts\n"
        + "".join(f"K-{i},10.00,OK,2026-12-15 10:00:00\n" for i in range(1, 6))
    ).encode("utf-8")
    with pytest.raises(ValueError, match="exceeds limit 3"):
        standardize_file(
            csv_bytes,
            data_source_id=uuid4(),
            system_type="PAYMENT",
            source_timezone="Asia/Shanghai",
            default_currency="CNY",
            file_format="CSV",
            header_row_index=0,
            column_mappings={"business_key": "k", "gross_amount": "a", "raw_status": "s", "biz_time": "ts"},
            status_mappings={"OK": "PAID"},
            max_import_rows=3,
        )


def test_recover_stalled_tasks_resets_running_job_and_parsing_batch():
    tid = uuid4()
    uid = uuid4()
    ds_id = uuid4()
    tpl_id = uuid4()
    rule_id = uuid4()
    job_id = uuid4()
    batch_id = uuid4()
    stale_ts = datetime.now(timezone.utc) - timedelta(minutes=10)

    with SyncSessionLocal() as s:
        s.add(Tenant(id=tid, tenant_code=f"rec_{uuid4().hex[:6]}", name="Recovery Corp", status="ACTIVE"))
        s.add(
            User(
                id=uid,
                tenant_id=tid,
                email=f"u_{uuid4().hex[:6]}@rec.com",
                full_name="Rec User",
                password_hash="x",
                is_active=True,
            )
        )
        s.add(DataSource(id=ds_id, tenant_id=tid, code="DS", name="DS", system_type="ORDER"))
        s.add(
            FieldMappingTemplate(
                id=tpl_id,
                tenant_id=tid,
                data_source_id=ds_id,
                name="tpl",
                version=1,
                file_format="CSV",
                header_row_index=0,
                column_mappings={"business_key": "k", "gross_amount": "a", "raw_status": "s", "biz_time": "t"},
                status_mappings={"OK": "PAID"},
                sign_rules={},
            )
        )
        s.add(
            ReconciliationRule(
                id=rule_id,
                tenant_id=tid,
                name="rule",
                recon_scope="ORDER_PAYMENT",
                left_source_id=ds_id,
                right_source_id=ds_id,
                match_key_config={},
                status_compatibility_matrix={},
            )
        )
        s.add(
            ReconciliationJob(
                id=job_id,
                tenant_id=tid,
                rule_id=rule_id,
                rule_snapshot={},
                input_batch_ids={"left": [], "right": []},
                biz_date_start=date(2026, 12, 15),
                biz_date_end=date(2026, 12, 15),
                idempotency_key=str(uuid4()),
                status="RUNNING",
                current_stage="STAGING",
                created_by=uid,
            )
        )
        s.add(
            ImportBatch(
                id=batch_id,
                tenant_id=tid,
                data_source_id=ds_id,
                mapping_template_id=tpl_id,
                mapping_snapshot={},
                business_date_start=date(2026, 12, 15),
                business_date_end=date(2026, 12, 15),
                file_name="stuck.csv",
                file_storage_path="stuck.csv",
                file_sha256="b" * 64,
                idempotency_key=str(uuid4()),
                status="PARSING",
                created_by=uid,
            )
        )
        s.add(
            TaskCheckpoint(
                tenant_id=tid,
                task_type="RECONCILE",
                business_id=job_id,
                celery_task_id="t-recon",
                stage="STAGING",
                stage_status="RUNNING",
                last_heartbeat_at=stale_ts,
            )
        )
        s.add(
            TaskCheckpoint(
                tenant_id=tid,
                task_type="IMPORT",
                business_id=batch_id,
                celery_task_id="t-imp",
                stage="STANDARDIZING",
                stage_status="RUNNING",
                last_heartbeat_at=stale_ts,
            )
        )
        s.commit()

    with (
        patch("app.tasks.recovery_tasks.execute_reconciliation_job_task.delay") as mock_recon_delay,
        patch("app.tasks.recovery_tasks.process_import_batch_task.delay") as mock_imp_delay,
    ):
        res = recover_stalled_tasks(stale_seconds=60, max_retries=3)
        assert res["recovered_tasks"] >= 2
        mock_recon_delay.assert_any_call(str(tid), str(job_id))
        mock_imp_delay.assert_any_call(str(tid), str(batch_id))

    with SyncSessionLocal() as s:
        job = s.scalar(select(ReconciliationJob).where(ReconciliationJob.id == job_id))
        batch = s.scalar(select(ImportBatch).where(ImportBatch.id == batch_id))
        assert job.status == "FAILED"
        assert batch.status == "UPLOADED"


@pytest.mark.asyncio
async def test_api_security_regression_sqli_idempotency_csv_and_resolutions(client):
    t_code = f"sec_{uuid4().hex[:6]}"
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": t_code,
            "tenant_name": "Sec Corp",
            "admin_email": "admin@sec.com",
            "admin_name": "Admin",
            "admin_password": "Password123!",
        },
    )
    h = {"Authorization": f"Bearer {boot.json()['data']['access_token']}"}

    # Invalid timezone rejected cleanly with 422
    bad_tz = await client.post(
        "/api/v1/data-sources",
        headers=h,
        json={"code": "BADTZ", "name": "Bad TZ", "system_type": "ORDER", "timezone": "Mars/Phobos"},
    )
    assert bad_tz.status_code == 422

    oms_id = (
        await client.post(
            "/api/v1/data-sources",
            headers=h,
            json={"code": "OMS", "name": "OMS", "system_type": "ORDER"},
        )
    ).json()["data"]["id"]
    pay_id = (
        await client.post(
            "/api/v1/data-sources",
            headers=h,
            json={"code": "PAY", "name": "PAY", "system_type": "PAYMENT"},
        )
    ).json()["data"]["id"]

    # SQL injection payload in rule match_key_config rejected with 422
    sqli_rule = await client.post(
        "/api/v1/reconciliation/rules",
        headers=h,
        json={
            "name": "SQLi Rule",
            "recon_scope": "ORDER_PAYMENT",
            "left_source_id": oms_id,
            "right_source_id": pay_id,
            "match_key_config": {"s1_left_key": "business_key, ''), '') --"},
        },
    )
    assert sqli_rule.status_code == 422

    rule_id = (
        await client.post(
            "/api/v1/reconciliation/rules",
            headers=h,
            json={"name": "Clean Rule", "recon_scope": "ORDER_PAYMENT", "left_source_id": oms_id, "right_source_id": pay_id},
        )
    ).json()["data"]["id"]

    oms_tpl = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=h,
            json={
                "data_source_id": oms_id,
                "name": "oms_tpl",
                "file_format": "CSV",
                "column_mappings": {"business_key": "k", "gross_amount": "a", "raw_status": "s", "biz_time": "t"},
                "status_mappings": {"PAID": "PAID"},
            },
        )
    ).json()["data"]["id"]
    pay_tpl = (
        await client.post(
            "/api/v1/mapping-templates",
            headers=h,
            json={
                "data_source_id": pay_id,
                "name": "pay_tpl",
                "file_format": "CSV",
                "column_mappings": {
                    "business_key": "k",
                    "parent_business_key": "p",
                    "gross_amount": "a",
                    "raw_status": "s",
                    "biz_time": "t",
                },
                "status_mappings": {"OK": "PAID"},
            },
        )
    ).json()["data"]["id"]

    # Date range validation on import
    bad_dates = await client.post(
        "/api/v1/imports/upload",
        headers={**h, "Idempotency-Key": str(uuid4())},
        data={
            "data_source_id": oms_id,
            "mapping_template_id": oms_tpl,
            "business_date_start": "2026-12-16",
            "business_date_end": "2026-12-15",
        },
        files={"file": ("o.csv", b"k,a,s,t\nORD-1,10,PAID,2026-12-15 10:00:00\n", "text/csv")},
    )
    assert bad_dates.status_code == 422

    # Import CSV containing CSV formula injection key
    b_l = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**h, "Idempotency-Key": str(uuid4())},
            data={
                "data_source_id": oms_id,
                "mapping_template_id": oms_tpl,
                "business_date_start": "2026-12-15",
                "business_date_end": "2026-12-15",
            },
            files={
                "file": (
                    "o.csv",
                    b"k,a,s,t\n=CMD|' /C calc'!A0,100.00,PAID,2026-12-15 10:00:00\nORD-SAFE,200.00,PAID,2026-12-15 10:00:00\n",
                    "text/csv",
                )
            },
        )
    ).json()["data"]["id"]
    b_r = (
        await client.post(
            "/api/v1/imports/upload",
            headers={**h, "Idempotency-Key": str(uuid4())},
            data={
                "data_source_id": pay_id,
                "mapping_template_id": pay_tpl,
                "business_date_start": "2026-12-15",
                "business_date_end": "2026-12-15",
            },
            files={
                "file": (
                    "p.csv",
                    b"k,p,a,s,t\nP1,=CMD|' /C calc'!A0,90.00,OK,2026-12-15 10:00:01\nP2,ORD-SAFE,180.00,OK,2026-12-15 10:00:01\n",
                    "text/csv",
                )
            },
        )
    ).json()["data"]["id"]

    # Swapped batch data_source_id rejected with 422
    wrong_src = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**h, "Idempotency-Key": str(uuid4())},
        json={
            "rule_id": rule_id,
            "biz_date_start": "2026-12-15",
            "biz_date_end": "2026-12-15",
            "input_batch_ids": {"left": [b_r], "right": [b_l]},
        },
    )
    assert wrong_src.status_code == 422

    # Run legitimate job & test Idempotency-Key payload conflict
    job_idem = str(uuid4())
    j_res = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**h, "Idempotency-Key": job_idem},
        json={
            "rule_id": rule_id,
            "biz_date_start": "2026-12-15",
            "biz_date_end": "2026-12-15",
            "input_batch_ids": {"left": [b_l], "right": [b_r]},
        },
    )
    assert j_res.status_code == 200
    job_id = j_res.json()["data"]["id"]

    mismatch_res = await client.post(
        "/api/v1/reconciliation/jobs",
        headers={**h, "Idempotency-Key": job_idem},
        json={
            "rule_id": rule_id,
            "biz_date_start": "2026-12-15",
            "biz_date_end": "2026-12-16",
            "input_batch_ids": {"left": [b_l], "right": [b_r]},
        },
    )
    assert mismatch_res.status_code == 409
    assert mismatch_res.json()["code"] == "IDEMPOTENCY_CONFLICT_409"

    # Exported CSV must neutralize Excel formula injection!
    csv_resp = await client.get(f"/api/v1/reconciliation/jobs/{job_id}/report?format=csv", headers=h)
    assert csv_resp.status_code == 200
    assert "'=CMD|' /C calc'!A0" in csv_resp.text
    assert ",=CMD|" not in csv_resp.text

    # Add operator user to propose resolutions
    assert (
        await client.post(
            "/api/v1/auth/users",
            headers=h,
            json={"email": "op@sec.com", "full_name": "Op", "password": "Password123!", "role_codes": ["RECON_OPERATOR"]},
        )
    ).status_code == 200
    op_tok = (
        await client.post(
            "/api/v1/auth/login",
            json={"tenant_code": t_code, "email": "op@sec.com", "password": "Password123!"},
        )
    ).json()["data"]["access_token"]
    op_h = {"Authorization": f"Bearer {op_tok}"}

    excs = (await client.get(f"/api/v1/exceptions?job_id={job_id}", headers=op_h)).json()["data"]["items"]
    e0, e1 = excs[0], excs[1]

    # Trigger AI on e0, try binding e0's ai_analysis_id onto e1 -> MUST be rejected (404)
    ai_e0 = (await client.post(f"/api/v1/exceptions/{e0['id']}/ai-analyze", headers=op_h)).json()["data"]
    cross_ai = await client.post(
        f"/api/v1/exceptions/{e1['id']}/resolutions",
        headers=op_h,
        json={
            "action_type": "MANUAL_ADJUSTMENT",
            "adjustment_amount": e1["diff_amount"],
            "reason": "Cross-exception link attempt",
            "ai_analysis_id": ai_e0["id"],
        },
    )
    assert cross_ai.status_code == 404

    # Propose resolution on e0, then second concurrent proposal MUST return 409 Conflict!
    p1 = await client.post(
        f"/api/v1/exceptions/{e0['id']}/resolutions",
        headers=op_h,
        json={
            "action_type": "MANUAL_ADJUSTMENT",
            "adjustment_amount": e0["diff_amount"],
            "reason": "Valid resolution",
            "ai_analysis_id": ai_e0["id"],
        },
    )
    assert p1.status_code == 200

    p2 = await client.post(
        f"/api/v1/exceptions/{e0['id']}/resolutions",
        headers=op_h,
        json={
            "action_type": "MANUAL_ADJUSTMENT",
            "adjustment_amount": e0["diff_amount"],
            "reason": "Duplicate resolution attempt",
        },
    )
    assert p2.status_code == 409


def test_audit_log_response_coerces_asyncpg_inet_addresses() -> None:
    """PostgreSQL asyncpg decodes INET into ipaddress objects; schema must serialize cleanly."""
    from ipaddress import IPv4Address, IPv6Address, IPv4Interface
    from types import SimpleNamespace
    from app.schemas.import_batch import AuditLogResponse

    now = datetime.now(timezone.utc)
    base = {
        "id": uuid4(),
        "tenant_id": uuid4(),
        "actor_type": "USER",
        "actor_id": "tester",
        "action": "LOGIN_SUCCESS",
        "resource_type": "auth",
        "resource_id": None,
        "before_state": None,
        "after_state": None,
        "trace_id": "trace-1",
        "created_at": now,
    }

    r4 = AuditLogResponse.model_validate(SimpleNamespace(**base, client_ip=IPv4Address("172.29.0.11")))
    assert r4.client_ip == "172.29.0.11"

    r6 = AuditLogResponse.model_validate(SimpleNamespace(**base, client_ip=IPv6Address("2001:db8::1")))
    assert r6.client_ip == "2001:db8::1"

    ri = AuditLogResponse.model_validate(SimpleNamespace(**base, client_ip=IPv4Interface("10.0.0.5/24")))
    assert ri.client_ip == "10.0.0.5/24"

    rn = AuditLogResponse.model_validate(SimpleNamespace(**base, client_ip=None))
    assert rn.client_ip is None
