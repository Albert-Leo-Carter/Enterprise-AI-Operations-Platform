"""Deterministic multi-stage reconciliation engine backed by DuckDB DECIMAL(18, 4) & Python Decimal.

Architecture Invariants:
- ZERO LLM / AI involvement.
- Every monetary calculation uses DuckDB DECIMAL(18, 4) or Python Decimal (ROUND_HALF_EVEN).
- Isolated per-job DuckDB in-memory connection (never shares state across tenants or jobs).
- Supports all 4 V1.0 scopes: ORDER_PAYMENT, ORDER_ERP, PAYMENT_ERP, THREE_WAY.
- Stages: S0_DEDUP -> S1_EXACT (1:1) -> S2_1_TO_N -> S3_N_TO_1 -> S4_SUBSET -> S5_UNMATCHED -> S6_THREE_WAY.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from decimal import Decimal
from typing import Any
from uuid import UUID

import duckdb
import pyarrow as pa
from sqlalchemy import or_  # noqa: F401 - optional type hints unused

from app.core.config import get_settings
from app.core.decimal_utils import ZERO_DECIMAL, format_money, quantize_money
from app.core.uuid_utils import generate_uuid7

DEFAULT_STATUS_MATRIX: dict[str, list[str]] = {
    "PAID": ["PAID", "SETTLED", "SHIPPED"],
    "SETTLED": ["PAID", "SETTLED", "SHIPPED"],
    "SHIPPED": ["PAID", "SETTLED", "SHIPPED"],
    "REFUNDED": ["REFUNDED"],
    "PARTIAL_REFUND": ["PARTIAL_REFUND", "PAID", "SETTLED", "REFUNDED"],
    "CANCELLED": ["CANCELLED"],
}


@dataclass(frozen=True, slots=True)
class ReconTxRecord:
    id: UUID
    business_key: str
    parent_business_key: str | None
    external_ref_key: str | None
    trans_type: str
    amount: Decimal
    standard_status: str
    biz_time: datetime
    biz_date: date
    counterparty_id: str | None
    duplicate_flag: str  # NONE | EXACT_DUP | KEY_CONFLICT
    system_type: str
    currency: str = "CNY"


@dataclass(frozen=True)
class ReconRuleConfig:
    recon_scope: str  # ORDER_PAYMENT | ORDER_ERP | PAYMENT_ERP | THREE_WAY
    amount_tolerance: Decimal = ZERO_DECIMAL
    enable_1_to_n: bool = True
    enable_n_to_1: bool = True
    enable_subset_match: bool = False
    cross_period_days: int = 1
    match_key_config: dict[str, Any] = field(default_factory=dict)
    status_compatibility_matrix: dict[str, list[str]] = field(default_factory=lambda: DEFAULT_STATUS_MATRIX)
    low_risk_threshold: Decimal = Decimal("10000.0000")
    high_risk_threshold: Decimal = Decimal("50000.0000")


@dataclass(slots=True)
class MatchItemDraft:
    transaction_id: UUID
    side: str  # LEFT | RIGHT | THIRD
    allocated_amount: Decimal


@dataclass(slots=True)
class MatchDraft:
    id: UUID
    match_relation: str  # ONE_TO_ONE | ONE_TO_MANY | MANY_TO_ONE | SUBSET_CANDIDATE
    match_stage: str  # S1_EXACT | S2_1_TO_N | S3_N_TO_1 | S4_SUBSET
    match_status: str  # EXACT_MATCH | TOLERANCE_MATCH | AMOUNT_DIFF | STATUS_DIFF | CANDIDATE_PENDING
    match_key_value: str
    left_amount: Decimal
    right_amount: Decimal
    diff_amount: Decimal
    items: list[MatchItemDraft]


@dataclass(slots=True)
class ExceptionDraft:
    id: UUID
    match_id: UUID | None
    exception_type: str
    severity: str  # LOW | MEDIUM | HIGH | CRITICAL
    primary_business_key: str
    related_tx_ids: dict[str, list[str]]
    expected_amount: Decimal
    actual_amount: Decimal
    diff_amount: Decimal
    diff_detail: dict[str, Any]


@dataclass(frozen=True, slots=True)
class CarryoverCandidate:
    carryover_id: UUID
    version: int
    pair_scope: str  # LEFT_RIGHT | LEFT_THIRD
    anchor_side: str  # LEFT | RIGHT | THIRD
    waiting_side: str  # LEFT | RIGHT | THIRD
    origin_tx_id: UUID
    match_business_key: str
    match_parent_key: str | None
    match_external_key: str | None
    expected_amount: Decimal
    anchor_status: str
    origin_biz_date: date
    target_settle_date: date
    currency: str = "CNY"


@dataclass(frozen=True, slots=True)
class CarryoverSettlementDraft:
    carryover_id: UUID
    version: int
    pair_scope: str
    settled_match_id: UUID
    settled_tx_ids: list[str]
    settled_amount: Decimal
    settled_diff_amount: Decimal


@dataclass
class ReconciliationRunResult:
    left_total_count: int = 0
    right_total_count: int = 0
    left_total_amount: Decimal = ZERO_DECIMAL
    right_total_amount: Decimal = ZERO_DECIMAL
    matched_count: int = 0
    matched_amount: Decimal = ZERO_DECIMAL
    net_diff_amount: Decimal = ZERO_DECIMAL
    carryover_settled_count: int = 0
    carryover_settled_amount: Decimal = ZERO_DECIMAL
    matches: list[MatchDraft] = field(default_factory=list)
    exceptions: list[ExceptionDraft] = field(default_factory=list)
    carryover_settlements: list[CarryoverSettlementDraft] = field(default_factory=list)
    stage_stats: dict[str, dict[str, Any]] = field(default_factory=dict)


def _classify_severity(abs_diff: Decimal, rule: ReconRuleConfig) -> str:
    if abs_diff > rule.high_risk_threshold:
        return "CRITICAL"
    if abs_diff > rule.low_risk_threshold:
        return "HIGH"
    return "MEDIUM"


def _effective_group_status(records: list[ReconTxRecord], group_sum: Decimal) -> str:
    if len(records) == 1:
        return records[0].standard_status
    types = {r.trans_type for r in records}
    statuses = {r.standard_status for r in records}
    if "REFUND" in types or "REFUNDED" in statuses:
        if group_sum == ZERO_DECIMAL:
            return "REFUNDED"
        return "PARTIAL_REFUND"
    if len(statuses) == 1:
        return next(iter(statuses))
    if "PAID" in statuses:
        return "PAID"
    if "SETTLED" in statuses:
        return "SETTLED"
    if "SHIPPED" in statuses:
        return "SHIPPED"
    return sorted(statuses)[0]


def _compile_status_matrix(matrix: dict[str, list[str]] | None) -> dict[str, frozenset[str]]:
    active_matrix = matrix if matrix else DEFAULT_STATUS_MATRIX
    return {k.upper(): frozenset(x.upper() for x in vs) for k, vs in active_matrix.items()}


def _statuses_compatible(
    left_status: str,
    right_status: str,
    matrix: dict[str, list[str]] | dict[str, frozenset[str]],
) -> bool:
    ls = left_status.upper()
    rs = right_status.upper()
    if ls == rs:
        return True
    active_matrix = matrix if matrix else DEFAULT_STATUS_MATRIX
    allowed = active_matrix.get(ls)
    if not allowed:
        return False
    if isinstance(allowed, frozenset):
        return rs in allowed
    return rs in {x.upper() for x in allowed}


def _create_duckdb_sandbox() -> duckdb.DuckDBPyConnection:
    settings = get_settings()
    con = duckdb.connect(database=":memory:")
    con.execute(f"SET memory_limit='{settings.DUCKDB_MEMORY_LIMIT}'")
    con.execute(f"SET threads={int(settings.DUCKDB_THREADS)}")
    return con


def _register_tx_table(
    con: duckdb.DuckDBPyConnection,
    name: str,
    records: list[ReconTxRecord],
    *,
    include_amounts: bool = True,
) -> None:
    cols: dict[str, pa.Array] = {
        "id": pa.array([str(r.id) for r in records], type=pa.string()),
        "business_key": pa.array([r.business_key for r in records], type=pa.string()),
        "parent_business_key": pa.array([r.parent_business_key for r in records], type=pa.string()),
        "external_ref_key": pa.array([r.external_ref_key for r in records], type=pa.string()),
        "currency": pa.array([(r.currency or "CNY").upper()[:3] for r in records], type=pa.string()),
    }
    if include_amounts:
        dec_type = pa.decimal128(18, 4)
        cols["amount"] = pa.array([r.amount for r in records], type=dec_type)
        cols["standard_status"] = pa.array([r.standard_status for r in records], type=pa.string())
    con.register(name, pa.table(cols))


def _find_exact_subset_solutions(
    candidates: list[ReconTxRecord],
    target_amount: Decimal,
    *,
    max_candidates: int = 15,
    max_solutions: int = 2,
) -> list[list[ReconTxRecord]]:
    """Bounded exact subset-sum using int64 fixed-point (scaled 10,000) to avoid floats."""
    if not candidates or len(candidates) > max_candidates:
        return []
    target_int = int(quantize_money(target_amount) * 10000)
    scaled = [(r, int(quantize_money(r.amount) * 10000)) for r in candidates]
    solutions: list[list[ReconTxRecord]] = []

    def backtrack(idx: int, current_sum: int, chosen: list[ReconTxRecord]) -> None:
        if len(solutions) >= max_solutions:
            return
        if len(chosen) >= 2 and current_sum == target_int:
            solutions.append(list(chosen))
            return
        if idx >= len(scaled):
            return
        rec, val = scaled[idx]
        chosen.append(rec)
        backtrack(idx + 1, current_sum + val, chosen)
        chosen.pop()
        backtrack(idx + 1, current_sum, chosen)

    backtrack(0, 0, [])
    return solutions


ALLOWED_JOIN_FIELDS: frozenset[str] = frozenset(
    {"business_key", "parent_business_key", "external_ref_key"}
)
MATCH_KEY_CONFIG_KEYS: tuple[str, ...] = (
    "s1_left_key",
    "s1_right_key",
    "s2_left_key",
    "s2_right_key",
    "s3_left_key",
    "s3_right_key",
)


def validate_match_key_config(config: dict[str, Any] | None) -> dict[str, str]:
    """Validate join field names against strict column allowlist (prevents DuckDB SQL injection)."""
    if not config:
        return {}
    if not isinstance(config, dict):
        raise ValueError("match_key_config must be a JSON object")
    unknown_keys = set(config.keys()) - set(MATCH_KEY_CONFIG_KEYS)
    if unknown_keys:
        raise ValueError(f"Unsupported match_key_config keys: {sorted(unknown_keys)}")
    cleaned: dict[str, str] = {}
    for k, v in config.items():
        if not isinstance(v, str) or v not in ALLOWED_JOIN_FIELDS:
            raise ValueError(
                f"Invalid join column {v!r} for {k}; allowed columns: {sorted(ALLOWED_JOIN_FIELDS)}"
            )
        cleaned[k] = v
    return cleaned


def _side_bucket(side_label: str) -> str:
    upper = side_label.upper()
    if upper == "THIRD":
        return "third"
    if upper == "RIGHT":
        return "right"
    return "left"


def _build_related_tx_ids(
    left_ids: list[str] | None = None,
    right_ids: list[str] | None = None,
    *,
    left_side_label: str = "LEFT",
    right_side_label: str = "RIGHT",
) -> dict[str, list[str]]:
    buckets: dict[str, list[str]] = {"left": [], "right": [], "third": []}
    if left_ids:
        buckets[_side_bucket(left_side_label)].extend(left_ids)
    if right_ids:
        buckets[_side_bucket(right_side_label)].extend(right_ids)
    return buckets


def _extract_join_value(rec: ReconTxRecord, field_name: str) -> str | None:
    if field_name not in ALLOWED_JOIN_FIELDS:
        raise ValueError(f"Disallowed join column: {field_name!r}")
    val = getattr(rec, field_name, None)
    if val is None or str(val).strip() == "":
        return None
    return str(val).strip()


def _settle_open_carryovers_stage(
    *,
    open_carryovers: list[CarryoverCandidate],
    left_pool: dict[UUID, ReconTxRecord],
    right_pool: dict[UUID, ReconTxRecord],
    left_side_label: str,
    right_side_label: str,
    rule: ReconRuleConfig,
    tol: Decimal,
    matrix: dict[str, list[str]],
    res: ReconciliationRunResult,
) -> None:
    """Deterministically settle active cross-period carryovers against leftover period items."""
    expected_pair_scope = "LEFT_THIRD" if right_side_label.upper() == "THIRD" else "LEFT_RIGHT"
    scoped = sorted(
        [c for c in open_carryovers if c.pair_scope == expected_pair_scope],
        key=lambda c: (c.origin_biz_date, str(c.carryover_id)),
    )
    if not scoped:
        res.stage_stats["S5_CARRYOVER"] = {"settled_count": 0, "settled_amount": "0.0000"}
        return

    lookback = max(rule.cross_period_days, 0)
    settled_count = 0
    settled_total_amt = ZERO_DECIMAL

    # Pre-index leftover pools by all 3 join keys -> O(M + N) instead of O(M * N) scan
    def _build_key_index(pool: dict[UUID, ReconTxRecord]) -> dict[str, list[ReconTxRecord]]:
        idx: dict[str, list[ReconTxRecord]] = defaultdict(list)
        for tx in pool.values():
            if tx.business_key:
                idx[tx.business_key].append(tx)
            if tx.parent_business_key and tx.parent_business_key != tx.business_key:
                idx[tx.parent_business_key].append(tx)
            if (
                tx.external_ref_key
                and tx.external_ref_key != tx.business_key
                and tx.external_ref_key != tx.parent_business_key
            ):
                idx[tx.external_ref_key].append(tx)
        return idx

    left_key_idx = _build_key_index(left_pool) if left_pool else {}
    right_key_idx = _build_key_index(right_pool) if right_pool else {}

    for co in scoped:
        if co.waiting_side.upper() == right_side_label.upper():
            target_pool = right_pool
            target_idx = right_key_idx
            new_item_side = right_side_label.upper()
        elif co.waiting_side.upper() == left_side_label.upper():
            target_pool = left_pool
            target_idx = left_key_idx
            new_item_side = left_side_label.upper()
        else:
            continue

        co_keys = {k for k in (co.match_business_key, co.match_parent_key, co.match_external_key) if k}
        if not co_keys:
            continue
        min_date = co.origin_biz_date - timedelta(days=lookback)
        max_date = co.target_settle_date

        co_currency = (co.currency or "CNY").upper()[:3]
        key_matches: list[ReconTxRecord] = []
        seen_tx_ids: set[UUID] = set()
        for k in co_keys:
            for tx in target_idx.get(k, ()):
                if tx.id in seen_tx_ids or tx.id not in target_pool:
                    continue
                if (tx.currency or "CNY").upper()[:3] != co_currency:
                    continue
                if tx.biz_date < min_date or tx.biz_date > max_date:
                    continue
                seen_tx_ids.add(tx.id)
                key_matches.append(tx)
        if not key_matches:
            continue

        exact_cands = [
            tx
            for tx in key_matches
            if abs(co.expected_amount - tx.amount) <= tol
            and _statuses_compatible(co.anchor_status, tx.standard_status, matrix)
        ]
        chosen_txs: list[ReconTxRecord] = []
        rel_type = "CARRYOVER_1_TO_1"
        if exact_cands:
            exact_cands.sort(key=lambda t: (abs(co.expected_amount - t.amount), t.biz_date, str(t.id)))
            chosen_txs = [exact_cands[0]]
        elif rule.enable_1_to_n and len(key_matches) >= 2:
            grp_sum = quantize_money(sum((t.amount for t in key_matches), ZERO_DECIMAL))
            eff_st = _effective_group_status(key_matches, grp_sum)
            if abs(co.expected_amount - grp_sum) <= tol and _statuses_compatible(co.anchor_status, eff_st, matrix):
                chosen_txs = sorted(key_matches, key=lambda t: (t.biz_date, str(t.id)))
                rel_type = "CARRYOVER_1_TO_N"

        if not chosen_txs:
            continue

        for tx in chosen_txs:
            target_pool.pop(tx.id, None)

        settled_sum = quantize_money(sum((t.amount for t in chosen_txs), ZERO_DECIMAL))
        if co.anchor_side.upper() == left_side_label.upper():
            l_amt = quantize_money(co.expected_amount)
            r_amt = settled_sum
        else:
            l_amt = settled_sum
            r_amt = quantize_money(co.expected_amount)
        diff_amt = quantize_money(l_amt - r_amt)

        match_id = generate_uuid7()
        items = [
            MatchItemDraft(transaction_id=t.id, side=new_item_side, allocated_amount=t.amount)
            for t in chosen_txs
        ]
        # Avoid uq_match_items_tx_once collision if LEFT origin tx already participated in J2 THREE_WAY
        if co.pair_scope != "LEFT_THIRD":
            items.append(
                MatchItemDraft(
                    transaction_id=co.origin_tx_id,
                    side=co.anchor_side.upper(),
                    allocated_amount=quantize_money(co.expected_amount),
                )
            )

        res.matches.append(
            MatchDraft(
                id=match_id,
                match_relation=rel_type,
                match_stage="S5_CARRYOVER",
                match_status="CARRYOVER_SETTLED",
                match_key_value=co.match_business_key,
                left_amount=l_amt,
                right_amount=r_amt,
                diff_amount=diff_amt,
                items=items,
            )
        )
        res.carryover_settlements.append(
            CarryoverSettlementDraft(
                carryover_id=co.carryover_id,
                version=co.version,
                pair_scope=co.pair_scope,
                settled_match_id=match_id,
                settled_tx_ids=[str(t.id) for t in chosen_txs],
                settled_amount=settled_sum,
                settled_diff_amount=diff_amt,
            )
        )
        settled_count += 1
        settled_total_amt = quantize_money(settled_total_amt + settled_sum)

    res.carryover_settled_count += settled_count
    res.carryover_settled_amount = quantize_money(res.carryover_settled_amount + settled_total_amt)
    res.stage_stats["S5_CARRYOVER"] = {
        "settled_count": settled_count,
        "settled_amount": format_money(settled_total_amt),
    }


def _reconcile_two_way(
    left_all: list[ReconTxRecord],
    right_all: list[ReconTxRecord],
    rule: ReconRuleConfig,
    *,
    adjacent_left: list[ReconTxRecord] | None = None,
    adjacent_right: list[ReconTxRecord] | None = None,
    open_carryovers: list[CarryoverCandidate] | None = None,
    left_side_label: str = "LEFT",
    right_side_label: str = "RIGHT",
    emit_three_way_keys: dict[str, tuple[str, str]] | None = None,
    collect_matches: bool = True,
) -> ReconciliationRunResult:
    """Run deterministic two-way pipeline (S0 -> S5) inside an isolated DuckDB sandbox."""
    res = ReconciliationRunResult()
    matrix = _compile_status_matrix(rule.status_compatibility_matrix)
    tol = abs(quantize_money(rule.amount_tolerance))
    keys_cfg = validate_match_key_config(rule.match_key_config)

    # Configurable join fields validated against strict allowlist
    s1_left_field = keys_cfg.get("s1_left_key", "business_key")
    s1_right_field = keys_cfg.get("s1_right_key", "parent_business_key")
    s2_left_field = keys_cfg.get("s2_left_key", "business_key")
    s2_right_field = keys_cfg.get("s2_right_key", "parent_business_key")
    s3_left_field = keys_cfg.get("s3_left_key", "external_ref_key")
    s3_right_field = keys_cfg.get("s3_right_key", "business_key")

    # Exclude EXACT_DUP rows completely from active totals and matching pools
    left_active = [r for r in left_all if r.duplicate_flag != "EXACT_DUP"]
    right_active = [r for r in right_all if r.duplicate_flag != "EXACT_DUP"]

    res.left_total_count = len(left_active)
    res.right_total_count = len(right_active)
    res.left_total_amount = quantize_money(sum((r.amount for r in left_active), ZERO_DECIMAL))
    res.right_total_amount = quantize_money(sum((r.amount for r in right_active), ZERO_DECIMAL))

    # --- Stage 0: Pre-screen KEY_CONFLICT duplicate rows ---
    s0_exc = 0
    left_pool: dict[UUID, ReconTxRecord] = {}
    right_pool: dict[UUID, ReconTxRecord] = {}
    for r in left_active:
        if r.duplicate_flag == "KEY_CONFLICT":
            res.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="DUPLICATE_DATA",
                    severity="HIGH",
                    primary_business_key=r.business_key,
                    related_tx_ids=_build_related_tx_ids(
                        left_ids=[str(r.id)],
                        left_side_label=left_side_label,
                        right_side_label=right_side_label,
                    ),
                    expected_amount=r.amount,
                    actual_amount=ZERO_DECIMAL,
                    diff_amount=r.amount,
                    diff_detail={
                        "side": left_side_label,
                        "system_type": r.system_type,
                        "reason": "KEY_CONFLICT detected during standardization",
                        "status": r.standard_status,
                    },
                )
            )
            s0_exc += 1
        else:
            left_pool[r.id] = r

    for r in right_active:
        if r.duplicate_flag == "KEY_CONFLICT":
            res.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="DUPLICATE_DATA",
                    severity="HIGH",
                    primary_business_key=r.business_key,
                    related_tx_ids=_build_related_tx_ids(
                        right_ids=[str(r.id)],
                        left_side_label=left_side_label,
                        right_side_label=right_side_label,
                    ),
                    expected_amount=ZERO_DECIMAL,
                    actual_amount=r.amount,
                    diff_amount=quantize_money(-r.amount),
                    diff_detail={
                        "side": right_side_label,
                        "system_type": r.system_type,
                        "reason": "KEY_CONFLICT detected during standardization",
                        "status": r.standard_status,
                    },
                )
            )
            s0_exc += 1
        else:
            right_pool[r.id] = r
    res.stage_stats["S0_DEDUP"] = {"exceptions": s0_exc}

    def _build_pair_key_expr(alias: str, primary_field: str, fallback_field: str) -> str:
        return f"COALESCE(NULLIF({alias}.{primary_field}, ''), NULLIF({alias}.{fallback_field}, ''))"

    con = _create_duckdb_sandbox()
    matched_amount_acc = ZERO_DECIMAL
    gen_uuid = generate_uuid7
    try:
        # --- Stage 1: Exact 1:1 matching via DuckDB ---
        s1_matched = 0
        s1_exc = 0
        if left_pool and right_pool:
            _register_tx_table(con, "u_left_s1", list(left_pool.values()), include_amounts=False)
            _register_tx_table(con, "u_right_s1", list(right_pool.values()), include_amounts=False)
            r_key_expr = _build_pair_key_expr("r", s1_right_field, "business_key")
            l_key_expr = f"NULLIF(l.{s1_left_field}, '')"
            rows_s1 = con.execute(
                f"""
                WITH lk AS (
                    SELECT id, {l_key_expr} AS jk, currency
                    FROM u_left_s1 l
                    WHERE {l_key_expr} IS NOT NULL
                ),
                rk AS (
                    SELECT id, {r_key_expr} AS jk, currency
                    FROM u_right_s1 r
                    WHERE {r_key_expr} IS NOT NULL
                ),
                l_uniq AS (
                    SELECT jk, currency, MIN(id) AS id
                    FROM lk GROUP BY jk, currency HAVING COUNT(*) = 1
                ),
                r_uniq AS (
                    SELECT jk, currency, MIN(id) AS id
                    FROM rk GROUP BY jk, currency HAVING COUNT(*) = 1
                )
                SELECT l_uniq.jk, l_uniq.id, r_uniq.id
                FROM l_uniq
                JOIN r_uniq ON l_uniq.jk = r_uniq.jk AND l_uniq.currency = r_uniq.currency
                """
            ).fetchall()
            con.unregister("u_left_s1")
            con.unregister("u_right_s1")

            tol_str = format_money(tol)
            for jk, lid_s, rid_s in rows_s1:
                lid = UUID(lid_s)
                rid = UUID(rid_s)
                l_rec = left_pool.pop(lid, None)
                if l_rec is None:
                    continue
                r_rec = right_pool.pop(rid, None)
                if r_rec is None:
                    left_pool[lid] = l_rec
                    continue
                l_amt = l_rec.amount
                r_amt = r_rec.amount
                diff_amt = l_amt - r_amt
                l_st = l_rec.standard_status
                r_st = r_rec.standard_status
                status_ok = _statuses_compatible(l_st, r_st, matrix)

                if abs(diff_amt) <= tol and status_ok:
                    m_status = "EXACT_MATCH" if diff_amt == ZERO_DECIMAL else "TOLERANCE_MATCH"
                    res.matched_count += 1
                    matched_amount_acc += l_amt
                    s1_matched += 1
                elif abs(diff_amt) > tol:
                    m_status = "AMOUNT_DIFF"
                else:
                    m_status = "STATUS_DIFF"

                match_id = gen_uuid() if collect_matches else None
                if collect_matches and match_id is not None:
                    res.matches.append(
                        MatchDraft(
                            id=match_id,
                            match_relation="ONE_TO_ONE",
                            match_stage="S1_EXACT",
                            match_status=m_status,
                            match_key_value=jk,
                            left_amount=l_amt,
                            right_amount=r_amt,
                            diff_amount=diff_amt,
                            items=[
                                MatchItemDraft(transaction_id=l_rec.id, side=left_side_label, allocated_amount=l_amt),
                                MatchItemDraft(transaction_id=r_rec.id, side=right_side_label, allocated_amount=r_amt),
                            ],
                        )
                    )
                if emit_three_way_keys is not None:
                    emit_three_way_keys[l_rec.business_key] = (l_st, r_st)

                if m_status in ("AMOUNT_DIFF", "STATUS_DIFF"):
                    s1_exc += 1
                    res.exceptions.append(
                        ExceptionDraft(
                            id=gen_uuid(),
                            match_id=match_id,
                            exception_type=m_status,
                            severity=_classify_severity(abs(diff_amt), rule) if m_status == "AMOUNT_DIFF" else "HIGH",
                            primary_business_key=l_rec.business_key,
                            related_tx_ids=_build_related_tx_ids(
                                left_ids=[str(l_rec.id)],
                                right_ids=[str(r_rec.id)],
                                left_side_label=left_side_label,
                                right_side_label=right_side_label,
                            ),
                            expected_amount=l_amt,
                            actual_amount=r_amt,
                            diff_amount=diff_amt,
                            diff_detail={
                                "relation": "ONE_TO_ONE",
                                "left_status": l_st,
                                "right_status": r_st,
                                "tolerance": tol_str,
                            },
                        )
                    )
            del rows_s1
        res.stage_stats["S1_EXACT"] = {"matched": s1_matched, "exceptions": s1_exc}

        # --- Stage 2: Relation-key 1:N matching (1 left -> N right via DuckDB SUM DECIMAL) ---
        s2_matched = 0
        s2_exc = 0
        if rule.enable_1_to_n and left_pool and right_pool:
            _register_tx_table(con, "u_left_s2", list(left_pool.values()))
            _register_tx_table(con, "u_right_s2", list(right_pool.values()))
            r_agg_rows = con.execute(
                f"""
                WITH lk AS (
                    SELECT id, NULLIF(l.{s2_left_field}, '') AS jk, currency, amount
                    FROM u_left_s2 l
                    WHERE NULLIF(l.{s2_left_field}, '') IS NOT NULL
                ),
                l_uniq AS (
                    SELECT jk, currency, MIN(id) AS left_id, MIN(amount) AS left_amt
                    FROM lk GROUP BY jk, currency HAVING COUNT(*) = 1
                ),
                r_agg AS (
                    SELECT NULLIF(r.{s2_right_field}, '') AS jk,
                           currency,
                           COUNT(*) AS r_cnt,
                           CAST(SUM(r.amount) AS DECIMAL(18, 4)) AS r_sum
                    FROM u_right_s2 r
                    WHERE NULLIF(r.{s2_right_field}, '') IS NOT NULL
                    GROUP BY jk, currency
                    HAVING COUNT(*) >= 2
                )
                SELECT l_uniq.jk, l_uniq.currency, l_uniq.left_id,
                       CAST(l_uniq.left_amt AS VARCHAR),
                       CAST(r_agg.r_sum AS VARCHAR),
                       CAST((l_uniq.left_amt - r_agg.r_sum) AS VARCHAR)
                FROM l_uniq
                JOIN r_agg ON l_uniq.jk = r_agg.jk AND l_uniq.currency = r_agg.currency
                """
            ).fetchall()
            con.unregister("u_left_s2")
            con.unregister("u_right_s2")

            right_by_key: dict[tuple[str, str], list[ReconTxRecord]] = defaultdict(list)
            for rr in right_pool.values():
                rv = _extract_join_value(rr, s2_right_field)
                if rv:
                    right_by_key[(rv, (rr.currency or "CNY").upper()[:3])].append(rr)

            for jk, ccy, lid_s, l_amt_s, r_sum_s, diff_s in r_agg_rows:
                lid = UUID(lid_s)
                if lid not in left_pool:
                    continue
                r_group = [rr for rr in right_by_key.get((jk, ccy), []) if rr.id in right_pool]
                if len(r_group) < 2:
                    continue
                l_rec = left_pool.pop(lid)
                for rr in r_group:
                    right_pool.pop(rr.id, None)

                l_amt = quantize_money(Decimal(l_amt_s))
                r_amt = quantize_money(Decimal(r_sum_s))
                diff_amt = quantize_money(Decimal(diff_s))
                eff_r_status = _effective_group_status(r_group, r_amt)
                status_ok = _statuses_compatible(l_rec.standard_status, eff_r_status, matrix)

                if abs(diff_amt) <= tol and status_ok:
                    m_status = "EXACT_MATCH" if diff_amt == ZERO_DECIMAL else "TOLERANCE_MATCH"
                    res.matched_count += 1
                    matched_amount_acc += l_amt
                    s2_matched += 1
                elif abs(diff_amt) > tol:
                    m_status = "AMOUNT_DIFF"
                else:
                    m_status = "STATUS_DIFF"

                match_id = gen_uuid() if collect_matches else None
                if collect_matches and match_id is not None:
                    items = [MatchItemDraft(transaction_id=l_rec.id, side=left_side_label, allocated_amount=l_amt)] + [
                        MatchItemDraft(transaction_id=rr.id, side=right_side_label, allocated_amount=rr.amount)
                        for rr in r_group
                    ]
                    res.matches.append(
                        MatchDraft(
                            id=match_id,
                            match_relation="ONE_TO_MANY",
                            match_stage="S2_1_TO_N",
                            match_status=m_status,
                            match_key_value=jk,
                            left_amount=l_amt,
                            right_amount=r_amt,
                            diff_amount=diff_amt,
                            items=items,
                        )
                    )
                if emit_three_way_keys is not None:
                    emit_three_way_keys[l_rec.business_key] = (l_rec.standard_status, eff_r_status)

                if m_status in ("AMOUNT_DIFF", "STATUS_DIFF"):
                    s2_exc += 1
                    res.exceptions.append(
                        ExceptionDraft(
                            id=generate_uuid7(),
                            match_id=match_id,
                            exception_type=m_status,
                            severity=_classify_severity(abs(diff_amt), rule) if m_status == "AMOUNT_DIFF" else "HIGH",
                            primary_business_key=l_rec.business_key,
                            related_tx_ids=_build_related_tx_ids(
                                left_ids=[str(l_rec.id)],
                                right_ids=[str(rr.id) for rr in r_group],
                                left_side_label=left_side_label,
                                right_side_label=right_side_label,
                            ),
                            expected_amount=l_amt,
                            actual_amount=r_amt,
                            diff_amount=diff_amt,
                            diff_detail={
                                "relation": "ONE_TO_MANY",
                                "right_count": len(r_group),
                                "left_status": l_rec.standard_status,
                                "right_effective_status": eff_r_status,
                            },
                        )
                    )
        res.stage_stats["S2_1_TO_N"] = {"matched": s2_matched, "exceptions": s2_exc}

        # --- Stage 3: Relation-key N:1 matching (N left -> 1 right via DuckDB SUM DECIMAL) ---
        s3_matched = 0
        s3_exc = 0
        if rule.enable_n_to_1 and left_pool and right_pool:
            _register_tx_table(con, "u_left_s3", list(left_pool.values()))
            _register_tx_table(con, "u_right_s3", list(right_pool.values()))
            l_agg_rows = con.execute(
                f"""
                WITH l_agg AS (
                    SELECT NULLIF(l.{s3_left_field}, '') AS jk,
                           currency,
                           COUNT(*) AS l_cnt,
                           CAST(SUM(l.amount) AS DECIMAL(18, 4)) AS l_sum
                    FROM u_left_s3 l
                    WHERE NULLIF(l.{s3_left_field}, '') IS NOT NULL
                    GROUP BY jk, currency
                    HAVING COUNT(*) >= 2
                ),
                rk AS (
                    SELECT id, NULLIF(r.{s3_right_field}, '') AS jk, currency, amount
                    FROM u_right_s3 r
                    WHERE NULLIF(r.{s3_right_field}, '') IS NOT NULL
                ),
                r_uniq AS (
                    SELECT jk, currency, MIN(id) AS right_id, MIN(amount) AS right_amt
                    FROM rk GROUP BY jk, currency HAVING COUNT(*) = 1
                )
                SELECT l_agg.jk, l_agg.currency, r_uniq.right_id,
                       CAST(l_agg.l_sum AS VARCHAR),
                       CAST(r_uniq.right_amt AS VARCHAR),
                       CAST((l_agg.l_sum - r_uniq.right_amt) AS VARCHAR)
                FROM l_agg
                JOIN r_uniq ON l_agg.jk = r_uniq.jk AND l_agg.currency = r_uniq.currency
                """
            ).fetchall()
            con.unregister("u_left_s3")
            con.unregister("u_right_s3")

            left_by_key: dict[tuple[str, str], list[ReconTxRecord]] = defaultdict(list)
            for ll in left_pool.values():
                lv = _extract_join_value(ll, s3_left_field)
                if lv:
                    left_by_key[(lv, (ll.currency or "CNY").upper()[:3])].append(ll)

            for jk, ccy, rid_s, l_sum_s, r_amt_s, diff_s in l_agg_rows:
                rid = UUID(rid_s)
                if rid not in right_pool:
                    continue
                l_group = [ll for ll in left_by_key.get((jk, ccy), []) if ll.id in left_pool]
                if len(l_group) < 2:
                    continue
                r_rec = right_pool.pop(rid)
                for ll in l_group:
                    left_pool.pop(ll.id, None)

                l_amt = quantize_money(Decimal(l_sum_s))
                r_amt = quantize_money(Decimal(r_amt_s))
                diff_amt = quantize_money(Decimal(diff_s))
                eff_l_status = _effective_group_status(l_group, l_amt)
                status_ok = _statuses_compatible(eff_l_status, r_rec.standard_status, matrix)

                if abs(diff_amt) <= tol and status_ok:
                    m_status = "EXACT_MATCH" if diff_amt == ZERO_DECIMAL else "TOLERANCE_MATCH"
                    res.matched_count += 1
                    matched_amount_acc += l_amt
                    s3_matched += 1
                elif abs(diff_amt) > tol:
                    m_status = "AMOUNT_DIFF"
                else:
                    m_status = "STATUS_DIFF"

                match_id = gen_uuid() if collect_matches else None
                if collect_matches and match_id is not None:
                    items = [
                        MatchItemDraft(transaction_id=ll.id, side=left_side_label, allocated_amount=ll.amount)
                        for ll in l_group
                    ] + [MatchItemDraft(transaction_id=r_rec.id, side=right_side_label, allocated_amount=r_amt)]
                    res.matches.append(
                        MatchDraft(
                            id=match_id,
                            match_relation="MANY_TO_ONE",
                            match_stage="S3_N_TO_1",
                            match_status=m_status,
                            match_key_value=jk,
                            left_amount=l_amt,
                            right_amount=r_amt,
                            diff_amount=diff_amt,
                            items=items,
                        )
                    )
                if emit_three_way_keys is not None:
                    for ll in l_group:
                        emit_three_way_keys[ll.business_key] = (ll.standard_status, r_rec.standard_status)

                if m_status in ("AMOUNT_DIFF", "STATUS_DIFF"):
                    s3_exc += 1
                    res.exceptions.append(
                        ExceptionDraft(
                            id=generate_uuid7(),
                            match_id=match_id,
                            exception_type=m_status,
                            severity=_classify_severity(abs(diff_amt), rule) if m_status == "AMOUNT_DIFF" else "HIGH",
                            primary_business_key=jk,
                            related_tx_ids=_build_related_tx_ids(
                                left_ids=[str(ll.id) for ll in l_group],
                                right_ids=[str(r_rec.id)],
                                left_side_label=left_side_label,
                                right_side_label=right_side_label,
                            ),
                            expected_amount=l_amt,
                            actual_amount=r_amt,
                            diff_amount=diff_amt,
                            diff_detail={
                                "relation": "MANY_TO_ONE",
                                "left_count": len(l_group),
                                "left_effective_status": eff_l_status,
                                "right_status": r_rec.standard_status,
                            },
                        )
                    )
        res.stage_stats["S3_N_TO_1"] = {"matched": s3_matched, "exceptions": s3_exc}
    finally:
        con.close()

    res.matched_amount = quantize_money(matched_amount_acc)

    # --- Stage 4: Optional constrained subset-sum candidate matching (NEVER auto-closed!) ---
    s4_candidates = 0
    if rule.enable_subset_match and left_pool and right_pool:
        left_by_cp: dict[tuple[str, str], list[ReconTxRecord]] = defaultdict(list)
        for ll in left_pool.values():
            if ll.counterparty_id:
                left_by_cp[(ll.counterparty_id, (ll.currency or "CNY").upper()[:3])].append(ll)
        max_delta = timedelta(hours=24)
        for r_rec in list(right_pool.values()):
            if not r_rec.counterparty_id:
                continue
            r_ccy = (r_rec.currency or "CNY").upper()[:3]
            window_cands = [
                ll
                for ll in left_by_cp.get((r_rec.counterparty_id, r_ccy), ())
                if ll.id in left_pool and abs(ll.biz_time - r_rec.biz_time) <= max_delta
            ]
            if len(window_cands) < 2 or len(window_cands) > 15:
                continue
            solutions = _find_exact_subset_solutions(window_cands, r_rec.amount, max_candidates=15, max_solutions=2)
            if not solutions:
                continue
            s4_candidates += 1
            if len(solutions) == 1:
                chosen = solutions[0]
                right_pool.pop(r_rec.id, None)
                for ll in chosen:
                    left_pool.pop(ll.id, None)
                match_id = gen_uuid() if collect_matches else None
                l_sum = quantize_money(sum((ll.amount for ll in chosen), ZERO_DECIMAL))
                if collect_matches and match_id is not None:
                    res.matches.append(
                        MatchDraft(
                            id=match_id,
                            match_relation="SUBSET_CANDIDATE",
                            match_stage="S4_SUBSET",
                            match_status="CANDIDATE_PENDING",
                            match_key_value=r_rec.business_key,
                            left_amount=l_sum,
                            right_amount=r_rec.amount,
                            diff_amount=ZERO_DECIMAL,
                            items=[
                                MatchItemDraft(transaction_id=ll.id, side=left_side_label, allocated_amount=ll.amount)
                                for ll in chosen
                            ]
                            + [MatchItemDraft(transaction_id=r_rec.id, side=right_side_label, allocated_amount=r_rec.amount)],
                        )
                    )
                res.exceptions.append(
                    ExceptionDraft(
                        id=generate_uuid7(),
                        match_id=match_id,
                        exception_type="AMBIGUOUS_MATCH",
                        severity="MEDIUM",
                        primary_business_key=r_rec.business_key,
                        related_tx_ids=_build_related_tx_ids(
                            left_ids=[str(ll.id) for ll in chosen],
                            right_ids=[str(r_rec.id)],
                            left_side_label=left_side_label,
                            right_side_label=right_side_label,
                        ),
                        expected_amount=l_sum,
                        actual_amount=r_rec.amount,
                        diff_amount=ZERO_DECIMAL,
                        diff_detail={
                            "reason": "Subset-sum candidate requires human confirmation",
                            "counterparty_id": r_rec.counterparty_id,
                            "solution_count": 1,
                        },
                    )
                )
            else:
                # RX02: Decouple multi-solution ambiguity hint from diff accounting;
                # r_rec and window_cands stay in pools and are accounted ONCE in Stage 5.
                res.exceptions.append(
                    ExceptionDraft(
                        id=generate_uuid7(),
                        match_id=None,
                        exception_type="AMBIGUOUS_MATCH",
                        severity="HIGH",
                        primary_business_key=r_rec.business_key,
                        related_tx_ids=_build_related_tx_ids(
                            left_ids=[str(ll.id) for ll in window_cands],
                            right_ids=[str(r_rec.id)],
                            left_side_label=left_side_label,
                            right_side_label=right_side_label,
                        ),
                        expected_amount=ZERO_DECIMAL,
                        actual_amount=ZERO_DECIMAL,
                        diff_amount=ZERO_DECIMAL,
                        diff_detail={
                            "reason": "Multiple subset-sum combinations match target amount",
                            "counterparty_id": r_rec.counterparty_id,
                            "currency": (r_rec.currency or "CNY").upper()[:3],
                            "solution_count": len(solutions),
                            "candidate_right_amount": format_money(r_rec.amount),
                            "counts_toward_diff": False,
                        },
                    )
                )
    res.stage_stats["S4_SUBSET"] = {"candidates": s4_candidates}

    # --- Stage 5A: Settle active cross-period carryovers against leftover period items ---
    _settle_open_carryovers_stage(
        open_carryovers=open_carryovers or [],
        left_pool=left_pool,
        right_pool=right_pool,
        left_side_label=left_side_label,
        right_side_label=right_side_label,
        rule=rule,
        tol=tol,
        matrix=matrix,
        res=res,
    )

    # --- Stage 5: Cross-period verification & unilateral MISSING_LEFT / MISSING_RIGHT ---
    adj_r_by_key: dict[str, list[ReconTxRecord]] = defaultdict(list)
    for ar in adjacent_right or []:
        if ar.duplicate_flag == "NONE":
            for k in (ar.business_key, ar.parent_business_key, ar.external_ref_key):
                if k:
                    adj_r_by_key[k].append(ar)

    adj_l_by_key: dict[str, list[ReconTxRecord]] = defaultdict(list)
    for al in adjacent_left or []:
        if al.duplicate_flag == "NONE":
            for k in (al.business_key, al.parent_business_key, al.external_ref_key):
                if k:
                    adj_l_by_key[k].append(al)

    s5_cross = 0
    s5_missing = 0
    max_days = max(rule.cross_period_days, 0)

    for l_rec in left_pool.values():
        l_ccy = (l_rec.currency or "CNY").upper()[:3]
        cross_hits = [
            ar
            for ar in adj_r_by_key.get(l_rec.business_key, [])
            + (adj_r_by_key.get(l_rec.external_ref_key, []) if l_rec.external_ref_key else [])
            if (ar.currency or "CNY").upper()[:3] == l_ccy
            and abs((ar.biz_date - l_rec.biz_date).days) <= max_days
            and abs(ar.amount - l_rec.amount) <= tol
        ]
        if cross_hits:
            s5_cross += 1
            hit = cross_hits[0]
            res.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="CROSS_PERIOD",
                    severity="LOW",
                    primary_business_key=l_rec.business_key,
                    related_tx_ids=_build_related_tx_ids(
                        left_ids=[str(l_rec.id)],
                        right_ids=[str(hit.id)],
                        left_side_label=left_side_label,
                        right_side_label=right_side_label,
                    ),
                    expected_amount=l_rec.amount,
                    actual_amount=hit.amount,
                    diff_amount=quantize_money(l_rec.amount - hit.amount),
                    diff_detail={
                        "left_biz_date": l_rec.biz_date.isoformat(),
                        "right_biz_date": hit.biz_date.isoformat(),
                        "reason": "Matched in adjacent settlement period (T+N)",
                    },
                )
            )
            if emit_three_way_keys is not None:
                emit_three_way_keys[l_rec.business_key] = (l_rec.standard_status, hit.standard_status)
        else:
            s5_missing += 1
            res.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="MISSING_RIGHT",
                    severity=_classify_severity(abs(l_rec.amount), rule),
                    primary_business_key=l_rec.business_key,
                    related_tx_ids=_build_related_tx_ids(
                        left_ids=[str(l_rec.id)],
                        left_side_label=left_side_label,
                        right_side_label=right_side_label,
                    ),
                    expected_amount=l_rec.amount,
                    actual_amount=ZERO_DECIMAL,
                    diff_amount=l_rec.amount,
                    diff_detail={
                        "missing_side": right_side_label,
                        "left_status": l_rec.standard_status,
                        "left_biz_date": l_rec.biz_date.isoformat(),
                    },
                )
            )
            if emit_three_way_keys is not None:
                emit_three_way_keys[l_rec.business_key] = (l_rec.standard_status, "MISSING")

    for r_rec in right_pool.values():
        r_ccy = (r_rec.currency or "CNY").upper()[:3]
        keys_to_check = [r_rec.business_key]
        if r_rec.parent_business_key:
            keys_to_check.append(r_rec.parent_business_key)
        cross_hits = [
            al
            for k in keys_to_check
            for al in adj_l_by_key.get(k, [])
            if (al.currency or "CNY").upper()[:3] == r_ccy
            and abs((al.biz_date - r_rec.biz_date).days) <= max_days
            and abs(al.amount - r_rec.amount) <= tol
        ]
        if cross_hits:
            s5_cross += 1
            hit = cross_hits[0]
            res.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="CROSS_PERIOD",
                    severity="LOW",
                    primary_business_key=r_rec.business_key,
                    related_tx_ids=_build_related_tx_ids(
                        left_ids=[str(hit.id)],
                        right_ids=[str(r_rec.id)],
                        left_side_label=left_side_label,
                        right_side_label=right_side_label,
                    ),
                    expected_amount=hit.amount,
                    actual_amount=r_rec.amount,
                    diff_amount=quantize_money(hit.amount - r_rec.amount),
                    diff_detail={
                        "left_biz_date": hit.biz_date.isoformat(),
                        "right_biz_date": r_rec.biz_date.isoformat(),
                        "reason": "Matched in adjacent settlement period (T+N)",
                    },
                )
            )
        else:
            s5_missing += 1
            res.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="MISSING_LEFT",
                    severity=_classify_severity(abs(r_rec.amount), rule),
                    primary_business_key=r_rec.business_key,
                    related_tx_ids=_build_related_tx_ids(
                        right_ids=[str(r_rec.id)],
                        left_side_label=left_side_label,
                        right_side_label=right_side_label,
                    ),
                    expected_amount=ZERO_DECIMAL,
                    actual_amount=r_rec.amount,
                    diff_amount=quantize_money(-r_rec.amount),
                    diff_detail={
                        "missing_side": left_side_label,
                        "right_status": r_rec.standard_status,
                        "right_biz_date": r_rec.biz_date.isoformat(),
                    },
                )
            )

    res.stage_stats["S5_UNMATCHED"] = {"cross_period": s5_cross, "missing": s5_missing}

    # RX02: Verify every transaction ID is counted at most once across diff-bearing exceptions
    seen_diff_tx_ids: set[str] = set()
    net_diff_acc = ZERO_DECIMAL
    for e in res.exceptions:
        if (e.diff_detail or {}).get("counts_toward_diff") is False:
            if e.diff_amount != ZERO_DECIMAL:
                raise ValueError(
                    f"Non-diff advisory exception {e.exception_type} must have diff_amount == 0"
                )
            continue
        for side in ("left", "right", "third"):
            for tx_id_s in e.related_tx_ids.get(side, []):
                if tx_id_s in seen_diff_tx_ids:
                    raise ValueError(f"Transaction {tx_id_s} double-counted in diff exceptions")
                seen_diff_tx_ids.add(tx_id_s)
        net_diff_acc += e.diff_amount
    res.net_diff_amount = quantize_money(net_diff_acc)
    return res


def run_reconciliation(
    left_records: list[ReconTxRecord],
    right_records: list[ReconTxRecord],
    rule: ReconRuleConfig,
    *,
    third_records: list[ReconTxRecord] | None = None,
    adjacent_left: list[ReconTxRecord] | None = None,
    adjacent_right: list[ReconTxRecord] | None = None,
    adjacent_third: list[ReconTxRecord] | None = None,
    open_carryovers: list[CarryoverCandidate] | None = None,
) -> ReconciliationRunResult:
    """Public entrypoint supporting ORDER_PAYMENT, ORDER_ERP, PAYMENT_ERP, and THREE_WAY scopes."""
    scope = rule.recon_scope.upper()
    if scope != "THREE_WAY":
        return _reconcile_two_way(
            left_records,
            right_records,
            rule,
            adjacent_left=adjacent_left,
            adjacent_right=adjacent_right,
            open_carryovers=open_carryovers,
            left_side_label="LEFT",
            right_side_label="RIGHT",
        )

    # THREE_WAY: Order <-> Payment + Order <-> ERP + Stage 6 cross-projection
    op_states: dict[str, tuple[str, str]] = {}
    oe_states: dict[str, tuple[str, str]] = {}

    op_res = _reconcile_two_way(
        left_records,
        right_records,
        rule,
        adjacent_left=adjacent_left,
        adjacent_right=adjacent_right,
        open_carryovers=open_carryovers,
        left_side_label="LEFT",
        right_side_label="RIGHT",
        emit_three_way_keys=op_states,
    )
    oe_res = _reconcile_two_way(
        left_records,
        third_records or [],
        rule,
        adjacent_left=adjacent_left,
        adjacent_right=adjacent_third,
        open_carryovers=open_carryovers,
        left_side_label="LEFT",
        right_side_label="THIRD",
        emit_three_way_keys=oe_states,
        collect_matches=False,
    )

    # Keep OP matches as primary (avoids uq_match_items_tx_once conflict on LEFT items),
    # plus S5_CARRYOVER matches from OE, while merging Order <-> ERP exceptions + Stage 6 composite risks.
    oe_carryover_matches = [m for m in oe_res.matches if m.match_stage == "S5_CARRYOVER"]
    combined = ReconciliationRunResult(
        left_total_count=op_res.left_total_count,
        right_total_count=op_res.right_total_count,
        left_total_amount=op_res.left_total_amount,
        right_total_amount=op_res.right_total_amount,
        matched_count=op_res.matched_count,
        matched_amount=op_res.matched_amount,
        carryover_settled_count=op_res.carryover_settled_count + oe_res.carryover_settled_count,
        carryover_settled_amount=quantize_money(op_res.carryover_settled_amount + oe_res.carryover_settled_amount),
        matches=list(op_res.matches) + oe_carryover_matches,
        exceptions=list(op_res.exceptions),
        carryover_settlements=list(op_res.carryover_settlements) + list(oe_res.carryover_settlements),
        stage_stats=dict(op_res.stage_stats),
    )

    # Stage 6: cross-project (Order, Payment, ERP) composite risk anomalies (lazy map build for risk keys only)
    all_keys = sorted(set(op_states.keys()) | set(oe_states.keys()))
    risk_candidates: list[tuple[str, str, str, str, str, str]] = []
    s6_risk_keys: set[str] = set()
    for ok in all_keys:
        ord_st, pay_st = op_states.get(ok, ("MISSING", "MISSING"))
        _, erp_st = oe_states.get(ok, (ord_st, "MISSING"))
        risk_reason = None
        severity = "HIGH"

        if pay_st == "REFUNDED" and erp_st == "SHIPPED":
            risk_reason = "PAYMENT_REFUNDED_BUT_ERP_SHIPPED"
            severity = "CRITICAL"
        elif ord_st in ("CANCELLED", "REFUNDED") and erp_st == "SHIPPED":
            risk_reason = "ORDER_CANCELLED_OR_REFUNDED_BUT_ERP_SHIPPED"
            severity = "CRITICAL"
        elif pay_st == "MISSING" and erp_st == "SHIPPED":
            risk_reason = "NO_PAYMENT_RECORD_BUT_ERP_SHIPPED"
            severity = "CRITICAL"
        elif ord_st in ("PAID", "SETTLED") and pay_st in ("PAID", "SETTLED") and erp_st == "MISSING":
            risk_reason = "PAID_BUT_ERP_FULFILLMENT_MISSING"
            severity = "HIGH"

        if risk_reason:
            s6_risk_keys.add(ok)
            risk_candidates.append((ok, ord_st, pay_st, erp_st, risk_reason, severity))

    s6_count = len(risk_candidates)
    s6_third_tx_ids: set[str] = set()
    if risk_candidates:
        order_map = {
            r.business_key: r
            for r in left_records
            if r.duplicate_flag != "EXACT_DUP" and r.business_key in s6_risk_keys
        }
        pay_map: dict[str, list[ReconTxRecord]] = defaultdict(list)
        for pr in right_records:
            if pr.duplicate_flag != "EXACT_DUP" and pr.parent_business_key in s6_risk_keys:
                pay_map[pr.parent_business_key].append(pr)
        erp_map: dict[str, list[ReconTxRecord]] = defaultdict(list)
        for er in third_records or []:
            if er.duplicate_flag != "EXACT_DUP":
                ek = er.parent_business_key or er.business_key
                if ek in s6_risk_keys:
                    erp_map[ek].append(er)

        for ok, ord_st, pay_st, erp_st, risk_reason, severity in risk_candidates:
            o_rec = order_map.get(ok)
            p_recs = pay_map.get(ok, [])
            e_recs = erp_map.get(ok, [])
            third_ids = [str(e.id) for e in e_recs]
            s6_third_tx_ids.update(third_ids)
            expected_amt = o_rec.amount if o_rec else ZERO_DECIMAL
            actual_amt = quantize_money(sum((e.amount for e in e_recs), ZERO_DECIMAL))
            combined.exceptions.append(
                ExceptionDraft(
                    id=generate_uuid7(),
                    match_id=None,
                    exception_type="THREE_WAY_MISMATCH",
                    severity=severity,
                    primary_business_key=ok,
                    related_tx_ids={
                        "left": [str(o_rec.id)] if o_rec else [],
                        "right": [str(p.id) for p in p_recs],
                        "third": third_ids,
                    },
                    expected_amount=expected_amt,
                    actual_amount=actual_amt,
                    diff_amount=quantize_money(expected_amt - actual_amt),
                    diff_detail={
                        "risk_pattern": risk_reason,
                        "order_status": ord_st,
                        "payment_status": pay_st,
                        "erp_status": erp_st,
                    },
                )
            )

    # Preserve non-redundant Order <-> ERP exceptions (e.g., unmatched ERP shipments, ERP amount diffs, ERP duplicates)
    op_missing_right_keys = {
        e.primary_business_key for e in op_res.exceptions if e.exception_type == "MISSING_RIGHT"
    }
    oe_merged = 0
    for oe_exc in oe_res.exceptions:
        include = False
        if oe_exc.exception_type == "DUPLICATE_DATA":
            include = bool(oe_exc.related_tx_ids.get("third"))
        elif oe_exc.exception_type in ("AMOUNT_DIFF", "AMBIGUOUS_MATCH", "CROSS_PERIOD"):
            include = True
        elif oe_exc.exception_type == "STATUS_DIFF":
            include = oe_exc.primary_business_key not in s6_risk_keys
        elif oe_exc.exception_type == "MISSING_LEFT":
            third_list = oe_exc.related_tx_ids.get("third", [])
            include = not any(tid in s6_third_tx_ids for tid in third_list)
        elif oe_exc.exception_type == "MISSING_RIGHT":
            left_st = str((oe_exc.diff_detail or {}).get("left_status", "")).upper()
            include = (
                left_st not in ("CANCELLED", "REFUNDED")
                and oe_exc.primary_business_key not in s6_risk_keys
                and oe_exc.primary_business_key not in op_missing_right_keys
            )
        if include:
            oe_merged += 1
            combined.exceptions.append(
                ExceptionDraft(
                    id=oe_exc.id,
                    match_id=None,  # oe_res.matches are not persisted as OP primary matches
                    exception_type=oe_exc.exception_type,
                    severity=oe_exc.severity,
                    primary_business_key=oe_exc.primary_business_key,
                    related_tx_ids=oe_exc.related_tx_ids,
                    expected_amount=oe_exc.expected_amount,
                    actual_amount=oe_exc.actual_amount,
                    diff_amount=oe_exc.diff_amount,
                    diff_detail={**(oe_exc.diff_detail or {}), "scope": "ORDER_ERP"},
                )
            )

    combined.stage_stats["S6_THREE_WAY"] = {
        "order_erp_matched": oe_res.matched_count,
        "order_erp_exceptions_merged": oe_merged,
        "composite_anomalies": s6_count,
    }
    combined.net_diff_amount = quantize_money(
        sum((e.diff_amount for e in combined.exceptions), ZERO_DECIMAL)
    )
    return combined
