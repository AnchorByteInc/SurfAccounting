"""Reading every table of a database into a snapshot.

The exporter is deliberately dumb: it selects every row of every application
table and encodes it. It does not recalculate a total, skip a draft or rebuild a
ledger entry, because a snapshot's job is to reproduce the database it was taken
from. Anything the exporter "fixed" here would be a difference between
production and the development copy that nobody could account for.

Tables are emitted in foreign-key dependency order (`metadata.sorted_tables`), so
applying the file parent-first satisfies the constraints as it goes.
"""

import gzip
import json
from datetime import UTC, datetime

from sqlalchemy import select

from .. import models  # noqa: F401  (imported for the side effect of registering every table)
from ..extensions import db
from .bundle import (
    FORMAT_NAME,
    FORMAT_VERSION,
    SYSTEM_TABLES,
    BundleError,
    checksum_of,
    describe_bundle,
    encode_value,
    parse_bundle,
)
from .database import alembic_revision, app_version, describe_database

#: What a snapshot is called when the caller does not say otherwise.
FILENAME_PREFIX = 'surf-accounting-export'


def application_tables(exclude=()):
    """Every application table, parents before children.

    `exclude` is validated rather than ignored: a typo in `--exclude` would
    otherwise produce a snapshot that silently leaves a table out.
    """
    excluded = {name.strip() for name in exclude if name and name.strip()}
    known = {table.name for table in db.metadata.sorted_tables}
    unknown = excluded - known
    if unknown:
        raise BundleError(
            f"Unknown table(s) in the exclusion list: {', '.join(sorted(unknown))}. "
            f"Available tables: {', '.join(sorted(known))}."
        )

    return [
        table for table in db.metadata.sorted_tables
        if table.name not in SYSTEM_TABLES and table.name not in excluded
    ]


def export_bundle(exclude=(), environment=None):
    """Read every application table into a snapshot dict.

    Runs on a single connection so the rows all come from the same point in time
    as far as SQLite is concerned, and so a table cannot be exported twice with a
    different set of rows in between.
    """
    tables = application_tables(exclude)
    excluded = sorted({table.name for table in db.metadata.sorted_tables} - {
        table.name for table in tables
    } - set(SYSTEM_TABLES))

    engine = db.engine
    counts = {}
    payload = {}

    with engine.connect() as connection:
        revision = alembic_revision(connection)
        for table in tables:
            columns = [column.key for column in table.columns]
            rows = [
                {column.key: encode_value(row._mapping[column.key]) for column in table.columns}
                for row in connection.execute(select(table))
            ]
            payload[table.name] = {'columns': columns, 'rows': rows}
            counts[table.name] = len(rows)

    bundle = {
        'format': FORMAT_NAME,
        'format_version': FORMAT_VERSION,
        'generated_at': datetime.now(UTC).isoformat(timespec='seconds'),
        'generator': {
            'name': 'surf-accounting',
            'version': app_version(),
            'environment': environment,
        },
        'source': {**describe_database(engine), 'alembic_revision': revision},
        'counts': counts,
        'total_rows': sum(counts.values()),
        'excluded_tables': excluded,
        'tables': payload,
    }
    bundle['checksum'] = checksum_of(payload)
    return bundle


def dump_snapshot(bundle, stream, compress=False):
    """Write `bundle` to a binary stream as UTF-8 JSON, optionally gzipped."""
    text = json.dumps(bundle, indent=2, ensure_ascii=False) + '\n'
    data = text.encode('utf-8')
    if compress:
        # mtime=0 keeps two exports of the same rows byte-identical, which makes
        # a snapshot reproducible and diffable.
        data = gzip.compress(data, mtime=0)
    stream.write(data)


def save_snapshot(bundle, path, compress=None):
    """Write `bundle` to `path`, gzipping when the name says so or when asked."""
    if compress is None:
        compress = str(path).endswith('.gz')
    with open(path, 'wb') as handle:
        dump_snapshot(bundle, handle, compress=compress)
    return path


def load_snapshot(stream):
    """Read and validate a snapshot from a binary stream.

    Compression is detected from the bytes rather than the file name, because the
    upload from the Data Transfer screen arrives as a stream with whatever name
    the user's file manager gave it.
    """
    data = stream.read() if hasattr(stream, 'read') else stream
    if isinstance(data, str):
        data = data.encode('utf-8')
    if data[:2] == b'\x1f\x8b':
        try:
            data = gzip.decompress(data)
        except OSError as exc:
            raise BundleError(f"The compressed snapshot could not be read: {exc}") from exc
    return parse_bundle(data)


def snapshot_filename(bundle, compress=False, prefix=FILENAME_PREFIX):
    """A file name that says what the file is and when it was taken."""
    try:
        moment = datetime.fromisoformat(bundle.get('generated_at'))
    except (TypeError, ValueError):
        moment = datetime.now(UTC)
    if moment.tzinfo is not None:
        moment = moment.astimezone(UTC)

    suffix = '.json.gz' if compress else '.json'
    return f"{prefix}-{moment.strftime('%Y%m%dT%H%M%SZ')}{suffix}"


def snapshot_summary(bundle):
    """The manifest plus the per-table counts, for `inspect` and the preview."""
    summary = describe_bundle(bundle)
    summary['counts'] = dict(bundle['counts'])
    return summary
