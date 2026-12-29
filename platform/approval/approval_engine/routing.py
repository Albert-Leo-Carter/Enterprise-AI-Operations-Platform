"""Amount-tiered multi-currency approval routing (`Decimal(18, 6)` exact arithmetic)."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Any

from app.core.errors import ValidationError

QUANT_6 = Decimal("0.000001")


def quantize_amount(raw: Decimal | str | int | None) -> Decimal | None:
    if raw is None:
        return None
    if isinstance(raw, float):
        raise ValidationError("Approval amount must be passed as Decimal or string, never binary float")
    try:
        dec = Decimal(str(raw)).quantize(QUANT_6, rounding=ROUND_HALF_EVEN)
    except (InvalidOperation, ValueError) as exc:
        raise ValidationError(f"Invalid Decimal(18,6) amount: {raw!r}") from exc
    if dec < Decimal("0"):
        raise ValidationError("Approval amount must be non-negative")
    return dec


@dataclass(frozen=True)
class ResolvedStage:
    stage_order: int
    stage_name: str
    stage_mode: str  # SERIAL | COUNTERSIGN
    required_approvals: int
    approver_roles: tuple[str, ...]


@dataclass(frozen=True)
class RoutingResolution:
    matched_tier_code: str | None
    stages: tuple[ResolvedStage, ...]


def _parse_stages(raw_stages: list[dict[str, Any]]) -> tuple[ResolvedStage, ...]:
    if not raw_stages:
        raise ValidationError("Approval routing tier must define at least one stage")
    parsed: list[ResolvedStage] = []
    for idx, st in enumerate(sorted(raw_stages, key=lambda x: int(x.get("stage_order", 0))), start=1):
        mode = str(st.get("mode") or "SERIAL").upper()
        if mode not in {"SERIAL", "COUNTERSIGN"}:
            raise ValidationError(f"Unsupported stage mode '{mode}'; must be SERIAL or COUNTERSIGN")
        req_cnt = max(1, int(st.get("required_approvals", 1)))
        if mode == "SERIAL":
            req_cnt = 1
        roles = tuple(str(r).strip() for r in (st.get("approver_roles") or []) if str(r).strip())
        if not roles:
            raise ValidationError(f"Stage '{st.get('name', idx)}' must specify at least one approver_role")
        parsed.append(
            ResolvedStage(
                stage_order=idx,
                stage_name=str(st.get("name") or f"Stage {idx}"),
                stage_mode=mode,
                required_approvals=req_cnt,
                approver_roles=roles,
            )
        )
    return tuple(parsed)


def resolve_approval_route(
    *,
    currency_tiers: dict[str, list[dict[str, Any]]],
    default_stages: list[dict[str, Any]],
    amount: Decimal | None,
    currency: str,
) -> RoutingResolution:
    """Resolve multi-level approval stages based on exact Decimal(18,6) amount & currency.

    Fail-Closed: if `currency_tiers` is configured and `amount` is provided for a currency
    that has no configured tiers, raises ValidationError instead of mixing currencies.
    """
    curr = (currency or "CNY").strip().upper()
    if amount is not None and currency_tiers:
        tiers = currency_tiers.get(curr)
        if not tiers:
            raise ValidationError(
                f"No amount-tiered approval routing configured for currency '{curr}' (cross-currency fallback forbidden)"
            )
        q_amt = quantize_amount(amount)
        assert q_amt is not None
        for tier in tiers:
            min_raw = tier.get("min_amount", "0")
            max_raw = tier.get("max_amount")
            min_dec = quantize_amount(str(min_raw))
            max_dec = quantize_amount(str(max_raw)) if max_raw is not None else None
            assert min_dec is not None
            if q_amt >= min_dec and (max_dec is None or q_amt < max_dec):
                return RoutingResolution(
                    matched_tier_code=str(tier.get("tier_code") or "TIER"),
                    stages=_parse_stages(list(tier.get("stages") or [])),
                )
        raise ValidationError(
            f"Amount {q_amt} {curr} did not match any configured tier range in approval template"
        )

    if default_stages:
        return RoutingResolution(matched_tier_code="DEFAULT", stages=_parse_stages(default_stages))

    raise ValidationError("Approval template has neither matching currency tiers nor default_stages")
