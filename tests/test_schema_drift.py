"""Schema drift: the alembic stamp and the columns are two different things.

`test_migrations.py` proves the migration history builds the schema the models
expect. This proves the check that notices when a *particular database* has not,
which is the failure that reaches a user: stamped at head, missing a column, and
failing only when a query finally selects it.
"""

import pytest
import sqlalchemy as sa

from backend.utils.schema_drift import SchemaDriftError, find_drift, require_current


def _metadata(*, with_notes=True):
    """The shape of `bills`, with or without the column that migration adds."""
    metadata = sa.MetaData()
    columns = [
        sa.Column('id', sa.Integer, primary_key=True),
        sa.Column('bill_number', sa.String(50)),
    ]
    if with_notes:
        columns.append(sa.Column('notes', sa.Text))
    sa.Table('bills', metadata, *columns)
    return metadata


def _engine(*, with_notes=True):
    """A database built from the models, so it has exactly their columns."""
    engine = sa.create_engine('sqlite://')
    _metadata(with_notes=with_notes).create_all(engine)
    return engine


def test_no_drift_when_the_schema_matches_the_models():
    assert find_drift(_engine(), _metadata()) == []


def test_a_column_the_database_lacks_is_reported():
    # The exact failure: the models select `bills.notes`, the table has no such column.
    problems = find_drift(_engine(with_notes=False), _metadata())
    assert problems == ['bills: missing column(s) notes']


def test_a_table_the_database_lacks_is_reported():
    empty = sa.create_engine('sqlite://')
    assert find_drift(empty, _metadata()) == ['bills: table is missing']


def test_a_column_the_models_lack_is_not_drift():
    # Dead weight, not a failing query: a retired column may legitimately remain.
    assert find_drift(_engine(with_notes=True), _metadata(with_notes=False)) == []


def test_every_problem_is_reported_together():
    metadata = _metadata()
    sa.Table('vendors', metadata, sa.Column('id', sa.Integer, primary_key=True))
    engine = _engine(with_notes=False)

    assert find_drift(engine, metadata) == [
        'bills: missing column(s) notes',
        'vendors: table is missing',
    ]


def test_require_current_passes_a_matching_database():
    require_current(_engine(), _metadata())


def test_require_current_raises_with_the_problems_and_the_remedy():
    with pytest.raises(SchemaDriftError) as caught:
        require_current(_engine(with_notes=False), _metadata())

    message = str(caught.value)
    assert 'bills: missing column(s) notes' in message
    assert 'flask db upgrade' in message
    assert caught.value.problems == ['bills: missing column(s) notes']
