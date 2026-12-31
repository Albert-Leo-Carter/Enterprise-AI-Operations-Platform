"""LangGraph StateGraph workflow for ReconcileX exception attribution (strictly read-only + HITL draft)."""

from __future__ import annotations

from datetime import date
from uuid import UUID

from langgraph.checkpoint.memory import MemorySaver
from langgraph.graph import END, START, StateGraph
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.guardrails import run_cluster_policy_guardrail_check, run_policy_guardrail_check
from app.ai.llm_gateway import LlmGatewayProvider, get_llm_provider
from app.ai.state import ReconcileExceptionState
from app.ai.tools import (
    query_fee_and_refund_siblings,
    query_related_transactions_by_key,
    query_rule_status_matrix,
    query_tenant_similar_closed_exceptions,
)
from app.core.decimal_utils import format_money
from app.core.tenant import apply_sync_rls_context
from app.models.batch_ops import AiClusterRun, ExceptionCluster
from app.models.exception import AiAnalysisRun, ReconciliationException
from app.models.reconciliation import ReconciliationJob
from app.models.tenant import Tenant


def _resolve_llm_provider(
    provider: LlmGatewayProvider | None,
    *,
    bearer_token: str | None = None,
    trace_id: str | None = None,
) -> LlmGatewayProvider:
    if provider is not None:
        return provider
    if bearer_token is None and not trace_id:
        return get_llm_provider()
    try:
        return get_llm_provider(bearer_token=bearer_token, trace_id=trace_id)
    except TypeError:
        return get_llm_provider()


