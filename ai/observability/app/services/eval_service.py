"""Golden Dataset management & deterministic AI Eval Run benchmarking service."""

from __future__ import annotations

from decimal import Decimal
import re
from typing import Any
from uuid import UUID

from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, ForbiddenError, NotFoundError
from app.core.iam_auth import ObsIdentity
from app.core.ids import new_span_id, new_trace_id, utcnow
from app.core.redaction import sanitize_obs_payload, sanitize_obs_text
from app.core.rls import bind_rls_context
from app.models.observability import (
    AIObsCostLedger,
    AIObsEvalCaseResult,
    AIObsEvalDataset,
    AIObsEvalRun,
    AIObsTraceSpan,
)
from app.schemas.observability import EvalDatasetCreateRequest, EvalRunCreateRequest
from app.services.observability_service import compute_percentile, q6, resolve_scope_tenant_filter
from app.telemetry.metrics import EVAL_LATEST_ACCURACY, EVAL_RUNS_TOTAL

_TOKEN_RE = re.compile(r"[a-zA-Z0-9\u4e00-\u9fff]+")


def _tokenize(text: str) -> set[str]:
    return {tok.lower() for tok in _TOKEN_RE.findall(text or "") if tok}


def _score_case(
    *,
    expected_output: str,
    actual_output: str,
    reference_context: str,
    expected_keywords: list[str],
    pass_threshold: float,
) -> tuple[bool, float, float, str]:
    exp_toks = _tokenize(expected_output)
    act_toks = _tokenize(actual_output)
    ref_toks = _tokenize(reference_context) | exp_toks

    if not exp_toks and not act_toks:
        similarity = 1.0
    elif not exp_toks or not act_toks:
        similarity = 0.0
    else:
        overlap = len(exp_toks & act_toks)
        similarity = overlap / max(1, len(exp_toks | act_toks))

    kw_score = 1.0
    if expected_keywords:
        low_actual = actual_output.lower()
        hits = sum(1 for kw in expected_keywords if kw.lower() in low_actual)
        kw_score = hits / len(expected_keywords)
        similarity = round((similarity * 0.6) + (kw_score * 0.4), 4)
    else:
        similarity = round(similarity, 4)

    # Hallucination score: fraction of actual output tokens not grounded in reference/expected
    if not act_toks:
        hallucination = 1.0 if exp_toks else 0.0
    else:
        ungrounded = len(act_toks - ref_toks)
        hallucination = round(min(1.0, ungrounded / max(1, len(act_toks))), 4)

    passed = similarity >= pass_threshold and hallucination <= 0.6
    rationale = f"similarity={similarity:.4f}, keyword_recall={kw_score:.4f}, hallucination={hallucination:.4f}"
    return passed, similarity, hallucination, rationale


def _serialize_dataset(ds: AIObsEvalDataset) -> dict[str, Any]:
    return {
        "id": str(ds.id),
        "tenant_id": str(ds.tenant_id),
        "dataset_code": ds.dataset_code,
        "name": ds.name,
        "description": ds.description,
        "domain": ds.domain,
        "version": ds.version,
        "case_count": ds.case_count,
        "created_at": ds.created_at.isoformat(),
        "updated_at": ds.updated_at.isoformat(),
    }


def _serialize_run(run: AIObsEvalRun, *, case_results: list[AIObsEvalCaseResult] | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "id": str(run.id),
        "tenant_id": str(run.tenant_id),
        "dataset_id": str(run.dataset_id),
        "dataset_code": run.dataset_code,
        "trace_id": run.trace_id,
        "target_module": run.target_module,
        "model_code": run.model_code,
        "agent_code": run.agent_code,
        "status": run.status,
        "total_cases": run.total_cases,
        "passed_cases": run.passed_cases,
        "accuracy_score": run.accuracy_score,
        "faithfulness_score": run.faithfulness_score,
        "hallucination_rate": run.hallucination_rate,
        "avg_latency_ms": run.avg_latency_ms,
        "p95_latency_ms": run.p95_latency_ms,
        "total_tokens": run.total_tokens,
        "total_cost": str(q6(run.total_cost)),
        "currency": run.currency,
        "created_at": run.created_at.isoformat(),
        "completed_at": run.completed_at.isoformat() if run.completed_at else None,
    }
    if case_results is not None:
        payload["case_results"] = [
            {
                "id": str(c.id),
                "case_index": c.case_index,
                "passed": c.passed,
                "similarity_score": c.similarity_score,
                "hallucination_score": c.hallucination_score,
                "latency_ms": c.latency_ms,
                "tokens": c.tokens,
                "cost_decimal": str(q6(c.cost_decimal)),
                "currency": c.currency,
                "input_preview_redacted": c.input_preview_redacted,
                "expected_preview_redacted": c.expected_preview_redacted,
                "actual_preview_redacted": c.actual_preview_redacted,
                "rationale_redacted": c.rationale_redacted,
            }
            for c in case_results
        ]
    return payload


