"""Pydantic v2 schemas for `data/lineage/`."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field


class LineageNodeCreateRequest(BaseModel):
    node_type: Literal["TABLE", "FIELD"]
    asset_qualified_name: str = Field(..., min_length=3, max_length=256)
    field_name: str | None = Field(default=None, min_length=1, max_length=128)
    metadata: dict[str, Any] = Field(default_factory=dict)


class LineageNodeResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    node_key: str
    node_type: str
    asset_qualified_name: str
    field_name: str | None
    metadata: dict[str, Any]
    created_by: UUID
    created_at: datetime


class LineageEdgeCreateRequest(BaseModel):
    upstream_node_id: UUID
    downstream_node_id: UUID
    transformation_type: Literal["DIRECT", "AGGREGATE", "JOIN", "FILTER", "MASKED", "DERIVED"] = "DIRECT"
    transformation_expr: str = Field(default="", max_length=512)


class LineageEdgeResponse(BaseModel):
    id: UUID
    tenant_id: UUID
    upstream_node_id: UUID
    downstream_node_id: UUID
    transformation_type: str
    transformation_expr: str
    created_by: UUID
    created_at: datetime


class LineageTraversalNode(BaseModel):
    node_id: UUID
    node_key: str
    node_type: str
    asset_qualified_name: str
    field_name: str | None
    hop_distance: int


class LineageTraversalEdge(BaseModel):
    upstream_node_id: UUID
    downstream_node_id: UUID


class LineageAnalysisResponse(BaseModel):
    root_node: LineageNodeResponse
    direction: Literal["downstream", "upstream"]
    max_depth: int
    total_related_nodes: int
    nodes: list[LineageTraversalNode]
    edges: list[LineageTraversalEdge]
