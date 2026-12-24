"""CSV export: the answer a list or a report already gives, as a file (M-22).

Every list endpoint and every report answers JSON, and the only way to get those
figures into a spreadsheet was to copy them out of the screen or to query SQLite
by hand. `?format=csv` on the same URL with the same filters turns the same
answer into a file, so the filter a person has already applied is the filter the
file has, and there is no second implementation of "what the list contains".

Three decisions are worth stating because they look like details:

* **The whole filtered set, not the page.** Somebody exporting a list to
  reconcile it wants the list, not the ten rows on screen, so the export ignores
  `page`/`per_page`. What it does not ignore is the ceiling: `MAX_EXPORT_ROWS`
  refuses rather than truncating, because a file that silently stops at row
  50,000 is a file somebody reconciles against and gets a wrong answer from.
* **Money leaves as the string the API already produces.** `csv_response`
  spells a `Decimal` with `str()`, which is what the JSON provider does, so an
  amount is never turned into a float on the way into the file and never loses a
  cent to a binary fraction.
* **The columns come from the schema.** A hand-written column list per endpoint
  would be a second description of the resource that goes stale the first time a
  field is added; `schema_columns` reads the schema the endpoint dumps with.
"""

import csv
import io
from collections.abc import Mapping
from datetime import date
from decimal import Decimal

from flask import Response, request
from marshmallow import fields as marshmallow_fields

#: The most rows one export will write. A file is opened by a person or a
#: spreadsheet, and neither is a way to read a database; past this the answer is
#: "narrow the filter", not a bigger file.
MAX_EXPORT_ROWS = 50_000

#: The content type a CSV answer carries. The charset is explicit because a
#: customer name with an accent in it is the normal case, not the exception.
CSV_CONTENT_TYPE = 'text/csv; charset=utf-8'


def export_requested():
    """True when the caller asked for the file rather than the JSON.

    `?format=csv` is the only spelling that means yes: `?format=json`, an empty
    value and no parameter at all all leave the endpoint answering exactly as it
    did before.
    """
    return (request.args.get('format') or '').strip().lower() == 'csv'


def enforce_row_cap(row_count):
    """Refuse an export of `row_count` rows that is larger than the ceiling.

    Raises `ValueError` carrying the sentence the caller reads. Truncating is the
    one thing this must never do: a file that quietly stops short looks complete,
    and a reconciliation done against it is wrong in a way nobody notices.
    """
    if row_count > MAX_EXPORT_ROWS:
        raise ValueError(
            f"That export would write {row_count:,} rows, and the limit for one "
            f"file is {MAX_EXPORT_ROWS:,}. Narrow the filters — a date range, a "
            "status or a counterparty — and export again."
        )


def csv_response(filename, columns, rows):
    """`rows` as a CSV attachment with one column per `(header, accessor)`.

    An accessor is either a callable taking the row or a key into it, so a caller
    can export the rows a schema dumped (keys) or the rows it built itself
    (callables) without reshaping either.
    """
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow([header for header, _ in columns])
    for row in rows:
        writer.writerow([_cell(_read(row, accessor)) for _, accessor in columns])

    return Response(
        buffer.getvalue(),
        content_type=CSV_CONTENT_TYPE,
        headers={'Content-Disposition': f'attachment; filename="{filename}"'},
    )


def schema_columns(schema, exclude=()):
    """The flat field names `schema` dumps, in the order it declares them.

    Nested and list fields are left out: a CSV has one row per record and one
    value per cell, and a nested object or an array of lines has nowhere to go in
    one. Load-only fields are left out too — they are input, not part of the
    resource — and so is anything the caller excludes by name.

    This is what makes a list export follow the resource instead of a list
    somebody typed once: a field added to the schema appears in the file.
    """
    # Field types that do not fit in a cell.
    nested = (
        marshmallow_fields.Nested,
        marshmallow_fields.List,
        marshmallow_fields.Dict,
        marshmallow_fields.Tuple,
        marshmallow_fields.Raw,
    )
    excluded = set(exclude)
    return [
        name
        for name, field in schema.fields.items()
        if name not in excluded
        and not isinstance(field, nested)
        and not getattr(field, 'load_only', False)
    ]


def _read(row, accessor):
    """One value out of `row`, by callable, by key or by attribute."""
    if callable(accessor):
        return accessor(row)
    if isinstance(row, Mapping):
        return row.get(accessor)
    return getattr(row, accessor, None)


def _cell(value):
    """One value as CSV text, spelled the way the API spells it in JSON.

    The point of the type-by-type handling is the money: a `Decimal` becomes
    exactly the string the JSON answer carries, never a float that a spreadsheet
    would show as 99.99999999999999.
    """
    if value is None:
        return ''
    if isinstance(value, bool):
        return 'true' if value else 'false'
    if isinstance(value, Decimal):
        return str(value)
    # `datetime` is a `date`, so this covers both and ISO 8601 is what JSON has.
    if isinstance(value, date):
        return value.isoformat()
    return str(value)
