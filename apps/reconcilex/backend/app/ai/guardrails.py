"""Deterministic AI safety guardrails (pure Python, zero LLM involvement).

Enforces:
1. Action whitelist (no arbitrary SQL/API commands).
2. Decimal conservation: abs(suggested.adjustment_amount) <= abs(state.diff_amount).
3. Evidence authenticity: every cited record_id MUST exist in gathered evidence_items.
4. Deterministic risk & approval-level override using tenant policy (10,000 / 50,000 defaults).
5. Low-confidence circuit breaker (< 0.65 -> ESCALATE_MANUAL_INVESTIGATION).
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any

from app.core.decimal_utils import parse_money
from app.core.security import evaluate_approval_requirements

ALLOWED_ACTION_TYPES = frozenset(
    {
        "MANUAL_ADJUSTMENT",
        "WRITE_OFF_FEE",
        "MARK_CROSS_PERIOD",
        "IGNORE_DUPLICATE",
        "REQUEST_REIMPORT",
        "TRIGGER_ERP_SYNC",
        "ESCALATE_MANUAL_INVESTIGATION",
    }
)
MIN_CONFIDENCE = Decimal("0.6500")


def run_policy_guardrail_check(
    *,
    diff_amount_str: str,
    evidence_items: list[dict[str, Any]],
    cited_record_ids: list[str],
    confidence_score_str: str | None,
    suggested_actions: list[dict[str, Any]],
    approval_policy: dict[str, Any] | None = None,
) -> tuple[bool, list[str], list[dict[str, Any]]]:
    """Validate LLM outputs deterministically. Returns (passed, errors, sanitized_actions)."""
    errors: list[str] = []
    valid_ids = {str(ev.get("record_id")) for ev in evidence_items if ev.get("record_id")}
    diff_abs = abs(parse_money(diff_amount_str))

    # 1. Evidence authenticity check (block hallucinated record IDs)
    for cid in cited_record_ids:
        if str(cid) not in valid_ids:
            errors.append(f"HALLUCINATED_EVIDENCE_ID: {cid}")

    # 2. Confidence check
    low_confidence = False
    if confidence_score_str is not None:
        try:
            conf = Decimal(str(confidence_score_str))
            if conf < MIN_CONFIDENCE:
                low_confidence = True
        except Exception:
            errors.append(f"INVALID_CONFIDENCE_SCORE: {confidence_score_str}")

    sanitized: list[dict[str, Any]] = []
    for action in suggested_actions:
        act_type = str(action.get("action_type", ""))
        if act_type not in ALLOWED_ACTION_TYPES:
            errors.append(f"UNAUTHORIZED_ACTION_TYPE: {act_type}")
            continue

        try:
            adj_dec = parse_money(action.get("adjustment_amount", "0.0000"))
        except Exception:
            errors.append(f"INVALID_ADJUSTMENT_AMOUNT: {action.get('adjustment_amount')!r}")
            continue

        # 3. Amount conservation bound (AI cannot invent or inflate adjustment beyond deterministic diff)
        if abs(adj_dec) > diff_abs:
            errors.append(
                f"AMOUNT_BOUND_EXCEEDED: suggested={abs(adj_dec)} > deterministic_diff={diff_abs}"
            )
            continue

        # 4. Deterministic risk & approval level override (NEVER trust LLM self-rated risk)
        req = evaluate_approval_requirements(
            action_type=act_type,
            abs_diff_amount=max(abs(adj_dec), diff_abs),
            tenant_policy=approval_policy,
        )
        sanitized.append(
            {
                "action_type": act_type,
                "adjustment_amount": f"{adj_dec:.4f}",
                "rationale": str(action.get("rationale", "")),
                "risk_level": req.risk_level,
                "required_approval_levels": req.required_approval_levels,
            }
        )

    if errors:
        return False, errors, []

    if low_confidence:
        # Preserve deterministic high-risk / L2 dual-approval floor even on low-confidence fallback (RX2-05)
        escalate_req = evaluate_approval_requirements(
            action_type="ESCALATE_MANUAL_INVESTIGATION",
            abs_diff_amount=diff_abs,
            tenant_policy=approval_policy,
        )
        floor_risk = "HIGH" if escalate_req.risk_level == "HIGH" else "MEDIUM"
        floor_levels = max(1, escalate_req.required_approval_levels)
        return (
            True,
            ["LOW_CONFIDENCE_ESCALATED"],
            [
                {
                    "action_type": "ESCALATE_MANUAL_INVESTIGATION",
                    "adjustment_amount": "0.0000",
                    "rationale": "AI 归因置信度低于 0.65，系统护栏已自动降级为人工深度排查。",
                    "risk_level": floor_risk,
                    "required_approval_levels": floor_levels,
                }
            ],
        )

    return True, [], sanitized


def run_cluster_policy_guardrail_check(
    *,
    sample_diff_amount_str: str,
    total_abs_diff_amount_str: str,
    evidence_items: list[dict[str, Any]],
    cited_record_ids: list[str],
    confidence_score_str: str | None,
    suggested_actions: list[dict[str, Any]],
    approval_policy: dict[str, Any] | None = None,
) -> tuple[bool, list[str], list[dict[str, Any]]]:
    """Validate cluster AI output and force risk policy on CUMULATIVE batch total (anti-split)."""
    passed, errs, sanitized = run_policy_guardrail_check(
        diff_amount_str=sample_diff_amount_str,
        evidence_items=evidence_items,
        cited_record_ids=cited_record_ids,
        confidence_score_str=confidence_score_str,
        suggested_actions=suggested_actions,
        approval_policy=approval_policy,
    )
    if not passed:
        return False, errs, []

    batch_abs_total = abs(parse_money(total_abs_diff_amount_str))
    overridden: list[dict[str, Any]] = []
    for act in sanitized:
        act_type = act["action_type"]
        req = evaluate_approval_requirements(
            action_type=act_type,
            abs_diff_amount=batch_abs_total,
            tenant_policy=approval_policy,
        )
        overridden.append(
            {
                **act,
                "adjustment_mode": (
                    "MATCH_EXCEPTION_DIFF"
                    if act_type in ("MANUAL_ADJUSTMENT", "WRITE_OFF_FEE")
                    else "ZERO_NON_MONETARY"
                ),
                "cluster_total_abs_diff": f"{batch_abs_total:.4f}",
                "risk_level": req.risk_level,
                "required_approval_levels": req.required_approval_levels,
                "requires_voucher": req.requires_voucher,
            }
        )
    return True, errs, overridden
