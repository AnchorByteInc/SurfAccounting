"""Applying a snapshot to a database.

The importer writes rows through SQLAlchemy Core rather than through the models,
and that is the central decision of this module. Every `before_flush` listener in
the application — the invoice and bill total recalculation, the ledger sync, the
journal balance check, the closed-period lock — exists to police *data entry*.
A snapshot is not data entry: it is a copy of a database that already passed
those checks. Running it back through them would recompute totals from lines,
re-post ledger entries with new ids, and refuse a historic posting that falls in
a period which is closed today. So the rows go in as they are, and the file is
validated instead:

* the format and its checksum (`bundle.parse_bundle`);
* that every column the snapshot carries exists here, and that every required
  column the snapshot omits is filled by a default (`plan_import`);
* that the database's own constraints accept the rows — they are enforced, since
  SQLite has foreign keys switched on and PostgreSQL never had them off;
* that the result is what the snapshot said it would be (`_verify`), which counts
  the rows again, asks the database for foreign-key violations and checks that
  the trial balance still nets to zero.

Two modes: `replace` empties each table the snapshot covers and writes the
snapshot's rows, so the target ends up equal to the source; `merge` updates the
rows whose primary key already exists and inserts the rest, leaving local-only
rows alone. Both preserve primary keys, so the foreign keys inside the snapshot
keep pointing at the same rows.
"""

import time
from decimal import Decimal

from sqlalchemy import Integer, and_, func, literal, select, text
from sqlalchemy.exc import IntegrityError

from .. import models  # noqa: F401  (imported for the side effect of registering every table)
from ..extensions import db
from ..utils.money import to_decimal
from .bundle import SYSTEM_TABLES, BundleError, decode_value
from .database import alembic_revision

#: How the target is written. `replace` makes it equal to the snapshot; `merge`
#: brings the snapshot's rows in and keeps everything else.
MODES = ('replace', 'merge')

#: Rows per INSERT statement. A single executemany of a few thousand rows is
#: fine, but the payload is one statement and a very large table would otherwise
#: build one enormous parameter list.
INSERT_CHUNK = 500

#: Journal amounts are stored with four decimals, so an imbalance is reported —
#: and float noise from summing them is ignored — at that precision.
AMOUNT_QUANTUM = Decimal('0.0001')


def plan_import(bundle, mode='replace'):
    """What applying `bundle` would do, without writing anything.

    This is what the preview shows and what the CLI prints before asking for
    confirmation: the per-table plan, plus every reason the snapshot cannot be
    applied. Schema drift is collected here rather than discovered half way
    through the write, so an unusable file is refused before the first delete.
    """
    if mode not in MODES:
        raise BundleError(f"Unknown import mode '{mode}'. Expected one of: {', '.join(MODES)}.")

    errors = []
    warnings = []

    known = {table.name for table in db.metadata.sorted_tables}
    unknown = sorted(set(bundle['tables']) - known)
    if unknown:
        errors.append(
            f"The snapshot contains table(s) this database does not have: "
            f"{', '.join(unknown)}. It was taken by a newer version of the application."
        )

    tables = [
        table for table in db.metadata.sorted_tables
        if table.name in bundle['tables'] and table.name not in SYSTEM_TABLES
    ]
    for table in tables:
        errors.extend(_column_problems(table, bundle['tables'][table.name]['columns']))

    source_revision = (bundle.get('source') or {}).get('alembic_revision')
    dependents = _external_dependents(tables)
    with db.engine.connect() as connection:
        target_revision = alembic_revision(connection)
        current = {
            table.name: connection.execute(
                select(func.count()).select_from(table)
            ).scalar_one()
            for table in tables
        }
        if dependents:
            populated = {
                name: connection.execute(
                    select(func.count()).select_from(db.metadata.tables[name])
                ).scalar_one()
                for name in dependents
            }
        else:
            populated = {}

    for name, count in populated.items():
        if count and mode == 'replace':
            warnings.append(
                f"Table '{name}' is not in the snapshot but holds {count} row(s) pointing at "
                f"tables it replaces ({', '.join(dependents[name])}). Importing with 'replace' "
                "will be refused by the database unless those rows go too: export every table, "
                "or use 'merge'."
            )

    if source_revision and target_revision and source_revision != target_revision:
        warnings.append(
            f"The snapshot was taken at revision {source_revision} but this database is at "
            f"{target_revision}. The columns line up, but review anything the newer "
            "migrations add."
        )
    elif source_revision and not target_revision:
        warnings.append(
            f"The snapshot was taken at revision {source_revision}, but this database has "
            "never been stamped by a migration. Run 'flask db upgrade' first if it is not "
            "supposed to be a scratch database."
        )

    changes = []
    for table in tables:
        rows = len(bundle['tables'][table.name]['rows'])
        existing = current.get(table.name, 0)
        if existing and mode == 'replace':
            action = 'replace'
        elif existing:
            action = 'merge'
        else:
            action = 'insert'
        changes.append({
            'table': table.name,
            'bundle_rows': rows,
            'current_rows': existing,
            'action': action,
        })

    untouched = sorted(known - {table.name for table in tables} - set(SYSTEM_TABLES))

    return {
        'mode': mode,
        'importable': not errors,
        'errors': errors,
        'warnings': warnings,
        'order': [table.name for table in tables],
        'changes': changes,
        'untouched_tables': untouched,
        # Rows that live outside the snapshot but point into it, so a refusal
        # caused by one of them can name it.
        'external_dependents': {name: count for name, count in populated.items() if count},
    }


