"""Registry & governance service for Providers, API Keys, Models, Pricing Versions, Routing, and Quotas."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.adapters import ProviderConnectionConfig, get_provider_adapter
from app.core.config import get_settings
from app.core.errors import ConflictError, NotFoundError, ValidationGatewayError
from app.core.rls import apply_async_ai_rls_context
from app.models.gateway import (
    AIKeyAccessAudit,
    AIModel,
    AIModelPricingVersion,
    AIModelProvider,
    AIProviderAPIKey,
    AIRoutingPolicy,
    AITenantQuota,
)
from app.security.crypto import KeyVault, mask_api_key
from app.security.ssrf import validate_provider_endpoint


async def create_provider(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    code: str,
    name: str,
    provider_type: str,
    base_url: str,
    protocol: str | None = None,
    default_headers: dict[str, str] | None = None,
    api_key: str | None = None,
    key_name: str = "primary",
    vault: KeyVault | None = None,
) -> tuple[AIModelProvider, AIProviderAPIKey | None]:
    await apply_async_ai_rls_context(session, tenant_id)
    ptype = provider_type.strip().lower()
    get_provider_adapter(ptype)  # validates supported provider type

    settings = get_settings()
    if ptype == "mock" and not settings.ALLOW_MOCK_PROVIDER:
        raise ValidationGatewayError("Mock provider is disabled in this environment")

    validated_url = validate_provider_endpoint(base_url, allow_mock=(ptype == "mock"))
    existing = await session.scalar(
        select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id, AIModelProvider.code == code.strip())
    )
    if existing:
        raise ConflictError(f"Provider code '{code}' already exists in this tenant")

    provider = AIModelProvider(
        tenant_id=tenant_id,
        code=code.strip(),
        name=name.strip(),
        provider_type=ptype,
        base_url=validated_url,
        protocol=(protocol or ptype).strip().lower(),
        default_headers=default_headers or {},
        status="ACTIVE",
        health_status="HEALTHY" if ptype == "mock" else "UNKNOWN",
        created_by=actor_user_id,
    )
    session.add(provider)
    await session.flush()

    key_row: AIProviderAPIKey | None = None
    if api_key:
        key_row = await add_or_rotate_provider_key(
            session,
            tenant_id=tenant_id,
            provider_id=provider.id,
            actor_user_id=actor_user_id,
            key_name=key_name,
            plaintext_secret=api_key,
            vault=vault,
            commit=False,
        )

    await session.commit()
    await session.refresh(provider)
    return provider, key_row


async def add_or_rotate_provider_key(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    provider_id: UUID,
    actor_user_id: UUID,
    key_name: str,
    plaintext_secret: str,
    vault: KeyVault | None = None,
    commit: bool = True,
) -> AIProviderAPIKey:
    await apply_async_ai_rls_context(session, tenant_id)
    provider = await session.scalar(
        select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id, AIModelProvider.id == provider_id)
    )
    if not provider:
        raise NotFoundError("Model provider not found")

    kv = vault or KeyVault()
    now = datetime.now(timezone.utc)

    # Mark existing ACTIVE keys for this provider as ROTATED
    active_keys = (
        await session.scalars(
            select(AIProviderAPIKey).where(
                AIProviderAPIKey.tenant_id == tenant_id,
                AIProviderAPIKey.provider_id == provider_id,
                AIProviderAPIKey.status == "ACTIVE",
            )
        )
    ).all()
    action = "ROTATED" if active_keys else "CREATED"
    for old in active_keys:
        old.status = "ROTATED"
        old.rotated_at = now

    max_ver = await session.scalar(
        select(func.coalesce(func.max(AIProviderAPIKey.key_version), 0)).where(
            AIProviderAPIKey.tenant_id == tenant_id,
            AIProviderAPIKey.provider_id == provider_id,
        )
    )
    next_ver = int(max_ver or 0) + 1

    new_key = AIProviderAPIKey(
        tenant_id=tenant_id,
        provider_id=provider_id,
        key_name=key_name.strip() or f"v{next_ver}",
        key_version=next_ver,
        encryption_key_id=kv.active_key_id,
        encrypted_secret=kv.encrypt(plaintext_secret),
        key_masked=mask_api_key(plaintext_secret),
        status="ACTIVE",
        created_by=actor_user_id,
    )
    session.add(new_key)
    await session.flush()

    session.add(
        AIKeyAccessAudit(
            tenant_id=tenant_id,
            provider_id=provider_id,
            api_key_id=new_key.id,
            actor_user_id=actor_user_id,
            action=action,
            detail=f"version={next_ver} masked={new_key.key_masked}",
        )
    )
    if commit:
        await session.commit()
        await session.refresh(new_key)
    return new_key


async def reencrypt_keys_with_primary_master(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    vault: KeyVault,
) -> int:
    """Re-encrypt all active/rotated provider keys under the newest MultiFernet primary key."""
    await apply_async_ai_rls_context(session, tenant_id)
    rows = (
        await session.scalars(
            select(AIProviderAPIKey).where(
                AIProviderAPIKey.tenant_id == tenant_id,
                AIProviderAPIKey.status.in_(["ACTIVE", "ROTATED"]),
            )
        )
    ).all()
    rotated_count = 0
    for row in rows:
        row.encrypted_secret = vault.rotate_ciphertext(row.encrypted_secret)
        row.encryption_key_id = vault.active_key_id
        session.add(
            AIKeyAccessAudit(
                tenant_id=tenant_id,
                provider_id=row.provider_id,
                api_key_id=row.id,
                actor_user_id=actor_user_id,
                action="MASTER_REENCRYPTED",
                detail=f"encryption_key_id={vault.active_key_id}",
            )
        )
        rotated_count += 1
    await session.commit()
    return rotated_count


async def revoke_provider_key(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    api_key_id: UUID,
    actor_user_id: UUID,
) -> AIProviderAPIKey:
    await apply_async_ai_rls_context(session, tenant_id)
    key_row = await session.scalar(
        select(AIProviderAPIKey).where(AIProviderAPIKey.tenant_id == tenant_id, AIProviderAPIKey.id == api_key_id)
    )
    if not key_row:
        raise NotFoundError("API key not found")
    key_row.status = "REVOKED"
    session.add(
        AIKeyAccessAudit(
            tenant_id=tenant_id,
            provider_id=key_row.provider_id,
            api_key_id=key_row.id,
            actor_user_id=actor_user_id,
            action="REVOKED",
            detail=f"version={key_row.key_version} masked={key_row.key_masked}",
        )
    )
    await session.commit()
    await session.refresh(key_row)
    return key_row


_KEY_LAST_USED_THROTTLE_SECONDS = 60


async def decrypt_active_provider_key(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    provider_id: UUID,
    actor_user_id: UUID,
    request_id: str,
    allow_missing_for_local: bool = False,
    vault: KeyVault | None = None,
    commit: bool = True,
) -> str:
    """Decrypt active provider key in a short transaction and release DB row locks immediately (MGW-01)."""
    await apply_async_ai_rls_context(session, tenant_id)
    key_row = await session.scalar(
        select(AIProviderAPIKey)
        .where(
            AIProviderAPIKey.tenant_id == tenant_id,
            AIProviderAPIKey.provider_id == provider_id,
            AIProviderAPIKey.status == "ACTIVE",
        )
        .order_by(AIProviderAPIKey.key_version.desc())
        .limit(1)
    )
    if not key_row:
        if commit and session.in_transaction():
            await session.commit()
        if allow_missing_for_local:
            return ""
        raise NotFoundError("No ACTIVE API key configured for this model provider")
    kv = vault or KeyVault()
    secret = kv.decrypt(key_row.encrypted_secret)
    now = datetime.now(timezone.utc)
    prev_used = key_row.last_used_at
    if prev_used is not None and prev_used.tzinfo is None:
        prev_used = prev_used.replace(tzinfo=timezone.utc)
    if prev_used is None or (now - prev_used) >= timedelta(seconds=_KEY_LAST_USED_THROTTLE_SECONDS):
        key_row.last_used_at = now
    session.add(
        AIKeyAccessAudit(
            tenant_id=tenant_id,
            provider_id=provider_id,
            api_key_id=key_row.id,
            actor_user_id=actor_user_id,
            action="DECRYPTED_FOR_CALL",
            request_id=request_id,
            detail=f"version={key_row.key_version}",
        )
    )
    if commit:
        await session.commit()
    else:
        await session.flush()
    return secret


async def register_model(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    provider_id: UUID,
    model_name: str,
    display_name: str,
    model_type: str,
    endpoint: str | None,
    protocol: str | None,
    capabilities: dict[str, bool],
    context_window: int,
    max_output_tokens: int,
    currency: str,
    input_price_per_1m: Decimal,
    output_price_per_1m: Decimal,
    cached_input_price_per_1m: Decimal,
    timeout_config: dict[str, float] | None = None,
    rpm_limit: int = 120,
    tpm_limit: int = 200000,
    max_concurrency: int = 20,
) -> tuple[AIModel, AIModelPricingVersion]:
    await apply_async_ai_rls_context(session, tenant_id)
    provider = await session.scalar(
        select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id, AIModelProvider.id == provider_id)
    )
    if not provider:
        raise NotFoundError("Referenced model provider not found in tenant")

    resolved_endpoint = validate_provider_endpoint(
        endpoint or provider.base_url, allow_mock=(provider.provider_type == "mock")
    )
    dup = await session.scalar(
        select(AIModel).where(
            AIModel.tenant_id == tenant_id,
            AIModel.provider_id == provider_id,
            AIModel.model_name == model_name.strip(),
        )
    )
    if dup:
        raise ConflictError(f"Model '{model_name}' already registered under provider '{provider.code}'")

    default_caps = {
        "chat": model_type.upper() == "CHAT",
        "streaming": model_type.upper() == "CHAT",
        "embedding": model_type.upper() == "EMBEDDING",
        "reranking": model_type.upper() == "RERANK",
        "vision": False,
        "tool_calling": False,
        "structured_output": False,
    }
    merged_caps = {**default_caps, **{k: bool(v) for k, v in capabilities.items()}}
    pricing_cfg = {
        "currency": currency.upper(),
        "input_price_per_1m": str(input_price_per_1m),
        "output_price_per_1m": str(output_price_per_1m),
        "cached_input_price_per_1m": str(cached_input_price_per_1m),
        "version": 1,
    }
    timeout_cfg = timeout_config or {"connect_seconds": 5.0, "read_seconds": 30.0}

    model = AIModel(
        tenant_id=tenant_id,
        provider_id=provider_id,
        model_name=model_name.strip(),
        display_name=display_name.strip(),
        model_type=model_type.upper(),
        endpoint=resolved_endpoint,
        protocol=(protocol or provider.protocol).lower(),
        capabilities=merged_caps,
        context_window=context_window,
        max_output_tokens=max_output_tokens,
        pricing_config=pricing_cfg,
        timeout_config=timeout_cfg,
        rpm_limit=rpm_limit,
        tpm_limit=tpm_limit,
        max_concurrency=max_concurrency,
        status="ACTIVE",
        health_status="HEALTHY" if provider.provider_type == "mock" else provider.health_status,
    )
    session.add(model)
    await session.flush()

    pricing_ver = AIModelPricingVersion(
        tenant_id=tenant_id,
        model_id=model.id,
        version=1,
        currency=currency.upper(),
        input_price_per_1m=input_price_per_1m,
        output_price_per_1m=output_price_per_1m,
        cached_input_price_per_1m=cached_input_price_per_1m,
        effective_from=datetime.now(timezone.utc),
        created_by=actor_user_id,
    )
    session.add(pricing_ver)
    await session.commit()
    await session.refresh(model)
    await session.refresh(pricing_ver)
    return model, pricing_ver


async def add_pricing_version(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    model_id: UUID,
    actor_user_id: UUID,
    currency: str,
    input_price_per_1m: Decimal,
    output_price_per_1m: Decimal,
    cached_input_price_per_1m: Decimal,
    effective_from: datetime | None = None,
) -> AIModelPricingVersion:
    await apply_async_ai_rls_context(session, tenant_id)
    model = await session.scalar(select(AIModel).where(AIModel.tenant_id == tenant_id, AIModel.id == model_id))
    if not model:
        raise NotFoundError("Model not found")
    max_ver = await session.scalar(
        select(func.coalesce(func.max(AIModelPricingVersion.version), 0)).where(
            AIModelPricingVersion.tenant_id == tenant_id,
            AIModelPricingVersion.model_id == model_id,
        )
    )
    next_ver = int(max_ver or 0) + 1
    now = datetime.now(timezone.utc)
    resolved_eff = effective_from or now
    if resolved_eff.tzinfo is None:
        resolved_eff = resolved_eff.replace(tzinfo=timezone.utc)
    row = AIModelPricingVersion(
        tenant_id=tenant_id,
        model_id=model_id,
        version=next_ver,
        currency=currency.upper(),
        input_price_per_1m=input_price_per_1m,
        output_price_per_1m=output_price_per_1m,
        cached_input_price_per_1m=cached_input_price_per_1m,
        effective_from=resolved_eff,
        created_by=actor_user_id,
    )
    if resolved_eff <= now:
        model.pricing_config = {
            "currency": currency.upper(),
            "input_price_per_1m": str(input_price_per_1m),
            "output_price_per_1m": str(output_price_per_1m),
            "cached_input_price_per_1m": str(cached_input_price_per_1m),
            "version": next_ver,
        }
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def upsert_routing_policy(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    policy_code: str,
    name: str,
    strategy: str,
    task_type: str | None,
    required_capabilities: list[str],
    primary_model_id: UUID | None,
    fallback_model_ids: list[str],
    max_retries: int,
    timeout_seconds: int,
    is_active: bool = True,
) -> AIRoutingPolicy:
    await apply_async_ai_rls_context(session, tenant_id)
    existing = await session.scalar(
        select(AIRoutingPolicy).where(
            AIRoutingPolicy.tenant_id == tenant_id,
            AIRoutingPolicy.policy_code == policy_code.strip(),
        )
    )
    if existing:
        existing.name = name.strip()
        existing.strategy = strategy.upper()
        existing.task_type = task_type
        existing.required_capabilities = required_capabilities
        existing.primary_model_id = primary_model_id
        existing.fallback_model_ids = fallback_model_ids
        existing.max_retries = max_retries
        existing.timeout_seconds = timeout_seconds
        existing.is_active = is_active
        await session.commit()
        await session.refresh(existing)
        return existing

    row = AIRoutingPolicy(
        tenant_id=tenant_id,
        policy_code=policy_code.strip(),
        name=name.strip(),
        strategy=strategy.upper(),
        task_type=task_type,
        required_capabilities=required_capabilities,
        primary_model_id=primary_model_id,
        fallback_model_ids=fallback_model_ids,
        max_retries=max_retries,
        timeout_seconds=timeout_seconds,
        is_active=is_active,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def upsert_quota(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    scope_type: str,
    scope_id: str,
    rpm_limit: int,
    tpm_limit: int,
    max_concurrency: int,
    max_request_bytes: int,
    daily_budget_amount: Decimal | None,
    monthly_budget_amount: Decimal | None,
    budget_currency: str,
    is_active: bool = True,
) -> AITenantQuota:
    await apply_async_ai_rls_context(session, tenant_id)
    st = scope_type.upper()
    existing = await session.scalar(
        select(AITenantQuota).where(
            AITenantQuota.tenant_id == tenant_id,
            AITenantQuota.scope_type == st,
            AITenantQuota.scope_id == scope_id,
        )
    )
    if existing:
        existing.rpm_limit = rpm_limit
        existing.tpm_limit = tpm_limit
        existing.max_concurrency = max_concurrency
        existing.max_request_bytes = max_request_bytes
        existing.daily_budget_amount = daily_budget_amount
        existing.monthly_budget_amount = monthly_budget_amount
        existing.budget_currency = budget_currency.upper()
        existing.is_active = is_active
        await session.commit()
        await session.refresh(existing)
        return existing

    row = AITenantQuota(
        tenant_id=tenant_id,
        scope_type=st,
        scope_id=scope_id,
        rpm_limit=rpm_limit,
        tpm_limit=tpm_limit,
        max_concurrency=max_concurrency,
        max_request_bytes=max_request_bytes,
        daily_budget_amount=daily_budget_amount,
        monthly_budget_amount=monthly_budget_amount,
        budget_currency=budget_currency.upper(),
        is_active=is_active,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row


async def run_provider_health_check(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    provider_id: UUID,
    actor_user_id: UUID,
    vault: KeyVault | None = None,
) -> dict[str, object]:
    await apply_async_ai_rls_context(session, tenant_id)
    provider = await session.scalar(
        select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id, AIModelProvider.id == provider_id)
    )
    if not provider:
        raise NotFoundError("Model provider not found")

    provider_type = provider.provider_type
    provider_base_url = provider.base_url
    provider_headers = dict(provider.default_headers or {})
    provider_code = provider.code
    api_key = await decrypt_active_provider_key(
        session,
        tenant_id=tenant_id,
        provider_id=provider_id,
        actor_user_id=actor_user_id,
        request_id="health-check",
        allow_missing_for_local=provider_type in ("mock", "ollama", "vllm"),
        vault=vault,
        commit=True,
    )
    adapter = get_provider_adapter(provider_type)
    result = await adapter.health_check(
        ProviderConnectionConfig(
            provider_type=provider_type,
            endpoint=provider_base_url,
            model_name="health-probe",
            api_key=api_key,
            default_headers=provider_headers,
            connect_timeout=5.0,
            read_timeout=10.0,
        )
    )
    await apply_async_ai_rls_context(session, tenant_id)
    provider = await session.scalar(
        select(AIModelProvider).where(AIModelProvider.tenant_id == tenant_id, AIModelProvider.id == provider_id)
    )
    if not provider:
        raise NotFoundError("Model provider not found")
    provider.health_status = result.status
    provider.last_health_check_at = datetime.now(timezone.utc)
    provider.last_health_message = result.message[:500]

    # Propagate health status to active models of this provider
    models = (
        await session.scalars(
            select(AIModel).where(AIModel.tenant_id == tenant_id, AIModel.provider_id == provider_id)
        )
    ).all()
    for m in models:
        m.health_status = result.status
        if result.healthy and result.latency_ms > 0:
            m.avg_latency_ms = result.latency_ms

    await session.commit()
    return {
        "provider_id": str(provider.id),
        "provider_code": provider_code,
        "healthy": result.healthy,
        "status": result.status,
        "latency_ms": result.latency_ms,
        "message": result.message,
    }
