"""Deterministic 5-step Data Standardization Pipeline (Pandas + Decimal ROUND_HALF_EVEN + Parquet).

Guarantees:
1. All raw input columns are read as strings (dtype=str) to prevent float64 corruption.
2. Monetary parsing uses Decimal with Banker's Rounding (ROUND_HALF_EVEN) at NUMERIC(18, 4).
3. Two-tier duplicate detection: EXACT_DUP (full row dedup_hash) vs KEY_CONFLICT (same business_key & trans_type).
4. Parquet output uses native Arrow decimal128(18, 4) columns for exact DuckDB reconciliation.
"""

from __future__ import annotations

import hashlib
import io
import json
import re
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq

from app.core.decimal_utils import ZERO_DECIMAL, format_money, parse_money, quantize_money
from app.core.uuid_utils import generate_uuid7

_INVISIBLE_TRANS = str.maketrans("", "", "\u200b\u200c\u200d\ufeff\r\t")
_UNAMBIGUOUS_DATETIME_RE = re.compile(
    r"^\d{4}[-/]\d{1,2}[-/]\d{1,2}(?:[T\s]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)?$"
)


@dataclass(slots=True)
class StandardizedRow:
    id: UUID
    business_key: str
    parent_business_key: str | None
    external_ref_key: str | None
    trans_type: str
    currency: str
    gross_amount: Decimal
    fee_amount: Decimal
    net_amount: Decimal
    standard_status: str
    raw_status: str
    biz_time: datetime
    biz_date: date
    counterparty_id: str | None
    dedup_hash: str
    duplicate_flag: str  # NONE | EXACT_DUP | KEY_CONFLICT
    raw_row_number: int
    raw_payload: dict[str, Any]


@dataclass(slots=True)
class RowError:
    row_number: int
    error: str
    raw_payload: dict[str, Any]


@dataclass
class StandardizationResult:
    total_rows: int = 0
    valid_rows: int = 0
    duplicate_rows: int = 0
    conflict_rows: int = 0
    error_rows: int = 0
    total_amount: Decimal = ZERO_DECIMAL
    currency: str | None = None
    currencies: list[str] = field(default_factory=list)
    rows: list[StandardizedRow] = field(default_factory=list)
    errors: list[RowError] = field(default_factory=list)
    conflicting_keys: list[str] = field(default_factory=list)
    parquet_path: str | None = None


def _clean_str(val: Any) -> str:
    if isinstance(val, str):
        if val == "nan" or val == "NaN":
            return ""
        return val.translate(_INVISIBLE_TRANS).strip()
    if val is None or (isinstance(val, float) and pd.isna(val)):
        return ""
    s = str(val)
    if s.lower() == "nan":
        return ""
    return s.translate(_INVISIBLE_TRANS).strip()


def _load_dataframe(
    file_bytes: bytes,
    *,
    file_format: str,
    header_row_index: int = 0,
    max_rows: int | None = None,
) -> pd.DataFrame:
    fmt = file_format.upper()
    if fmt == "CSV":
        # Try UTF-8-SIG first, fallback to GB18030 for Chinese payment/ERP exports
        for encoding in ("utf-8-sig", "utf-8", "gb18030"):
            try:
                return pd.read_csv(
                    io.BytesIO(file_bytes),
                    dtype=str,
                    keep_default_na=False,
                    header=header_row_index,
                    nrows=max_rows,
                    encoding=encoding,
                )
            except UnicodeDecodeError:
                continue
        raise ValueError("Unable to decode CSV file as UTF-8 or GB18030")

    if fmt in ("XLSX", "EXCEL"):
        return pd.read_excel(
            io.BytesIO(file_bytes),
            dtype=str,
            keep_default_na=False,
            header=header_row_index,
            nrows=max_rows,
            engine="openpyxl",
        )

    if fmt == "JSON":
        # Preserve exact numeric strings to prevent IEEE-754 float64 precision corruption (RX-05)
        parsed = json.loads(file_bytes.decode("utf-8-sig"), parse_float=str, parse_int=str)
        if isinstance(parsed, dict):
            # Support wrapper payloads like {"records": [...]} or {"data": [...]}
            for key in ("records", "data", "items", "rows"):
                if isinstance(parsed.get(key), list):
                    parsed = parsed[key]
                    break
        if not isinstance(parsed, list):
            raise ValueError("JSON input must be a list of objects")
        if max_rows is not None:
            parsed = parsed[:max_rows]
        df = pd.DataFrame(parsed, dtype=object)
        return df.fillna("").astype(str)

    raise ValueError(f"Unsupported file format: {file_format}")