def _external_dependents(tables):
    """Tables outside the snapshot that point at tables inside it.

    A snapshot can be partial (`--exclude api_keys`), and a local table that the
    file does not cover can still hold rows whose foreign keys land in a table the
    import is about to empty. Naming them up front turns "FOREIGN KEY constraint
    failed" into a sentence that says what to do about it.
    """
    inside = {table.name for table in tables}
    dependents = {}
    for table in db.metadata.sorted_tables:
        if table.name in inside or table.name in SYSTEM_TABLES:
            continue
        targets = sorted({
            fk.column.table.name for fk in table.foreign_keys if fk.column.table.name in inside
        })
        if targets:
            dependents[table.name] = targets
    return dependents


def apply_import(bundle, mode='replace', dry_run=False):
    """Write `bundle` into this database and report what happened.

    Everything runs in one transaction, so a file that fails half way leaves the
    database exactly as it was. `dry_run` performs the same writes and then rolls
    them back: that is the only way to know the constraints accept the rows
    without having to reason about which of them would fire.
    """
    started = time.monotonic()
    plan = plan_import(bundle, mode)
    if not plan['importable']:
        raise BundleError(' '.join(plan['errors']))

    tables = [db.metadata.tables[name] for name in plan['order']]
    warnings = list(plan['warnings'])

    # The import owns its own connection and transaction. Releasing the ORM's
    # session first means no half-open transaction of its own is sitting on the
    # same connection, and every object it had loaded is dropped afterwards
    # rather than lingering with pre-import values.
    db.session.remove()

    results = []
    engine = db.engine
    with engine.connect() as connection:
        transaction = connection.begin()
        try:
            cleared = _clear(connection, tables) if mode == 'replace' else {}
            for table in tables:
                results.append(
                    _write_table(
                        connection, table, bundle['tables'][table.name], mode,
                        cleared.get(table.name, 0),
                    )
                )
            _reset_sequences(connection, tables)
            verification = _verify(connection, bundle, tables, mode)

            if dry_run:
                transaction.rollback()
            else:
                transaction.commit()
        except IntegrityError as exc:
            transaction.rollback()
            outside = ', '.join(sorted(plan['external_dependents']))
            if outside:
                hint = (
                    f" The rows that block it are in {outside}, which the snapshot does not "
                    "include: export every table, or import with mode 'merge'."
                )
            else:
                hint = (
                    " A row in the snapshot points at a row that is not in it: the file was "
                    "probably exported with --exclude."
                )
            raise BundleError(
                f"The database refused the snapshot: {getattr(exc, 'orig', exc)}.{hint}"
            ) from exc
        except Exception:
            transaction.rollback()
            raise

    db.session.remove()

    if not verification['counts_match']:
        warnings.append(
            "The row counts after the import do not match the snapshot; the tables listed "
            "in 'mismatched_tables' did not take every row."
        )
    if verification['foreign_key_violations']:
        warnings.append(
            f"{verification['foreign_key_violations']} foreign key violation(s) remain after "
            "the import."
        )
    if not verification['journal_balanced']:
        warnings.append(
            "The trial balance does not net to zero after the import "
            f"(difference {verification['journal_difference']})."
        )

    return {
        'mode': mode,
        'applied': not dry_run,
        'duration_ms': int((time.monotonic() - started) * 1000),
        'tables': results,
        'verification': verification,
        'warnings': warnings,
    }


