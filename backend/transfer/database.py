"""Describing the database the application is attached to.

Both halves of the transfer feature need the same three facts — where the rows
came from, which migration revision the schema is stamped at, and how many rows
each table holds — and neither of them may leak credentials. This module is the
one place that answers them, so an export and an import preview describe the two
databases in the same words and a snapshot taken here can be compared with the
target without translating between two dialects of description.
"""

import os

from sqlalchemy import func, inspect, select, text

from .. import models  # noqa: F401  (imported for the side effect of registering every table)
from ..extensions import db
from .bundle import SYSTEM_TABLES


def app_version():
    """The installed version of this application, for a snapshot's metadata."""
    try:
        from importlib.metadata import version

        return version('surfaccounting')
    except Exception:
        # A version string must never fail an export: the package may be run from
        # a checkout that was never installed.
        return 'unknown'


def describe_database(engine=None):
    """The dialect and the file or host-and-database, without any credentials.

    A snapshot ends up on a laptop, in a ticket and in a chat message, so the
    database URL is described rather than printed: the password in it is not the
    thing anyone needs to read, and the host and database name are enough to tell
    a production export from a development one.
    """
    url = (engine or db.engine).url
    if url.get_backend_name() == 'sqlite':
        database = os.path.basename(url.database) if url.database else ':memory:'
    else:
        database = f"{url.host or 'localhost'}/{url.database or ''}".rstrip('/')
    return {'dialect': url.get_backend_name(), 'database': database}


def alembic_revision(connection):
    """The revision the database is stamped at, or `None` if it never was.

    Recorded on both sides so an import can warn when the two databases are not
    on the same schema history. It is a warning rather than a refusal because the
    column check in the importer is the authoritative test: a revision can match
    while a column still does not.
    """
    if not inspect(connection).has_table('alembic_version'):
        return None
    row = connection.execute(text('SELECT version_num FROM alembic_version LIMIT 1')).first()
    return row[0] if row else None


def table_counts(connection, tables=None):
    """`{table: row count}` for `tables`, or for every application table."""
    if tables is None:
        tables = db.metadata.sorted_tables
    return {
        table.name: connection.execute(
            select(func.count()).select_from(table)
        ).scalar_one()
        for table in tables
        if table.name not in SYSTEM_TABLES
    }


def describe_target():
    """Everything a preview shows about the database an import would write to."""
    engine = db.engine
    with engine.connect() as connection:
        counts = table_counts(connection)
        revision = alembic_revision(connection)
    return {
        **describe_database(engine),
        'alembic_revision': revision,
        'total_rows': sum(counts.values()),
        'counts': counts,
    }