def _parse_biz_time(
    raw_time: str,
    source_tz: ZoneInfo,
    *,
    datetime_format: str | None = None,
    already_cleaned: bool = False,
) -> tuple[datetime, date]:
    text = raw_time if already_cleaned else _clean_str(raw_time)
    if not text:
        raise ValueError("Missing biz_time")

    if datetime_format:
        dt = datetime.strptime(text, datetime_format)
    else:
        if not _UNAMBIGUOUS_DATETIME_RE.fullmatch(text):
            raise ValueError(
                f"Ambiguous or unsupported datetime format {text!r}; configure explicit datetime_format"
            )
        iso_candidate = text.replace("/", "-", 2) if "/" in text else text
        try:
            dt = datetime.fromisoformat(iso_candidate)
        except ValueError:
            ts = pd.to_datetime(text, errors="raise")
            dt = ts.to_pydatetime()

    if dt.tzinfo is None:
        local_dt = dt.replace(tzinfo=source_tz)
    else:
        local_dt = dt.astimezone(source_tz)

    utc_dt = local_dt.astimezone(timezone.utc)
    return utc_dt, local_dt.date()


def _compute_dedup_hash(
    *,
    data_source_id: UUID | str,
    business_key: str,
    trans_type: str,
    currency: str = "CNY",
    gross_amount: Decimal,
    fee_amount: Decimal,
    biz_time: datetime,
    raw_status: str,
) -> str:
    norm_currency = (currency or "CNY").upper()[:3]
    canonical = (
        f"{data_source_id}|{business_key}|{trans_type}|{norm_currency}|"
        f"{gross_amount:.4f}|{fee_amount:.4f}|{biz_time.isoformat()}|{raw_status}"
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _resolve_trans_type(
    raw_val: str,
    sign_rules: dict[str, Any],
    *,
    has_trans_type_col: bool,
    type_map: dict[str, str] | None = None,
    refund_tokens: frozenset[str] | None = None,
    allow_empty_trans_type: bool | None = None,
    default_trans_type: str | None = None,
) -> str:
    cleaned = raw_val.upper().strip()
    if not cleaned:
        allow_empty = (
            allow_empty_trans_type
            if allow_empty_trans_type is not None
            else bool(sign_rules.get("allow_empty_trans_type", True))
        )
        if not has_trans_type_col or allow_empty:
            return (
                default_trans_type
                if default_trans_type is not None
                else str(sign_rules.get("default_trans_type", "SALE")).upper()
            )
        raise ValueError("Empty trans_type is not allowed")

    resolved_type_map = (
        type_map
        if type_map is not None
        else {k.upper(): v.upper() for k, v in sign_rules.get("trans_type_map", {}).items()}
    )
    if cleaned in resolved_type_map:
        return resolved_type_map[cleaned]
    if cleaned in ("SALE", "REFUND", "FEE", "ADJUSTMENT"):
        return cleaned
    resolved_refund_tokens = (
        refund_tokens
        if refund_tokens is not None
        else frozenset(t.upper() for t in sign_rules.get("refund_values", ["REFUND", "退款", "退货", "冲正"]))
    )
    if cleaned in resolved_refund_tokens:
        return "REFUND"
    raise ValueError(f"Unknown trans_type: {raw_val!r}")


def standardize_file(
    file_bytes: bytes,
    *,
    data_source_id: UUID,
    system_type: str,
    source_timezone: str,
    default_currency: str,
    file_format: str,
    header_row_index: int,
    column_mappings: dict[str, str],
    status_mappings: dict[str, str],
    sign_rules: dict[str, Any] | None = None,
    existing_dedup_hashes: set[str] | None = None,
    existing_active_keys: set[tuple[str, str]] | set[tuple[str, str, str]] | None = None,
    existing_key_fingerprints: dict[tuple[str, str], set[str]] | dict[tuple[str, str, str], set[str]] | None = None,
    max_rows: int | None = None,
    max_import_rows: int | None = None,
    parquet_output_path: Path | None = None,
    on_progress: Callable[[int, int], None] | None = None,
    progress_chunk_size: int = 2000,
) -> StandardizationResult:
    """Execute deterministic standardization over uploaded bytes."""
    load_limit = (
        max_rows
        if max_rows is not None
        else (max_import_rows + 1 if max_import_rows is not None else None)
    )
    df = _load_dataframe(
        file_bytes,
        file_format=file_format,
        header_row_index=header_row_index,
        max_rows=load_limit,
    )
    if max_import_rows is not None and len(df) > max_import_rows:
        raise ValueError(f"File row count {len(df)} exceeds limit {max_import_rows}")

    # Strip whitespace around column headers
    df.columns = [_clean_str(c) for c in df.columns]

    source_tz = ZoneInfo(source_timezone)
    rules = sign_rules or {}
    seen_hashes: set[str] = set(existing_dedup_hashes or ())
    existing_keys_set: set[tuple[str, ...]] = set(existing_active_keys or ())
    if existing_key_fingerprints:
        existing_keys_set.update(existing_key_fingerprints.keys())

    decimal_sep = str(rules.get("decimal_separator", "."))
    thousands_sep = str(rules.get("thousands_separator", ","))
    datetime_fmt = rules.get("datetime_format") or None
    match_granularity = str(rules.get("match_granularity", "HEADER")).upper()
    if match_granularity not in ("HEADER", "LINE"):
        raise ValueError(f"Unsupported match_granularity: {match_granularity!r}")
    line_key_col = (
        column_mappings.get("line_key")
        or column_mappings.get("detail_key")
        or rules.get("line_key_column")
    )
    has_trans_type_col = bool(column_mappings.get("trans_type"))

    normalized_status_map = {_clean_str(k).upper(): _clean_str(v).upper() for k, v in status_mappings.items()}

    # Hoist all batch-invariant rule lookups outside the per-row hot loop
    data_source_id_str = str(data_source_id)
    default_currency_norm = default_currency.upper()[:3]
    direction_col = rules.get("direction_column")
    negative_directions = frozenset(
        d.upper() for d in rules.get("negative_directions", ["OUT", "DEBIT", "支出", "退款"])
    )
    type_map = {k.upper(): v.upper() for k, v in rules.get("trans_type_map", {}).items()}
    refund_tokens = frozenset(
        t.upper() for t in rules.get("refund_values", ["REFUND", "退款", "退货", "冲正"])
    )
    allow_empty_tt = bool(rules.get("allow_empty_trans_type", True))
    default_tt = str(rules.get("default_trans_type", "SALE")).upper()

    result = StandardizationResult(total_rows=len(df))
    parsed_rows: list[StandardizedRow] = []

    # Pass 1: extract column vectors and immediately free the Pandas DataFrame before row processing
    col_names = [str(c) for c in df.columns]
    # Keep last index for duplicate column names to match dict(zip(col_names, row_vals)) semantics
    col_index: dict[str, int] = {name: i for i, name in enumerate(col_names)}

    def _mapped_idx(target_field: str) -> int:
        src = column_mappings.get(target_field)
        return col_index.get(src, -1) if src else -1

    idx_bk = _mapped_idx("business_key")
    idx_pbk = _mapped_idx("parent_business_key")
    idx_ext = _mapped_idx("external_ref_key")
    idx_cp = _mapped_idx("counterparty_id")
    idx_tt = _mapped_idx("trans_type")
    idx_cur = _mapped_idx("currency")
    idx_gross = _mapped_idx("gross_amount")
    idx_fee = _mapped_idx("fee_amount")
    idx_net = _mapped_idx("net_amount")
    idx_status = _mapped_idx("raw_status")
    idx_time = _mapped_idx("biz_time")
    idx_line = col_index.get(line_key_col, -1) if line_key_col else -1
    idx_dir = col_index.get(direction_col, -1) if direction_col else -1

    col_lists = [df.iloc[:, ci].tolist() for ci in range(len(col_names))]
    del df  # Release DataFrame buffers before allocating StandardizedRow objects

    clean = _clean_str
    gen_uuid = generate_uuid7
    parse_m = parse_money
    quant_m = quantize_money
    parse_dt = _parse_biz_time
    dedup_fn = _compute_dedup_hash
    resolve_tt = _resolve_trans_type
    is_line_granularity = match_granularity == "LINE"
    row_offset = header_row_index + 2
    total_row_count = result.total_rows
    chunk_step = max(int(progress_chunk_size), 1)

    for idx, raw_vals in enumerate(zip(*col_lists)):
        if on_progress is not None and idx > 0 and idx % chunk_step == 0:
            on_progress(idx, total_row_count)
        raw_row_number = idx + row_offset  # 1-based line number including header
        cleaned_vals = [clean(v) for v in raw_vals]
        raw_payload = dict(zip(col_names, cleaned_vals))

        try:
            raw_business_key = cleaned_vals[idx_bk] if idx_bk >= 0 else ""
            if not raw_business_key:
                raise ValueError("Missing required field: business_key")

            parent_business_key = (cleaned_vals[idx_pbk] if idx_pbk >= 0 else "") or None
            if is_line_granularity:
                if not line_key_col:
                    raise ValueError("LINE granularity requires line_key column mapping")
                line_val = cleaned_vals[idx_line] if idx_line >= 0 else ""
                if not line_val:
                    raise ValueError(f"Missing required line key field: {line_key_col}")
                if not parent_business_key:
                    parent_business_key = raw_business_key
                business_key = f"{raw_business_key}#{line_val}"
            else:
                business_key = raw_business_key

            external_ref_key = (cleaned_vals[idx_ext] if idx_ext >= 0 else "") or None
            counterparty_id = (cleaned_vals[idx_cp] if idx_cp >= 0 else "") or None

            raw_trans_type = cleaned_vals[idx_tt] if idx_tt >= 0 else ""
            trans_type = resolve_tt(
                raw_trans_type,
                rules,
                has_trans_type_col=has_trans_type_col,
                type_map=type_map,
                refund_tokens=refund_tokens,
                allow_empty_trans_type=allow_empty_tt,
                default_trans_type=default_tt,
            )

            raw_cur = cleaned_vals[idx_cur] if idx_cur >= 0 else ""
            currency = raw_cur.upper()[:3] if raw_cur else default_currency_norm

            raw_gross = cleaned_vals[idx_gross] if idx_gross >= 0 else ""
            if not raw_gross:
                raise ValueError("Missing required field: gross_amount")
            gross_amount = parse_m(
                raw_gross,
                allow_float=False,
                expected_currency=currency,
                decimal_separator=decimal_sep,
                thousands_separator=thousands_sep,
            )

            # Enforce sign rule: refunds / negative direction indicators must be negative
            direction_val = cleaned_vals[idx_dir].upper() if idx_dir >= 0 else ""
            is_negative_dir = trans_type == "REFUND" or (direction_val in negative_directions if direction_val else False)
            if is_negative_dir and gross_amount > ZERO_DECIMAL:
                gross_amount = quant_m(-abs(gross_amount))

            raw_fee = cleaned_vals[idx_fee] if idx_fee >= 0 else ""
            fee_amount = (
                parse_m(
                    raw_fee,
                    allow_float=False,
                    expected_currency=currency,
                    decimal_separator=decimal_sep,
                    thousands_separator=thousands_sep,
                )
                if raw_fee
                else ZERO_DECIMAL
            )

            expected_net = quant_m(gross_amount - fee_amount)
            raw_net = cleaned_vals[idx_net] if idx_net >= 0 else ""
            if raw_net:
                net_amount = parse_m(
                    raw_net,
                    allow_float=False,
                    expected_currency=currency,
                    decimal_separator=decimal_sep,
                    thousands_separator=thousands_sep,
                )
                if is_negative_dir and net_amount > ZERO_DECIMAL:
                    net_amount = quant_m(-abs(net_amount))
                if net_amount != expected_net:
                    raise ValueError(
                        f"Inconsistent net_amount {net_amount} != gross - fee ({expected_net})"
                    )
            else:
                net_amount = expected_net

            raw_status = cleaned_vals[idx_status] if idx_status >= 0 else ""
            if not raw_status:
                raise ValueError("Missing required field: raw_status")
            standard_status = normalized_status_map.get(raw_status.upper(), "UNKNOWN_STATUS")

            raw_biz_time = cleaned_vals[idx_time] if idx_time >= 0 else ""
            biz_time, biz_date = parse_dt(
                raw_biz_time, source_tz, datetime_format=datetime_fmt, already_cleaned=True
            )

            dedup_hash = dedup_fn(
                data_source_id=data_source_id_str,
                business_key=business_key,
                trans_type=trans_type,
                currency=currency,
                gross_amount=gross_amount,
                fee_amount=fee_amount,
                biz_time=biz_time,
                raw_status=raw_status,
            )

            parsed_rows.append(
                StandardizedRow(
                    id=gen_uuid(),
                    business_key=business_key,
                    parent_business_key=parent_business_key,
                    external_ref_key=external_ref_key,
                    trans_type=trans_type,
                    currency=currency,
                    gross_amount=gross_amount,
                    fee_amount=fee_amount,
                    net_amount=net_amount,
                    standard_status=standard_status,
                    raw_status=raw_status,
                    biz_time=biz_time,
                    biz_date=biz_date,
                    counterparty_id=counterparty_id,
                    dedup_hash=dedup_hash,
                    duplicate_flag="NONE",
                    raw_row_number=raw_row_number,
                    raw_payload=raw_payload,
                )
            )
        except (ValueError, KeyError, TypeError, InvalidOperation) as exc:
            result.error_rows += 1
            result.errors.append(
                RowError(row_number=raw_row_number, error=str(exc), raw_payload=raw_payload)
            )

    del col_lists

    # RX03: Reject mixed-currency single import batches before summing totals
    batch_currencies = sorted({row.currency for row in parsed_rows})
    if len(batch_currencies) > 1:
        raise ValueError(
            f"Mixed currencies in a single import batch are not allowed: {batch_currencies}"
        )
    result.currencies = batch_currencies
    result.currency = batch_currencies[0] if batch_currencies else default_currency_norm

    # Pass 2a: detect EXACT_DUP rows (identical canonical payload hash including currency)
    non_exact_by_key: dict[tuple[str, str, str], list[StandardizedRow]] = {}
    for row in parsed_rows:
        if row.dedup_hash in seen_hashes:
            row.duplicate_flag = "EXACT_DUP"
            result.duplicate_rows += 1
        else:
            seen_hashes.add(row.dedup_hash)
            non_exact_by_key.setdefault((row.business_key, row.trans_type, row.currency), []).append(row)

    # Pass 2b: enforce composite key uniqueness (tenant_id + data_source_id + trans_type + business_key + currency)
    # Any non-exact duplicate (even same amount/status with new timestamp) marks ALL rows in the group KEY_CONFLICT.
    conflicting_keys_seen: list[str] = []
    running_total = ZERO_DECIMAL
    for key_tuple, group in non_exact_by_key.items():
        legacy_2tuple = (key_tuple[0], key_tuple[1])
        if len(group) >= 2 or key_tuple in existing_keys_set or legacy_2tuple in existing_keys_set:
            conflicting_keys_seen.append(f"{key_tuple[1]}:{key_tuple[2]}:{key_tuple[0]}")
            for row in group:
                row.duplicate_flag = "KEY_CONFLICT"
                result.conflict_rows += 1
                result.duplicate_rows += 1
        else:
            row = group[0]
            row.duplicate_flag = "NONE"
            result.valid_rows += 1
            running_total += row.net_amount

    result.total_amount = quant_m(running_total)
    result.rows = parsed_rows
    result.conflicting_keys = conflicting_keys_seen

    if parquet_output_path is not None and result.rows:
        write_standardized_parquet(
            result.rows,
            output_path=parquet_output_path,
            data_source_id=data_source_id,
            system_type=system_type,
        )
        result.parquet_path = str(parquet_output_path)

    return result


def _build_parquet_chunk_table(
    chunk: list[StandardizedRow],
    *,
    data_source_id_str: str,
    system_type: str,
    dec_type: pa.DataType,
) -> pa.Table:
    n = len(chunk)
    return pa.table(
        {
            "id": pa.array([str(r.id) for r in chunk], type=pa.string()),
            "data_source_id": pa.array([data_source_id_str] * n, type=pa.string()),
            "system_type": pa.array([system_type] * n, type=pa.string()),
            "business_key": pa.array([r.business_key for r in chunk], type=pa.string()),
            "parent_business_key": pa.array([r.parent_business_key for r in chunk], type=pa.string()),
            "external_ref_key": pa.array([r.external_ref_key for r in chunk], type=pa.string()),
            "trans_type": pa.array([r.trans_type for r in chunk], type=pa.string()),
            "currency": pa.array([r.currency for r in chunk], type=pa.string()),
            "gross_amount": pa.array([r.gross_amount for r in chunk], type=dec_type),
            "fee_amount": pa.array([r.fee_amount for r in chunk], type=dec_type),
            "net_amount": pa.array([r.net_amount for r in chunk], type=dec_type),
            "standard_status": pa.array([r.standard_status for r in chunk], type=pa.string()),
            "raw_status": pa.array([r.raw_status for r in chunk], type=pa.string()),
            "biz_time": pa.array([r.biz_time for r in chunk], type=pa.timestamp("us", tz="UTC")),
            "biz_date": pa.array([r.biz_date for r in chunk], type=pa.date32()),
            "counterparty_id": pa.array([r.counterparty_id for r in chunk], type=pa.string()),
            "dedup_hash": pa.array([r.dedup_hash for r in chunk], type=pa.string()),
            "duplicate_flag": pa.array([r.duplicate_flag for r in chunk], type=pa.string()),
            "raw_row_number": pa.array([r.raw_row_number for r in chunk], type=pa.int32()),
        }
    )


def write_standardized_parquet(
    rows: list[StandardizedRow],
    *,
    output_path: Path,
    data_source_id: UUID,
    system_type: str,
    row_group_size: int = 100_000,
) -> None:
    """Persist standardized rows into Arrow/Parquet with exact decimal128(18, 4) columns."""
    output_path.parent.mkdir(parents=True, exist_ok=True)
    dec_type = pa.decimal128(18, 4)
    ds_str = str(data_source_id)

    if len(rows) <= row_group_size:
        table = _build_parquet_chunk_table(
            rows, data_source_id_str=ds_str, system_type=system_type, dec_type=dec_type
        )
        pq.write_table(table, output_path, compression="snappy")
        return

    first_table = _build_parquet_chunk_table(
        rows[:row_group_size], data_source_id_str=ds_str, system_type=system_type, dec_type=dec_type
    )
    with pq.ParquetWriter(output_path, first_table.schema, compression="snappy") as writer:
        writer.write_table(first_table)
        del first_table
        for start in range(row_group_size, len(rows), row_group_size):
            chunk_table = _build_parquet_chunk_table(
                rows[start : start + row_group_size],
                data_source_id_str=ds_str,
                system_type=system_type,
                dec_type=dec_type,
            )
            writer.write_table(chunk_table)
            del chunk_table
