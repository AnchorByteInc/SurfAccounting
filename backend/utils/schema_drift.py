"""Compare what the models declare against what the database actually has.

`flask db current` and `flask db heads` agreeing is not proof that the schema
matches the code. The stamp is a row in `alembic_version`; the columns are
elsewhere, and the two can disagree:

* `db.create_all()` creates the tables that are *missing* and never alters one
  that already exists, so a table carried over from an older schema keeps its
  old columns while the rest of the database is current.
* `scripts/migrate_sqlite_to_pg.py` copies the SQLite `alembic_version` row into
  PostgreSQL wholesale, so the target inherits a stamp it never earned.

The result is a database stamped at head whose `bills` table has no `notes`,
which fails only when something finally selects the column — the dashboard, for
instance, in the middle of the bills summary. That is why this check exists and
why the migration script calls it: the error belongs at the point the schema is
produced, not weeks later in a request.
"""

from sqlalchemy import inspect


class SchemaDriftError(RuntimeError):
    """The database is behind the models, and would fail a query that selects them."""

    def __init__(self, problems):
        self.problems = list(problems)
        detail = '\n'.join(f'  - {problem}' for problem in self.problems)
        super().__init__(
            'The database schema does not match the models:\n'
            f'{detail}\n'
            'Run `flask db upgrade` to bring it to the revision the code expects, '
            'and `flask db current` / `flask db heads` to see where it is stamped.'
        )


def find_drift(engine, metadata):
    """Tables and columns the models declare that the database does not have.

    Returns one readable line per problem, in the order a person would fix them;
    an empty list means every query the models build can be satisfied. Columns
    the database has but the models do not are *not* reported: they are dead
    weight, not a failing query, and a migration may legitimately leave one
    behind while a column is being retired.
    """
    inspector = inspect(engine)
    live_tables = set(inspector.get_table_names())
    problems = []

    for name in sorted(metadata.tables):
        table = metadata.tables[name]
        if name not in live_tables:
            problems.append(f'{name}: table is missing')
            continue

        live_columns = {column['name'] for column in inspector.get_columns(name)}
        missing = [column.name for column in table.columns if column.name not in live_columns]
        if missing:
            problems.append(f'{name}: missing column(s) {", ".join(missing)}')

    return problems


def require_current(engine, metadata):
    """Raise `SchemaDriftError` unless the database satisfies the models.

    For callers that are about to rely on the schema — writing rows through it,
    or declaring the database to be at a revision.
    """
    problems = find_drift(engine, metadata)
    if problems:
        raise SchemaDriftError(problems)
