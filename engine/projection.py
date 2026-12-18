"""Timeline helpers for the demo.

Pure and deterministic, like the rest of `engine/`: the judge can recompute every
date the UI shows. Months are calendar months, not 30-day blocks.
"""

from __future__ import annotations

from datetime import date

MONTH_NAMES = (
    "Jan",
    "Feb",
    "Mar",
    "Apr",
    "May",
    "Jun",
    "Jul",
    "Aug",
    "Sep",
    "Oct",
    "Nov",
    "Dec",
)


def months_to_target(*, current_krw: int, monthly_krw: int, target_krw: int) -> int | None:
    """Whole months needed to reach a target at a fixed monthly contribution.

    Returns 0 when the target is already met, None when nothing is being saved.
    """
    missing = max(0, target_krw - current_krw)
    if missing == 0:
        return 0
    if monthly_krw <= 0:
        return None
    return -(-missing // monthly_krw)


def add_months(year_month: str, months: int) -> str:
    """Add calendar months to a 'YYYY-MM' string."""
    year, month = (int(part) for part in year_month.split("-"))
    total = year * 12 + (month - 1) + months
    return f"{total // 12:04d}-{total % 12 + 1:02d}"


def month_label(year_month: str) -> str:
    """'2027-09' -> 'Sep 2027'."""
    year, month = (int(part) for part in year_month.split("-"))
    return f"{MONTH_NAMES[month - 1]} {year}"


def months_between(start: str, end: str) -> int:
    """Calendar months from start to end, both 'YYYY-MM'."""
    sy, sm = (int(part) for part in start.split("-"))
    ey, em = (int(part) for part in end.split("-"))
    return (ey * 12 + em) - (sy * 12 + sm)


def today_ym(today: date | None = None) -> str:
    d = today or date.today()
    return f"{d.year:04d}-{d.month:02d}"
