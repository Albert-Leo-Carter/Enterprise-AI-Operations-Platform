"""Financial-grade Decimal utilities using Banker's Rounding (ROUND_HALF_EVEN).

Invariant:
- Floats are strictly forbidden in monetary calculations and API payloads.
- All monetary values are stored and computed at NUMERIC(18, 4) precision.
- Rounding strictly uses ROUND_HALF_EVEN (Banker's Rounding).
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from functools import lru_cache
import re
from typing import Annotated, Any

from pydantic import AfterValidator, BeforeValidator, PlainSerializer

DECIMAL_PRECISION = Decimal("0.0001")
ZERO_DECIMAL = Decimal("0.0000")
MAX_MONEY_ABS = Decimal("99999999999999.9999")  # NUMERIC(18, 4) upper bound

_CURRENCY_TOKEN_RE = re.compile(r"(CNY|RMB|USD|EUR|GBP|HKD|JPY|[¥$€£￥])", re.IGNORECASE)
_INVISIBLE_WS_RE = re.compile(r"[\s\u00a0\u200b\ufeff]+")

_CURRENCY_ALLOWED_MAP: dict[str, frozenset[str]] = {
    "CNY": frozenset({"CNY"}),
    "RMB": frozenset({"CNY"}),
    "USD": frozenset({"USD"}),
    "$": frozenset({"USD"}),
    "EUR": frozenset({"EUR"}),
    "€": frozenset({"EUR"}),
    "GBP": frozenset({"GBP"}),
    "£": frozenset({"GBP"}),
    "HKD": frozenset({"HKD"}),
    "JPY": frozenset({"JPY"}),
    "¥": frozenset({"CNY", "JPY"}),
    "￥": frozenset({"CNY", "JPY"}),
}


def quantize_money(value: Decimal) -> Decimal:
    """Quantize a Decimal value to 4 decimal places using Banker's Rounding and NUMERIC(18,4) bounds."""
    if not isinstance(value, Decimal):
        raise TypeError(f"Expected Decimal, got {type(value).__name__}")
    if value.is_nan() or value.is_infinite():
        raise ValueError("Monetary value cannot be NaN or Infinite")
    quantized = value.quantize(DECIMAL_PRECISION, rounding=ROUND_HALF_EVEN)
    if abs(quantized) > MAX_MONEY_ABS:
        raise ValueError(f"Monetary value {quantized} exceeds NUMERIC(18, 4) bounds")
    return quantized


@lru_cache(maxsize=32)
def _compiled_money_pattern(decimal_separator: str, thousands_separator: str) -> re.Pattern[str]:
    dec_esc = re.escape(decimal_separator)
    if thousands_separator:
        th_esc = re.escape(thousands_separator)
        return re.compile(
            rf"^(?:(?:\d{{1,3}}(?:{th_esc}\d{{3}})+)|\d+)(?:{dec_esc}\d+)?$"
        )
    return re.compile(rf"^\d+(?:{dec_esc}\d+)?$")


def _validate_and_normalize_number(
    text: str,
    *,
    decimal_separator: str,
    thousands_separator: str,
) -> str:
    if decimal_separator == thousands_separator:
        raise ValueError("decimal_separator and thousands_separator must differ")
    if len(decimal_separator) != 1 or (thousands_separator and len(thousands_separator) != 1):
        raise ValueError("Separators must be single characters")

    sign = ""
    if text[0] in ("+", "-"):
        sign = text[0]
        text = text[1:]
    if not text:
        raise ValueError("Missing digits in monetary value")

    pattern = _compiled_money_pattern(decimal_separator, thousands_separator)

    if not pattern.fullmatch(text):
        raise ValueError(
            f"Invalid monetary format {text!r} for decimal={decimal_separator!r}, thousands={thousands_separator!r}"
        )

    if thousands_separator:
        text = text.replace(thousands_separator, "")
    if decimal_separator != ".":
        text = text.replace(decimal_separator, ".")
    return f"{sign}{text}"


def parse_money(
    raw: Any,
    *,
    allow_float: bool = False,
    expected_currency: str | None = None,
    decimal_separator: str = ".",
    thousands_separator: str = ",",
) -> Decimal:
    """Parse a raw monetary value into quantized Decimal(18, 4) using ROUND_HALF_EVEN.

    Handles:
    - Currency symbols/codes (¥, $, CNY, RMB, USD, EUR, etc.) with conflict detection
    - Strict separator validation (decimal_separator & thousands_separator)
    - Accounting negative parentheses: (123.45) -> -123.4500
    - NUMERIC(18, 4) magnitude bounds check
    - Explicitly rejects float by default to enforce precision safety.
    """
    if isinstance(raw, float):
        if not allow_float:
            raise ValueError("Float monetary input is forbidden; pass string or Decimal instead")
        raw = str(raw)

    if isinstance(raw, Decimal):
        return quantize_money(raw)

    if isinstance(raw, int) and not isinstance(raw, bool):
        return quantize_money(Decimal(raw))

    if raw is None or isinstance(raw, bool):
        raise ValueError(f"Invalid monetary value: {raw!r}")

    text = str(raw).strip()
    if not text:
        raise ValueError("Empty monetary string")

    if _INVISIBLE_WS_RE.search(text):
        text = _INVISIBLE_WS_RE.sub("", text)

    negative = False
    if text.startswith("(") and text.endswith(")"):
        negative = True
        text = text[1:-1]

    if _CURRENCY_TOKEN_RE.search(text):
        if expected_currency:
            exp_ccy = expected_currency.upper().strip()
            for tok in _CURRENCY_TOKEN_RE.findall(text):
                allowed = _CURRENCY_ALLOWED_MAP.get(tok.upper(), frozenset())
                if allowed and exp_ccy not in allowed:
                    raise ValueError(
                        f"Currency mismatch: token {tok!r} conflicts with expected currency {exp_ccy!r}"
                    )
        text = _CURRENCY_TOKEN_RE.sub("", text)
        if not text:
            raise ValueError(f"Invalid monetary value after cleaning: {raw!r}")

    normalized = _validate_and_normalize_number(
        text,
        decimal_separator=decimal_separator,
        thousands_separator=thousands_separator,
    )

    try:
        dec = Decimal(normalized)
    except InvalidOperation as exc:
        raise ValueError(f"Cannot parse monetary value {raw!r} as Decimal") from exc

    if negative:
        dec = -abs(dec)

    return quantize_money(dec)


def format_money(value: Decimal | str | int) -> str:
    """Serialize monetary Decimal as exact 4-decimal string (e.g. '1234.5600')."""
    dec = parse_money(value)
    return f"{dec:.4f}"


def _validate_money_input(v: Any) -> Decimal:
    return parse_money(v, allow_float=False)


def _validate_money_quantized(v: Decimal) -> Decimal:
    return quantize_money(v)


MoneyDecimal = Annotated[
    Decimal,
    BeforeValidator(_validate_money_input),
    AfterValidator(_validate_money_quantized),
    PlainSerializer(lambda v: f"{quantize_money(v):.4f}", return_type=str),
]
