"""Native LangGraph BaseCheckpointSaver persisted to PG16 (`orch_checkpoints`) with FORCE RLS."""

from __future__ import annotations

import base64
from collections.abc import AsyncIterator, Sequence
from typing import Any
from uuid import UUID

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import (
    BaseCheckpointSaver,
    ChannelVersions,
    Checkpoint,
    CheckpointMetadata,
    CheckpointTuple,
)
from sqlalchemy import desc, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.rls import apply_async_orch_rls_context
from app.core.security import redact_structure
from app.models.orchestration import OrchCheckpoint


def _encode_typed(saver: BaseCheckpointSaver, obj: Any) -> dict[str, str]:
    typ, raw_bytes = saver.serde.dumps_typed(obj)
    return {"type": typ, "b64": base64.b64encode(raw_bytes).decode("ascii")}


def _decode_typed(saver: BaseCheckpointSaver, blob: dict[str, Any]) -> Any:
    raw_bytes = base64.b64decode(str(blob["b64"]).encode("ascii"))
    return saver.serde.loads_typed((str(blob["type"]), raw_bytes))


def _build_redacted_summary(checkpoint: Checkpoint, metadata: CheckpointMetadata) -> dict[str, Any]:
    ch = checkpoint.get("channel_values") or {}
    summary: dict[str, Any] = {
        "step": metadata.get("step"),
        "source": metadata.get("source"),
        "workflow_version": ch.get("workflow_version"),
        "pattern": ch.get("pattern"),
        "status": ch.get("status"),
        "completed_node_ids": list(ch.get("completed_node_ids") or []),
        "handoff_count": ch.get("handoff_count"),
        "replan_count": ch.get("replan_count"),
        "waiting_approval_id": ch.get("waiting_approval_id"),
        "accumulated_tokens": ch.get("accumulated_tokens"),
        "accumulated_cost_decimal": ch.get("accumulated_cost_decimal"),
        "budget_currency": ch.get("budget_currency"),
    }
    return redact_structure(summary)