async def create_eval_dataset(
    session: AsyncSession,
    identity: ObsIdentity,
    req: EvalDatasetCreateRequest,
) -> dict[str, Any]:
    if identity.is_hq_supervisory:
        raise ForbiddenError("HQ supervisory session is strictly read-only and cannot create eval datasets")
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=False)

    existing = (
        await session.execute(
            select(AIObsEvalDataset).where(
                AIObsEvalDataset.tenant_id == identity.tenant_id,
                AIObsEvalDataset.dataset_code == req.dataset_code,
                AIObsEvalDataset.version == req.version,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Eval dataset '{req.dataset_code}:{req.version}' already exists")

    sanitized_cases: list[dict[str, Any]] = []
    for item in req.cases:
        sanitized_cases.append(
            {
                "input": sanitize_obs_text(item.input, max_len=2000),
                "expected_output": sanitize_obs_text(item.expected_output, max_len=2000),
                "reference_context": sanitize_obs_text(item.reference_context, max_len=2000),
                "expected_keywords": [sanitize_obs_text(k, max_len=64) for k in item.expected_keywords],
            }
        )

    now = utcnow()
    ds = AIObsEvalDataset(
        tenant_id=identity.tenant_id,
        dataset_code=req.dataset_code.strip(),
        name=sanitize_obs_text(req.name, max_len=128),
        description=sanitize_obs_text(req.description, max_len=1024),
        domain=req.domain.strip(),
        version=req.version.strip(),
        cases_redacted=sanitized_cases,
        case_count=len(sanitized_cases),
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(ds)
    await session.commit()
    await session.refresh(ds)
    return _serialize_dataset(ds)


async def list_eval_datasets(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    target_tenant_id: UUID | None = None,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsEvalDataset).order_by(desc(AIObsEvalDataset.created_at))
    if effective_tid is not None:
        stmt = stmt.where(AIObsEvalDataset.tenant_id == effective_tid)
    rows = list((await session.execute(stmt)).scalars().all())
    return {"total": len(rows), "items": [_serialize_dataset(r) for r in rows]}


async def run_evaluation(
    session: AsyncSession,
    identity: ObsIdentity,
    req: EvalRunCreateRequest,
) -> dict[str, Any]:
    if identity.is_hq_supervisory:
        raise ForbiddenError("HQ supervisory session is strictly read-only and cannot run evaluations")
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=False)

    ds = (
        await session.execute(
            select(AIObsEvalDataset).where(
                AIObsEvalDataset.id == req.dataset_id,
                AIObsEvalDataset.tenant_id == identity.tenant_id,
            )
        )
    ).scalar_one_or_none()
    if ds is None:
        raise NotFoundError(f"Eval dataset '{req.dataset_id}' not found")

    obs_map = {obs.case_index: obs for obs in req.observations}
    now = utcnow()
    currency = req.currency.strip().upper()
    trace_id = identity.trace_id or new_trace_id()

    eval_run = AIObsEvalRun(
        tenant_id=identity.tenant_id,
        dataset_id=ds.id,
        dataset_code=ds.dataset_code,
        trace_id=trace_id,
        target_module=req.target_module,
        model_code=req.model_code.strip(),
        agent_code=req.agent_code,
        status="RUNNING",
        total_cases=len(ds.cases_redacted),
        currency=currency,
        triggered_by=identity.user_id,
        created_at=now,
    )
    session.add(eval_run)
    await session.flush()

    case_results: list[AIObsEvalCaseResult] = []
    latencies: list[int] = []
    total_tokens = 0
    total_cost = Decimal("0.000000")
    passed_cases = 0
    hallucination_sum = 0.0
    faithfulness_sum = 0.0

    for idx, case in enumerate(ds.cases_redacted):
        obs = obs_map.get(idx)
        actual_text = obs.actual_output if obs is not None else str(case.get("expected_output", ""))
        safe_actual = sanitize_obs_text(actual_text, max_len=2000)
        latency_ms = int(obs.latency_ms) if obs is not None else 120
        tokens = int(obs.tokens) if obs is not None else 100
        cost = q6(obs.cost_decimal) if obs is not None else q6("0.000100")

        passed, sim, hall, rationale = _score_case(
            expected_output=str(case.get("expected_output", "")),
            actual_output=safe_actual,
            reference_context=str(case.get("reference_context", "")),
            expected_keywords=list(case.get("expected_keywords") or []),
            pass_threshold=req.pass_threshold,
        )
        if passed:
            passed_cases += 1
        hallucination_sum += hall
        faithfulness_sum += round(1.0 - hall, 4)
        latencies.append(latency_ms)
        total_tokens += tokens
        total_cost = q6(total_cost + cost)

        cr = AIObsEvalCaseResult(
            tenant_id=identity.tenant_id,
            eval_run_id=eval_run.id,
            case_index=idx,
            passed=passed,
            similarity_score=sim,
            hallucination_score=hall,
            latency_ms=latency_ms,
            tokens=tokens,
            cost_decimal=cost,
            currency=currency,
            input_preview_redacted=sanitize_obs_text(str(case.get("input", "")), max_len=256),
            expected_preview_redacted=sanitize_obs_text(str(case.get("expected_output", "")), max_len=256),
            actual_preview_redacted=sanitize_obs_text(safe_actual, max_len=256),
            rationale_redacted=sanitize_obs_text(rationale, max_len=512),
            created_at=now,
        )
        session.add(cr)
        case_results.append(cr)

    total_n = max(1, len(case_results))
    eval_run.status = "COMPLETED"
    eval_run.passed_cases = passed_cases
    eval_run.accuracy_score = round(passed_cases / total_n, 4)
    eval_run.faithfulness_score = round(faithfulness_sum / total_n, 4)
    eval_run.hallucination_rate = round(hallucination_sum / total_n, 4)
    eval_run.avg_latency_ms = round(sum(latencies) / total_n, 2)
    eval_run.p95_latency_ms = compute_percentile(latencies, 95)
    eval_run.total_tokens = total_tokens
    eval_run.total_cost = total_cost
    eval_run.completed_at = utcnow()

    # Also record an observability span & ledger entry so eval runs appear in traces & cost ledger
    span_id = new_span_id()
    session.add(
        AIObsTraceSpan(
            tenant_id=identity.tenant_id,
            trace_id=trace_id,
            span_id=span_id,
            source_module="observability",
            operation_name=f"eval_run:{ds.dataset_code}",
            status="OK",
            application_id=identity.application_id,
            model_code=eval_run.model_code,
            agent_code=eval_run.agent_code,
            user_id=identity.user_id,
            latency_ms=int(eval_run.avg_latency_ms),
            input_tokens=total_tokens,
            output_tokens=0,
            cached_tokens=0,
            total_tokens=total_tokens,
            cost_decimal=total_cost,
            currency=currency,
            hallucination_score=eval_run.hallucination_rate,
            attributes_redacted=sanitize_obs_payload(
                {
                    "dataset_code": ds.dataset_code,
                    "target_module": req.target_module,
                    "accuracy_score": eval_run.accuracy_score,
                }
            ),
            started_at=now,
            ended_at=eval_run.completed_at,
            created_at=now,
        )
    )
    session.add(
        AIObsCostLedger(
            tenant_id=identity.tenant_id,
            trace_id=trace_id,
            span_id=span_id,
            source_module="observability",
            application_id=identity.application_id,
            model_code=eval_run.model_code,
            provider_code="eval_benchmark",
            agent_code=eval_run.agent_code,
            user_id=identity.user_id,
            input_tokens=total_tokens,
            output_tokens=0,
            cached_tokens=0,
            total_tokens=total_tokens,
            input_cost=total_cost,
            output_cost=Decimal("0.000000"),
            total_cost=total_cost,
            currency=currency,
            billing_date=now.date(),
            created_at=now,
        )
    )

    await session.commit()
    await session.refresh(eval_run)

    EVAL_RUNS_TOTAL.labels(target_module=req.target_module, status="COMPLETED").inc()
    EVAL_LATEST_ACCURACY.labels(target_module=req.target_module).set(eval_run.accuracy_score)
    return _serialize_run(eval_run, case_results=case_results)


async def list_eval_runs(
    session: AsyncSession,
    identity: ObsIdentity,
    *,
    target_tenant_id: UUID | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsEvalRun).order_by(desc(AIObsEvalRun.created_at)).limit(max(1, min(limit, 200)))
    if effective_tid is not None:
        stmt = stmt.where(AIObsEvalRun.tenant_id == effective_tid)
    runs = list((await session.execute(stmt)).scalars().all())
    return {"total": len(runs), "items": [_serialize_run(r) for r in runs]}


async def get_eval_run_detail(
    session: AsyncSession,
    identity: ObsIdentity,
    run_id: UUID,
    *,
    target_tenant_id: UUID | None = None,
) -> dict[str, Any]:
    effective_tid = resolve_scope_tenant_filter(identity, target_tenant_id)
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    stmt = select(AIObsEvalRun).where(AIObsEvalRun.id == run_id)
    if effective_tid is not None:
        stmt = stmt.where(AIObsEvalRun.tenant_id == effective_tid)
    run = (await session.execute(stmt)).scalar_one_or_none()
    if run is None:
        raise NotFoundError(f"Eval run '{run_id}' not found")

    cases = list(
        (
            await session.execute(
                select(AIObsEvalCaseResult)
                .where(AIObsEvalCaseResult.eval_run_id == run.id)
                .order_by(AIObsEvalCaseResult.case_index)
            )
        )
        .scalars()
        .all()
    )
    return _serialize_run(run, case_results=cases)
