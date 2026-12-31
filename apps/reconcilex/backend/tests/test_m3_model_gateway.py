"""Dedicated tests for ReconcileX unified EAOP M3 Model Gateway integration.

Covers:
1. Successful M3 `/api/v1/ai/chat/completions` attribution without per-app LLM_API_KEY:
   - PII redaction (`mask_pii_dict` + `assert_no_sensitive_egress`, fail-closed)
   - `httpx.Client(trust_env=False, follow_redirects=False)` & SSRF allowlist
   - Bearer token + `X-Trace-Id` + `X-EAOP-App-Id: reconcilex` passthrough
   - Zero uncommitted DB transaction during outbound M3 HTTP call
   - Zero Bearer token leakage to DB (`ai_analysis_runs`, `audit_logs`), logs, or Celery args
2. Graceful degradation to `MockDeterministicProvider` on M3 503 / unreachable / missing token / missing URL
   with clear fallback source annotation in output and redacted logs.
3. Full backward compatibility with `mock` and `openai_compatible` providers.
"""

from __future__ import annotations

from datetime import date, datetime, timezone
from decimal import Decimal
import json
import logging
from unittest.mock import patch
from uuid import uuid4

import httpx
import pytest
from sqlalchemy import select

from app.ai.graph import run_cluster_attribution, run_exception_attribution
from app.ai.llm_gateway import (
    EAOPModelGatewayProvider,
    MockDeterministicProvider,
    OpenAICompatibleProvider,
    get_llm_provider,
    set_eaop_gateway_transport_for_tests,
)
from app.core.config import get_settings
from app.core.exceptions import ReconcileXError
from app.db.session import SyncSessionLocal
from app.models.batch_ops import ExceptionCluster, ExceptionClusterMember
from app.models.exception import AiAnalysisRun, ReconciliationException
from app.models.governance import AuditLog
from app.models.ingestion import DataSource, ImportBatch, StandardizedTransaction
from app.models.reconciliation import ReconciliationJob, ReconciliationRule
from app.models.tenant import Tenant, User
from app.services import exception_service


def _sample_context(*, include_pii: bool = True) -> dict:
    evidence = [
        {
            "source_table": "standardized_transactions",
            "record_id": "tx-m3-001",
            "system_type": "PAYMENT",
            "summary": "PAYMENT ORD-M3-001 SUCCESS gross=100.0000 fee=3.5000",
            "key_fields": {
                "business_key": "ORD-M3-001",
                "parent_business_key": "",
                "gross_amount": "100.0000",
                "fee_amount": "3.5000",
                "net_amount": "96.5000",
                "standard_status": "SUCCESS",
                "biz_date": "2026-12-20",
            },
        }
    ]
    if include_pii:
        evidence[0]["buyer_name"] = "王小明"
        evidence[0]["phone"] = "13812345678"
        evidence[0]["身份证"] = "110101199001011234"
        evidence[0]["email"] = "buyer@corp.example"
        evidence[0]["note"] = "Contact 13900001111 key sk-live-secret1234567890"
    return {
        "exception_type": "AMOUNT_DIFF",
        "severity": "MEDIUM",
        "primary_business_key": "ORD-M3-001",
        "expected_amount": "100.0000",
        "actual_amount": "96.5000",
        "diff_amount": "3.5000",
        "diff_detail": {},
        "evidence_items": evidence,
        "historical_cases": [],
        "rule_metadata": {},
    }


def _m3_success_json() -> dict:
    return {
        "id": "chatcmpl-m3-001",
        "model": "gpt-4o-mini",
        "choices": [
            {
                "index": 0,
                "message": {
                    "role": "assistant",
                    "content": json.dumps(
                        {
                            "root_cause_category": "CHANNEL_FEE_NOT_DEDUCTED_IN_OMS",
                            "root_cause_summary": "M3归因确认差额 3.5000 元系支付渠道手续费未扣减所致。",
                            "confidence_score": "0.9500",
                            "cited_record_ids": ["tx-m3-001"],
                            "proposed_action_type": "WRITE_OFF_FEE",
                            "proposed_adjustment_amount": "3.5000",
                            "proposed_rationale": "经集团 M3 网关归因核实为标准支付通道手续费，建议核销。",
                        },
                        ensure_ascii=False,
                    ),
                },
            }
        ],
        "usage": {"prompt_tokens": 120, "completion_tokens": 45},
    }