class EAOPOrchCheckpointSaver(BaseCheckpointSaver):
    """Tenant-isolated async SQLAlchemy LangGraph Checkpointer (PG16 FORCE RLS & SQLite compatible)."""

    def __init__(
        self,
        session_factory: async_sessionmaker[AsyncSession],
        *,
        tenant_id: UUID,
        orch_run_id: UUID,
    ) -> None:
        super().__init__()
        self._session_factory = session_factory
        self.tenant_id = tenant_id
        self.orch_run_id = orch_run_id

    async def aput(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or self.orch_run_id)
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        parent_id = configurable.get("checkpoint_id")
        checkpoint_id = str(checkpoint["id"])
        step_num = int(metadata.get("step") or 0)
        ch_vals = checkpoint.get("channel_values") or {}
        node_name = str(ch_vals.get("current_node_id") or metadata.get("source") or "orch_graph")

        encoded_chk = _encode_typed(self, checkpoint)
        encoded_meta = _encode_typed(self, metadata)
        summary = _build_redacted_summary(checkpoint, metadata)

        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, self.tenant_id)
            existing = await session.scalar(
                select(OrchCheckpoint).where(
                    OrchCheckpoint.tenant_id == self.tenant_id,
                    OrchCheckpoint.thread_id == thread_id,
                    OrchCheckpoint.checkpoint_ns == checkpoint_ns,
                    OrchCheckpoint.checkpoint_id == checkpoint_id,
                )
            )
            if existing:
                existing.checkpoint_blob = encoded_chk
                existing.metadata_blob = encoded_meta
                existing.state_summary = summary
                existing.node_name = node_name
                existing.step_number = step_num
            else:
                session.add(
                    OrchCheckpoint(
                        tenant_id=self.tenant_id,
                        orch_run_id=self.orch_run_id,
                        thread_id=thread_id,
                        checkpoint_ns=checkpoint_ns,
                        checkpoint_id=checkpoint_id,
                        parent_checkpoint_id=str(parent_id) if parent_id else None,
                        node_name=node_name,
                        step_number=step_num,
                        checkpoint_blob=encoded_chk,
                        metadata_blob=encoded_meta,
                        state_summary=summary,
                        pending_writes=[],
                    )
                )
            await session.commit()

        return {
            "configurable": {
                "thread_id": thread_id,
                "checkpoint_ns": checkpoint_ns,
                "checkpoint_id": checkpoint_id,
            }
        }

    async def aput_writes(
        self,
        config: RunnableConfig,
        writes: Sequence[tuple[str, Any]],
        task_id: str,
        task_path: str = "",
    ) -> None:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or self.orch_run_id)
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        checkpoint_id = configurable.get("checkpoint_id")
        if not checkpoint_id:
            return

        serialized_writes = [
            {"task_id": task_id, "channel": channel, "value": _encode_typed(self, val)}
            for channel, val in writes
        ]
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, self.tenant_id)
            row = await session.scalar(
                select(OrchCheckpoint).where(
                    OrchCheckpoint.tenant_id == self.tenant_id,
                    OrchCheckpoint.thread_id == thread_id,
                    OrchCheckpoint.checkpoint_ns == checkpoint_ns,
                    OrchCheckpoint.checkpoint_id == str(checkpoint_id),
                )
            )
            if row:
                cur = list(row.pending_writes or [])
                cur.extend(serialized_writes)
                row.pending_writes = cur
                await session.commit()

    def _row_to_tuple(self, row: OrchCheckpoint) -> CheckpointTuple:
        checkpoint = _decode_typed(self, row.checkpoint_blob)
        metadata = _decode_typed(self, row.metadata_blob)
        pending = [
            (str(w["task_id"]), str(w["channel"]), _decode_typed(self, w["value"]))
            for w in (row.pending_writes or [])
        ]
        parent_cfg: RunnableConfig | None = (
            {
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.parent_checkpoint_id,
                }
            }
            if row.parent_checkpoint_id
            else None
        )
        return CheckpointTuple(
            config={
                "configurable": {
                    "thread_id": row.thread_id,
                    "checkpoint_ns": row.checkpoint_ns,
                    "checkpoint_id": row.checkpoint_id,
                }
            },
            checkpoint=checkpoint,
            metadata=metadata,
            parent_config=parent_cfg,
            pending_writes=pending,
        )

    async def aget_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        configurable = config.get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or self.orch_run_id)
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        checkpoint_id = configurable.get("checkpoint_id")

        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, self.tenant_id)
            stmt = select(OrchCheckpoint).where(
                OrchCheckpoint.tenant_id == self.tenant_id,
                OrchCheckpoint.thread_id == thread_id,
                OrchCheckpoint.checkpoint_ns == checkpoint_ns,
            )
            if checkpoint_id:
                stmt = stmt.where(OrchCheckpoint.checkpoint_id == str(checkpoint_id))
            else:
                stmt = stmt.order_by(desc(OrchCheckpoint.created_at), desc(OrchCheckpoint.step_number)).limit(1)
            row = await session.scalar(stmt)
            if not row:
                return None
            return self._row_to_tuple(row)

    async def alist(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> AsyncIterator[CheckpointTuple]:
        configurable = (config or {}).get("configurable") or {}
        thread_id = str(configurable.get("thread_id") or self.orch_run_id)
        checkpoint_ns = str(configurable.get("checkpoint_ns") or "")
        async with self._session_factory() as session:
            await apply_async_orch_rls_context(session, self.tenant_id)
            stmt = (
                select(OrchCheckpoint)
                .where(
                    OrchCheckpoint.tenant_id == self.tenant_id,
                    OrchCheckpoint.thread_id == thread_id,
                    OrchCheckpoint.checkpoint_ns == checkpoint_ns,
                )
                .order_by(desc(OrchCheckpoint.created_at))
            )
            if limit:
                stmt = stmt.limit(limit)
            rows = (await session.scalars(stmt)).all()
            for r in rows:
                yield self._row_to_tuple(r)
