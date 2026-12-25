"""Agent Registry, Versioning, and Tool Registry service (tenant-isolated with PG16 FORCE RLS)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import ConflictError, NotFoundError, ValidationAgentError
from app.core.rls import apply_async_agent_rls_context
from app.core.security import assert_no_secrets_in_prompt, validate_tool_endpoint
from app.models.agent import AgentDefinition, AgentTool, AgentVersion

ALLOWED_AGENT_TYPES = frozenset({"SINGLE_REACT", "WORKFLOW_AGENT"})
ALLOWED_TOOL_TYPES = frozenset({"FUNCTION_CALLING", "INTERNAL_REST", "MCP"})
ALLOWED_RISK_LEVELS = frozenset({"LOW", "MEDIUM", "HIGH"})


def _normalize_agent_config(cfg: dict[str, Any] | None) -> dict[str, Any]:
    raw = cfg or {}
    max_steps = int(raw.get("max_steps", 12))
    timeout_seconds = int(raw.get("timeout_seconds", 120))
    max_context_messages = int(raw.get("max_context_messages", 20))
    max_token_budget = int(raw.get("max_token_budget", 16000))
    if not (1 <= max_steps <= 50):
        raise ValidationAgentError("configuration.max_steps must be between 1 and 50")
    if not (5 <= timeout_seconds <= 1800):
        raise ValidationAgentError("configuration.timeout_seconds must be between 5 and 1800")
    if not (2 <= max_context_messages <= 100):
        raise ValidationAgentError("configuration.max_context_messages must be between 2 and 100")
    if not (256 <= max_token_budget <= 200000):
        raise ValidationAgentError("configuration.max_token_budget must be between 256 and 200000")
    return {
        "max_steps": max_steps,
        "timeout_seconds": timeout_seconds,
        "max_context_messages": max_context_messages,
        "max_token_budget": max_token_budget,
        "memory_enabled": bool(raw.get("memory_enabled", True)),
        "require_approval_for_high_risk": bool(raw.get("require_approval_for_high_risk", True)),
    }


def _normalize_model_policy(policy: dict[str, Any] | None) -> dict[str, Any]:
    raw = policy or {}
    strategy = str(raw.get("routing_strategy", "EXPLICIT")).upper()
    return {
        "routing_strategy": strategy,
        "model_name": str(raw.get("model_name") or "").strip() or None,
        "policy_code": str(raw.get("policy_code") or "").strip() or None,
        "temperature": float(raw.get("temperature", 0.2)),
        "max_tokens": int(raw["max_tokens"]) if raw.get("max_tokens") is not None else 1024,
    }


async def register_agent(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    application_id: str,
    agent_code: str,
    agent_name: str,
    description: str,
    agent_type: str,
    system_prompt: str,
    system_prompt_version: str,
    model_policy: dict[str, Any],
    tool_permissions: list[str],
    configuration: dict[str, Any],
    status: str = "ACTIVE",
) -> tuple[AgentDefinition, AgentVersion]:
    await apply_async_agent_rls_context(session, tenant_id)
    code = agent_code.strip()
    atype = agent_type.strip().upper()
    if atype not in ALLOWED_AGENT_TYPES:
        raise ValidationAgentError(f"Unsupported agent_type '{agent_type}'; allowed: {sorted(ALLOWED_AGENT_TYPES)}")
    assert_no_secrets_in_prompt(system_prompt)

    dup = await session.scalar(
        select(AgentDefinition).where(AgentDefinition.tenant_id == tenant_id, AgentDefinition.agent_code == code)
    )
    if dup:
        raise ConflictError(f"Agent code '{code}' already exists in this tenant")

    norm_cfg = _normalize_agent_config(configuration)
    norm_policy = _normalize_model_policy(model_policy)
    clean_tools = sorted({t.strip() for t in tool_permissions if t.strip()})
    st = status.upper()
    if st not in {"DRAFT", "ACTIVE", "DISABLED"}:
        raise ValidationAgentError("Agent status must be DRAFT, ACTIVE, or DISABLED")

    agent = AgentDefinition(
        tenant_id=tenant_id,
        application_id=application_id.strip() or "eaop_console",
        agent_code=code,
        agent_name=agent_name.strip(),
        description=description.strip(),
        agent_type=atype,
        version=1,
        model_policy=norm_policy,
        tool_permissions=clean_tools,
        system_prompt=system_prompt,
        system_prompt_version=system_prompt_version.strip() or "v1",
        configuration=norm_cfg,
        status=st,
        created_by=actor_user_id,
    )
    session.add(agent)
    await session.flush()

    ver = AgentVersion(
        tenant_id=tenant_id,
        agent_id=agent.id,
        version=1,
        system_prompt=agent.system_prompt,
        system_prompt_version=agent.system_prompt_version,
        model_policy=norm_policy,
        tool_permissions=clean_tools,
        configuration=norm_cfg,
        change_summary="Initial agent registration",
        created_by=actor_user_id,
    )
    session.add(ver)
    await session.commit()
    await session.refresh(agent)
    await session.refresh(ver)
    return agent, ver


async def update_agent(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    agent_id: UUID,
    actor_user_id: UUID,
    agent_name: str | None = None,
    description: str | None = None,
    system_prompt: str | None = None,
    system_prompt_version: str | None = None,
    model_policy: dict[str, Any] | None = None,
    tool_permissions: list[str] | None = None,
    configuration: dict[str, Any] | None = None,
    status: str | None = None,
    change_summary: str = "Configuration update",
) -> AgentDefinition:
    await apply_async_agent_rls_context(session, tenant_id)
    agent = await session.scalar(
        select(AgentDefinition).where(AgentDefinition.tenant_id == tenant_id, AgentDefinition.id == agent_id)
    )
    if not agent:
        raise NotFoundError("Agent not found in current tenant")

    bump_version = False
    if agent_name is not None:
        agent.agent_name = agent_name.strip()
    if description is not None:
        agent.description = description.strip()
    if system_prompt is not None:
        assert_no_secrets_in_prompt(system_prompt)
        agent.system_prompt = system_prompt
        bump_version = True
    if system_prompt_version is not None:
        agent.system_prompt_version = system_prompt_version.strip()
        bump_version = True
    if model_policy is not None:
        agent.model_policy = _normalize_model_policy(model_policy)
        bump_version = True
    if tool_permissions is not None:
        agent.tool_permissions = sorted({t.strip() for t in tool_permissions if t.strip()})
        bump_version = True
    if configuration is not None:
        agent.configuration = _normalize_agent_config(configuration)
        bump_version = True
    if status is not None:
        st = status.upper()
        if st not in {"DRAFT", "ACTIVE", "DISABLED"}:
            raise ValidationAgentError("Agent status must be DRAFT, ACTIVE, or DISABLED")
        agent.status = st

    agent.updated_at = datetime.now(timezone.utc)
    if bump_version:
        max_ver = await session.scalar(
            select(func.coalesce(func.max(AgentVersion.version), agent.version)).where(
                AgentVersion.tenant_id == tenant_id, AgentVersion.agent_id == agent.id
            )
        )
        next_ver = int(max_ver or agent.version) + 1
        agent.version = next_ver
        session.add(
            AgentVersion(
                tenant_id=tenant_id,
                agent_id=agent.id,
                version=next_ver,
                system_prompt=agent.system_prompt,
                system_prompt_version=agent.system_prompt_version,
                model_policy=agent.model_policy,
                tool_permissions=agent.tool_permissions,
                configuration=agent.configuration,
                change_summary=change_summary[:250],
                created_by=actor_user_id,
            )
        )

    await session.commit()
    await session.refresh(agent)
    return agent


async def register_or_update_tool(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    actor_user_id: UUID,
    tool_name: str,
    tool_type: str,
    description: str,
    input_schema: dict[str, Any],
    output_schema: dict[str, Any],
    version: str,
    permissions: list[str],
    risk_level: str,
    requires_approval: bool,
    timeout_seconds: int,
    retry_policy: dict[str, Any],
    execution_config: dict[str, Any],
    enabled: bool = True,
) -> AgentTool:
    await apply_async_agent_rls_context(session, tenant_id)
    name = tool_name.strip()
    ttype = tool_type.strip().upper()
    rlevel = risk_level.strip().upper()
    if ttype not in ALLOWED_TOOL_TYPES:
        raise ValidationAgentError(f"Unsupported tool_type '{tool_type}'")
    if rlevel not in ALLOWED_RISK_LEVELS:
        raise ValidationAgentError(f"Unsupported risk_level '{risk_level}'")

    # SSRF check on INTERNAL_REST and MCP endpoints
    clean_exec_cfg = dict(execution_config or {})
    if ttype in {"INTERNAL_REST", "MCP"} and clean_exec_cfg.get("endpoint"):
        clean_exec_cfg["endpoint"] = validate_tool_endpoint(str(clean_exec_cfg["endpoint"]))

    # HIGH risk tools ALWAYS enforce approval by security invariant
    effective_approval = bool(requires_approval) or (rlevel == "HIGH")
    clean_perms = sorted({p.strip() for p in permissions if p.strip()})

    existing = await session.scalar(
        select(AgentTool).where(AgentTool.tenant_id == tenant_id, AgentTool.tool_name == name)
    )
    if existing:
        existing.tool_type = ttype
        existing.description = description.strip()
        existing.input_schema = input_schema or {}
        existing.output_schema = output_schema or {}
        existing.version = version.strip() or "1.0.0"
        existing.permissions = clean_perms
        existing.risk_level = rlevel
        existing.requires_approval = effective_approval
        existing.timeout_seconds = max(1, min(int(timeout_seconds), 120))
        existing.retry_policy = retry_policy or {"max_retries": 0}
        existing.execution_config = clean_exec_cfg
        existing.enabled = bool(enabled)
        existing.updated_at = datetime.now(timezone.utc)
        await session.commit()
        await session.refresh(existing)
        return existing

    row = AgentTool(
        tenant_id=tenant_id,
        tool_name=name,
        tool_type=ttype,
        description=description.strip(),
        input_schema=input_schema or {},
        output_schema=output_schema or {},
        version=version.strip() or "1.0.0",
        permissions=clean_perms,
        risk_level=rlevel,
        requires_approval=effective_approval,
        timeout_seconds=max(1, min(int(timeout_seconds), 120)),
        retry_policy=retry_policy or {"max_retries": 0},
        execution_config=clean_exec_cfg,
        enabled=bool(enabled),
        created_by=actor_user_id,
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return row
