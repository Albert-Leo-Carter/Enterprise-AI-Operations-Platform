"""Group HQ <-> Subsidiary personnel transfer, promotion, demotion/parachute, and role change request model."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import Boolean, DateTime, ForeignKey, Index, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.uuid_utils import generate_uuid7
from app.db.base import Base, JSONType, TimestampMixin


class IAMPersonnelChangeRequest(Base, TimestampMixin):
    """Cross-tier personnel change approval ticket bridging Subsidiary HR Liaison and Group HQ Approver."""

    __tablename__ = "iam_personnel_change_requests"
    __table_args__ = (
        Index("ix_iam_pcr_hq_status", "hq_tenant_id", "status"),
        Index("ix_iam_pcr_source_status", "source_tenant_id", "status"),
        Index("ix_iam_pcr_target_status", "target_tenant_id", "status"),
        Index("ix_iam_pcr_user", "target_user_id", "status"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True, default=generate_uuid7)
    hq_tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_tenants.id", ondelete="RESTRICT"), nullable=False
    )
    source_tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_tenants.id", ondelete="RESTRICT"), nullable=False
    )
    target_tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_tenants.id", ondelete="RESTRICT"), nullable=False
    )
    target_user_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_users.id", ondelete="CASCADE"), nullable=False
    )
    # PROMOTE_TO_HQ | DEMOTE_OR_PARACHUTE_TO_SUBSIDIARY | TRANSFER_BETWEEN_SUBSIDIARIES | ROLE_CHANGE_REQUEST
    change_type: Mapped[str] = mapped_column(String(40), nullable=False)
    # PENDING | APPROVED | REJECTED | CANCELLED
    status: Mapped[str] = mapped_column(String(20), nullable=False, default="PENDING")
    revoke_source_membership: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    target_org_unit_id: Mapped[UUID | None] = mapped_column(Uuid, nullable=True)
    target_role_codes: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    reason: Mapped[str] = mapped_column(Text, nullable=False)

    requested_by: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_users.id", ondelete="RESTRICT"), nullable=False
    )
    requested_from_tenant_id: Mapped[UUID] = mapped_column(
        Uuid, ForeignKey("iam_tenants.id", ondelete="RESTRICT"), nullable=False
    )
    reviewed_by: Mapped[UUID | None] = mapped_column(
        Uuid, ForeignKey("iam_users.id", ondelete="SET NULL"), nullable=True
    )
    review_comment: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    executed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    execution_summary: Mapped[dict[str, Any] | None] = mapped_column(JSONType, nullable=True)
