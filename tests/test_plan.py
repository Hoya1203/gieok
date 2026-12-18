"""Deterministic planner math — these numbers are what the demo cites."""

import pytest

from engine.plan import (
    allocate_monthly,
    debt_payoff,
    emergency_fund_months,
    rate_shock,
    required_saving_for_goal,
)


def test_emergency_months():
    assert emergency_fund_months(3_000_000, 1_500_000) == 2.0
    with pytest.raises(ValueError):
        emergency_fund_months(1_000_000, 0)


def test_allocate_priorities_kim_household():
    # 김하늘: 실수령 320만, 고정 110만, 카드 최소 30만, 비상금 300만(생활비 150만 → 2개월)
    alloc = allocate_monthly(
        net_income_krw=3_200_000,
        fixed_cost_krw=1_100_000,
        card_minimum_krw=300_000,
        emergency_krw=3_000_000,
        monthly_expense_krw=1_500_000,
        emergency_target_months=6,
        high_interest_balance_krw=0,
        high_interest_rate=0.0,
        goal_target_krw=10_800_000,  # 결혼자금 2,000만 중 남은 금액
        goal_months_left=36,
    )
    assert alloc.card_minimum == 300_000
    assert alloc.emergency_topup == 1_800_000  # 900만 - 300만 목표 중 이번 달은 전액
    assert alloc.surplus == 0
    assert alloc.total == 2_100_000  # 남은 가용액 전액 배분


def test_allocate_reaches_goal_stage_when_emergency_is_full():
    alloc = allocate_monthly(
        net_income_krw=4_200_000,
        fixed_cost_krw=1_100_000,
        card_minimum_krw=200_000,
        emergency_krw=9_000_000,
        monthly_expense_krw=1_500_000,
        emergency_target_months=6,
        high_interest_balance_krw=0,
        high_interest_rate=0.0,
        goal_target_krw=10_800_000,
        goal_months_left=36,
    )
    assert alloc.emergency_topup == 0
    assert alloc.goal_saving == 300_000  # 10,800,000 / 36 = 300,000
    assert alloc.surplus > 0


def test_allocate_income_below_fixed_costs_raises():
    with pytest.raises(ValueError):
        allocate_monthly(
            net_income_krw=1_000_000,
            fixed_cost_krw=1_200_000,
            card_minimum_krw=0,
            emergency_krw=0,
            monthly_expense_krw=800_000,
            emergency_target_months=6,
            high_interest_balance_krw=0,
            high_interest_rate=0.0,
            goal_target_krw=0,
            goal_months_left=12,
        )


def test_debt_payoff_finishes_and_counts_interest():
    res = debt_payoff(balance_krw=80_000_000, annual_rate=0.045, monthly_payment_krw=700_000)
    assert res["months"] is not None and 100 < res["months"] < 300
    assert res["total_interest_krw"] > 0
    assert len(res["first_rows"]) == 3


def test_debt_payoff_flagged_when_payment_below_interest():
    res = debt_payoff(balance_krw=80_000_000, annual_rate=0.06, monthly_payment_krw=300_000)
    assert res["months"] is None
    assert "never falls" in res["note"]


def test_rate_shock_raises_payment():
    res = rate_shock(
        balance_krw=80_000_000, annual_rate=0.035, delta=0.01, remaining_months=240
    )
    assert res["monthly_after_krw"] > res["monthly_before_krw"]
    assert res["delta_krw"] == res["monthly_after_krw"] - res["monthly_before_krw"]
    assert res["annual_delta_krw"] == res["delta_krw"] * 12


def test_required_saving_rounds_up():
    assert required_saving_for_goal(target_krw=20_000_000, months_left=36) == 555_556
    assert required_saving_for_goal(target_krw=20_000_000, months_left=36, current_krw=2_000_000) == 500_000
    assert required_saving_for_goal(target_krw=1_000_000, months_left=36, current_krw=2_000_000) == 0
