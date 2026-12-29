"""Service layer for `data/governance/` (classification, masking, cross-tenant share evaluation & append-only audit)."""

from __future__ import annotations

import re
from datetime import timezone
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import attach_monorepo_packages
from app.core.errors import BadRequestError, ConflictError
from app.core.iam_auth import DataIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.telemetry.metrics import DATA_GOVERNANCE_EVENTS_TOTAL
from governance.masking import apply_masking_rules_to_record
from governance.models import ClassificationPolicy, CrossTenantSharePolicy, GovernanceAuditEvent, MaskingRule
from governance.schemas import (
    ClassificationPolicyCreateRequest,
    ClassificationPolicyResponse,
    CrossTenantSharePolicyCreateRequest,
    CrossTenantSharePolicyResponse,
    MaskingPreviewRequest,
    MaskingRuleCreateRequest,
    MaskingRuleResponse,
    ShareEvaluateRequest,
    ShareEvaluateResponse,
)

attach_monorepo_packages()

from eaop_platform_core.redaction import mask_pii_dict  # noqa: E402


async def _record_audit(
    session: AsyncSession,
    *,
    identity: DataIdentity,
    event_type: str,
    resource_type: str,
    resource_id: str,
    decision: str,
    details: dict[str, Any],
) -> None:
    ev = GovernanceAuditEvent(
        tenant_id=identity.tenant_id,
        event_type=event_type,
        resource_type=resource_type,
        resource_id=resource_id,
        actor_id=identity.user_id,
        decision=decision,
        details_redacted_json=mask_pii_dict(details),
        trace_id=identity.trace_id,
        created_at=utcnow(),
    )
    session.add(ev)
    DATA_GOVERNANCE_EVENTS_TOTAL.labels(event_type=event_type, decision=decision).inc()


