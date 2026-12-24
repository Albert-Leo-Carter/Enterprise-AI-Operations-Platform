"""Admin governance endpoints for Providers, API Keys, Models, Pricing Versions, Routing, and Quotas."""

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_db_session
from app.core.errors import NotFoundError
from app.core.iam_auth import GatewayIdentity, require_gateway_permission
from app.core.rls import apply_async_ai_rls_context
from app.models.gateway import (
    AIModel,
    AIModelPricingVersion,
    AIModelProvider,
    AIProviderAPIKey,
    AIRoutingPolicy,
    AITenantQuota,
)
from app.schemas.gateway import (
    APIKeyCreateRotateRequest,
    APIKeySummary,
    ApiResponse,
    ModelCreateRequest,
    ModelUpdateRequest,
    PricingVersionCreateRequest,
    ProviderCreateRequest,
    ProviderSummary,
    ProviderUpdateRequest,
    QuotaUpsertRequest,
    RoutingPolicyUpsertRequest,
)
from app.security.crypto import KeyVault
from app.security.ssrf import validate_provider_endpoint
from app.services import registry_service

router = APIRouter(prefix="/ai", tags=["Model Gateway Governance"])


def _serialize_model(m: AIModel, provider_code: str = "") -> dict[str, object]:
    return {
        "model_id": str(m.id),
        "id": str(m.id),
        "provider_id": str(m.provider_id),
        "provider_code": provider_code,
        "model_name": m.model_name,
        "display_name": m.display_name,
        "model_type": m.model_type,
        "endpoint": m.endpoint,
        "protocol": m.protocol,
        "capabilities": m.capabilities,
        "context_window": m.context_window,
        "max_output_tokens": m.max_output_tokens,
        "pricing_config": m.pricing_config,
        "timeout_config": m.timeout_config,
        "rpm_limit": m.rpm_limit,
        "tpm_limit": m.tpm_limit,
        "max_concurrency": m.max_concurrency,
        "status": m.status,
        "health_status": m.health_status,
        "avg_latency_ms": m.avg_latency_ms,
        "created_at": m.created_at.isoformat(),
        "updated_at": m.updated_at.isoformat(),
    }


