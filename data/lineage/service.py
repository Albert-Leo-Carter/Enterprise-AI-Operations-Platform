"""Service layer for `data/lineage/` (node/edge DAG registration with cycle detection, impact & provenance)."""

from __future__ import annotations

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.errors import BadRequestError, ConflictError, DataErrorCode, NotFoundError
from app.core.iam_auth import DataIdentity
from app.core.ids import utcnow
from app.core.rls import bind_rls_context
from app.telemetry.metrics import DATA_LINEAGE_QUERIES_TOTAL
from lineage.graph import traverse_dag, would_create_cycle
from lineage.models import LineageEdge, LineageNode
from lineage.schemas import (
    LineageAnalysisResponse,
    LineageEdgeCreateRequest,
    LineageEdgeResponse,
    LineageNodeCreateRequest,
    LineageNodeResponse,
    LineageTraversalEdge,
    LineageTraversalNode,
)


def _canonical_node_key(node_type: str, asset_qualified_name: str, field_name: str | None) -> str:
    qname = asset_qualified_name.strip().lower()
    if node_type == "FIELD":
        if not field_name or not field_name.strip():
            raise BadRequestError("FIELD lineage node requires non-empty field_name")
        return f"{qname}#{field_name.strip().lower()}"
    return qname


def _to_node_resp(row: LineageNode) -> LineageNodeResponse:
    return LineageNodeResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        node_key=row.node_key,
        node_type=row.node_type,
        asset_qualified_name=row.asset_qualified_name,
        field_name=row.field_name,
        metadata=row.metadata_json or {},
        created_by=row.created_by,
        created_at=row.created_at,
    )


def _to_edge_resp(row: LineageEdge) -> LineageEdgeResponse:
    return LineageEdgeResponse(
        id=row.id,
        tenant_id=row.tenant_id,
        upstream_node_id=row.upstream_node_id,
        downstream_node_id=row.downstream_node_id,
        transformation_type=row.transformation_type,
        transformation_expr=row.transformation_expr,
        created_by=row.created_by,
        created_at=row.created_at,
    )


async def register_node(
    session: AsyncSession,
    identity: DataIdentity,
    req: LineageNodeCreateRequest,
) -> LineageNodeResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)
    node_key = _canonical_node_key(req.node_type, req.asset_qualified_name, req.field_name)

    existing = (
        await session.execute(
            select(LineageNode).where(
                LineageNode.tenant_id == identity.tenant_id,
                LineageNode.node_key == node_key,
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return _to_node_resp(existing)

    row = LineageNode(
        tenant_id=identity.tenant_id,
        node_key=node_key,
        node_type=req.node_type,
        asset_qualified_name=req.asset_qualified_name.strip().lower(),
        field_name=req.field_name.strip().lower() if req.field_name else None,
        metadata_json=req.metadata,
        created_by=identity.user_id,
        created_at=utcnow(),
    )
    session.add(row)
    await session.commit()
    await session.refresh(row)
    return _to_node_resp(row)


async def register_edge(
    session: AsyncSession,
    identity: DataIdentity,
    req: LineageEdgeCreateRequest,
) -> LineageEdgeResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    # Verify both endpoints exist in the caller's tenant
    nodes = list(
        (
            await session.execute(
                select(LineageNode).where(
                    LineageNode.tenant_id == identity.tenant_id,
                    LineageNode.id.in_([req.upstream_node_id, req.downstream_node_id]),
                )
            )
        ).scalars().all()
    )
    found_ids = {n.id for n in nodes}
    if req.upstream_node_id not in found_ids or req.downstream_node_id not in found_ids:
        raise NotFoundError("Both upstream_node_id and downstream_node_id must exist in tenant")

    # Check duplicate edge
    dup = (
        await session.execute(
            select(LineageEdge).where(
                LineageEdge.tenant_id == identity.tenant_id,
                LineageEdge.upstream_node_id == req.upstream_node_id,
                LineageEdge.downstream_node_id == req.downstream_node_id,
            )
        )
    ).scalar_one_or_none()
    if dup is not None:
        raise ConflictError("Lineage edge already exists")

    # Load all tenant edges for strict DAG cycle detection
    existing_edges = [
        (e.upstream_node_id, e.downstream_node_id)
        for e in (
            await session.execute(select(LineageEdge).where(LineageEdge.tenant_id == identity.tenant_id))
        ).scalars().all()
    ]
    if would_create_cycle(
        existing_edges,
        new_upstream=req.upstream_node_id,
        new_downstream=req.downstream_node_id,
    ):
        raise ConflictError(
            "Adding this lineage edge would create a cycle in the DAG (strictly forbidden)",
            code=DataErrorCode.LINEAGE_CYCLE_DETECTED,
        )

    edge = LineageEdge(
        tenant_id=identity.tenant_id,
        upstream_node_id=req.upstream_node_id,
        downstream_node_id=req.downstream_node_id,
        transformation_type=req.transformation_type,
        transformation_expr=req.transformation_expr,
        created_by=identity.user_id,
        created_at=utcnow(),
    )
    session.add(edge)
    await session.commit()
    await session.refresh(edge)
    return _to_edge_resp(edge)


async def analyze_lineage(
    session: AsyncSession,
    identity: DataIdentity,
    *,
    node_id: UUID,
    direction: str,  # "downstream" | "upstream"
    max_depth: int = 10,
) -> LineageAnalysisResponse:
    await bind_rls_context(session, identity.tenant_id, is_hq_supervisory=identity.is_hq_supervisory)

    node_stmt = select(LineageNode).where(LineageNode.id == node_id)
    if not identity.is_hq_supervisory:
        node_stmt = node_stmt.where(LineageNode.tenant_id == identity.tenant_id)
    root = (await session.execute(node_stmt)).scalar_one_or_none()
    if root is None:
        raise NotFoundError(f"Lineage node {node_id} not found")

    # Traverse within the root node's tenant graph
    all_edges = [
        (e.upstream_node_id, e.downstream_node_id)
        for e in (
            await session.execute(select(LineageEdge).where(LineageEdge.tenant_id == root.tenant_id))
        ).scalars().all()
    ]
    clamped_depth = max(1, min(int(max_depth), 32))
    distances, traversed_edges = traverse_dag(
        all_edges,
        start_node=root.id,
        direction=direction,
        max_depth=clamped_depth,
    )

    related_ids = list(distances.keys())
    related_nodes_map: dict[UUID, LineageNode] = {}
    if related_ids:
        rows = (
            await session.execute(select(LineageNode).where(LineageNode.id.in_(related_ids)))
        ).scalars().all()
        related_nodes_map = {r.id: r for r in rows}

    traversal_nodes = [
        LineageTraversalNode(
            node_id=nid,
            node_key=related_nodes_map[nid].node_key,
            node_type=related_nodes_map[nid].node_type,
            asset_qualified_name=related_nodes_map[nid].asset_qualified_name,
            field_name=related_nodes_map[nid].field_name,
            hop_distance=dist,
        )
        for nid, dist in sorted(distances.items(), key=lambda x: (x[1], related_nodes_map[x[0]].node_key))
        if nid in related_nodes_map
    ]

    DATA_LINEAGE_QUERIES_TOTAL.labels(query_type="impact" if direction == "downstream" else "provenance").inc()
    return LineageAnalysisResponse(
        root_node=_to_node_resp(root),
        direction="downstream" if direction == "downstream" else "upstream",
        max_depth=clamped_depth,
        total_related_nodes=len(traversal_nodes),
        nodes=traversal_nodes,
        edges=[LineageTraversalEdge(upstream_node_id=u, downstream_node_id=d) for u, d in traversed_edges],
    )