def test_m3_gateway_success_pii_redaction_headers_and_httpx_safety(monkeypatch):
    """① Normal M3 gateway call: PII masked, Bearer + X-Trace-Id + X-EAOP-App-Id forwarded, safe httpx flags."""
    secret_bearer = "eyJhbGciOiJSUzI1NiIsImtpZCI6Im0zLWsxIn0.eyJzdWIiOiJ1c2VyLTEifQ.sig_secret_token_987654"
    captured: dict = {}

    def _handler(request: httpx.Request) -> httpx.Response:
        captured["url"] = str(request.url)
        captured["headers"] = dict(request.headers)
        captured["body"] = json.loads(request.content.decode("utf-8"))
        return httpx.Response(200, json=_m3_success_json())

    real_httpx_client = httpx.Client
    captured_client_kwargs: dict = {}

    def _spy_client(**kwargs):
        captured_client_kwargs.update(kwargs)
        return real_httpx_client(**kwargs)

    monkeypatch.setattr("app.ai.llm_gateway.httpx.Client", _spy_client)

    provider = EAOPModelGatewayProvider(
        gateway_url="http://eaop-modelgate-proxy:8112",
        model="gpt-4o-mini",
        bearer_token=secret_bearer,
        trace_id="trace-m3-1001",
        allowed_hosts=("eaop-modelgate-proxy", "eaop-model-gateway", "eaop-ai-api"),
        resolve_dns=True,
        transport=httpx.MockTransport(_handler),
    )

    out = provider.diagnose(_sample_context(include_pii=True))

    assert out.provider_source == "eaop_gateway"
    assert out.fallback_reason is None
    assert out.model_name == "gpt-4o-mini"
    assert out.root_cause_category == "CHANNEL_FEE_NOT_DEDUCTED_IN_OMS"
    assert out.proposed_action_type == "WRITE_OFF_FEE"
    assert out.proposed_adjustment_amount == "3.5000"
    assert out.cited_record_ids == ["tx-m3-001"]
    assert out.token_usage == {"prompt_tokens": 120, "completion_tokens": 45}

    # Contract & identity passthrough headers
    assert captured["url"] == "http://eaop-modelgate-proxy:8112/api/v1/ai/chat/completions"
    assert captured["headers"]["authorization"] == f"Bearer {secret_bearer}"
    assert captured["headers"]["x-trace-id"] == "trace-m3-1001"
    assert captured["headers"]["x-eaop-app-id"] == "reconcilex"

    # W3 httpx safety flags
    assert captured_client_kwargs["trust_env"] is False
    assert captured_client_kwargs["follow_redirects"] is False

    # W3 PII zero-leakage verification
    outbound_raw = json.dumps(captured["body"], ensure_ascii=False)
    for forbidden in ("王小明", "13812345678", "13900001111", "110101199001011234", "buyer@corp.example", "sk-live-secret1234567890"):
        assert forbidden not in outbound_raw
    assert "<UNTRUSTED_EVIDENCE_JSON>" in outbound_raw
    assert "tx-m3-001" in outbound_raw


