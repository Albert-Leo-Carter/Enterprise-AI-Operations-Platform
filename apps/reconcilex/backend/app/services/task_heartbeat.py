"""Worker lease heartbeat, ownership validation, and stale-worker write fencing (RX2-01)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import threading
import time
from typing import Any
from uuid import UUID

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.core.security import DistributedLockLease
from app.core.tenant import apply_for_update_if_supported, apply_sync_rls_context
from app.models.governance import TaskCheckpoint


class TaskOwnershipLostError(RuntimeError):
    """Raised when a worker loses its distributed lease or checkpoint ownership to recovery."""


class TaskLeaseHeartbeat:
    """Continuously renews both Redis distributed lock TTL and TaskCheckpoint.last_heartbeat_at.

    Design guarantees:
    - Healthy long-running tasks (>120s) continuously renew both Redis lock and DB heartbeat.
    - On PostgreSQL, an optional background daemon thread ticks during blocking DuckDB/COPY phases
      using an independent short transaction so the watchdog always observes fresh heartbeats.
    - Before any final status commit, `verify_ownership()` validates both Redis lock token and DB
      checkpoint ownership so a stale/partitioned worker can never overwrite recovered results.
    """

    def __init__(
        self,
        *,
        tenant_id: UUID,
        checkpoint_id: UUID,
        task_id: str,
        lock_lease: DistributedLockLease,
        lease_ttl_seconds: int = 180,
        heartbeat_interval_seconds: float = 15.0,
        min_inline_interval_seconds: float = 1.0,
        initial_stage: str = "RUNNING",
        initial_progress_pct: int = 10,
    ) -> None:
        self.tenant_id = tenant_id
        self.checkpoint_id = checkpoint_id
        self.task_id = task_id
        self.lock_lease = lock_lease
        self.lease_ttl_seconds = max(int(lease_ttl_seconds), 10)
        self.heartbeat_interval_seconds = max(float(heartbeat_interval_seconds), 0.1)
        self.min_inline_interval_seconds = max(float(min_inline_interval_seconds), 0.0)
        self.stage = initial_stage
        self.progress_pct = initial_progress_pct
        self.heartbeat_count = 0
        self._last_beat_mono = 0.0
        self._lock = threading.Lock()
        self._stop_evt = threading.Event()
        self._thread: threading.Thread | None = None
        self._ownership_lost = False

    def build_payload(self, extra: dict[str, Any] | None = None) -> dict[str, Any]:
        now = datetime.now(timezone.utc)
        lease_exp = now + timedelta(seconds=self.lease_ttl_seconds)
        base: dict[str, Any] = {
            "owner_token": self.lock_lease.token,
            "lock_key": self.lock_lease.lock_key,
            "fencing_token": self.lock_lease.fencing_token,
            "lease_ttl_seconds": self.lease_ttl_seconds,
            "lease_expires_at": lease_exp.isoformat(),
            "heartbeat_count": self.heartbeat_count,
        }
        if extra:
            base.update(extra)
        return base

    def _is_pg(self, session: Session | None) -> bool:
        if session is not None:
            bind = session.get_bind()
            return bind is not None and bind.dialect.name == "postgresql"
        from app.db.session import sync_engine

        return sync_engine.dialect.name == "postgresql"

    def beat(
        self,
        *,
        stage: str | None = None,
        progress_pct: int | None = None,
        extra_payload: dict[str, Any] | None = None,
        session: Session | None = None,
        force: bool = False,
    ) -> bool:
        """Renew Redis lease and persist fresh TaskCheckpoint.last_heartbeat_at.

        Returns True if a heartbeat was persisted, False if throttled; raises
        TaskOwnershipLostError if lock or DB checkpoint ownership was lost.
        """
        with self._lock:
            now_mono = time.monotonic()
            stage_changed = stage is not None and stage != self.stage
            if (
                not force
                and not stage_changed
                and self._last_beat_mono > 0
                and (now_mono - self._last_beat_mono) < self.min_inline_interval_seconds
            ):
                return False

            if stage is not None:
                self.stage = stage
            if progress_pct is not None:
                self.progress_pct = max(0, min(int(progress_pct), 99))

            if not self.lock_lease.renew(self.lease_ttl_seconds):
                self._ownership_lost = True
                raise TaskOwnershipLostError(
                    f"Worker lost distributed lock '{self.lock_lease.lock_key}' (token={self.lock_lease.token})"
                )

            self.heartbeat_count += 1
            now_utc = datetime.now(timezone.utc)
            payload = self.build_payload(extra_payload)

            # Use independent short transaction on PostgreSQL so watchdog sees heartbeat immediately
            if self._is_pg(session):
                from app.db.session import SyncSessionLocal

                with SyncSessionLocal() as hb_sess:
                    apply_sync_rls_context(hb_sess, self.tenant_id)
                    cas = hb_sess.execute(
                        update(TaskCheckpoint)
                        .where(
                            TaskCheckpoint.id == self.checkpoint_id,
                            TaskCheckpoint.tenant_id == self.tenant_id,
                            TaskCheckpoint.stage_status == "RUNNING",
                            TaskCheckpoint.celery_task_id == self.task_id,
                        )
                        .values(
                            stage=self.stage,
                            progress_pct=self.progress_pct,
                            last_heartbeat_at=now_utc,
                            checkpoint_payload=payload,
                        )
                    )
                    hb_sess.commit()
                    if cas.rowcount == 0:
                        self._ownership_lost = True
                        raise TaskOwnershipLostError(
                            f"Checkpoint {self.checkpoint_id} is no longer owned by task '{self.task_id}'"
                        )
            elif session is not None:
                apply_sync_rls_context(session, self.tenant_id)
                cas = session.execute(
                    update(TaskCheckpoint)
                    .where(
                        TaskCheckpoint.id == self.checkpoint_id,
                        TaskCheckpoint.tenant_id == self.tenant_id,
                        TaskCheckpoint.stage_status == "RUNNING",
                        TaskCheckpoint.celery_task_id == self.task_id,
                    )
                    .values(
                        stage=self.stage,
                        progress_pct=self.progress_pct,
                        last_heartbeat_at=now_utc,
                        checkpoint_payload=payload,
                    )
                )
                session.flush()
                if cas.rowcount == 0:
                    self._ownership_lost = True
                    raise TaskOwnershipLostError(
                        f"Checkpoint {self.checkpoint_id} is no longer owned by task '{self.task_id}'"
                    )

            self._last_beat_mono = now_mono
            return True

    def start_background(self, *, session: Session | None = None) -> None:
        """Start background heartbeat thread on PostgreSQL for blocking DuckDB/COPY stages."""
        if not self._is_pg(session):
            return
        if self._thread is not None and self._thread.is_alive():
            return
        self._stop_evt.clear()

        def _loop() -> None:
            while not self._stop_evt.wait(self.heartbeat_interval_seconds):
                try:
                    self.beat(force=True)
                except TaskOwnershipLostError:
                    self._ownership_lost = True
                    break
                except Exception:
                    # Keep trying next tick; final verify_ownership() still fails closed
                    continue

        self._thread = threading.Thread(
            target=_loop,
            name=f"rx-hb-{str(self.checkpoint_id)[:8]}",
            daemon=True,
        )
        self._thread.start()

    def stop_background(self) -> None:
        self._stop_evt.set()
        if self._thread is not None and self._thread.is_alive():
            self._thread.join(timeout=2.0)
        self._thread = None

    def verify_ownership_or_raise(self, session: Session) -> TaskCheckpoint:
        """Enforce fencing & ownership right before committing terminal business state."""
        if self._ownership_lost or not self.lock_lease.is_owned():
            raise TaskOwnershipLostError(
                f"Stale worker prevented from committing: lock '{self.lock_lease.lock_key}' no longer owned"
            )
        apply_sync_rls_context(session, self.tenant_id)
        stmt = apply_for_update_if_supported(
            select(TaskCheckpoint).where(
                TaskCheckpoint.id == self.checkpoint_id,
                TaskCheckpoint.tenant_id == self.tenant_id,
            ),
            session,
        )
        cp = session.scalar(stmt)
        if cp is None or cp.stage_status != "RUNNING" or cp.celery_task_id != self.task_id:
            raise TaskOwnershipLostError(
                f"Stale worker prevented from committing: checkpoint {self.checkpoint_id} ownership revoked"
            )
        cp_owner = (cp.checkpoint_payload or {}).get("owner_token")
        if cp_owner and cp_owner != self.lock_lease.token:
            raise TaskOwnershipLostError(
                f"Stale worker prevented from committing: owner_token mismatch on checkpoint {self.checkpoint_id}"
            )
        return cp
