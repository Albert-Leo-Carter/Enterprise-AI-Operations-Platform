"""Domain 2 API routes: Real-Time Risk Rules & Transaction Evaluation (`/api/v1/finx/risk-rules`, `/transactions`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import FINXIdentity, require_permission
from app.schemas.risk_rules import (
    BlacklistEntryCreateRequest,
    RiskRuleCreateRequest,
    TransactionEvaluateRequest,
)
from app.services.risk_rule_service import (
    create_blacklist_entry,
    create_or_version_risk_rule,
    evaluate_transaction,
    list_blacklist_entries,
    list_risk_rules,
    list_transaction_evaluations,
)

router = APIRouter(prefix="/api/v1/finx", tags=["Risk Rules & Transaction Evaluation"])


@router.post("/risk-rules", status_code=201)
async def api_create_risk_rule(
    payload: RiskRuleCreateRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:rule:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await create_or_version_risk_rule(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/risk-rules")
async def api_list_risk_rules(
    request: Request,
    active_only: bool = Query(default=True),
    identity: FINXIdentity = Depends(require_permission("finx:rule:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_risk_rules(session, identity, active_only=active_only)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/risk-rules/blacklist", status_code=201)
async def api_create_blacklist_entry(
    payload: BlacklistEntryCreateRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:rule:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await create_blacklist_entry(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/risk-rules/blacklist")
async def api_list_blacklist_entries(
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:rule:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_blacklist_entries(session, identity)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/transactions/evaluate", status_code=201)
async def api_evaluate_transaction(
    payload: TransactionEvaluateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: FINXIdentity = Depends(require_permission("finx:txn:evaluate")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await evaluate_transaction(session, identity, payload, header_idempotency_key=idempotency_key)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/transactions/evaluations")
async def api_list_evaluations(
    request: Request,
    customer_code: str | None = Query(default=None),
    decision: str | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    identity: FINXIdentity = Depends(require_permission("finx:txn:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_transaction_evaluations(
        session, identity, customer_code=customer_code, decision=decision, limit=limit
    )
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}
