"""Reading the ISO dates a tool takes.

A tool's date is a string, because that is what an assistant can write and what
the REST query parameters carry. Parsing it here rather than in each tool keeps
the refusal in one place and in the same words `GET /api/reports/...` uses for a
bad query parameter, so the two doors tell the caller the same thing.
"""

from datetime import date


def iso_date(value, name, default=None):
    """`value` as a date, `default` when it was not given.

    A date object is passed through, so a tool can hand a parsed date to the next
    one without a round trip through its string form. Anything that is not an ISO
    date is a `ValueError` naming the parameter and the shape expected, rather
    than the `fromisoformat` message about an argument nobody can see.
    """
    if value is None or value == '':
        return default
    if isinstance(value, date):
        return value
    try:
        return date.fromisoformat(str(value))
    except (TypeError, ValueError):
        raise ValueError(
            f"{name} must be an ISO date (YYYY-MM-DD), e.g. 2026-03-19."
        ) from None
