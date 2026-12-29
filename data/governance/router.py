"""FastAPI router for `data/governance/` (`/api/v1/data/governance/*`)."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.iam_auth import DataIdentity, require_permission
from governance import service
from governance.schemas import (
    ClassificationPolicyCreateRequest,
    CrossTenantSharePolicyCreateRequest,
    MaskingPreviewRequest,
    MaskingRuleCreateRequest,
    ShareEvaluateRequest,
)

router = APIRouter(prefix="/api/v1/data/governance", tags=["Data Governance"])


@router.post("/classification-policies")
async def create_classification_policy(
    req: ClassificationPolicyCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:governance:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.create_classification_policy(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/classification-policies")
async def list_classification_policies(
    identity: DataIdentity = Depends(require_permission("data:governance:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_classification_policies(session, identity)
    return {"code": "OK", "data": [i.model_dump(mode="json") for i in items], "trace_id": identity.trace_id}


@router.post("/masking-rules")
async def create_masking_rule(
    req: MaskingRuleCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:governance:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.create_masking_rule(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.post("/masking/preview")
async def preview_masking(
    req: MaskingPreviewRequest,
    identity: DataIdentity = Depends(require_permission("data:governance:read")),
    session: AsyncSession = Depends(get_db_session),
):
    masked = await service.preview_masking(session, identity, req)
    return {"code": "OK", "data": {"records": masked}, "trace_id": identity.trace_id}


@router.post("/share-policies")
async def create_share_policy(
    req: CrossTenantSharePolicyCreateRequest,
    identity: DataIdentity = Depends(require_permission("data:governance:manage")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.create_share_policy(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.post("/share-policies/evaluate")
async def evaluate_share_access(
    req: ShareEvaluateRequest,
    identity: DataIdentity = Depends(require_permission("data:governance:read")),
    session: AsyncSession = Depends(get_db_session),
):
    data = await service.evaluate_share_access(session, identity, req)
    return {"code": "OK", "data": data.model_dump(mode="json"), "trace_id": identity.trace_id}


@router.get("/audit-events")
async def list_audit_events(
    identity: DataIdentity = Depends(require_permission("data:governance:read")),
    session: AsyncSession = Depends(get_db_session),
):
    items = await service.list_audit_events(session, identity)
    return {"code": "OK", "data": items, "trace_id": identity.trace_id}