def build_attribution_graph(
    session: Session,
    provider: LlmGatewayProvider | None = None,
    *,
    bearer_token: str | None = None,
    trace_id: str | None = None,
):
    llm = _resolve_llm_provider(provider, bearer_token=bearer_token, trace_id=trace_id)

    def load_exception_context(state: ReconcileExceptionState) -> dict:
        tid = UUID(state["tenant_id"])
        eid = UUID(state["exception_id"])
        apply_sync_rls_context(session, tid)
        exc = session.scalar(
            select(ReconciliationException).where(
                ReconciliationException.tenant_id == tid,
                ReconciliationException.id == eid,
            )
        )
        if not exc:
            raise RuntimeError(f"Exception {eid} not found")
        job = session.scalar(
            select(ReconciliationJob).where(
                ReconciliationJob.tenant_id == tid, ReconciliationJob.id == exc.job_id
            )
        )
        tenant = session.scalar(select(Tenant).where(Tenant.id == tid))
        return {
            "job_id": str(exc.job_id),
            "exception_type": exc.exception_type,
            "severity": exc.severity,
            "primary_business_key": exc.primary_business_key,
            "expected_amount": format_money(exc.expected_amount),
            "actual_amount": format_money(exc.actual_amount),
            "diff_amount": format_money(exc.diff_amount),
            "diff_detail": exc.diff_detail or {},
            "related_tx_ids": exc.related_tx_ids or {},
            "rule_id": str(job.rule_id) if job else "",
            "approval_policy": (tenant.approval_policy if tenant else {}) or {},
            "tool_call_count": 0,
        }

    def gather_evidence(state: ReconcileExceptionState) -> dict:
        tid = UUID(state["tenant_id"])
        key = state["primary_business_key"]
        anchor = None
        if state.get("diff_detail", {}).get("left_biz_date"):
            try:
                anchor = date.fromisoformat(state["diff_detail"]["left_biz_date"])
            except ValueError:
                anchor = None

        rel_txs = query_related_transactions_by_key(
            session, tenant_id=tid, key=key, window_days=3, anchor_date=anchor
        )
        siblings = query_fee_and_refund_siblings(session, tenant_id=tid, parent_key=key)

        seen_ids: set[str] = set()
        evidence = []
        for tx in rel_txs + siblings:
            rid = tx["record_id"]
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            evidence.append(
                {
                    "source_table": "standardized_transactions",
                    "record_id": rid,
                    "system_type": tx["system_type"],
                    "summary": f"{tx['system_type']} {tx['business_key']} {tx['standard_status']} gross={tx['gross_amount']} fee={tx['fee_amount']}",
                    "key_fields": {
                        "business_key": tx["business_key"],
                        "parent_business_key": tx["parent_business_key"] or "",
                        "gross_amount": tx["gross_amount"],
                        "fee_amount": tx["fee_amount"],
                        "net_amount": tx["net_amount"],
                        "standard_status": tx["standard_status"],
                        "biz_date": tx["biz_date"],
                    },
                }
            )
        return {
            "evidence_items": evidence,
            "tool_call_count": state.get("tool_call_count", 0) + 2,
        }

    def retrieve_context_and_cases(state: ReconcileExceptionState) -> dict:
        tid = UUID(state["tenant_id"])
        cases = query_tenant_similar_closed_exceptions(
            session, tenant_id=tid, exception_type=state["exception_type"], top_k=3
        )
        rule_meta = {}
        if state.get("rule_id"):
            rule_meta = (
                query_rule_status_matrix(session, tenant_id=tid, rule_id=UUID(state["rule_id"])) or {}
            )
        return {
            "historical_cases": cases,
            "rule_metadata": rule_meta,
            "tool_call_count": state.get("tool_call_count", 0) + 2,
        }

    def diagnose_and_propose(state: ReconcileExceptionState) -> dict:
        # W3/M3 safety: release read-only DB transaction before any outbound LLM HTTP call
        if session.in_transaction():
            session.commit()
        out = llm.diagnose(
            {
                "exception_type": state["exception_type"],
                "severity": state["severity"],
                "primary_business_key": state["primary_business_key"],
                "expected_amount": state["expected_amount"],
                "actual_amount": state["actual_amount"],
                "diff_amount": state["diff_amount"],
                "diff_detail": state.get("diff_detail", {}),
                "evidence_items": state.get("evidence_items", []),
                "historical_cases": state.get("historical_cases", []),
                "rule_metadata": state.get("rule_metadata", {}),
            }
        )
        return {
            "root_cause_category": out.root_cause_category,
            "root_cause_summary": out.root_cause_summary,
            "confidence_score": out.confidence_score,
            "cited_record_ids": out.cited_record_ids,
            "model_name": out.model_name,
            "token_usage": out.token_usage,
            "provider_source": getattr(out, "provider_source", "mock"),
            "fallback_reason": getattr(out, "fallback_reason", None),
            "suggested_actions": [
                {
                    "action_type": out.proposed_action_type,
                    "adjustment_amount": out.proposed_adjustment_amount,
                    "rationale": out.proposed_rationale,
                    "risk_level": "HIGH",  # placeholder — always overwritten deterministically by guardrail
                    "required_approval_levels": 2,
                }
            ],
        }

    def policy_guardrail_check(state: ReconcileExceptionState) -> dict:
        passed, errs, sanitized = run_policy_guardrail_check(
            diff_amount_str=state["diff_amount"],
            evidence_items=state.get("evidence_items", []),
            cited_record_ids=state.get("cited_record_ids", []),
            confidence_score_str=state.get("confidence_score"),
            suggested_actions=state.get("suggested_actions", []),
            approval_policy=state.get("approval_policy"),
        )
        return {
            "guardrail_passed": passed,
            "guardrail_errors": errs,
            "suggested_actions": sanitized,
            "human_approval_status": "PENDING",
            "final_status": "AI_SUGGESTED" if passed else "GUARDRAIL_BLOCKED",
        }

    graph = StateGraph(ReconcileExceptionState)
    graph.add_node("load_exception_context", load_exception_context)
    graph.add_node("gather_evidence", gather_evidence)
    graph.add_node("retrieve_context_and_cases", retrieve_context_and_cases)
    graph.add_node("diagnose_and_propose", diagnose_and_propose)
    graph.add_node("policy_guardrail_check", policy_guardrail_check)

    graph.add_edge(START, "load_exception_context")
    graph.add_edge("load_exception_context", "gather_evidence")
    graph.add_edge("gather_evidence", "retrieve_context_and_cases")
    graph.add_edge("retrieve_context_and_cases", "diagnose_and_propose")
    graph.add_edge("diagnose_and_propose", "policy_guardrail_check")
    graph.add_edge("policy_guardrail_check", END)

    return graph.compile(checkpointer=MemorySaver())


