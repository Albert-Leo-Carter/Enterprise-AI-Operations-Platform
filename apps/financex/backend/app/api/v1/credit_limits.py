"""Domain 1 API routes: Customer Credit Limits & Multi-Currency Ledger (`/api/v1/finx/credit-limits`)."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Header, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import FINXIdentity, require_permission
from app.schemas.credit_limits import (
    CreditDrawdownCreateRequest,
    CreditLimitCreateRequest,
    CreditLimitStatusRequest,
    CreditLimitUnfreezeApprovalRequest,
    CreditReleaseRequest,
)
from app.services.credit_limit_service import (
    create_credit_drawdown,
    create_credit_limit,
    decide_credit_unfreeze_approval,
    get_credit_limit,
    list_credit_limit_ledger,
    list_credit_limits,
    release_credit_utilization,
    submit_credit_drawdown,
    transition_credit_limit_status,
)

router = APIRouter(prefix="/api/v1/finx/credit-limits", tags=["Credit Limits"])


@router.post("", status_code=201)
async def api_create_credit_limit(
    payload: CreditLimitCreateRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await create_credit_limit(session, identity, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("")
async def api_list_credit_limits(
    request: Request,
    customer_code: str | None = Query(default=None),
    currency: str | None = Query(default=None),
    status: str | None = Query(default=None),
    identity: FINXIdentity = Depends(require_permission("finx:credit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_credit_limits(session, identity, customer_code=customer_code, currency=currency, status=status)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/drawdowns/{drawdown_id}/submit")
async def api_submit_drawdown(
    drawdown_id: UUID,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await submit_credit_drawdown(session, identity, drawdown_id)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/{limit_id}")
async def api_get_credit_limit(
    limit_id: UUID,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await get_credit_limit(session, identity, limit_id)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/{limit_id}/status")
async def api_transition_credit_limit_status(
    limit_id: UUID,
    payload: CreditLimitStatusRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await transition_credit_limit_status(session, identity, limit_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/{limit_id}/unfreeze-approve")
async def api_decide_unfreeze_approval(
    limit_id: UUID,
    payload: CreditLimitUnfreezeApprovalRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:approve")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await decide_credit_unfreeze_approval(session, identity, limit_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/{limit_id}/drawdowns", status_code=201)
async def api_create_drawdown(
    limit_id: UUID,
    payload: CreditDrawdownCreateRequest,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: FINXIdentity = Depends(require_permission("finx:credit:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await create_credit_drawdown(
        session, identity, limit_id, payload, header_idempotency_key=idempotency_key
    )
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.post("/{limit_id}/release")
async def api_release_credit(
    limit_id: UUID,
    payload: CreditReleaseRequest,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await release_credit_utilization(session, identity, limit_id, payload)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}


@router.get("/{limit_id}/ledger")
async def api_list_credit_ledger(
    limit_id: UUID,
    request: Request,
    identity: FINXIdentity = Depends(require_permission("finx:credit:read")),
    session: AsyncSession = Depends(get_db_session),
) -> dict:
    data = await list_credit_limit_ledger(session, identity, limit_id)
    return {"code": "OK", "data": data, "trace_id": getattr(request.state, "trace_id", "")}
