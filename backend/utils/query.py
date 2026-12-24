"""Query helpers shared by the API list endpoints."""

from sqlalchemy import func


def document_number_order(column):
    """
    Natural ordering for user-facing document numbers ("INV-0001", "BILL-12").

    Sorting the raw string alone puts "BILL-10" ahead of "BILL-9"; sorting by
    nothing at all lets the database return rows in whatever order it likes,
    which visibly reshuffles the list whenever a row is updated (for example
    when a document changes status). Ordering by length first keeps shorter --
    and therefore lower -- numbers ahead of longer ones, so both zero-padded
    ("INV-0001") and plain ("9" before "10") numbering come out numerically. The
    column itself breaks ties, keeping the order deterministic across pages.

    Returns a tuple of order-by expressions, so callers spread it directly:
    ``query.order_by(*document_number_order(Bill.bill_number))``.
    """
    return (func.length(column), column)


def parse_status_filter(raw_status):
    """
    Split a ``status`` query parameter into the list of statuses to match.

    A single value ("sent") keeps working exactly as before, while a comma
    separated list ("draft,approved,sent") lets the UI ask for a group of
    statuses -- e.g. every status that still needs attention -- in one request.
    Returns an empty list when no filter was supplied.
    """
    if not raw_status:
        return []
    return [status.strip() for status in raw_status.split(",") if status.strip()]


#: What a query string counts as "yes".
TRUTHY = frozenset({'1', 'true', 'yes', 'on'})


def parse_flag(raw_value):
    """Read a query-string flag as a boolean.

    `?dry_run=1`, `?dry_run=true` and `?dry_run=` are all written by clients in
    the wild, and a flag that only understood one of them would silently do the
    opposite of what was asked. Anything not listed is false.
    """
    if raw_value is None:
        return False
    return str(raw_value).strip().lower() in TRUTHY
