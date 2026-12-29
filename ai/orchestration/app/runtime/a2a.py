"""Strong-typed, PII/secret-redacted A2A Envelope builder & persistence helper."""

from __future__ import annotations

from typing import Any
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import get_settings
from app.core.ids import new_uuid, utcnow
from app.core.security import sanitize_a2a_payload
from app.models.orchestration import OrchA2AMessage
from app.telemetry.metrics import ORCH_A2A_MESSAGES_TOTAL

VALID_A2A_TYPES = frozenset({"TASK_DISPATCH", "ARTIFACT_HANDOFF", "REVIEW_FEEDBACK", "ESCALATION"})


def build_a2a_message(
    *,
    tenant_id: UUID,
    orch_run_id: UUID,
    trace_id: str,
    from_node_id: str,
    to_node_id: str,
    message_type: str,
    payload: dict[str, Any],
    to_agent_run_id: str | None = None,
    artifact_refs: list[str] | None = None,
    payload_schema_version: str = "1.0",
) -> OrchA2AMessage:
    msg_type = message_type if message_type in VALID_A2A_TYPES else "TASK_DISPATCH"
    clean_payload = sanitize_a2a_payload(payload, max_bytes=get_settings().MAX_A2A_PAYLOAD_BYTES)
    clean_refs = [str(ref)[:128] for ref in (artifact_refs or [])][:32]
    return OrchA2AMessage(
        id=new_uuid(),
        tenant_id=tenant_id,
        orch_run_id=orch_run_id,
        trace_id=trace_id,
        from_node_id=from_node_id[:64],
        to_node_id=to_node_id[:64],
        to_agent_run_id=str(to_agent_run_id)[:64] if to_agent_run_id else None,
        message_type=msg_type,
        payload_schema_version=payload_schema_version,
        payload=clean_payload,
        artifact_refs=clean_refs,
        created_at=utcnow(),
    )


async def persist_a2a_message(
    session: AsyncSession,
    *,
    tenant_id: UUID,
    orch_run_id: UUID,
    trace_id: str,
    from_node_id: str,
    to_node_id: str,
    message_type: str,
    payload: dict[str, Any],
    to_agent_run_id: str | None = None,
    artifact_refs: list[str] | None = None,
) -> OrchA2AMessage:
    msg = build_a2a_message(
        tenant_id=tenant_id,
        orch_run_id=orch_run_id,
        trace_id=trace_id,
        from_node_id=from_node_id,
        to_node_id=to_node_id,
        message_type=message_type,
        payload=payload,
        to_agent_run_id=to_agent_run_id,
        artifact_refs=artifact_refs,
    )
    session.add(msg)
    ORCH_A2A_MESSAGES_TOTAL.labels(message_type=msg.message_type).inc()
    return msg
