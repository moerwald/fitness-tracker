"""Which time ranges of the charts a day belongs to."""

import calendar
from datetime import date
from typing import TypedDict


class InRanges(TypedDict):
    """The ranges of the charts, which also have "everything"."""

    in_3_months: bool
    in_1_year: bool


def _months_back(day: date, months: int) -> date:
    """The same day of an earlier month, or its last day if it is shorter."""
    year, month = divmod(day.year * 12 + day.month - 1 - months, 12)
    last = calendar.monthrange(year, month + 1)[1]
    return date(year, month + 1, min(day.day, last))


def in_ranges(day: str, today: date) -> InRanges:
    """`day` is YYYY-MM-DD. The first day of a range counts too."""
    return InRanges(
        in_3_months=day >= _months_back(today, 3).isoformat(),
        in_1_year=day >= _months_back(today, 12).isoformat(),
    )
