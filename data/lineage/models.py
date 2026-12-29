"""SQLAlchemy models for `data/lineage/` (`data_lineage_nodes`, `data_lineage_edges`)."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import DateTime, ForeignKey, Index, JSON, String, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base
from app.core.ids import new_uuid, utcnow


class LineageNode(Base):
    __tablename__ = "data_lineage_nodes"
    __table_args__ = (
        UniqueConstraint("tenant_id", "node_key", name="uq_data_lin_node_tenant_key"),
        Index("ix_data_lin_node_tenant_type", "tenant_id", "node_type", "asset_qualified_name"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    # Canonical key: TABLE -> "db.schema.table", FIELD -> "db.schema.table#field_name"
    node_key: Mapped[str] = mapped_column(String(384), nullable=False)
    node_type: Mapped[str] = mapped_column(String(16), nullable=False)  # TABLE | FIELD
    asset_qualified_name: Mapped[str] = mapped_column(String(256), nullable=False)
    field_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    metadata_json: Mapped[dict[str, Any]] = mapped_column(JSON, nullable=False, default=dict)
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)


class LineageEdge(Base):
    __tablename__ = "data_lineage_edges"
    __table_args__ = (
        UniqueConstraint("tenant_id", "upstream_node_id", "downstream_node_id", name="uq_data_lin_edge_pair"),
        Index("ix_data_lin_edge_up", "tenant_id", "upstream_node_id"),
        Index("ix_data_lin_edge_down", "tenant_id", "downstream_node_id"),
    )

    id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=new_uuid)
    tenant_id: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    upstream_node_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_lineage_nodes.id", ondelete="CASCADE"), nullable=False
    )
    downstream_node_id: Mapped[UUID] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("data_lineage_nodes.id", ondelete="CASCADE"), nullable=False
    )
    transformation_type: Mapped[str] = mapped_column(String(32), nullable=False, default="DIRECT")  # DIRECT|AGGREGATE|JOIN|FILTER|MASKED
    transformation_expr: Mapped[str] = mapped_column(String(512), nullable=False, default="")
    created_by: Mapped[UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False, default=utcnow)
