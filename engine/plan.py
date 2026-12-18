"""Deterministic planning math for Gieok.

Pure Python, no network, no LLM: every number a judge sees must be reproducible.
All amounts in KRW unless noted. Synthetic data only.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Allocation:
    """One month's plan, in priority order."""

    card_minimum: int
    emergency_topup: int
    high_interest_extra: int
    goal_saving: int
    surplus: int

    @property
    def total(self) -> int:
        return (
            self.card_minimum
            + self.emergency_topup
            + self.high_interest_extra
            + self.goal_saving
            + self.surplus
        )


def emergency_fund_months(current_krw: int, monthly_expense_krw: int) -> float:
    """How many months of expenses the current emergency fund covers."""
    if monthly_expense_krw <= 0:
        raise ValueError("monthly_expense_krw must be positive")
    return round(current_krw / monthly_expense_krw, 2)


def allocate_monthly(
    *,
    net_income_krw: int,
    fixed_cost_krw: int,
    card_minimum_krw: int,
    emergency_krw: int,
    monthly_expense_krw: int,
    emergency_target_months: float,
    high_interest_balance_krw: int,
    high_interest_rate: float,
    goal_target_krw: int,
    goal_months_left: int,
) -> Allocation:
    """Priority: card minimum -> emergency target -> high-interest debt -> goal -> surplus.

    The emergency target is capped by what is missing; the debt stage stops once the
    balance is gone; the goal stage only funds what the goal still needs.
    """
    free = net_income_krw - fixed_cost_krw
    if free <= 0:
        raise ValueError("income does not cover fixed costs")

    card = min(card_minimum_krw, free)
    free -= card

    target_krw = int(round(monthly_expense_krw * emergency_target_months))
    missing = max(0, target_krw - emergency_krw)
    emergency_topup = min(missing, free)
    free -= emergency_topup

    # Only above ~10% APR is the debt stage worth more than the goal stage.
    debt_extra = min(high_interest_balance_krw, free) if high_interest_rate >= 0.10 else 0
    free -= debt_extra

    # goal_target_krw is the amount the goal still needs (caller passes the remainder).
    goal_needed = -(-max(0, goal_target_krw) // max(1, goal_months_left))  # ceil division
    goal = min(goal_needed, free)
    free -= goal

    return Allocation(
        card_minimum=card,
        emergency_topup=emergency_topup,
        high_interest_extra=debt_extra,
        goal_saving=goal,
        surplus=free,
    )


def debt_payoff(balance_krw: int, annual_rate: float, monthly_payment_krw: int) -> dict:
    """Amortise a single debt. Returns months, total interest, and the first 3 rows."""
    if monthly_payment_krw <= 0:
        raise ValueError("monthly_payment_krw must be positive")
    monthly_rate = annual_rate / 12
    remaining = balance_krw
    interest_paid = 0
    rows: list[dict] = []
    months = 0
    while remaining > 0:
        interest = int(round(remaining * monthly_rate))
        principal = monthly_payment_krw - interest
        if principal <= 0:
            return {
                "months": None,
                "total_interest_krw": None,
                "first_rows": rows,
                "note": "payment does not cover interest; balance never falls",
            }
        pay = min(principal, remaining)
        remaining -= pay
        interest_paid += interest
        months += 1
        if len(rows) < 3:
            rows.append(
                {
                    "month": months,
                    "interest_krw": interest,
                    "principal_krw": pay,
                    "balance_krw": max(0, remaining),
                }
            )
        if months > 1200:
            break
    return {"months": months, "total_interest_krw": interest_paid, "first_rows": rows}


def rate_shock(
    *, balance_krw: int, annual_rate: float, delta: float, remaining_months: int
) -> dict:
    """Monthly payment before and after a rate step, on an equal-term basis."""
    if remaining_months <= 0:
        raise ValueError("remaining_months must be positive")

    def payment(rate: float) -> int:
        r = rate / 12
        if r == 0:
            return int(round(balance_krw / remaining_months))
        f = (1 + r) ** remaining_months
        return int(round(balance_krw * r * f / (f - 1)))

    before = payment(annual_rate)
    after = payment(annual_rate + delta)
    return {
        "monthly_before_krw": before,
        "monthly_after_krw": after,
        "delta_krw": after - before,
        "annual_delta_krw": (after - before) * 12,
    }


def required_saving_for_goal(
    *, target_krw: int, months_left: int, current_krw: int = 0
) -> int:
    """Monthly amount needed to hit a goal, rounded up."""
    if months_left <= 0:
        raise ValueError("months_left must be positive")
    missing = max(0, target_krw - current_krw)
    if missing == 0:
        return 0
    return -(-missing // months_left)
