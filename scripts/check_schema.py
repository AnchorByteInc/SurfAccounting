#!/usr/bin/env python3
"""Check that a database is at the revision the code expects *and* has its schema.

`flask db current` == `flask db heads` is the check the README suggests, and it is
not enough. The stamp is a row in `alembic_version`; the columns live elsewhere,
and a database can be stamped at head while missing a column that revision adds —
`db.create_all()` never alters an existing table, and
`scripts/migrate_sqlite_to_pg.py` copies the stamp across wholesale. Alembic will
not repair that on the next `upgrade`, because it believes the revision is already
applied, so the failure surfaces later and somewhere else: a dashboard query that
selects `bills.notes` and gets `UndefinedColumn`.

This script reports the three things separately, because they fail separately:

    python3 scripts/check_schema.py

    Database:     postgresql://postgres:***@localhost:5432/surf
    Stamped at:   8100024c825b
    Code expects: 8100024c825b
    Schema:       matches the models.

Exit status is 0 when the database is at head and its schema satisfies the models,
1 when either is wrong, and 2 when the database could not be inspected at all —
so a cron entry or a deployment gate can rely on it. `--database-url` mirrors
`scripts/transfer.py` and `scripts/run_recurring.py`.
"""

import argparse
import os
import sys

from sqlalchemy import inspect, text

# Ensure project root is in sys.path so the script runs as `python3 scripts/...`
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from alembic.config import Config as AlembicConfig  # noqa: E402
from alembic.script import ScriptDirectory  # noqa: E402

from backend.app import create_app  # noqa: E402
from backend.config import Config  # noqa: E402
from backend.extensions import db  # noqa: E402
from backend.utils.schema_drift import find_drift  # noqa: E402


def main(argv=None):
    args = _parser().parse_args(argv)

    app = create_app(_config(args.database_url))
    try:
        with app.app_context():
            url = db.engine.url.render_as_string(hide_password=True)
            stamped = _stamped_at(db.engine)
            expected = _head_revision()
            problems = find_drift(db.engine, db.metadata)
    except Exception as error:
        print(f"Could not inspect the database: {error}", file=sys.stderr)
        return 2

    print(f"Database:     {url}")
    print(f"Stamped at:   {stamped or '(unstamped)'}")
    print(f"Code expects: {expected}")

    if not problems and stamped == expected:
        print("Schema:       matches the models.")
        return 0

    if problems:
        print("Schema:       does NOT match the models.")
        for problem in problems:
            print(f"  - {problem}")
        if stamped == expected:
            print(
                "\nThe stamp is at head, so `flask db upgrade` will do nothing: alembic "
                "believes this revision is already applied. The schema has to be brought "
                "up to the revision the stamp claims — add what is missing above, or "
                "rebuild the database from the migrations."
            )
        else:
            print("\nRun `flask db upgrade` to apply the revisions the database is behind on.")
        return 1

    print("Schema:       matches the models, but the stamp is not at head.")
    print("\nRun `flask db upgrade` to apply the remaining revisions.")
    return 1


def _parser():
    parser = argparse.ArgumentParser(
        description="Check that a database is at the revision the code expects, with its schema.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        '--database-url', metavar='URL',
        help='Database to check instead of the configured one, e.g. sqlite:///dev.sqlite.',
    )
    return parser


def _config(database_url):
    """The app configuration, optionally pointed at another database."""
    if not database_url:
        return Config

    class OverrideConfig(Config):
        SQLALCHEMY_DATABASE_URI = database_url

    return OverrideConfig


def _stamped_at(engine):
    """The revision the database records, or `None` if it has never been migrated."""
    if not inspect(engine).has_table('alembic_version'):
        return None
    with engine.connect() as connection:
        row = connection.execute(text('SELECT version_num FROM alembic_version LIMIT 1')).first()
    return row[0] if row else None


def _head_revision():
    """The revision the code expects: the single head of the migration history."""
    config = AlembicConfig()
    config.set_main_option('script_location', 'migrations')
    return ScriptDirectory.from_config(config).get_current_head()


if __name__ == '__main__':
    sys.exit(main())
