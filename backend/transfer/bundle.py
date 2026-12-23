"""The file format of a data-transfer snapshot.

A snapshot is one JSON document holding every row of every application table
plus enough metadata to refuse a file that is not what it claims to be. It is
what `scripts/transfer.py` writes on a production machine and what the same
script — or the Data Transfer screen — applies to a development one.

Three decisions shape the format:

* **Values are encoded from Python types, decoded from the target column's
  type.** A `Decimal` is written as a string, a `date` as ISO-8601 and a blob as
  base64, so the payload is ordinary JSON. On the way back in, the *column* says
  what the string means. Nothing in the payload has to be trusted to describe
  itself, and a column whose type changed between versions fails loudly instead
  of being silently mistyped.
* **A checksum covers the rows.** A snapshot that was truncated by a full disk
  or mangled by an editor is refused before a single row is written, rather than
  half-applied.
* **The format is versioned and the tables are named explicitly.** An importer
  that meets a newer `format_version` says so instead of guessing, and a table
  missing from the snapshot is one the import leaves alone rather than one it
  empties.
"""

import base64
import hashlib
import json
from datetime import date, datetime, time
from decimal import Decimal

from sqlalchemy import types

#: Marker in the payload, so a file that is merely JSON cannot be mistaken for a
#: snapshot and applied over the database.
FORMAT_NAME = 'surf-accounting-data-transfer'

#: The shape of the payload. Bump it when a reader of the current version would
#: misinterpret a file written by a newer one.
FORMAT_VERSION = 1

#: Versions this build can read.
SUPPORTED_FORMAT_VERSIONS = (1,)

#: Tables that belong to the migration tooling rather than to the application.
#: They are never exported: the target database keeps its own, because the
#: revision it is stamped at has to describe the schema the *code* expects.
#: `audit_log` is excluded for the same reason in the other direction: it is the
#: evidence of what happened *in this deployment*, and a file that can replace it
#: can replace the trail (S-17).
SYSTEM_TABLES = ('alembic_version', 'audit_log')


class BundleError(ValueError):
    """A snapshot that cannot be trusted, or cannot be applied as asked."""


def encode_value(value):
    """Render a column value as a JSON scalar.

    Chosen by Python type rather than by column type, because this side always
    has the value: `Decimal` and `date` are the two JSON cannot hold, and a blob
    would otherwise make the document unreadable. `bool` is checked before
    `int` — it is a subclass of it — so a flag stays `true`/`false`.
    """
    if value is None or isinstance(value, bool):
        return value
    if isinstance(value, Decimal):
        # `str` keeps the stored scale, so a Numeric(20, 4) round-trips as
        # '10.0000' rather than as the float 10.0.
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (date, time)):
        return value.isoformat()
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode('ascii')
    if isinstance(value, (int, float, str)):
        return value
    return str(value)


def decode_value(column, value):
    """Turn an encoded value back into what `column` can store.

    `Float` is tested before `Numeric` because it is a subclass of it, and
    `DateTime` before `Date` for the same reason. A string that does not parse is
    reported with the column it belongs to: that message ends up in front of a
    person deciding whether to apply the snapshot.
    """
    if value is None:
        return None

    column_type = column.type
    try:
        if isinstance(column_type, types.LargeBinary):
            return base64.b64decode(value)
        if isinstance(column_type, types.DateTime):
            return datetime.fromisoformat(value)
        if isinstance(column_type, types.Date):
            return date.fromisoformat(value)
        if isinstance(column_type, types.Float):
            return float(value)
        if isinstance(column_type, types.Numeric):
            return Decimal(str(value))
        if isinstance(column_type, types.Boolean):
            return bool(value)
        if isinstance(column_type, types.Integer):
            return int(value)
    except (TypeError, ValueError, ArithmeticError) as exc:
        raise BundleError(
            f"Column '{column.table.name}.{column.name}' holds {value!r}, which is not "
            f"a valid {column_type} value: {exc}"
        ) from exc

    return value


