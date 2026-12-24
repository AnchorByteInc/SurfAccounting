"""Query helpers shared by the API list endpoints.

`pagination_args`, `pagination_body` and `paginated` are the one rule for a list
request in this API. Before them, every list route carried its own copy of the
same eight lines, and the copies had drifted: most read `per_page <= 0` as "no
pagination" and handed back the whole table, so `?per_page=0` on the invoice list
serialised every invoice in the installation in one response, and nothing capped
`?per_page=1000000` at all (Q-01). A rule that exists in twenty-two places is a
rule that is wrong in twenty-two places.

The contract, stated once:

* a page size that is **missing, unparsable or not a positive integer** is not a
  request for everything — you get the default page;
* a page size **above the ceiling** is the ceiling;
* a page number that is missing, unparsable or below 1 is page 1.

`?format=csv` on the same URL answers with the file instead (M-22), built from
the same filtered query, so the export and the list can never disagree about
what the filter matched.
"""

from flask import jsonify, request
from sqlalchemy import func

from .export import csv_response, enforce_row_cap, export_requested, schema_columns

#: How many rows a page holds when the caller does not say.
DEFAULT_PER_PAGE = 10

#: The most rows one page will hold, whatever was asked for. A page is rendered
#: on a screen; asking for more than this is asking for a dump, and the export is
#: the supported way to get one.
MAX_PER_PAGE = 200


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


def pagination_args(default=DEFAULT_PER_PAGE):
    """The `(page, per_page)` a list request asks for, both bounded (Q-01).

    A page size that is not a positive integer is **not** a request for
    everything: `?per_page=0`, `?per_page=-1` and `?per_page=lots` all get
    `default` rows, because the alternative is one request that serialises a
    table. A page size above `MAX_PER_PAGE` is `MAX_PER_PAGE` for the same
    reason. A page below 1, or one that is not a number, is page 1.
    """
    page = request.args.get('page', type=int)
    per_page = request.args.get('per_page', type=int)
    # A caller's own default is still a page size, so it is held to the ceiling.
    default = min(default, MAX_PER_PAGE)

    if page is None or page < 1:
        page = 1

    # A page size that is not a positive integer is not a request for everything.
    per_page = default if per_page is None or per_page < 1 else min(per_page, MAX_PER_PAGE)

    return page, per_page


def pagination_body(key, items, total, page, per_page):
    """The body every list route answers with, so the shape has one definition.

    `key` is the route's own name for its array — "invoices", "credit_note_lines",
    "entries" — and is the only thing that differs between two lists. `pages` is
    the same count flask-sqlalchemy reports, including 0 for an empty result.
    """
    return {
        key: items,
        'total': total,
        'pages': (total + per_page - 1) // per_page,
        'current_page': page,
        'per_page': per_page,
    }


def paginated(query, serializer, key, default=DEFAULT_PER_PAGE):
    """One page of `query`, or the whole filtered set as a CSV file (M-22).

    `serializer` is either a marshmallow schema — dumped with `many=True` — or a
    callable turning one row into a dict, which is what a list whose rows are not
    a model (a reconciliation summary, an audit entry) needs. The return value is
    the body dict for a JSON request and a `Response` for `?format=csv`; Flask
    answers either, so a route is one line::

        return paginated(query, invoices_schema, 'invoices')

    The export deliberately ignores `page`/`per_page` — a download is the list,
    not the page — and is bounded by `MAX_EXPORT_ROWS` rather than truncated.
    """
    if export_requested():
        return _csv(query, serializer, key)

    page, per_page = pagination_args(default)
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return pagination_body(
        key,
        _serialize(serializer, pagination.items),
        pagination.total,
        pagination.page,
        pagination.per_page,
    )


def _csv(query, serializer, key):
    """Every row the filters match, as a CSV attachment named after `key`."""
    try:
        enforce_row_cap(query.count())
    except ValueError as error:
        return jsonify({'message': str(error)}), 400

    rows = _serialize(serializer, query.all())
    return csv_response(f'{key}.csv', _columns(serializer, rows), rows)


def _serialize(serializer, items):
    """Serialise a page of rows with a marshmallow schema or a per-row callable."""
    if hasattr(serializer, 'dump'):
        return serializer.dump(items)
    return [serializer(item) for item in items]


def _columns(serializer, rows):
    """The export's columns: the schema's own fields, or the first row's keys.

    A schema describes the resource, so its fields are the columns. A callable
    serializer describes nothing, so the row it produced does — and every row of
    one list is built by the same function, so the first row's keys are the
    columns of all of them.
    """
    if hasattr(serializer, 'fields'):
        names = schema_columns(serializer)
    elif rows:
        names = list(rows[0])
    else:
        names = []
    return [(name, name) for name in names]