async def create_classification_policy(
    session: AsyncSession,
    identity: DataIdentity,
    req: ClassificationPolicyCreateRequest,
) -> ClassificationPolicyResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    try:
        re.compile(req.field_pattern)
    except re.error as exc:
        raise BadRequestError(f"Invalid regex field_pattern: {exc}") from exc

    existing = (
        await session.execute(
            select(ClassificationPolicy).where(
                ClassificationPolicy.tenant_id == identity.tenant_id,
                ClassificationPolicy.policy_code == req.policy_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Classification policy '{req.policy_code}' already exists")

    now = utcnow()
    row = ClassificationPolicy(
        tenant_id=identity.tenant_id,
        policy_code=req.policy_code,
        name=req.name,
        field_pattern=req.field_pattern,
        sensitivity_level=req.sensitivity_level,
        pii_tag=req.pii_tag,
        default_masking_strategy=req.default_masking_strategy,
        enabled=True,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    await _record_audit(
        session,
        identity=identity,
        event_type="CLASSIFICATION_POLICY_CREATED",
        resource_type="classification_policy",
        resource_id=str(row.id),
        decision="RECORDED",
        details={"policy_code": row.policy_code, "sensitivity_level": row.sensitivity_level, "pii_tag": row.pii_tag},
    )
    await session.commit()
    await session.refresh(row)
    return ClassificationPolicyResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        policy_code=row.policy_code,
        name=row.name,
        field_pattern=row.field_pattern,
        sensitivity_level=row.sensitivity_level,
        pii_tag=row.pii_tag,
        default_masking_strategy=row.default_masking_strategy,
        enabled=row.enabled,
        created_by=row.created_by,
        created_at=row.created_at,
    )


async def list_classification_policies(
    session: AsyncSession,
    identity: DataIdentity,
) -> list[ClassificationPolicyResponse]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(ClassificationPolicy).order_by(ClassificationPolicy.created_at.desc())
    if not identity.is_hq_supervisory:
        stmt = stmt.where(ClassificationPolicy.tenant_id == identity.tenant_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        ClassificationPolicyResponse(
            id=r.id,
            tenant_id=r.tenant_id,
            policy_code=r.policy_code,
            name=r.name,
            field_pattern=r.field_pattern,
            sensitivity_level=r.sensitivity_level,
            pii_tag=r.pii_tag,
            default_masking_strategy=r.default_masking_strategy,
            enabled=r.enabled,
            created_by=r.created_by,
            created_at=r.created_at,
        )
        for r in rows
    ]


async def create_masking_rule(
    session: AsyncSession,
    identity: DataIdentity,
    req: MaskingRuleCreateRequest,
) -> MaskingRuleResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    existing = (
        await session.execute(
            select(MaskingRule).where(
                MaskingRule.tenant_id == identity.tenant_id,
                MaskingRule.rule_code == req.rule_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Masking rule '{req.rule_code}' already exists")

    now = utcnow()
    row = MaskingRule(
        tenant_id=identity.tenant_id,
        rule_code=req.rule_code,
        name=req.name,
        target_field=req.target_field.strip().lower(),
        strategy=req.strategy,
        exempt_roles_json=list(dict.fromkeys(req.exempt_roles)),
        enabled=True,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    await _record_audit(
        session,
        identity=identity,
        event_type="MASKING_RULE_CREATED",
        resource_type="masking_rule",
        resource_id=str(row.id),
        decision="RECORDED",
        details={"rule_code": row.rule_code, "target_field": row.target_field, "strategy": row.strategy},
    )
    await session.commit()
    await session.refresh(row)
    return MaskingRuleResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        rule_code=row.rule_code,
        name=row.name,
        target_field=row.target_field,
        strategy=row.strategy,
        exempt_roles=list(row.exempt_roles_json or []),
        enabled=row.enabled,
        created_by=row.created_by,
        created_at=row.created_at,
    )


async def preview_masking(
    session: AsyncSession,
    identity: DataIdentity,
    req: MaskingPreviewRequest,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(MaskingRule).where(MaskingRule.enabled.is_(True))
    if not identity.is_hq_supervisory:
        stmt = stmt.where(MaskingRule.tenant_id == identity.tenant_id)
    rules = (await session.execute(stmt)).scalars().all()
    field_strategies = {r.target_field.lower(): r.strategy for r in rules}
    exempt_roles = {r.target_field.lower(): list(r.exempt_roles_json or []) for r in rules}
    return [
        apply_masking_rules_to_record(
            rec,
            field_strategies=field_strategies,
            caller_roles=identity.roles,
            rule_exempt_roles=exempt_roles,
        )
        for rec in req.records
    ]


async def create_share_policy(
    session: AsyncSession,
    identity: DataIdentity,
    req: CrossTenantSharePolicyCreateRequest,
) -> CrossTenantSharePolicyResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    if req.target_tenant_id == identity.tenant_id:
        raise BadRequestError("Cross-tenant share policy target_tenant_id must differ from owner tenant_id")

    existing = (
        await session.execute(
            select(CrossTenantSharePolicy).where(
                CrossTenantSharePolicy.tenant_id == identity.tenant_id,
                CrossTenantSharePolicy.policy_code == req.policy_code,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        raise ConflictError(f"Share policy '{req.policy_code}' already exists")

    now = utcnow()
    row = CrossTenantSharePolicy(
        tenant_id=identity.tenant_id,
        policy_code=req.policy_code,
        asset_qualified_name=req.asset_qualified_name.strip().lower(),
        target_tenant_id=req.target_tenant_id,
        allowed_fields_json=list(dict.fromkeys(f.strip().lower() for f in req.allowed_fields)),
        require_masking=req.require_masking,
        purpose=req.purpose,
        status="ACTIVE",
        expires_at=req.expires_at,
        created_by=identity.user_id,
        created_at=now,
        updated_at=now,
    )
    session.add(row)
    await session.flush()
    await _record_audit(
        session,
        identity=identity,
        event_type="SHARE_POLICY_CREATED",
        resource_type="share_policy",
        resource_id=str(row.id),
        decision="RECORDED",
        details={
            "policy_code": row.policy_code,
            "asset_qualified_name": row.asset_qualified_name,
            "target_tenant_id": str(row.target_tenant_id),
            "require_masking": row.require_masking,
        },
    )
    await session.commit()
    await session.refresh(row)
    return CrossTenantSharePolicyResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        policy_code=row.policy_code,
        asset_qualified_name=row.asset_qualified_name,
        target_tenant_id=row.target_tenant_id,
        allowed_fields=list(row.allowed_fields_json or []),
        require_masking=row.require_masking,
        purpose=row.purpose,
        status=row.status,
        expires_at=row.expires_at,
        created_by=row.created_by,
        created_at=row.created_at,
    )


async def evaluate_share_access(
    session: AsyncSession,
    identity: DataIdentity,
    req: ShareEvaluateRequest,
) -> ShareEvaluateResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    qname = req.asset_qualified_name.strip().lower()
    requested = [f.strip().lower() for f in req.requested_fields]

    stmt = select(CrossTenantSharePolicy).where(
        CrossTenantSharePolicy.asset_qualified_name == qname,
        CrossTenantSharePolicy.target_tenant_id == req.target_tenant_id,
        CrossTenantSharePolicy.status == "ACTIVE",
    )
    if not identity.is_hq_supervisory:
        stmt = stmt.where(CrossTenantSharePolicy.tenant_id == identity.tenant_id)
    policies = list((await session.execute(stmt)).scalars().all())

    now = utcnow()
    valid_policies = []
    for p in policies:
        exp = p.expires_at
        if exp is not None:
            if exp.tzinfo is None:
                exp = exp.replace(tzinfo=timezone.utc)
            if exp <= now:
                continue
        valid_policies.append(p)

    if not valid_policies:
        res = ShareEvaluateResponse(
            allowed=False,
            decision="DENY",
            reason="No active non-expired cross-tenant share policy authorizes this access",
            denied_fields=requested,
        )
    else:
        matched = valid_policies[0]
        allowed_set = set(matched.allowed_fields_json or [])
        approved = [f for f in requested if f in allowed_set]
        denied = [f for f in requested if f not in allowed_set]
        if denied:
            res = ShareEvaluateResponse(
                allowed=False,
                decision="DENY",
                reason=f"Requested fields not permitted by share policy '{matched.policy_code}': {denied}",
                matched_policy_code=matched.policy_code,
                approved_fields=approved,
                denied_fields=denied,
                require_masking=matched.require_masking,
            )
        else:
            res = ShareEvaluateResponse(
                allowed=True,
                decision="ALLOW",
                reason=f"Authorized by active share policy '{matched.policy_code}'",
                matched_policy_code=matched.policy_code,
                approved_fields=approved,
                denied_fields=[],
                require_masking=matched.require_masking,
            )

    if not identity.is_hq_supervisory:
        await _record_audit(
            session,
            identity=identity,
            event_type="SHARE_ACCESS_EVALUATED",
            resource_type="share_policy",
            resource_id=res.matched_policy_code or qname,
            decision=res.decision,
            details={
                "asset_qualified_name": qname,
                "target_tenant_id": str(req.target_tenant_id),
                "requested_fields": requested,
                "reason": res.reason,
            },
        )
        await session.commit()
    return res


async def list_audit_events(
    session: AsyncSession,
    identity: DataIdentity,
) -> list[dict[str, Any]]:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    stmt = select(GovernanceAuditEvent).order_by(GovernanceAuditEvent.created_at.desc()).limit(200)
    if not identity.is_hq_supervisory:
        stmt = stmt.where(GovernanceAuditEvent.tenant_id == identity.tenant_id)
    rows = (await session.execute(stmt)).scalars().all()
    return [
        {
            "id": str(r.id),
            "tenant_id": str(r.tenant_id),
            "event_type": r.event_type,
            "resource_type": r.resource_type,
            "resource_id": r.resource_id,
            "actor_id": str(r.actor_id),
            "decision": r.decision,
            "details": r.details_redacted_json or {},
            "trace_id": r.trace_id,
            "created_at": r.created_at.isoformat(),
        }
        for r in rows
    ]