def test_m3_gateway_w3_fail_closed_ssrf_and_pii_redaction_block_egress():
    """W3 security redlines: SSRF violation and PII redaction failure MUST fail closed with 0 outbound calls."""
    called = False

    def _never_called(request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200, json=_m3_success_json())

    # 1. SSRF blocked (metadata IP / non-allowlisted internal host)
    for blocked_url in ("http://169.254.169.254/latest/meta-data", "http://10.0.0.8:8095", "http://evil.internal:8095"):
        provider = EAOPModelGatewayProvider(
            gateway_url=blocked_url,
            bearer_token="eyJ.abc.def",
            allowed_hosts=("eaop-modelgate-proxy", "eaop-model-gateway"),
            resolve_dns=False,
            transport=httpx.MockTransport(_never_called),
        )
        with pytest.raises(ReconcileXError) as exc:
            provider.diagnose(_sample_context())
        assert exc.value.code == "AI_GATEWAY_SSRF_BLOCKED_422"
        assert exc.value.status_code == 422
    assert called is False

    # 2. PII redaction crash -> fail-closed 500, zero outbound HTTP call
    provider_ok = EAOPModelGatewayProvider(
        gateway_url="http://eaop-model-gateway:8095",
        bearer_token="eyJ.abc.def",
        allowed_hosts=("eaop-model-gateway",),
        resolve_dns=True,
        transport=httpx.MockTransport(_never_called),
    )
    with patch("app.ai.llm_gateway.mask_pii_dict", side_effect=RuntimeError("redactor crashed")):
        with pytest.raises(ReconcileXError) as exc:
            provider_ok.diagnose(_sample_context())
        assert exc.value.code == "AI_PII_REDACTION_FAILED_500"
        assert exc.value.status_code == 500
    assert called is False


def test_m3_gateway_graceful_degradation_on_503_unreachable_and_missing_token():
    """② M3 503 / no-key / unreachable / missing token -> seamless MockDeterministicProvider fallback & zero token leak in logs."""
    secret_bearer = "eyJhbGciOiJSUzI1NiIsImtpZCI6Im0zLWsxIn0.eyJzdWIiOiJ1c2VyLTIifQ.super_secret_jwt_payload_xyz"
    ctx = _sample_context(include_pii=False)

    # Capture logs directly from app.ai.llm_gateway (immune to Alembic fileConfig disable_existing_loggers)
    gw_logger = logging.getLogger("app.ai.llm_gateway")
    orig_disabled = gw_logger.disabled
    orig_level = gw_logger.level
    captured_logs: list[str] = []

    class _ListHandler(logging.Handler):
        def emit(self, record: logging.LogRecord) -> None:
            captured_logs.append(self.format(record))

    handler = _ListHandler(level=logging.WARNING)
    gw_logger.disabled = False
    gw_logger.setLevel(logging.WARNING)
    gw_logger.addHandler(handler)

    try:
        # Case A: M3 returns 503 (e.g. no real model key configured yet or upstream down)
        captured_logs.clear()
        provider_503 = EAOPModelGatewayProvider(
            gateway_url="http://eaop-modelgate-proxy:8112",
            bearer_token=secret_bearer,
            trace_id="trace-503",
            allowed_hosts=("eaop-modelgate-proxy",),
            max_retries=0,
            transport=httpx.MockTransport(
                lambda req: httpx.Response(503, json={"detail": f"No provider key configured (echo {secret_bearer})"})
            ),
        )
        out_503 = provider_503.diagnose(ctx)

        assert out_503.provider_source == "eaop_gateway_fallback_mock"
        assert out_503.fallback_reason == "gateway_503_unavailable"
        assert "fallback" in out_503.model_name
        assert "[M3降级:gateway_503_unavailable]" in out_503.root_cause_summary
        assert out_503.root_cause_category == "CHANNEL_FEE_NOT_DEDUCTED_IN_OMS"
        # Bearer token MUST NEVER appear in logs!
        logs_503 = "\n".join(captured_logs)
        assert secret_bearer not in logs_503
        assert "gateway_503_unavailable" in logs_503

        # Case B: M3 offline / network transport error
        def _raise_connect(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError(f"Connection refused while using {secret_bearer}")

        captured_logs.clear()
        provider_offline = EAOPModelGatewayProvider(
            gateway_url="http://eaop-model-gateway:8095",
            bearer_token=secret_bearer,
            trace_id="trace-offline",
            allowed_hosts=("eaop-model-gateway",),
            max_retries=0,
            transport=httpx.MockTransport(_raise_connect),
        )
        out_off = provider_offline.diagnose(ctx)

        assert out_off.provider_source == "eaop_gateway_fallback_mock"
        assert out_off.fallback_reason == "gateway_unreachable"
        logs_off = "\n".join(captured_logs)
        assert secret_bearer not in logs_off
        assert "gateway_unreachable" in logs_off

        # Case C: Missing upstream Bearer token (e.g. stateless Celery background worker) -> 0 HTTP calls, seamless fallback
        http_called = False

        def _should_not_call(request: httpx.Request) -> httpx.Response:
            nonlocal http_called
            http_called = True
            return httpx.Response(200, json=_m3_success_json())

        provider_no_tok = EAOPModelGatewayProvider(
            gateway_url="http://eaop-modelgate-proxy:8112",
            bearer_token=None,
            trace_id="trace-celery-bg",
            allowed_hosts=("eaop-modelgate-proxy",),
            transport=httpx.MockTransport(_should_not_call),
        )
        out_bg = provider_no_tok.diagnose(ctx)
        assert http_called is False
        assert out_bg.provider_source == "eaop_gateway_fallback_mock"
        assert out_bg.fallback_reason == "missing_bearer_token"

        # Case D: Missing MODEL_GATEWAY_URL -> seamless fallback
        provider_no_url = EAOPModelGatewayProvider(gateway_url="", bearer_token=secret_bearer)
        out_no_url = provider_no_url.diagnose(ctx)
        assert out_no_url.provider_source == "eaop_gateway_fallback_mock"
        assert out_no_url.fallback_reason == "missing_gateway_url"
    finally:
        gw_logger.removeHandler(handler)
        gw_logger.disabled = orig_disabled
        gw_logger.setLevel(orig_level)


def test_backward_compatibility_mock_openai_compatible_and_eaop_gateway_factory(monkeypatch):
    """③ Factory selection backward-compatible for `mock`, `openai_compatible`, and `eaop_gateway` (no LLM_API_KEY)."""
    settings = get_settings()

    # 1. mock
    monkeypatch.setattr(settings, "LLM_PROVIDER", "mock")
    assert isinstance(get_llm_provider(), MockDeterministicProvider)

    # 2. openai_compatible
    monkeypatch.setattr(settings, "LLM_PROVIDER", "openai_compatible")
    monkeypatch.setattr(settings, "LLM_BASE_URL", "https://api.openai.example/v1")
    monkeypatch.setattr(settings, "LLM_API_KEY", "sk-test-compat-1234567890")
    monkeypatch.setattr(settings, "LLM_MODEL", "gpt-4o-mini")
    p_openai = get_llm_provider()
    assert isinstance(p_openai, OpenAICompatibleProvider)
    assert p_openai.base_url == "https://api.openai.example/v1"

    # 3. eaop_gateway without LLM_API_KEY
    monkeypatch.setattr(settings, "LLM_PROVIDER", "eaop_gateway")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "LLM_MODEL", "mock-reconcilex-v1")
    monkeypatch.setattr(settings, "MODEL_GATEWAY_URL", "http://eaop-modelgate-proxy:8112")
    monkeypatch.setattr(settings, "MODEL_GATEWAY_DEFAULT_MODEL", "gpt-4o-mini")
    p_eaop = get_llm_provider(bearer_token="eyJ.token.sig", trace_id="tr-factory")
    assert isinstance(p_eaop, EAOPModelGatewayProvider)
    assert p_eaop.gateway_url == "http://eaop-modelgate-proxy:8112"
    assert p_eaop.model == "gpt-4o-mini"
    assert p_eaop.trace_id == "tr-factory"