def run_exception_attribution(
    session: Session,
    *,
    tenant_id: UUID,
    exception_id: UUID,
    provider: LlmGatewayProvider | None = None,
    bearer_token: str | None = None,
    trace_id: str | None = None,
) -> AiAnalysisRun:
    """Execute the LangGraph workflow and persist an immutable AiAnalysisRun (draft only)."""
    apply_sync_rls_context(session, tenant_id)
    compiled = build_attribution_graph(
        session,
        provider=provider,
        bearer_token=bearer_token,
        trace_id=trace_id,
    )
    thread_id = f"{tenant_id}:{exception_id}"
    final_state = compiled.invoke(
        {"tenant_id": str(tenant_id), "exception_id": str(exception_id)},
        config={"configurable": {"thread_id": thread_id}},
    )

    passed = bool(final_state.get("guardrail_passed", False))
    from decimal import Decimal

    conf = None
    if final_state.get("confidence_score") is not None:
        try:
            conf = Decimal(str(final_state["confidence_score"]))
        except Exception:
            conf = None

    apply_sync_rls_context(session, tenant_id)
    guardrail_report: dict = {
        "passed": passed,
        "errors": final_state.get("guardrail_errors", []),
        "checked_rules": [
            "NO_LLM_ARITHMETIC_OVERRIDE",
            "EVIDENCE_ID_AUTHENTICITY",
            "AMOUNT_CONSERVATION_BOUND",
            "DETERMINISTIC_RISK_POLICY",
            "CONFIDENCE_CIRCUIT_BREAKER",
        ],
        "provider_source": final_state.get("provider_source", "mock"),
    }
    if final_state.get("fallback_reason"):
        guardrail_report["fallback_reason"] = final_state["fallback_reason"]

    run = AiAnalysisRun(
        tenant_id=tenant_id,
        exception_id=exception_id,
        langgraph_thread_id=thread_id,
        status="COMPLETED" if passed else "GUARDRAIL_BLOCKED",
        root_cause_category=final_state.get("root_cause_category"),
        root_cause_summary=final_state.get("root_cause_summary"),
        evidence_chain=final_state.get("evidence_items", []),
        suggested_actions=final_state.get("suggested_actions", []),
        confidence_score=conf,
        guardrail_report=guardrail_report,
        model_name=str(final_state.get("model_name", "mock-reconcilex-v1"))[:64],
        token_usage=final_state.get("token_usage", {}),
    )
    session.add(run)

    exc = session.scalar(
        select(ReconciliationException).where(
            ReconciliationException.tenant_id == tenant_id,
            ReconciliationException.id == exception_id,
        )
    )
    if exc and exc.status == "OPEN":
        exc.status = "AI_ANALYZED"
    session.flush()
    return run


