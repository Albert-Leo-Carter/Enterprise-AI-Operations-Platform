"""BQR-compliant multi-currency Decimal(18, 6) exact accounting utilities.

Strict accounting discipline:
- All quantities, prices, tax amounts, and totals use `Decimal` with `ROUND_HALF_EVEN` (Banker's Rounding).
- Precision: 6 decimal places (`Decimal("0.000001")`) matching PG16 `NUMERIC(18, 6)`.
- Cross-currency addition or subtraction is STRICTLY FORBIDDEN and raises `CurrencyMismatchError` (HTTP 400).
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation, ROUND_HALF_EVEN
from typing import Iterable

from app.core.errors import BadRequestError, SCXErrorCode

QUANT6 = Decimal("0.000001")
ZERO6 = Decimal("0.000000")


class CurrencyMismatchError(BadRequestError):
    def __init__(self, left_currency: str, right_currency: str) -> None:
        super().__init__(
            f"Cross-currency arithmetic is strictly forbidden: cannot combine {left_currency} and {right_currency}",
            code=SCXErrorCode.CURRENCY_MISMATCH,
            details={"left_currency": left_currency, "right_currency": right_currency},
        )


def normalize_currency(currency: str) -> str:
    ccy = (currency or "").strip().upper()
    if len(ccy) < 3 or len(ccy) > 8 or not ccy.isalpha():
        raise BadRequestError(f"Invalid ISO currency code: '{currency}'")
    return ccy


def to_decimal6(value: Decimal | int | str | float) -> Decimal:
    """Convert numeric input to exact Decimal(18, 6) using ROUND_HALF_EVEN.

    Note: float inputs are converted via `str(value)` to avoid binary floating-point artifacts.
    """
    if isinstance(value, Decimal):
        raw = value
    elif isinstance(value, int):
        raw = Decimal(value)
    elif isinstance(value, str):
        try:
            raw = Decimal(value.strip())
        except InvalidOperation as exc:
            raise BadRequestError(f"Invalid decimal value: '{value}'") from exc
    elif isinstance(value, float):
        try:
            raw = Decimal(str(value))
        except InvalidOperation as exc:
            raise BadRequestError(f"Invalid float decimal value: '{value}'") from exc
    else:
        raise BadRequestError(f"Unsupported numeric type: {type(value).__name__}")
    if not raw.is_finite():
        raise BadRequestError("Non-finite decimal values (NaN/Infinity) are forbidden")
    return raw.quantize(QUANT6, rounding=ROUND_HALF_EVEN)


@dataclass(frozen=True)
class Money:
    amount: Decimal
    currency: str

    def __post_init__(self) -> None:
        object.__setattr__(self, "amount", to_decimal6(self.amount))
        object.__setattr__(self, "currency", normalize_currency(self.currency))

    def __add__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        if self.currency != other.currency:
            raise CurrencyMismatchError(self.currency, other.currency)
        return Money(self.amount + other.amount, self.currency)

    def __sub__(self, other: Money) -> Money:
        if not isinstance(other, Money):
            return NotImplemented
        if self.currency != other.currency:
            raise CurrencyMismatchError(self.currency, other.currency)
        return Money(self.amount - other.amount, self.currency)


def compute_line_amounts(
    *,
    quantity: Decimal | str,
    unit_price: Decimal | str,
    tax_rate: Decimal | str,
    currency: str,
) -> tuple[Money, Money, Money]:
    """Compute exact (subtotal, tax, total) in Decimal(18, 6) ROUND_HALF_EVEN."""
    ccy = normalize_currency(currency)
    qty = to_decimal6(quantity)
    price = to_decimal6(unit_price)
    rate = to_decimal6(tax_rate)
    if qty <= ZERO6:
        raise BadRequestError("Line quantity must be strictly positive")
    if price < ZERO6:
        raise BadRequestError("Line unit_price cannot be negative")
    if rate < ZERO6 or rate > Decimal("1.000000"):
        raise BadRequestError("Line tax_rate must be between 0.000000 and 1.000000")

    subtotal = Money((qty * price).quantize(QUANT6, rounding=ROUND_HALF_EVEN), ccy)
    tax = Money((subtotal.amount * rate).quantize(QUANT6, rounding=ROUND_HALF_EVEN), ccy)
    total = subtotal + tax
    return subtotal, tax, total


def sum_money_by_currency(items: Iterable[Money]) -> dict[str, Decimal]:
    """Aggregate Money values strictly grouped by currency (never summing across currencies)."""
    totals: dict[str, Money] = {}
    for item in items:
        if item.currency not in totals:
            totals[item.currency] = item
        else:
            totals[item.currency] = totals[item.currency] + item
    return {ccy: money.amount for ccy, money in sorted(totals.items())}