def _column_problems(table, bundle_columns):
    """Why this table's rows cannot be written as they stand, if they cannot.

    A column the snapshot carries but the model does not have means the file was
    written by a newer schema and its rows describe more than this database
    knows. A required column the snapshot does not carry means every row would be
    written without it — unless a default fills it, in which case omitting it is
    exactly right and the default applies.
    """
    present = set(bundle_columns)
    target = {column.key: column for column in table.columns}

    problems = []
    newer = sorted(present - set(target))
    if newer:
        problems.append(
            f"Table '{table.name}' in the snapshot has column(s) this database does not "
            f"have: {', '.join(newer)}. The snapshot was taken by a newer version of the "
            "application: upgrade this one, or export from a database on the same version."
        )

    missing = sorted(
        key for key, column in target.items()
        if key not in present
        and not column.nullable
        and column.default is None
        and column.server_default is None
    )
    if missing:
        problems.append(
            f"Table '{table.name}' requires column(s) the snapshot does not carry: "
            f"{', '.join(missing)}. The snapshot predates them and nothing fills them in."
        )
    return problems


def _target_columns(table, bundle_columns):
    """The columns of `table` the snapshot supplies, in table order."""
    present = set(bundle_columns)
    return [column for column in table.columns if column.key in present]


def _decode_rows(table, bundle_table):
    """Decode a snapshot table's rows into values `table` can store."""
    columns = _target_columns(table, bundle_table['columns'])
    return [
        {column.key: decode_value(column, row.get(column.key)) for column in columns}
        for row in bundle_table['rows']
    ]


def _clear(connection, tables):
    """Empty every table in `tables`, children first, and count what went."""
    cleared = {}
    for table in reversed(tables):
        cleared[table.name] = connection.execute(
            select(func.count()).select_from(table)
        ).scalar_one()
        if not cleared[table.name]:
            continue

        if _self_references(table):
            # One DELETE per row, deepest child first: a bulk DELETE empties a
            # self-referencing table in row order, and a parent removed before
            # its child is exactly what the foreign key forbids.
            _delete_rows_individually(connection, table)
        else:
            connection.execute(table.delete())
    return cleared


def _self_references(table):
    """`(local column, remote column)` for the foreign keys that point at `table`."""
    return [
        (fk.parent, fk.column) for fk in table.foreign_keys if fk.column.table is table
    ]


def _row_key(table, row):
    """The primary key of `row`, as a hashable tuple."""
    return tuple(row.get(column.key) for column in table.primary_key.columns)


