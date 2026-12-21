from decimal import Decimal

import pytest
from pydantic import BaseModel, ValidationError

from app.core.decimal_utils import MoneyDecimal, format_money, parse_money, quantize_money


class _AmountPayload(BaseModel):
    amount: MoneyDecimal


def test_bankers_rounding_round_half_even():
    # Halfway digits round to nearest EVEN fourth decimal place
    assert parse_money("1.00005") == Decimal("1.0000")
    assert parse_money("1.00015") == Decimal("1.0002")
    assert parse_money("2.00025") == Decimal("2.0002")
    assert parse_money("2.00035") == Decimal("2.0004")
    assert quantize_money(Decimal("-1.00015")) == Decimal("-1.0002")
    assert quantize_money(Decimal("-1.00025")) == Decimal("-1.0002")


def test_currency_and_accounting_parsing():
    assert parse_money("¥1,234.56") == Decimal("1234.5600")
    assert parse_money("CNY 88,888.12345") == Decimal("88888.1234")
    assert parse_money("(99.50)") == Decimal("-99.5000")
    assert format_money(Decimal("999999999999.9999")) == "999999999999.9999"


def test_float_input_is_strictly_rejected():
    with pytest.raises(ValueError, match="Float monetary input is forbidden"):
        parse_money(12.34)

    with pytest.raises(ValidationError):
        _AmountPayload(amount=12.34)  # type: ignore[arg-type]


def test_money_serializes_as_exact_string():
    model = _AmountPayload(amount="10000.00015")
    dumped = model.model_dump(mode="json")
    assert dumped["amount"] == "10000.0002"
    assert isinstance(dumped["amount"], str)