def checksum_of(tables):
    """The digest that detects a truncated or edited payload.

    Computed over the canonical JSON of the rows alone, so the surrounding
    metadata can be read without invalidating it.
    """
    payload = json.dumps(tables, sort_keys=True, separators=(',', ':'), ensure_ascii=False)
    return 'sha256:' + hashlib.sha256(payload.encode('utf-8')).hexdigest()


def describe_bundle(bundle):
    """The manifest of a snapshot, for a preview, a CLI listing or a log line."""
    source = bundle.get('source') or {}
    generator = bundle.get('generator') or {}
    return {
        'format_version': bundle['format_version'],
        'generated_at': bundle.get('generated_at'),
        'app_version': generator.get('version'),
        'environment': generator.get('environment'),
        'dialect': source.get('dialect'),
        'database': source.get('database'),
        'alembic_revision': source.get('alembic_revision'),
        'tables': len(bundle['tables']),
        'total_rows': bundle.get('total_rows', 0),
        'excluded_tables': list(bundle.get('excluded_tables') or []),
    }


def parse_bundle(payload):
    """Validate a decoded payload and return it.

    `payload` is the parsed JSON (or its text, or its bytes). Everything the rest
    of the importer relies on is checked here, once, so no later stage has to
    wonder whether it is looking at a snapshot at all.
    """
    if isinstance(payload, (bytes, bytearray)):
        payload = payload.decode('utf-8-sig')
    if isinstance(payload, str):
        try:
            payload = json.loads(payload)
        except json.JSONDecodeError as exc:
            raise BundleError(f"The file is not valid JSON: {exc}") from exc

    if not isinstance(payload, dict):
        raise BundleError("The file does not contain a snapshot object.")

    if payload.get('format') != FORMAT_NAME:
        raise BundleError(
            f"The file is not a Surf Accounting snapshot (expected format '{FORMAT_NAME}')."
        )

    version = payload.get('format_version')
    if version not in SUPPORTED_FORMAT_VERSIONS:
        raise BundleError(
            f"The snapshot is format version {version!r}, which this version of the "
            f"application cannot read (it understands {SUPPORTED_FORMAT_VERSIONS}). "
            "Upgrade the application that is importing it."
        )

    tables = payload.get('tables')
    if not isinstance(tables, dict) or not tables:
        raise BundleError("The snapshot contains no tables.")

    for name, table in tables.items():
        if not isinstance(table, dict):
            raise BundleError(f"Table '{name}' is not an object.")
        columns = table.get('columns')
        rows = table.get('rows')
        if not isinstance(columns, list) or not all(isinstance(c, str) for c in columns):
            raise BundleError(f"Table '{name}' has no usable column list.")
        if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
            raise BundleError(f"Table '{name}' has no usable row list.")
        for row in rows:
            unknown = set(row) - set(columns)
            if unknown:
                raise BundleError(
                    f"Table '{name}' has a row with columns that are not in its column "
                    f"list: {', '.join(sorted(unknown))}."
                )

    expected = payload.get('checksum')
    if not expected:
        raise BundleError("The snapshot carries no checksum, so it cannot be verified.")
    actual = checksum_of(tables)
    if actual != expected:
        raise BundleError(
            "The snapshot failed its checksum: the file was truncated or edited after "
            "it was written. Export it again rather than applying a partial file."
        )

    counts = payload.get('counts')
    if not isinstance(counts, dict):
        payload['counts'] = {name: len(table['rows']) for name, table in tables.items()}
    else:
        mismatched = [
            name for name, table in tables.items() if counts.get(name) != len(table['rows'])
        ]
        if mismatched:
            raise BundleError(
                "The snapshot's row counts disagree with its contents: "
                f"{', '.join(sorted(mismatched))}. The file is damaged."
            )

    if not isinstance(payload.get('total_rows'), int):
        payload['total_rows'] = sum(len(table['rows']) for table in tables.values())

    payload.setdefault('excluded_tables', [])
    return payload