@router.get("/providers", response_model=ApiResponse[list[ProviderSummary]])
async def list_providers(
    request: Request,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[ProviderSummary]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    providers = (
        await session.scalars(
            select(AIModelProvider)
            .where(AIModelProvider.tenant_id == identity.tenant_id)
            .order_by(AIModelProvider.created_at.desc())
        )
    ).all()
    keys = (
        await session.scalars(
            select(AIProviderAPIKey)
            .where(AIProviderAPIKey.tenant_id == identity.tenant_id, AIProviderAPIKey.status == "ACTIVE")
            .order_by(AIProviderAPIKey.key_version.desc())
        )
    ).all()
    active_key_by_provider: dict[UUID, AIProviderAPIKey] = {}
    for k in keys:
        active_key_by_provider.setdefault(k.provider_id, k)

    items = [
        ProviderSummary(
            id=str(p.id),
            code=p.code,
            name=p.name,
            provider_type=p.provider_type,
            base_url=p.base_url,
            protocol=p.protocol,
            status=p.status,
            health_status=p.health_status,
            last_health_check_at=p.last_health_check_at.isoformat() if p.last_health_check_at else None,
            last_health_message=p.last_health_message,
            active_key_masked=active_key_by_provider[p.id].key_masked if p.id in active_key_by_provider else None,
            active_key_version=active_key_by_provider[p.id].key_version if p.id in active_key_by_provider else None,
            created_at=p.created_at.isoformat(),
            updated_at=p.updated_at.isoformat(),
        )
        for p in providers
    ]
    return ApiResponse(data=items, trace_id=request.state.trace_id)


@router.post("/providers", response_model=ApiResponse[ProviderSummary])
async def create_provider(
    request: Request,
    payload: ProviderCreateRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ProviderSummary]:
    provider, key_row = await registry_service.create_provider(
        session,
        tenant_id=identity.tenant_id,
        actor_user_id=identity.user_id,
        code=payload.code,
        name=payload.name,
        provider_type=payload.provider_type,
        base_url=payload.base_url,
        protocol=payload.protocol,
        default_headers=payload.default_headers,
        api_key=payload.api_key,
        key_name=payload.key_name,
    )
    return ApiResponse(
        data=ProviderSummary(
            id=str(provider.id),
            code=provider.code,
            name=provider.name,
            provider_type=provider.provider_type,
            base_url=provider.base_url,
            protocol=provider.protocol,
            status=provider.status,
            health_status=provider.health_status,
            active_key_masked=key_row.key_masked if key_row else None,
            active_key_version=key_row.key_version if key_row else None,
            created_at=provider.created_at.isoformat(),
            updated_at=provider.updated_at.isoformat(),
        ),
        trace_id=request.state.trace_id,
    )


@router.patch("/providers/{provider_id}", response_model=ApiResponse[ProviderSummary])
async def update_provider(
    request: Request,
    provider_id: UUID,
    payload: ProviderUpdateRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[ProviderSummary]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    p = await session.scalar(
        select(AIModelProvider).where(AIModelProvider.tenant_id == identity.tenant_id, AIModelProvider.id == provider_id)
    )
    if not p:
        raise NotFoundError("Model provider not found")
    if payload.name is not None:
        p.name = payload.name.strip()
    if payload.base_url is not None:
        p.base_url = validate_provider_endpoint(payload.base_url, allow_mock=(p.provider_type == "mock"))
    if payload.status is not None:
        p.status = payload.status
    if payload.default_headers is not None:
        p.default_headers = payload.default_headers
    await session.commit()
    await session.refresh(p)
    return ApiResponse(
        data=ProviderSummary(
            id=str(p.id),
            code=p.code,
            name=p.name,
            provider_type=p.provider_type,
            base_url=p.base_url,
            protocol=p.protocol,
            status=p.status,
            health_status=p.health_status,
            last_health_check_at=p.last_health_check_at.isoformat() if p.last_health_check_at else None,
            last_health_message=p.last_health_message,
            created_at=p.created_at.isoformat(),
            updated_at=p.updated_at.isoformat(),
        ),
        trace_id=request.state.trace_id,
    )


@router.post("/providers/{provider_id}/health-check", response_model=ApiResponse[dict[str, object]])
async def health_check_provider(
    request: Request,
    provider_id: UUID,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    res = await registry_service.run_provider_health_check(
        session, tenant_id=identity.tenant_id, provider_id=provider_id, actor_user_id=identity.user_id
    )
    return ApiResponse(data=res, trace_id=request.state.trace_id)


# --- API Keys (strictly masked responses, MultiFernet rotation & audit) ---
@router.get("/api-keys", response_model=ApiResponse[list[APIKeySummary]])
async def list_api_keys(
    request: Request,
    provider_id: UUID | None = None,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[APIKeySummary]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    providers = {
        p.id: p.code
        for p in (await session.scalars(select(AIModelProvider).where(AIModelProvider.tenant_id == identity.tenant_id))).all()
    }
    stmt = select(AIProviderAPIKey).where(AIProviderAPIKey.tenant_id == identity.tenant_id)
    if provider_id:
        stmt = stmt.where(AIProviderAPIKey.provider_id == provider_id)
    rows = (await session.scalars(stmt.order_by(AIProviderAPIKey.created_at.desc()))).all()
    return ApiResponse(
        data=[
            APIKeySummary(
                id=str(k.id),
                provider_id=str(k.provider_id),
                provider_code=providers.get(k.provider_id, ""),
                key_name=k.key_name,
                key_version=k.key_version,
                encryption_key_id=k.encryption_key_id,
                key_masked=k.key_masked,
                status=k.status,
                last_used_at=k.last_used_at.isoformat() if k.last_used_at else None,
                rotated_at=k.rotated_at.isoformat() if k.rotated_at else None,
                created_at=k.created_at.isoformat(),
            )
            for k in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/api-keys", response_model=ApiResponse[APIKeySummary])
async def create_or_rotate_api_key(
    request: Request,
    payload: APIKeyCreateRotateRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[APIKeySummary]:
    k = await registry_service.add_or_rotate_provider_key(
        session,
        tenant_id=identity.tenant_id,
        provider_id=payload.provider_id,
        actor_user_id=identity.user_id,
        key_name=payload.key_name,
        plaintext_secret=payload.api_key,
    )
    return ApiResponse(
        data=APIKeySummary(
            id=str(k.id),
            provider_id=str(k.provider_id),
            key_name=k.key_name,
            key_version=k.key_version,
            encryption_key_id=k.encryption_key_id,
            key_masked=k.key_masked,
            status=k.status,
            created_at=k.created_at.isoformat(),
        ),
        trace_id=request.state.trace_id,
    )


@router.post("/api-keys/rotate-master", response_model=ApiResponse[dict[str, object]])
async def reencrypt_keys_with_master(
    request: Request,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    vault = KeyVault()
    count = await registry_service.reencrypt_keys_with_primary_master(
        session, tenant_id=identity.tenant_id, actor_user_id=identity.user_id, vault=vault
    )
    return ApiResponse(
        data={"reencrypted_keys": count, "active_encryption_key_id": vault.active_key_id},
        trace_id=request.state.trace_id,
    )


@router.post("/api-keys/{api_key_id}/revoke", response_model=ApiResponse[APIKeySummary])
async def revoke_api_key(
    request: Request,
    api_key_id: UUID,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[APIKeySummary]:
    k = await registry_service.revoke_provider_key(
        session, tenant_id=identity.tenant_id, api_key_id=api_key_id, actor_user_id=identity.user_id
    )
    return ApiResponse(
        data=APIKeySummary(
            id=str(k.id),
            provider_id=str(k.provider_id),
            key_name=k.key_name,
            key_version=k.key_version,
            encryption_key_id=k.encryption_key_id,
            key_masked=k.key_masked,
            status=k.status,
            created_at=k.created_at.isoformat(),
        ),
        trace_id=request.state.trace_id,
    )


# --- Models & Pricing Versions ---
@router.get("/models", response_model=ApiResponse[list[dict[str, object]]])
async def list_models(
    request: Request,
    model_type: str | None = None,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    providers = {
        p.id: p.code
        for p in (await session.scalars(select(AIModelProvider).where(AIModelProvider.tenant_id == identity.tenant_id))).all()
    }
    stmt = select(AIModel).where(AIModel.tenant_id == identity.tenant_id)
    if model_type:
        stmt = stmt.where(AIModel.model_type == model_type.upper())
    rows = (await session.scalars(stmt.order_by(AIModel.created_at.desc()))).all()
    return ApiResponse(
        data=[_serialize_model(m, providers.get(m.provider_id, "")) for m in rows],
        trace_id=request.state.trace_id,
    )


@router.post("/models", response_model=ApiResponse[dict[str, object]])
async def register_model(
    request: Request,
    payload: ModelCreateRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    model, _ = await registry_service.register_model(
        session,
        tenant_id=identity.tenant_id,
        actor_user_id=identity.user_id,
        provider_id=payload.provider_id,
        model_name=payload.model_name,
        display_name=payload.display_name,
        model_type=payload.model_type,
        endpoint=payload.endpoint,
        protocol=payload.protocol,
        capabilities=payload.capabilities.model_dump(),
        context_window=payload.context_window,
        max_output_tokens=payload.max_output_tokens,
        currency=payload.currency,
        input_price_per_1m=payload.input_price_per_1m,
        output_price_per_1m=payload.output_price_per_1m,
        cached_input_price_per_1m=payload.cached_input_price_per_1m,
        timeout_config=payload.timeout_config.model_dump(),
        rpm_limit=payload.rpm_limit,
        tpm_limit=payload.tpm_limit,
        max_concurrency=payload.max_concurrency,
    )
    return ApiResponse(data=_serialize_model(model), trace_id=request.state.trace_id)


@router.patch("/models/{model_id}", response_model=ApiResponse[dict[str, object]])
async def update_model(
    request: Request,
    model_id: UUID,
    payload: ModelUpdateRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    m = await session.scalar(select(AIModel).where(AIModel.tenant_id == identity.tenant_id, AIModel.id == model_id))
    if not m:
        raise NotFoundError("Model not found")
    if payload.display_name is not None:
        m.display_name = payload.display_name.strip()
    if payload.status is not None:
        m.status = payload.status
    if payload.capabilities is not None:
        m.capabilities = payload.capabilities.model_dump()
    if payload.rpm_limit is not None:
        m.rpm_limit = payload.rpm_limit
    if payload.tpm_limit is not None:
        m.tpm_limit = payload.tpm_limit
    if payload.max_concurrency is not None:
        m.max_concurrency = payload.max_concurrency
    if payload.timeout_config is not None:
        m.timeout_config = payload.timeout_config.model_dump()
    await session.commit()
    await session.refresh(m)
    return ApiResponse(data=_serialize_model(m), trace_id=request.state.trace_id)


@router.get("/models/{model_id}/pricing-versions", response_model=ApiResponse[list[dict[str, object]]])
async def list_pricing_versions(
    request: Request,
    model_id: UUID,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIModelPricingVersion)
            .where(AIModelPricingVersion.tenant_id == identity.tenant_id, AIModelPricingVersion.model_id == model_id)
            .order_by(AIModelPricingVersion.version.desc())
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(r.id),
                "model_id": str(r.model_id),
                "version": r.version,
                "currency": r.currency,
                "input_price_per_1m": f"{r.input_price_per_1m:.6f}",
                "output_price_per_1m": f"{r.output_price_per_1m:.6f}",
                "cached_input_price_per_1m": f"{r.cached_input_price_per_1m:.6f}",
                "effective_from": r.effective_from.isoformat(),
                "created_at": r.created_at.isoformat(),
            }
            for r in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/models/{model_id}/pricing-versions", response_model=ApiResponse[dict[str, object]])
async def create_pricing_version(
    request: Request,
    model_id: UUID,
    payload: PricingVersionCreateRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    row = await registry_service.add_pricing_version(
        session,
        tenant_id=identity.tenant_id,
        model_id=model_id,
        actor_user_id=identity.user_id,
        currency=payload.currency,
        input_price_per_1m=payload.input_price_per_1m,
        output_price_per_1m=payload.output_price_per_1m,
        cached_input_price_per_1m=payload.cached_input_price_per_1m,
        effective_from=payload.effective_from,
    )
    return ApiResponse(
        data={
            "id": str(row.id),
            "model_id": str(row.model_id),
            "version": row.version,
            "currency": row.currency,
            "input_price_per_1m": f"{row.input_price_per_1m:.6f}",
            "output_price_per_1m": f"{row.output_price_per_1m:.6f}",
            "cached_input_price_per_1m": f"{row.cached_input_price_per_1m:.6f}",
            "effective_from": row.effective_from.isoformat(),
        },
        trace_id=request.state.trace_id,
    )


# --- Routing Policies ---
@router.get("/routing-policies", response_model=ApiResponse[list[dict[str, object]]])
async def list_routing_policies(
    request: Request,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AIRoutingPolicy)
            .where(AIRoutingPolicy.tenant_id == identity.tenant_id)
            .order_by(AIRoutingPolicy.created_at.desc())
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(r.id),
                "policy_code": r.policy_code,
                "name": r.name,
                "strategy": r.strategy,
                "task_type": r.task_type,
                "required_capabilities": r.required_capabilities,
                "primary_model_id": str(r.primary_model_id) if r.primary_model_id else None,
                "fallback_model_ids": r.fallback_model_ids,
                "max_retries": r.max_retries,
                "timeout_seconds": r.timeout_seconds,
                "is_active": r.is_active,
                "updated_at": r.updated_at.isoformat(),
            }
            for r in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/routing-policies", response_model=ApiResponse[dict[str, object]])
async def upsert_routing_policy(
    request: Request,
    payload: RoutingPolicyUpsertRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    r = await registry_service.upsert_routing_policy(
        session,
        tenant_id=identity.tenant_id,
        policy_code=payload.policy_code,
        name=payload.name,
        strategy=payload.strategy,
        task_type=payload.task_type,
        required_capabilities=payload.required_capabilities,
        primary_model_id=payload.primary_model_id,
        fallback_model_ids=payload.fallback_model_ids,
        max_retries=payload.max_retries,
        timeout_seconds=payload.timeout_seconds,
        is_active=payload.is_active,
    )
    return ApiResponse(
        data={
            "id": str(r.id),
            "policy_code": r.policy_code,
            "name": r.name,
            "strategy": r.strategy,
            "task_type": r.task_type,
            "required_capabilities": r.required_capabilities,
            "primary_model_id": str(r.primary_model_id) if r.primary_model_id else None,
            "fallback_model_ids": r.fallback_model_ids,
            "max_retries": r.max_retries,
            "timeout_seconds": r.timeout_seconds,
            "is_active": r.is_active,
        },
        trace_id=request.state.trace_id,
    )


# --- Quotas ---
@router.get("/quotas", response_model=ApiResponse[list[dict[str, object]]])
async def list_quotas(
    request: Request,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:read")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[list[dict[str, object]]]:
    await apply_async_ai_rls_context(session, identity.tenant_id)
    rows = (
        await session.scalars(
            select(AITenantQuota)
            .where(AITenantQuota.tenant_id == identity.tenant_id)
            .order_by(AITenantQuota.scope_type.asc())
        )
    ).all()
    return ApiResponse(
        data=[
            {
                "id": str(q.id),
                "scope_type": q.scope_type,
                "scope_id": q.scope_id,
                "rpm_limit": q.rpm_limit,
                "tpm_limit": q.tpm_limit,
                "max_concurrency": q.max_concurrency,
                "max_request_bytes": q.max_request_bytes,
                "daily_budget_amount": f"{q.daily_budget_amount:.6f}" if q.daily_budget_amount is not None else None,
                "monthly_budget_amount": f"{q.monthly_budget_amount:.6f}" if q.monthly_budget_amount is not None else None,
                "budget_currency": q.budget_currency,
                "is_active": q.is_active,
                "updated_at": q.updated_at.isoformat(),
            }
            for q in rows
        ],
        trace_id=request.state.trace_id,
    )


@router.post("/quotas", response_model=ApiResponse[dict[str, object]])
async def upsert_quota(
    request: Request,
    payload: QuotaUpsertRequest,
    identity: GatewayIdentity = Depends(require_gateway_permission("ai:model:manage")),
    session: AsyncSession = Depends(get_db_session),
) -> ApiResponse[dict[str, object]]:
    resolved_scope_id = payload.scope_id or str(identity.tenant_id)
    q = await registry_service.upsert_quota(
        session,
        tenant_id=identity.tenant_id,
        scope_type=payload.scope_type,
        scope_id=resolved_scope_id,
        rpm_limit=payload.rpm_limit,
        tpm_limit=payload.tpm_limit,
        max_concurrency=payload.max_concurrency,
        max_request_bytes=payload.max_request_bytes,
        daily_budget_amount=payload.daily_budget_amount,
        monthly_budget_amount=payload.monthly_budget_amount,
        budget_currency=payload.budget_currency,
        is_active=payload.is_active,
    )
    return ApiResponse(
        data={
            "id": str(q.id),
            "scope_type": q.scope_type,
            "scope_id": q.scope_id,
            "rpm_limit": q.rpm_limit,
            "tpm_limit": q.tpm_limit,
            "max_concurrency": q.max_concurrency,
            "max_request_bytes": q.max_request_bytes,
            "daily_budget_amount": f"{q.daily_budget_amount:.6f}" if q.daily_budget_amount is not None else None,
            "monthly_budget_amount": f"{q.monthly_budget_amount:.6f}" if q.monthly_budget_amount is not None else None,
            "budget_currency": q.budget_currency,
            "is_active": q.is_active,
        },
        trace_id=request.state.trace_id,
    )