def order_rows(table, rows):
    """Order `rows` so that every row comes after the rows it points at.

    Only *within* a table is order significant here: the tables themselves are
    written parent-first. What remains is a table whose own foreign key points
    back at it — `accounts.parent_id` — where a child row must not be inserted
    before its parent, and a parent must not be deleted before its child.
    """
    rows = list(rows)
    references = _self_references(table)
    if not references:
        return rows

    by_key = {}
    for row in rows:
        by_key.setdefault(_row_key(table, row), row)

    # For each self-referencing column, the row it names, indexed by the value
    # the referring row carries.
    edges = [
        (local.key, {
            row.get(remote.key): _row_key(table, row)
            for row in rows
            if row.get(remote.key) is not None
        })
        for local, remote in references
    ]

    ordered = []
    placed = set()
    visiting = set()
    for start in by_key:
        if start in placed:
            continue
        # Iterative depth-first: an account hierarchy is shallow in practice, but
        # a deep one must not be able to exhaust the interpreter's stack here.
        stack = [(start, False)]
        while stack:
            key, expanded = stack.pop()
            if key in placed:
                continue
            if expanded:
                visiting.discard(key)
                placed.add(key)
                ordered.append(by_key[key])
                continue
            if key in visiting:
                # A cycle. No order satisfies it, so it is left to the foreign
                # key to refuse the rows rather than being silently reordered.
                continue
            visiting.add(key)
            stack.append((key, True))
            row = by_key[key]
            for local_key, index in edges:
                parent = index.get(row.get(local_key))
                if parent is not None and parent not in placed and parent not in visiting:
                    stack.append((parent, False))

    return ordered


def _delete_rows_individually(connection, table):
    """Delete the rows of a self-referencing table, children before parents."""
    columns = {column.key: column for column in table.primary_key.columns}
    for local, remote in _self_references(table):
        columns.setdefault(local.key, local)
        columns.setdefault(remote.key, remote)

    rows = [
        dict(row._mapping)
        for row in connection.execute(select(*columns.values()))
    ]
    for row in reversed(order_rows(table, rows)):
        connection.execute(
            table.delete().where(
                *[column == row[column.key] for column in table.primary_key.columns]
            )
        )


def _write_table(connection, table, bundle_table, mode, cleared):
    """Write one table's rows, in dependency order, and report the counts."""
    rows = order_rows(table, _decode_rows(table, bundle_table))

    if mode == 'merge':
        inserted, updated, skipped = _merge_rows(connection, table, rows)
    else:
        inserted, updated, skipped = _insert_rows(connection, table, rows)

    return {
        'table': table.name,
        'deleted': cleared,
        'inserted': inserted,
        'updated': updated,
        'skipped': skipped,
        'rows': len(rows),
    }


def _insert_rows(connection, table, rows):
    """Insert every row, keeping the snapshot's primary keys."""
    for start in range(0, len(rows), INSERT_CHUNK):
        connection.execute(table.insert(), rows[start:start + INSERT_CHUNK])
    return len(rows), 0, 0


def _merge_rows(connection, table, rows):
    """Update the rows whose key already exists and insert the rest.

    `skipped` counts the join-table rows that were already there: those tables
    have nothing but their primary key, so an existing row is already the row the
    snapshot carries and there is nothing to update.
    """
    primary_key = list(table.primary_key.columns)
    key_names = {column.key for column in primary_key}
    inserted = updated = skipped = 0

    for row in rows:
        condition = and_(*[column == row[column.key] for column in primary_key])
        values = {key: value for key, value in row.items() if key not in key_names}

        if not values:
            exists = connection.execute(
                select(literal(1)).select_from(table).where(condition)
            ).first()
            if exists:
                skipped += 1
            else:
                connection.execute(table.insert().values(**row))
                inserted += 1
            continue

        changed = connection.execute(table.update().where(condition).values(**values))
        if changed.rowcount:
            updated += 1
        else:
            connection.execute(table.insert().values(**row))
            inserted += 1

    return inserted, updated, skipped


def _single_integer_primary_key(table):
    """The `id`-style column a sequence belongs to, if the table has one."""
    columns = list(table.primary_key.columns)
    if len(columns) != 1:
        return None
    column = columns[0]
    if not isinstance(column.type, Integer):
        return None
    return column