def run_cluster_attribution(
    session: Session,
    *,
    tenant_id: UUID,
    cluster_id: UUID,
    provider: LlmGatewayProvider | None = None,
    bearer_token: str | None = None,
    trace_id: str | None = None,
) -> AiClusterRun:
    """Execute read-only LangGraph attribution on up to 5 sampled cluster members & override risk by batch sum."""
    apply_sync_rls_context(session, tenant_id)
    cluster = session.scalar(
        select(ExceptionCluster).where(
            ExceptionCluster.tenant_id == tenant_id,
            ExceptionCluster.id == cluster_id,
        )
    )
    if not cluster:
        raise RuntimeError(f"ExceptionCluster {cluster_id} not found")

    sample_uuids = [UUID(x) for x in (cluster.sample_exception_ids or [])[:5] if x]
    if not sample_uuids:
        raise RuntimeError("Cluster contains no sample exceptions")

    sampled_excs = (
        session.execute(
            select(ReconciliationException).where(
                ReconciliationException.tenant_id == tenant_id,
                ReconciliationException.id.in_(sample_uuids),
            )
        )
        .scalars()
        .all()
    )
    if not sampled_excs:
        raise RuntimeError("Sampled exceptions not found")

    rep_exc = sampled_excs[0]
    job = session.scalar(
        select(ReconciliationJob).where(
            ReconciliationJob.tenant_id == tenant_id,
            ReconciliationJob.id == cluster.job_id,
        )
    )
    tenant = session.scalar(select(Tenant).where(Tenant.id == tenant_id))
    approval_policy = (tenant.approval_policy if tenant else {}) or {}

    seen_ids: set[str] = set()
    evidence_items: list[dict] = []
    for ex in sampled_excs:
        anchor = None
        if (ex.diff_detail or {}).get("left_biz_date"):
            try:
                anchor = date.fromisoformat(ex.diff_detail["left_biz_date"])
            except ValueError:
                anchor = None
        rel_txs = query_related_transactions_by_key(
            session, tenant_id=tenant_id, key=ex.primary_business_key, window_days=3, anchor_date=anchor
        )
        siblings = query_fee_and_refund_siblings(
            session, tenant_id=tenant_id, parent_key=ex.primary_business_key
        )
        for tx in rel_txs + siblings:
            rid = tx["record_id"]
            if rid in seen_ids:
                continue
            seen_ids.add(rid)
            evidence_items.append(
                {
                    "source_table": "standardized_transactions",
                    "record_id": rid,
                    "system_type": tx["system_type"],
                    "summary": f"{tx['system_type']} {tx['business_key']} {tx['standard_status']} gross={tx['gross_amount']} fee={tx['fee_amount']}",
                    "key_fields": {
                        "business_key": tx["business_key"],
                        "parent_business_key": tx["parent_business_key"] or "",
                        "gross_amount": tx["gross_amount"],
                        "fee_amount": tx["fee_amount"],
                        "net_amount": tx["net_amount"],
                        "standard_status": tx["standard_status"],
                        "biz_date": tx["biz_date"],
                    },
                }
            )

    cases = query_tenant_similar_closed_exceptions(
        session, tenant_id=tenant_id, exception_type=cluster.exception_type, top_k=3
    )
    rule_meta = (
        query_rule_status_matrix(session, tenant_id=tenant_id, rule_id=job.rule_id) or {}
        if job is not None
        else {}
    )

    cluster_job_id = cluster.job_id
    cluster_pk = cluster.id
    cluster_exception_type = cluster.exception_type
    cluster_severity = cluster.severity
    cluster_label = cluster.cluster_label
    cluster_member_count = cluster.member_count
    cluster_total_abs_diff = cluster.total_abs_diff_amount
    sampled_ids_str = [str(e.id) for e in sampled_excs]
    rep_expected_str = format_money(rep_exc.expected_amount)
    rep_actual_str = format_money(rep_exc.actual_amount)
    rep_diff_str = format_money(rep_exc.diff_amount)
    rep_diff_detail = dict(rep_exc.diff_detail or {})
    rep_business_key = rep_exc.primary_business_key

    # W3/M3 safety: release read-only DB transaction before any outbound LLM HTTP call
    if session.in_transaction():
        session.commit()

    llm = _resolve_llm_provider(provider, bearer_token=bearer_token, trace_id=trace_id)
    out = llm.diagnose(
        {
            "exception_type": cluster_exception_type,
            "severity": cluster_severity,
            "primary_business_key": cluster_label,
            "expected_amount": rep_expected_str,
            "actual_amount": rep_actual_str,
            "diff_amount": rep_diff_str,
            "diff_detail": {
                **rep_diff_detail,
                "rep_business_key": rep_business_key,
                "cluster_member_count": cluster_member_count,
                "cluster_total_abs_diff_amount": format_money(cluster_total_abs_diff),
            },
            "evidence_items": evidence_items,
            "historical_cases": cases,
            "rule_metadata": rule_meta,
        }
    )

    passed, errs, sanitized = run_cluster_policy_guardrail_check(
        sample_diff_amount_str=rep_diff_str,
        total_abs_diff_amount_str=format_money(cluster_total_abs_diff),
        evidence_items=evidence_items,
        cited_record_ids=out.cited_record_ids,
        confidence_score_str=out.confidence_score,
        suggested_actions=[
            {
                "action_type": out.proposed_action_type,
                "adjustment_amount": out.proposed_adjustment_amount,
                "rationale": out.proposed_rationale,
                "risk_level": "HIGH",
                "required_approval_levels": 2,
            }
        ],
        approval_policy=approval_policy,
    )

    from decimal import Decimal

    conf = None
    if out.confidence_score is not None:
        try:
            conf = Decimal(str(out.confidence_score))
        except Exception:
            conf = None

    apply_sync_rls_context(session, tenant_id)
    guardrail_report: dict = {
        "passed": passed,
        "errors": errs,
        "checked_rules": [
            "NO_LLM_ARITHMETIC_OVERRIDE",
            "EVIDENCE_ID_AUTHENTICITY",
            "BATCH_CUMULATIVE_RISK_POLICY",
            "CONFIDENCE_CIRCUIT_BREAKER",
        ],
        "provider_source": getattr(out, "provider_source", "mock"),
    }
    if getattr(out, "fallback_reason", None):
        guardrail_report["fallback_reason"] = out.fallback_reason

    thread_id = f"{tenant_id}:cluster:{cluster_id}"
    run = AiClusterRun(
        tenant_id=tenant_id,
        job_id=cluster_job_id,
        cluster_id=cluster_pk,
        langgraph_thread_id=thread_id,
        status="COMPLETED" if passed else "GUARDRAIL_BLOCKED",
        sampled_exception_ids=sampled_ids_str,
        target_exception_count=cluster_member_count,
        total_abs_diff_amount=cluster_total_abs_diff,
        root_cause_category=out.root_cause_category,
        root_cause_summary=out.root_cause_summary,
        evidence_chain=evidence_items,
        suggested_actions=sanitized,
        confidence_score=conf,
        guardrail_report=guardrail_report,
        model_name=str(out.model_name)[:64],
        token_usage=out.token_usage,
    )
    session.add(run)
    cluster_live = session.scalar(
        select(ExceptionCluster).where(
            ExceptionCluster.tenant_id == tenant_id,
            ExceptionCluster.id == cluster_pk,
        )
    )
    if cluster_live and cluster_live.status == "OPEN":
        cluster_live.status = "AI_ANALYZED"
        cluster_live.version += 1
    session.flush()
    return run
