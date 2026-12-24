"""Calendar arithmetic for the periods the reports are cut along.

Month and fiscal-year boundaries were previously derived by stepping back a
fixed thirty days at a time, which drifts: a six-month window ending in March
produced December twice and skipped February entirely (F-14). Everything that
needs "the month containing this date" or "the last n months" goes through this
module, so the dashboard, the reports and the year-end close all agree on where a
period starts and ends.
"""

from datetime import date, timedelta


def fiscal_year_start_month():
    """The month this installation's fiscal year starts in (M-15).

    Read from the settings row rather than assumed, so an installation whose year
    runs April to March gets the right bounds everywhere the year is cut — the
    year-end close, the opening balances and the reports. The fallback keeps this
    module usable without an application context (a migration, a script).
    """
    from .configuration import fiscal_year_start_month as configured

    return configured()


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
    start_month = fiscal_year_start_month()
    start = date(year, start_month, 1)
    end = date(year + 1, start_month, 1) - timedelta(days=1)
    return start, end


def fiscal_year_of(day):
    """The fiscal year `day` belongs to."""
    start_month = fiscal_year_start_month()
    if start_month == 1 or day.month >= start_month:
        return day.year
    return day.year - 1


def add_months_keeping_day(day, months):
    """`day` shifted `months` later, keeping the day of the month where it can.

    The 31st of January plus one month is the 28th of February (or the 29th in a
    leap year) rather than an invalid date or a slide into March: a document that
    recurs on the last day of the month keeps landing in the month it belongs to.
    """
    from calendar import monthrange

    index = day.year * 12 + day.month - 1 + months
    year, month = divmod(index, 12)
    month += 1
    return date(year, month, min(day.day, monthrange(year, month)[1]))


#: How many months each recurrence step is worth.
FREQUENCY_MONTHS = {'monthly': 1, 'quarterly': 3, 'yearly': 12}


def advance(day, frequency):
    """The next occurrence of `frequency` after `day` (M-14).

    A weekly schedule is seven days, and a monthly, quarterly or yearly one is a
    whole number of months, so a monthly retainer raised on the 15th stays on the
    15th and one raised on the 31st clamps to the end of a shorter month.
    """
    if frequency == 'weekly':
        return day + timedelta(days=7)
    months = FREQUENCY_MONTHS.get(frequency)
    if months is None:
        raise ValueError(
            f"Unknown recurrence '{frequency}'. Use one of: weekly, monthly, "
            "quarterly, yearly."
        )
    return add_months_keeping_day(day, months)