def test_no_uncommitted_db_transaction_during_outbound_m3_call():
    """Verify neither single-exception nor cluster attribution holds an open DB transaction during outbound M3 call."""
    tid = uuid4()
    uid = uuid4()
    ds_l = uuid4()
    ds_r = uuid4()
    rs_id = uuid4()
    batch_id = uuid4()
    tx_id = uuid4()
    job_id = uuid4()
    exc_id = uuid4()
    cluster_id = uuid4()

    with SyncSessionLocal() as s:
        s.add(Tenant(id=tid, tenant_code=f"m3_tx_{uuid4().hex[:6]}", name="M3 Txn Tenant", status="ACTIVE"))
        s.add(User(id=uid, tenant_id=tid, email=f"m3_{uuid4().hex[:6]}@test.local", full_name="M3", password_hash="x"))
        s.add(DataSource(id=ds_l, tenant_id=tid, code=f"M3L_{uuid4().hex[:5]}", name="L", system_type="ORDER"))
        s.add(DataSource(id=ds_r, tenant_id=tid, code=f"M3R_{uuid4().hex[:5]}", name="R", system_type="PAYMENT"))
        s.add(
            ImportBatch(
                id=batch_id,
                tenant_id=tid,
                data_source_id=ds_r,
                mapping_snapshot={"file_format": "CSV"},
                business_date_start=date(2026, 12, 1),
                business_date_end=date(2026, 12, 1),
                file_name="m3.csv",
                file_storage_path="/tmp/m3.csv",
                file_sha256="d" * 64,
                idempotency_key=f"m3_{batch_id}",
                status="COMPLETED",
                created_by=uid,
            )
        )
        s.add(
            StandardizedTransaction(
                id=tx_id,
                tenant_id=tid,
                batch_id=batch_id,
                data_source_id=ds_r,
                system_type="PAYMENT",
                business_key="ORD-M3-TXN-1",
                trans_type="SALE",
                currency="CNY",
                gross_amount=Decimal("100.0000"),
                fee_amount=Decimal("3.5000"),
                net_amount=Decimal("96.5000"),
                raw_status="PAID",
                standard_status="SUCCESS",
                biz_time=datetime.now(timezone.utc),
                biz_date=date(2026, 12, 1),
                dedup_hash="e" * 64,
                duplicate_flag="NONE",
                raw_row_number=2,
                raw_payload={"order_no": "ORD-M3-TXN-1"},
            )
        )
        s.add(
            ReconciliationRule(
                id=rs_id,
                tenant_id=tid,
                name="M3 Rule",
                recon_scope="ORDER_PAYMENT",
                left_source_id=ds_l,
                right_source_id=ds_r,
                match_key_config={"left_key": "business_key", "right_key": "business_key"},
                status_compatibility_matrix={"SUCCESS": ["SUCCESS"]},
                version=1,
                is_active=True,
            )
        )
        s.add(
            ReconciliationJob(
                id=job_id,
                tenant_id=tid,
                rule_id=rs_id,
                rule_snapshot={"name": "M3 Rule"},
                input_batch_ids={},
                biz_date_start=date(2026, 12, 1),
                biz_date_end=date(2026, 12, 1),
                idempotency_key=f"m3j_{job_id}",
                status="COMPLETED",
                created_by=uid,
            )
        )
        s.add(
            ReconciliationException(
                id=exc_id,
                tenant_id=tid,
                job_id=job_id,
                exception_type="AMOUNT_DIFF",
                severity="MEDIUM",
                primary_business_key="ORD-M3-TXN-1",
                related_tx_ids={"left": [], "right": [str(tx_id)]},
                expected_amount=Decimal("100.0000"),
                actual_amount=Decimal("96.5000"),
                diff_amount=Decimal("3.5000"),
                diff_detail={},
                status="OPEN",
            )
        )
        s.add(
            ExceptionCluster(
                id=cluster_id,
                tenant_id=tid,
                job_id=job_id,
                cluster_key=f"m3_ck_{uuid4().hex[:8]}",
                cluster_label="M3 Cluster",
                exception_type="AMOUNT_DIFF",
                severity="MEDIUM",
                diff_direction="POS",
                system_pattern="ORDER_PAYMENT",
                currency="CNY",
                member_count=1,
                total_abs_diff_amount=Decimal("3.5000"),
                net_diff_amount=Decimal("3.5000"),
                sample_exception_ids=[str(exc_id)],
            )
        )
        s.add(
            ExceptionClusterMember(
                tenant_id=tid,
                job_id=job_id,
                cluster_id=cluster_id,
                exception_id=exc_id,
            )
        )
        s.commit()

    txn_states_during_diagnose: list[bool] = []

    class _TxnCheckingProvider:
        def __init__(self, sess):
            self._sess = sess
            self._mock = MockDeterministicProvider()

        def diagnose(self, context):
            txn_states_during_diagnose.append(self._sess.in_transaction())
            return self._mock.diagnose(context)

    with SyncSessionLocal() as s:
        run_exception_attribution(s, tenant_id=tid, exception_id=exc_id, provider=_TxnCheckingProvider(s))
        s.commit()
    with SyncSessionLocal() as s:
        run_cluster_attribution(s, tenant_id=tid, cluster_id=cluster_id, provider=_TxnCheckingProvider(s))
        s.commit()

    assert txn_states_during_diagnose == [False, False]


