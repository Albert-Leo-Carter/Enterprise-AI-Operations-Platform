"""AnalyticsRepository abstraction (`DuckDBAnalyticsRepository` default + `ClickHouseAnalyticsRepository` reserved)."""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
import re
from typing import Any

import duckdb

from app.core.config import get_settings
from app.core.errors import BadRequestError, DataErrorCode

_QUANT6 = Decimal("0.000001")
_SAFE_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")


@dataclass(frozen=True)
class QualityRuleSpec:
    rule_code: str
    field_name: str
    rule_type: str  # COMPLETENESS | UNIQUENESS | RANGE | REGEX | DECIMAL_PRECISION
    params: dict[str, Any]
    threshold: Decimal
    severity: str


@dataclass(frozen=True)
class RuleEvaluationResult:
    rule_code: str
    field_name: str
    rule_type: str
    severity: str
    total_rows: int
    passed_rows: int
    failed_rows: int
    pass_rate: Decimal
    threshold: Decimal
    passed: bool
    details: dict[str, Any]


@dataclass(frozen=True)
class QualityProfileReport:
    engine_name: str
    asset_qualified_name: str
    total_rows: int
    rules_evaluated: int
    rules_passed: int
    overall_score: Decimal
    status: str  # PASSED | WARN | FAILED
    rule_results: tuple[RuleEvaluationResult, ...]


class AnalyticsRepository(ABC):
    """Reserved analytics abstraction allowing DuckDB today and ClickHouse in future scale-out."""

    @property
    @abstractmethod
    def engine_name(self) -> str:
        """Identifier of the backing analytical engine (e.g., 'duckdb', 'clickhouse')."""

    @abstractmethod
    def profile_dataset(
        self,
        *,
        asset_qualified_name: str,
        records: list[dict[str, Any]],
        rules: list[QualityRuleSpec],
    ) -> QualityProfileReport:
        """Execute quality rules against dataset records and return deterministic score report."""


def _validate_decimal_18_6(raw_val: Any, *, max_precision: int = 18, max_scale: int = 6) -> bool:
    """Strictly verify a value conforms to Decimal(max_precision, max_scale) without precision loss."""
    if raw_val is None or isinstance(raw_val, bool):
        return False
    s_val = str(raw_val).strip()
    if not s_val:
        return False
    try:
        d = Decimal(s_val)
    except InvalidOperation:
        return False
    if not d.is_finite():
        return False
    tup = d.as_tuple()
    exp = int(tup.exponent)
    scale = -exp if exp < 0 else 0
    if scale > max_scale:
        return False
    digits_count = len(tup.digits)
    integer_digits = digits_count - scale if exp < 0 else digits_count + exp
    if integer_digits > (max_precision - max_scale):
        return False
    return True


def _quote_ident(name: str) -> str:
    if not _SAFE_IDENT_RE.match(name):
        raise BadRequestError(f"Unsafe field identifier '{name}' for analytical SQL execution")
    return f'"{name}"'


