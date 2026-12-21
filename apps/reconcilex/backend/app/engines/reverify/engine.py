"""Deterministic re-verification verifying approval completeness, SoD, and diff conservation."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal
from typing import Any
from uuid import UUID

from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money


@dataclass(frozen=True)
class ReverifyOutcome:
    passed: bool
    before_diff_amount: Decimal
    after_diff_amount: Decimal
    detail: dict[str, Any]


def verify_exception_resolution(
    *,
    exception_type: str,
    diff_amount: Decimal,
    action_type: str,
    adjustment_amount: Decimal,
    resolution_status: str,
    required_approval_levels: int,
    proposer_id: UUID,
    approved_approver_ids: list[UUID],
) -> ReverifyOutcome:
    """Verify deterministically that an exception is authorized and balanced before closing."""
    before_diff = quantize_money(diff_amount)
    adj = quantize_money(adjustment_amount)

    checks: dict[str, bool] = {}
    checks["resolution_approved"] = resolution_status in ("APPROVED", "EXECUTED", "VERIFIED")
    distinct_approvers = set(approved_approver_ids)
    checks["sufficient_approvals"] = len(distinct_approvers) >= required_approval_levels
    checks["sod_enforced"] = proposer_id not in distinct_approvers

    if action_type in ("MANUAL_ADJUSTMENT", "WRITE_OFF_FEE"):
        residual = quantize_money(before_diff - adj)
        # Allow exact sign cancellation either (before - adj == 0) or (before + adj == 0)
        if residual != ZERO_DECIMAL and quantize_money(before_diff + adj) == ZERO_DECIMAL:
            residual = ZERO_DECIMAL
        checks["amount_balanced"] = residual == ZERO_DECIMAL
        after_diff = residual
    elif action_type in ("MARK_CROSS_PERIOD", "IGNORE_DUPLICATE", "REQUEST_REIMPORT", "TRIGGER_ERP_SYNC"):
        checks["non_monetary_authorized"] = True
        after_diff = ZERO_DECIMAL
    else:
        checks["known_action"] = False
        after_diff = before_diff

    passed = all(checks.values())
    return ReverifyOutcome(
        passed=passed,
        before_diff_amount=before_diff,
        after_diff_amount=after_diff,
        detail={
            "exception_type": exception_type,
            "action_type": action_type,
            "before_diff": format_money(before_diff),
            "adjustment_amount": format_money(adj),
            "after_diff": format_money(after_diff),
            "checks": checks,
        },
    )
