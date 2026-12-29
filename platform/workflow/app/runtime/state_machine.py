"""8-state Workflow Engine FSM, DAG validator, and deterministic conditional router."""

from __future__ import annotations

from collections import deque
from decimal import Decimal, InvalidOperation
from enum import StrEnum
from typing import Any

from app.core.errors import ConflictError, ValidationError, WFErrorCode


class WFStatus(StrEnum):
    DRAFT = "DRAFT"
    PENDING = "PENDING"
    RUNNING = "RUNNING"
    WAITING_APPROVAL = "WAITING_APPROVAL"
    SUCCEEDED = "SUCCEEDED"
    REJECTED = "REJECTED"
    CANCELLED = "CANCELLED"
    TIMEOUT = "TIMEOUT"


TERMINAL_STATUSES = frozenset(
    {
        WFStatus.SUCCEEDED.value,
        WFStatus.REJECTED.value,
        WFStatus.CANCELLED.value,
        WFStatus.TIMEOUT.value,
    }
)

ALLOWED_TRANSITIONS: dict[str, frozenset[str]] = {
    WFStatus.DRAFT.value: frozenset({WFStatus.PENDING.value, WFStatus.CANCELLED.value}),
    WFStatus.PENDING.value: frozenset({WFStatus.RUNNING.value, WFStatus.CANCELLED.value, WFStatus.TIMEOUT.value}),
    WFStatus.RUNNING.value: frozenset(
        {
            WFStatus.WAITING_APPROVAL.value,
            WFStatus.SUCCEEDED.value,
            WFStatus.REJECTED.value,
            WFStatus.CANCELLED.value,
            WFStatus.TIMEOUT.value,
        }
    ),
    WFStatus.WAITING_APPROVAL.value: frozenset(
        {
            WFStatus.RUNNING.value,
            WFStatus.SUCCEEDED.value,
            WFStatus.REJECTED.value,
            WFStatus.CANCELLED.value,
            WFStatus.TIMEOUT.value,
        }
    ),
    WFStatus.SUCCEEDED.value: frozenset(),
    WFStatus.REJECTED.value: frozenset(),
    WFStatus.CANCELLED.value: frozenset(),
    WFStatus.TIMEOUT.value: frozenset(),
}

VALID_NODE_TYPES = frozenset({"START", "TASK", "CONDITION", "APPROVAL", "END"})
VALID_OPERATORS = frozenset({"eq", "ne", "gt", "gte", "lt", "lte", "in"})


def assert_valid_transition(current_status: str, target_status: str) -> None:
    if current_status == target_status:
        return
    allowed = ALLOWED_TRANSITIONS.get(current_status, frozenset())
    if target_status not in allowed:
        raise ConflictError(
            f"Illegal workflow state transition: {current_status} -> {target_status}",
            code=WFErrorCode.INVALID_STATE_TRANSITION,
        )


def validate_workflow_graph(
    engine_mode: str,
    nodes: list[dict[str, Any]],
    edges: list[dict[str, Any]],
) -> None:
    if engine_mode not in {"FSM", "DAG"}:
        raise ValidationError(f"Unsupported engine_mode '{engine_mode}'; must be FSM or DAG")
    if not nodes:
        raise ValidationError("Workflow definition must contain at least one node")

    node_ids: set[str] = set()
    start_count = 0
    for node in nodes:
        nid = str(node.get("node_id") or "").strip()
        ntype = str(node.get("node_type") or "").upper()
        if not nid:
            raise ValidationError("Every workflow node must define a non-empty node_id")
        if nid in node_ids:
            raise ValidationError(f"Duplicate workflow node_id: '{nid}'")
        if ntype not in VALID_NODE_TYPES:
            raise ValidationError(f"Invalid node_type '{ntype}' on node '{nid}'")
        if ntype == "START":
            start_count += 1
        node_ids.add(nid)

    if start_count != 1:
        raise ValidationError("Workflow definition must have exactly one START node")

    adj: dict[str, list[str]] = {nid: [] for nid in node_ids}
    indegree: dict[str, int] = {nid: 0 for nid in node_ids}
    for edge in edges:
        src = str(edge.get("from_node") or "").strip()
        dst = str(edge.get("to_node") or "").strip()
        if src not in node_ids or dst not in node_ids:
            raise ValidationError(f"Edge references unknown node: {src!r} -> {dst!r}")
        op = edge.get("condition_op")
        if op is not None and str(op) not in VALID_OPERATORS:
            raise ValidationError(f"Unsupported edge condition_op '{op}'")
        adj[src].append(dst)
        indegree[dst] += 1

    if engine_mode == "DAG":
        # Kahn's topological sort cycle check
        q = deque(nid for nid, deg in indegree.items() if deg == 0)
        visited = 0
        while q:
            cur = q.popleft()
            visited += 1
            for nxt in adj[cur]:
                indegree[nxt] -= 1
                if indegree[nxt] == 0:
                    q.append(nxt)
        if visited != len(node_ids):
            raise ValidationError("DAG workflow definition contains a cycle")


def _to_decimal_or_none(val: Any) -> Decimal | None:
    if isinstance(val, bool) or val is None:
        return None
    try:
        return Decimal(str(val))
    except (InvalidOperation, ValueError):
        return None


def evaluate_edge_condition(edge: dict[str, Any], context: dict[str, Any]) -> bool:
    """Evaluate a deterministic edge routing condition against workflow context."""
    cond_key = edge.get("condition_key")
    if not cond_key:
        return True
    op = str(edge.get("condition_op") or "eq")
    expected = edge.get("condition_value")

    # Support dotted path lookup in context
    cur: Any = context
    for part in str(cond_key).split("."):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            cur = None
            break

    if op == "eq":
        return cur == expected or (
            _to_decimal_or_none(cur) is not None
            and _to_decimal_or_none(expected) is not None
            and _to_decimal_or_none(cur) == _to_decimal_or_none(expected)
        )
    if op == "ne":
        return not evaluate_edge_condition({**edge, "condition_op": "eq"}, context)
    if op == "in":
        if isinstance(expected, (list, tuple, set)):
            return cur in expected
        return False

    dec_cur = _to_decimal_or_none(cur)
    dec_exp = _to_decimal_or_none(expected)
    if dec_cur is None or dec_exp is None:
        return False
    if op == "gt":
        return dec_cur > dec_exp
    if op == "gte":
        return dec_cur >= dec_exp
    if op == "lt":
        return dec_cur < dec_exp
    if op == "lte":
        return dec_cur <= dec_exp
    return False