def _reset_sequences(connection, tables):
    """Move each table's counter past the rows that were just written.

    A snapshot keeps the source's primary keys, and on PostgreSQL the sequence
    behind an `id` column does not move with them: without this, the first
    invoice created after an import collides with an imported one. SQLite derives
    the next rowid from the table itself, so only an explicit `AUTOINCREMENT`
    counter — which lives in `sqlite_sequence` — needs the same treatment.
    """
    dialect = connection.dialect.name
    for table in tables:
        column = _single_integer_primary_key(table)
        if column is None:
            continue

        if dialect == 'postgresql':
            _reset_postgres_sequence(connection, table, column)
        elif dialect == 'sqlite':
            _reset_sqlite_sequence(connection, table, column)


def _reset_postgres_sequence(connection, table, column):
    """Point the sequence behind `column` at the highest imported value."""
    sequence = connection.execute(
        text('SELECT pg_get_serial_sequence(:table, :column)'),
        {'table': table.name, 'column': column.name},
    ).scalar()
    if not sequence:
        # An `id` column that is not backed by a sequence (an identity column
        # managed by the database itself, or a table without one) needs nothing.
        return

    quoted = connection.dialect.identifier_preparer.quote
    connection.execute(
        text(
            f"SELECT setval(:sequence, COALESCE((SELECT MAX({quoted(column.name)}) "
            f"FROM {quoted(table.name)}), 0) + 1, false)"
        ),
        {'sequence': sequence},
    )


def _reset_sqlite_sequence(connection, table, column):
    """Advance an `AUTOINCREMENT` counter, when the table has one."""
    has_sequence = connection.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'sqlite_sequence'"
    ).first()
    if not has_sequence:
        return

    current = connection.execute(
        text('SELECT seq FROM sqlite_sequence WHERE name = :name'), {'name': table.name}
    ).scalar()
    if current is None:
        return

    highest = connection.execute(
        select(func.max(table.c[column.key]))
    ).scalar()
    connection.execute(
        text('UPDATE sqlite_sequence SET seq = :seq WHERE name = :name'),
        {'seq': highest or 0, 'name': table.name},
    )


def _verify(connection, bundle, tables, mode):
    """Check that the database now holds what the snapshot said it would.

    `replace` has to reproduce the snapshot exactly. `merge` deliberately keeps
    rows the snapshot does not mention, so there the test is that every row the
    snapshot carries is there — a table with fewer rows than the file says is
    still a failed import, a table with more is the mode working as designed.
    """
    mismatched = {}
    for table in tables:
        actual = connection.execute(select(func.count()).select_from(table)).scalar_one()
        expected = bundle['counts'].get(table.name, 0)
        matches = actual >= expected if mode == 'merge' else actual == expected
        if not matches:
            mismatched[table.name] = {'expected': expected, 'actual': actual}

    violations = 0
    if connection.dialect.name == 'sqlite':
        violations = len(connection.exec_driver_sql('PRAGMA foreign_key_check').fetchall())

    balanced, difference = _journal_balance(connection)

    return {
        'counts_match': not mismatched,
        'mismatched_tables': mismatched,
        'foreign_key_violations': violations,
        'journal_balanced': balanced,
        'journal_difference': f'{difference:.4f}',
    }


def _journal_balance(connection):
    """Whether the ledger the import left behind still balances.

    The check is worth repeating after an import even though every entry was
    balanced where it came from: a partially applied file, or a snapshot taken
    while someone was editing, is exactly the case where it is not.
    """
    table = db.metadata.tables.get('journal_entry_lines')
    if table is None:
        return True, Decimal('0.0000')

    debits = connection.execute(select(func.sum(table.c.debit))).scalar()
    credits = connection.execute(select(func.sum(table.c.credit))).scalar()
    difference = to_decimal(debits or 0, AMOUNT_QUANTUM) - to_decimal(credits or 0, AMOUNT_QUANTUM)
    return difference == 0, difference