class DuckDBAnalyticsRepository(AnalyticsRepository):
    """In-process DuckDB OLAP profiler executing deterministic SQL + Decimal(18, 6) checks."""

    @property
    def engine_name(self) -> str:
        return "duckdb"

    def profile_dataset(
        self,
        *,
        asset_qualified_name: str,
        records: list[dict[str, Any]],
        rules: list[QualityRuleSpec],
    ) -> QualityProfileReport:
        total_rows = len(records)
        if not rules:
            return QualityProfileReport(
                engine_name=self.engine_name,
                asset_qualified_name=asset_qualified_name,
                total_rows=total_rows,
                rules_evaluated=0,
                rules_passed=0,
                overall_score=Decimal("1.000000"),
                status="PASSED",
                rule_results=(),
            )

        # Collect all referenced fields plus record keys to build a uniform DuckDB relation
        all_columns: list[str] = []
        seen_cols: set[str] = set()
        for r in rules:
            if r.field_name not in seen_cols:
                _quote_ident(r.field_name)
                all_columns.append(r.field_name)
                seen_cols.add(r.field_name)
        for rec in records:
            for k in rec.keys():
                if k not in seen_cols and _SAFE_IDENT_RE.match(str(k)):
                    all_columns.append(str(k))
                    seen_cols.add(str(k))

        conn = duckdb.connect(":memory:")
        try:
            col_defs = ", ".join(f"{_quote_ident(c)} VARCHAR" for c in all_columns)
            conn.execute(f"CREATE TABLE staging_dataset ({col_defs})")
            if records:
                placeholders = ", ".join(["?"] * len(all_columns))
                rows_to_insert = [
                    [None if rec.get(c) is None else str(rec.get(c)) for c in all_columns]
                    for rec in records
                ]
                conn.executemany(f"INSERT INTO staging_dataset VALUES ({placeholders})", rows_to_insert)

            results: list[RuleEvaluationResult] = []
            for spec in rules:
                res = self._evaluate_single_rule(conn, spec, records, total_rows)
                results.append(res)
        finally:
            conn.close()

        rules_evaluated = len(results)
        rules_passed = sum(1 for r in results if r.passed)
        score_sum = sum((r.pass_rate for r in results), Decimal("0"))
        overall_score = (score_sum / Decimal(rules_evaluated)).quantize(_QUANT6, rounding=ROUND_HALF_EVEN)

        has_hard_fail = any((not r.passed and r.severity in {"ERROR", "CRITICAL"}) for r in results)
        has_warn_fail = any((not r.passed and r.severity == "WARN") for r in results)
        if has_hard_fail:
            status = "FAILED"
        elif has_warn_fail:
            status = "WARN"
        else:
            status = "PASSED"

        return QualityProfileReport(
            engine_name=self.engine_name,
            asset_qualified_name=asset_qualified_name,
            total_rows=total_rows,
            rules_evaluated=rules_evaluated,
            rules_passed=rules_passed,
            overall_score=overall_score,
            status=status,
            rule_results=tuple(results),
        )

    def _evaluate_single_rule(
        self,
        conn: duckdb.DuckDBPyConnection,
        spec: QualityRuleSpec,
        records: list[dict[str, Any]],
        total_rows: int,
    ) -> RuleEvaluationResult:
        col_sql = _quote_ident(spec.field_name)
        rtype = spec.rule_type.upper()

        if total_rows == 0:
            pass_rate = Decimal("1.000000")
            return RuleEvaluationResult(
                rule_code=spec.rule_code,
                field_name=spec.field_name,
                rule_type=rtype,
                severity=spec.severity,
                total_rows=0,
                passed_rows=0,
                failed_rows=0,
                pass_rate=pass_rate,
                threshold=spec.threshold,
                passed=pass_rate >= spec.threshold,
                details={"note": "empty_dataset"},
            )

        details: dict[str, Any] = {}
        if rtype == "COMPLETENESS":
            passed_rows = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM staging_dataset WHERE {col_sql} IS NOT NULL AND TRIM({col_sql}) <> ''"
                ).fetchone()[0]
            )
            failed_rows = total_rows - passed_rows
        elif rtype == "UNIQUENESS":
            distinct_non_null = int(
                conn.execute(
                    f"SELECT COUNT(DISTINCT {col_sql}) FROM staging_dataset WHERE {col_sql} IS NOT NULL"
                ).fetchone()[0]
            )
            # Duplicate rows = total_rows - distinct_non_null
            passed_rows = distinct_non_null
            failed_rows = total_rows - passed_rows
            details["distinct_values"] = distinct_non_null
        elif rtype == "RANGE":
            min_v = spec.params.get("min")
            max_v = spec.params.get("max")
            conds = [f"TRY_CAST({col_sql} AS DOUBLE) IS NOT NULL"]
            bind_params: list[Any] = []
            if min_v is not None:
                conds.append(f"TRY_CAST({col_sql} AS DOUBLE) >= ?")
                bind_params.append(float(Decimal(str(min_v))))
            if max_v is not None:
                conds.append(f"TRY_CAST({col_sql} AS DOUBLE) <= ?")
                bind_params.append(float(Decimal(str(max_v))))
            passed_rows = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM staging_dataset WHERE {' AND '.join(conds)}",
                    bind_params,
                ).fetchone()[0]
            )
            failed_rows = total_rows - passed_rows
            details["min"] = min_v
            details["max"] = max_v
        elif rtype == "REGEX":
            pattern = str(spec.params.get("pattern") or "")
            if not pattern:
                raise BadRequestError(
                    f"REGEX quality rule '{spec.rule_code}' requires 'pattern' parameter",
                    code=DataErrorCode.QUALITY_ENGINE_ERROR,
                )
            try:
                re.compile(pattern)
            except re.error as exc:
                raise BadRequestError(f"Invalid regex pattern: {exc}", code=DataErrorCode.QUALITY_ENGINE_ERROR) from exc
            passed_rows = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM staging_dataset WHERE {col_sql} IS NOT NULL AND regexp_full_match({col_sql}, ?)",
                    [pattern],
                ).fetchone()[0]
            )
            failed_rows = total_rows - passed_rows
            details["pattern"] = pattern
        elif rtype == "DECIMAL_PRECISION":
            precision = int(spec.params.get("precision", 18))
            scale = int(spec.params.get("scale", 6))
            # Verify via DuckDB TRY_CAST(col AS DECIMAL(p, s)) + exact Python Decimal scale/precision check
            sql_cast_ok = int(
                conn.execute(
                    f"SELECT COUNT(*) FROM staging_dataset WHERE TRY_CAST({col_sql} AS DECIMAL({precision}, {scale})) IS NOT NULL"
                ).fetchone()[0]
            )
            exact_ok = sum(
                1
                for rec in records
                if _validate_decimal_18_6(rec.get(spec.field_name), max_precision=precision, max_scale=scale)
            )
            passed_rows = min(sql_cast_ok, exact_ok)
            failed_rows = total_rows - passed_rows
            details["precision"] = precision
            details["scale"] = scale
            details["duckdb_cast_ok"] = sql_cast_ok
            details["exact_decimal_ok"] = exact_ok
        else:
            raise BadRequestError(
                f"Unsupported quality rule_type '{rtype}'",
                code=DataErrorCode.QUALITY_ENGINE_ERROR,
            )

        pass_rate = (Decimal(passed_rows) / Decimal(total_rows)).quantize(_QUANT6, rounding=ROUND_HALF_EVEN)
        return RuleEvaluationResult(
            rule_code=spec.rule_code,
            field_name=spec.field_name,
            rule_type=rtype,
            severity=spec.severity,
            total_rows=total_rows,
            passed_rows=passed_rows,
            failed_rows=failed_rows,
            pass_rate=pass_rate,
            threshold=spec.threshold,
            passed=pass_rate >= spec.threshold,
            details=details,
        )


class ClickHouseAnalyticsRepository(AnalyticsRepository):
    """Reserved ClickHouse AnalyticsRepository adapter for future 10M+ row scale-out."""

    def __init__(self, clickhouse_url: str = "") -> None:
        self.clickhouse_url = clickhouse_url

    @property
    def engine_name(self) -> str:
        return "clickhouse"

    def profile_dataset(
        self,
        *,
        asset_qualified_name: str,
        records: list[dict[str, Any]],
        rules: list[QualityRuleSpec],
    ) -> QualityProfileReport:
        raise NotImplementedError(
            "ClickHouseAnalyticsRepository is reserved for future ClickHouse cluster integration; "
            "use ANALYTICS_BACKEND=duckdb for current Phase 4 runtime."
        )


def get_analytics_repository() -> AnalyticsRepository:
    settings = get_settings()
    if settings.ANALYTICS_BACKEND.strip().lower() == "clickhouse":
        return ClickHouseAnalyticsRepository(settings.CLICKHOUSE_URL)
    return DuckDBAnalyticsRepository()
