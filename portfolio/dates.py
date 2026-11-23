import calendar
from datetime import date, timedelta


def add_months(d: date, months: int, anchor_day: int | None = None) -> date:
    """Add months, keeping the rent day stable (31st -> 28/29 Feb -> 31 Mar)."""
    day = anchor_day or d.day
    month_index = d.month - 1 + months
    year = d.year + month_index // 12
    month = month_index % 12 + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day, last_day))


def advance(d: date, frequency: str, anchor_day: int | None = None) -> date:
    """Next due date after d for a rent frequency."""
    if frequency == "weekly":
        return d + timedelta(weeks=1)
    if frequency == "fortnightly":
        return d + timedelta(weeks=2)
    if frequency == "four_weekly":
        return d + timedelta(weeks=4)
    if frequency == "quarterly":
        return add_months(d, 3, anchor_day)
    return add_months(d, 1, anchor_day)
