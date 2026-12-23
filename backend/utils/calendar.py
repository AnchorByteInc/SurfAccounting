"""Calendar arithmetic for the periods the reports are cut along.

Month and fiscal-year boundaries were previously derived by stepping back a
fixed thirty days at a time, which drifts: a six-month window ending in March
produced December twice and skipped February entirely (F-14). Everything that
needs "the month containing this date" or "the last n months" goes through this
module, so the dashboard, the reports and the year-end close all agree on where a
period starts and ends.
"""

from datetime import date, timedelta

#: The fiscal year the books are cut on. The application keeps calendar years —
#: `Settings` has no fiscal-year start — but every caller asks here rather than
#: assuming January, so introducing a different year end later is a change to
#: these three functions and nothing else.
FISCAL_YEAR_START_MONTH = 1


def month_start(day):
    """The first day of the month `day` falls in."""
    return date(day.year, day.month, 1)


def add_months(day, months):
    """The first day of the month `months` away from the month `day` falls in.

    The result is always a month start, which is what every caller wants — it is
    the month a period begins or ends on, never a particular day — so no day
    clamping is needed and the arithmetic does not depend on `dateutil`.
    """
    month_index = (day.year * 12 + day.month - 1) + months
    year, month = divmod(month_index, 12)
    return date(year, month + 1, 1)


def month_end(day):
    """The last day of the month `day` falls in."""
    return add_months(month_start(day), 1) - timedelta(days=1)


def trailing_months(end_day, count):
    """`count` consecutive `(start, end)` month bounds, oldest first.

    The last pair is the month `end_day` falls in, so a six-month chart always
    ends on the current month and every month in between appears exactly once.
    """
    last_start = month_start(end_day)
    bounds = []
    for offset in range(count - 1, -1, -1):
        start = add_months(last_start, -offset)
        bounds.append((start, month_end(start)))
    return bounds


def fiscal_year_bounds(year):
    """The `(start, end)` dates of fiscal year `year`."""
    start = date(year, FISCAL_YEAR_START_MONTH, 1)
    end = date(year + 1, FISCAL_YEAR_START_MONTH, 1) - timedelta(days=1)
    return start, end


def fiscal_year_of(day):
    """The fiscal year `day` belongs to."""
    if FISCAL_YEAR_START_MONTH == 1 or day.month >= FISCAL_YEAR_START_MONTH:
        return day.year
    return day.year - 1