async def test_e2e_ai_analyze_route_passes_bearer_and_never_persists_token(client: httpx.AsyncClient, monkeypatch):
    """End-to-end route test: Bearer token & X-Trace-Id forwarded to M3, never written to DB/AuditLog/Celery."""
    suffix = uuid4().hex[:6]
    boot = await client.post(
        "/api/v1/auth/bootstrap-tenant",
        json={
            "tenant_code": f"m3_e2e_{suffix}",
            "tenant_name": "M3 E2E Tenant",
            "admin_email": f"admin_{suffix}@m3.test",
            "admin_name": "M3 Admin",
            "admin_password": "M3Password123!",
        },
    )
    assert boot.status_code == 200, boot.text
    token = boot.json()["data"]["access_token"]
    tenant_id = boot.json()["data"]["profile"]["tenant_id"]
    user_id = boot.json()["data"]["profile"]["user_id"]

    # Seed one exception directly in DB
    tid_uuid = uuid4()
    from uuid import UUID

    tid_uuid = UUID(tenant_id)
    uid_uuid = UUID(user_id)
    ds_l, ds_r, rs_id, batch_id, tx_id, job_id, exc_id = (uuid4() for _ in range(7))
    with SyncSessionLocal() as s:
        s.add(DataSource(id=ds_l, tenant_id=tid_uuid, code=f"EL_{suffix}", name="EL", system_type="ORDER"))
        s.add(DataSource(id=ds_r, tenant_id=tid_uuid, code=f"ER_{suffix}", name="ER", system_type="PAYMENT"))
        s.add(
            ImportBatch(
                id=batch_id,
                tenant_id=tid_uuid,
                data_source_id=ds_r,
                mapping_snapshot={"file_format": "CSV"},
                business_date_start=date(2026, 12, 1),
                business_date_end=date(2026, 12, 1),
                file_name="e2e.csv",
                file_storage_path="/tmp/e2e.csv",
                file_sha256="f" * 64,
                idempotency_key=f"e2e_{batch_id}",
                status="COMPLETED",
                created_by=uid_uuid,
            )
        )
        s.add(
            StandardizedTransaction(
                id=tx_id,
                tenant_id=tid_uuid,
                batch_id=batch_id,
                data_source_id=ds_r,
                system_type="PAYMENT",
                business_key="ORD-E2E-M3",
                trans_type="SALE",
                currency="CNY",
                gross_amount=Decimal("100.0000"),
                fee_amount=Decimal("3.5000"),
                net_amount=Decimal("96.5000"),
                raw_status="PAID",
                standard_status="SUCCESS",
                biz_time=datetime.now(timezone.utc),
                biz_date=date(2026, 12, 1),
                dedup_hash="9" * 64,
                duplicate_flag="NONE",
                raw_row_number=2,
                raw_payload={"order_no": "ORD-E2E-M3", "phone": "13800138000"},
            )
        )
        s.add(
            ReconciliationRule(
                id=rs_id,
                tenant_id=tid_uuid,
                name="E2E M3 Rule",
                recon_scope="ORDER_PAYMENT",
                left_source_id=ds_l,
                right_source_id=ds_r,
                match_key_config={"left_key": "business_key", "right_key": "business_key"},
                status_compatibility_matrix={"SUCCESS": ["SUCCESS"]},
                version=1,
                is_active=True,
            )
        )
        s.add(
            ReconciliationJob(
                id=job_id,
                tenant_id=tid_uuid,
                rule_id=rs_id,
                rule_snapshot={"name": "E2E M3 Rule"},
                input_batch_ids={},
                biz_date_start=date(2026, 12, 1),
                biz_date_end=date(2026, 12, 1),
                idempotency_key=f"e2ej_{job_id}",
                status="COMPLETED",
                created_by=uid_uuid,
            )
        )
        s.add(
            ReconciliationException(
                id=exc_id,
                tenant_id=tid_uuid,
                job_id=job_id,
                exception_type="AMOUNT_DIFF",
                severity="MEDIUM",
                primary_business_key="ORD-E2E-M3",
                related_tx_ids={"left": [], "right": [str(tx_id)]},
                expected_amount=Decimal("100.0000"),
                actual_amount=Decimal("96.5000"),
                diff_amount=Decimal("3.5000"),
                diff_detail={},
                status="OPEN",
            )
        )
        s.commit()

    captured_headers: dict = {}

    def _m3_handler(request: httpx.Request) -> httpx.Response:
        captured_headers.update(dict(request.headers))
        payload = _m3_success_json()
        # Cite the real tx_id so guardrail passes cleanly
        content = json.loads(payload["choices"][0]["message"]["content"])
        content["cited_record_ids"] = [str(tx_id)]
        payload["choices"][0]["message"]["content"] = json.dumps(content, ensure_ascii=False)
        return httpx.Response(200, json=payload)

    settings = get_settings()
    monkeypatch.setattr(settings, "LLM_PROVIDER", "eaop_gateway")
    monkeypatch.setattr(settings, "LLM_API_KEY", "")
    monkeypatch.setattr(settings, "MODEL_GATEWAY_URL", "http://eaop-modelgate-proxy:8112")
    monkeypatch.setattr(settings, "MODEL_GATEWAY_ALLOWED_HOSTS", "eaop-modelgate-proxy,eaop-model-gateway")
    monkeypatch.setattr(settings, "MODEL_GATEWAY_DEFAULT_MODEL", "gpt-4o-mini")
    set_eaop_gateway_transport_for_tests(httpx.MockTransport(_m3_handler))

    try:
        res = await client.post(
            f"/api/v1/exceptions/{exc_id}/ai-analyze",
            headers={"Authorization": f"Bearer {token}", "X-Trace-Id": "e2e-trace-m3-99"},
        )
        assert res.status_code == 200, res.text
        data = res.json()["data"]
        assert data["status"] == "COMPLETED"
        assert data["model_name"] == "gpt-4o-mini"
        assert data["guardrail_report"]["provider_source"] == "eaop_gateway"
        assert captured_headers["authorization"] == f"Bearer {token}"
        assert captured_headers["x-eaop-app-id"] == "reconcilex"
        assert captured_headers.get("x-trace-id")

        # Verify Bearer token is NEVER persisted in ai_analysis_runs or audit_logs
        with SyncSessionLocal() as s:
            runs = s.execute(select(AiAnalysisRun).where(AiAnalysisRun.exception_id == exc_id)).scalars().all()
            audits = s.execute(select(AuditLog).where(AuditLog.resource_id == exc_id)).scalars().all()
            assert len(runs) == 1
            assert len(audits) >= 1
            serialized_runs = json.dumps(
                [
                    {
                        "summary": r.root_cause_summary,
                        "guardrail": r.guardrail_report,
                        "evidence": r.evidence_chain,
                        "actions": r.suggested_actions,
                        "model": r.model_name,
                    }
                    for r in runs
                ],
                ensure_ascii=False,
            )
            serialized_audits = json.dumps(
                [{"after_state": a.after_state, "trace_id": a.trace_id} for a in audits],
                ensure_ascii=False,
            )
            assert token not in serialized_runs
            assert token not in serialized_audits

        # Verify Celery fallback dispatch NEVER passes bearer_token as argument when eager=False and bearer_token=None
        celery_args: list[tuple] = []
        monkeypatch.setattr(settings, "CELERY_TASK_ALWAYS_EAGER", False)
        with patch("app.tasks.ai_tasks.analyze_exception_task.delay", side_effect=lambda *a: celery_args.append(a)):
            from app.db.session import AsyncSessionLocal

            async with AsyncSessionLocal() as async_sess:
                await exception_service.trigger_ai_analysis(
                    async_sess,
                    tenant_id=tid_uuid,
                    exception_id=exc_id,
                    trace_id="bg-trace-no-token",
                    bearer_token=None,
                )
        assert celery_args == [(str(tid_uuid), str(exc_id), "bg-trace-no-token")]
    finally:
        set_eaop_gateway_transport_for_tests(None)
