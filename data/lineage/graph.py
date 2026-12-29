"""Pure DAG cycle detection, downstream impact analysis, and upstream provenance traversal."""

from __future__ import annotations

from collections import deque
from uuid import UUID


def would_create_cycle(
    edges: list[tuple[UUID, UUID]],
    *,
    new_upstream: UUID,
    new_downstream: UUID,
) -> bool:
    """Return True if adding `new_upstream -> new_downstream` would introduce a cycle in the DAG.

    A cycle occurs iff `new_upstream == new_downstream` (self-loop) or `new_upstream` is already
    reachable from `new_downstream` in the existing directed graph.
    """
    if new_upstream == new_downstream:
        return True

    adj: dict[UUID, list[UUID]] = {}
    for up, down in edges:
        adj.setdefault(up, []).append(down)

    visited: set[UUID] = {new_downstream}
    queue: deque[UUID] = deque([new_downstream])
    while queue:
        cur = queue.popleft()
        for nxt in adj.get(cur, ()):
            if nxt == new_upstream:
                return True
            if nxt not in visited:
                visited.add(nxt)
                queue.append(nxt)
    return False


def traverse_dag(
    edges: list[tuple[UUID, UUID]],
    *,
    start_node: UUID,
    direction: str,  # "downstream" (impact) | "upstream" (provenance)
    max_depth: int = 10,
) -> tuple[dict[UUID, int], list[tuple[UUID, UUID]]]:
    """BFS traversal from `start_node` returning (node_id -> hop_distance, traversed_edges)."""
    adj: dict[UUID, list[UUID]] = {}
    for up, down in edges:
        if direction == "downstream":
            adj.setdefault(up, []).append(down)
        else:
            adj.setdefault(down, []).append(up)

    distances: dict[UUID, int] = {}
    traversed_edges: list[tuple[UUID, UUID]] = []
    seen_edges: set[tuple[UUID, UUID]] = set()
    queue: deque[tuple[UUID, int]] = deque([(start_node, 0)])
    visited: set[UUID] = {start_node}

    while queue:
        cur, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for nxt in adj.get(cur, ()):
            edge_pair = (cur, nxt) if direction == "downstream" else (nxt, cur)
            if edge_pair not in seen_edges:
                seen_edges.add(edge_pair)
                traversed_edges.append(edge_pair)
            if nxt not in visited:
                visited.add(nxt)
                distances[nxt] = depth + 1
                queue.append((nxt, depth + 1))

    return distances, traversed_edges
