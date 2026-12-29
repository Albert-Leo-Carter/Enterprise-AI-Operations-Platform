"""Decimal(18,6) multi-currency cost accumulator & hard budget circuit breaker.

Invariant:
- NEVER sums amounts of different currencies into a single mixed total.
- Maintains exact per-currency totals in `cost_by_currency` using `ROUND_HALF_EVEN`.
- Immediately raises `BudgetExceededError` when the configured `budget_limit_decimal`
  in `budget_currency` is exceeded.
"""

from __future__ import annotations

from decimal import Decimal, ROUND_HALF_EVEN

from app.core.errors import BudgetExceededError

QUANT = Decimal("0.000001")


def quantize_decimal(val: Decimal | str | int | float) -> Decimal:
    return Decimal(str(val)).quantize(QUANT, rounding=ROUND_HALF_EVEN)


class MultiCurrencyBudgetGuard:
    def __init__(
        self,
        *,
        budget_limit: Decimal | None,
        budget_currency: str = "USD",
        initial_by_currency: dict[str, str] | None = None,
        initial_planner_cost: Decimal = Decimal("0.000000"),
        initial_subtask_cost: Decimal = Decimal("0.000000"),
    ) -> None:
        self.budget_limit = quantize_decimal(budget_limit) if budget_limit is not None else None
        self.budget_currency = (budget_currency or "USD").upper()
        self._by_currency: dict[str, Decimal] = {}
        for cur, amt in (initial_by_currency or {}).items():
            self._by_currency[cur.upper()] = quantize_decimal(amt)
        self.planner_cost = quantize_decimal(initial_planner_cost)
        self.subtask_cost = quantize_decimal(initial_subtask_cost)

    def add_cost(self, *, amount: Decimal, currency: str, source: str) -> None:
        cur = (currency or "USD").upper()
        delta = quantize_decimal(amount)
        if delta < Decimal("0"):
            delta = Decimal("0.000000")
        self._by_currency[cur] = quantize_decimal(self._by_currency.get(cur, Decimal("0")) + delta)
        if cur == self.budget_currency:
            if source == "planner":
                self.planner_cost = quantize_decimal(self.planner_cost + delta)
            else:
                self.subtask_cost = quantize_decimal(self.subtask_cost + delta)
        self.check_budget()

    def total_in_budget_currency(self) -> Decimal:
        return quantize_decimal(self._by_currency.get(self.budget_currency, Decimal("0")))

    def as_currency_dict(self) -> dict[str, str]:
        return {k: f"{v:.6f}" for k, v in sorted(self._by_currency.items())}

    def check_budget(self) -> None:
        if self.budget_limit is None:
            return
        spent = self.total_in_budget_currency()
        if spent > self.budget_limit:
            raise BudgetExceededError(
                f"Orchestration budget exceeded: {spent:.6f} {self.budget_currency} > limit {self.budget_limit:.6f} {self.budget_currency}"
            )
