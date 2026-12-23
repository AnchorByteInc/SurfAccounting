"""Import: applying a snapshot reproduces the database it came from.

Two properties are worth more than the rest and are tested first: the import is
*faitful* (the same rows, the same numbers, the same ledger entries — nothing
recalculated) and it is *all or nothing* (a snapshot that cannot be applied in
full leaves the target exactly as it was).
"""

from datetime import date
from decimal import Decimal

import pytest

from backend.extensions import db
from backend.models import (
    Account,
    AccountingPeriod,
    Customer,
    Invoice,
    JournalEntry,
    JournalEntryLine,
    Settings,
)
from backend.transfer.bundle import BundleError, parse_bundle
from tests.transfer_helpers import (
    export_from,
    import_into,
    make_app,
    plan_for,
    retamper,
    seed_books,
    table_counts,
)


@pytest.fixture
def source():
    app = make_app()
    seed_books(app)
    return app


@pytest.fixture
def target():
    return make_app()


def test_import_reproduces_every_table(source, target):
    bundle = export_from(source)

    result = import_into(target, bundle)

    assert result['applied'] is True
    assert result['verification']['counts_match'] is True
    assert result['verification']['foreign_key_violations'] == 0
    assert result['verification']['journal_balanced'] is True

    assert table_counts(target) == table_counts(source)
    assert bundle['counts'] == {k: v for k, v in table_counts(target).items() if k in bundle['counts']}


def test_import_keeps_the_numbers_the_source_had(source, target):
    bundle = export_from(source)
    import_into(target, bundle)

    with source.app_context():
        original = db.session.get(Invoice, 1)
        original_entry_ids = [entry.id for entry in JournalEntry.query.order_by(JournalEntry.id)]
        original_line_ids = [
            line.id for line in JournalEntryLine.query.order_by(JournalEntryLine.id)
        ]

    with target.app_context():
        imported = db.session.get(Invoice, 1)

        assert imported.invoice_number == original.invoice_number == 'INV-0001'
        assert imported.total == original.total == Decimal('113.0000')
        assert imported.balance == original.balance == Decimal('63.0000')
        assert imported.status == original.status
        # The ledger is copied, not rebuilt: the same entries, the same ids.
        assert [entry.id for entry in JournalEntry.query.order_by(JournalEntry.id)] == (
            original_entry_ids
        )
        assert [line.id for line in JournalEntryLine.query.order_by(JournalEntryLine.id)] == (
            original_line_ids
        )
        assert JournalEntry.query.count() == 2


def test_import_writes_into_a_closed_period(source, target):
    """A snapshot is history, not data entry, so the period lock does not apply.

    Posting this invoice through the API would be refused; restoring the books it
    belongs to must not be, or an old database could never be restored at all.
    """
    with target.app_context():
        db.session.add(AccountingPeriod(
            name='2026', start_date=date(2026, 1, 1), end_date=date(2026, 12, 31),
            is_closed=True,
        ))
        db.session.commit()

    result = import_into(target, export_from(source))

    assert result['verification']['journal_balanced'] is True
    with target.app_context():
        assert JournalEntry.query.count() == 2


def test_replace_empties_what_the_snapshot_covers(source, target):
    with target.app_context():
        db.session.execute(db.text(
            "INSERT INTO customers (id, name, balance, created_at) "
            "VALUES (999, 'Local Only', 0, '2026-01-01 00:00:00')"
        ))
        db.session.commit()

    import_into(target, export_from(source), mode='replace')

    with target.app_context():
        assert db.session.get(Customer, 999) is None
        assert Customer.query.one().name == 'Acme Widgets'


def test_replace_leaves_tables_the_snapshot_does_not_cover_alone(source, target):
    with target.app_context():
        db.session.execute(db.text(
            "INSERT INTO settings (id, business_name, default_currency, created_at) "
            "VALUES (1, 'Local Business', 'USD', '2026-01-01 00:00:00')"
        ))
        db.session.commit()

    bundle = export_from(source, exclude=['settings'])
    import_into(target, bundle, mode='replace')

    with target.app_context():
        assert Settings.query.one().business_name == 'Local Business'
    assert 'settings' in plan_for(target, bundle)['untouched_tables']


def test_merge_keeps_local_rows_and_updates_shared_ones(source, target):
    with target.app_context():
        db.session.execute(db.text(
            "INSERT INTO customers (id, name, balance, created_at) "
            "VALUES (999, 'Local Only', 0, '2026-01-01 00:00:00')"
        ))
        db.session.execute(db.text(
            "INSERT INTO settings (id, business_name, default_currency, created_at) "
            "VALUES (1, 'Local Business', 'USD', '2026-01-01 00:00:00')"
        ))
        db.session.commit()

    result = import_into(target, export_from(source), mode='merge')

    with target.app_context():
        assert db.session.get(Customer, 999).name == 'Local Only'
        assert Customer.query.filter_by(name='Acme Widgets').one()
        assert Settings.query.one().business_name == 'My Business'
    assert result['verification']['counts_match'] is True


def test_a_dry_run_leaves_the_database_untouched(source, target):
    bundle = export_from(source)
    before = table_counts(target)

    result = import_into(target, bundle, dry_run=True)

    assert result['applied'] is False
    assert result['verification']['counts_match'] is True
    assert table_counts(target) == before
    with target.app_context():
        assert Invoice.query.count() == 0


def test_a_snapshot_from_a_newer_schema_is_refused(source, target):
    bundle = retamper(export_from(source), lambda tables: (
        tables['accounts']['columns'].append('reconciled_at'),
        [row.update({'reconciled_at': None}) for row in tables['accounts']['rows']],
    ))

    with pytest.raises(BundleError, match='newer version'):
        import_into(target, bundle)


def test_a_snapshot_missing_a_required_column_is_refused(source, target):
    def drop_name(tables):
        tables['accounts']['columns'].remove('name')
        for row in tables['accounts']['rows']:
            del row['name']

    with pytest.raises(BundleError, match='requires column'):
        import_into(target, retamper(export_from(source), drop_name))


def test_a_snapshot_missing_a_primary_key_is_refused(source, target):
    """The keys have to come from the file: the rows' foreign keys point at them."""
    def drop_id(tables):
        tables['accounts']['columns'].remove('id')
        for row in tables['accounts']['rows']:
            del row['id']

    with pytest.raises(BundleError, match='requires column'):
        import_into(target, retamper(export_from(source), drop_id))


def test_a_damaged_snapshot_is_refused_before_anything_is_written(source, target):
    bundle = export_from(source)
    bundle['tables']['invoices']['rows'][0]['total'] = '1.0000'

    with pytest.raises(BundleError, match='checksum'):
        parse_bundle(bundle)
    with target.app_context():
        assert Invoice.query.count() == 0


def test_a_refused_import_rolls_everything_back(source, target):
    """The failure has to come from the database, half way through the write."""
    bundle = retamper(export_from(source), lambda tables: (
        tables['invoice_lines']['rows'][0].update({'account_id': 424242}),
    ))

    with pytest.raises(BundleError, match='database refused'):
        import_into(target, bundle)

    assert table_counts(target)['accounts'] == 0
    assert table_counts(target)['invoices'] == 0


def test_self_referencing_rows_are_written_parent_first(source, target):
    """`accounts.parent_id` means row order inside a table matters."""
    with source.app_context():
        parent = Account.query.filter_by(code='1000').one()
        child = Account(
            name='Petty Cash', code='1010', type='Asset', subtype='Bank',
            parent_id=parent.id,
        )
        db.session.add(child)
        db.session.commit()
        child_id, parent_id = child.id, parent.id

    # Deepest first: exactly the order a bulk insert must not use.
    def child_first(tables):
        tables['accounts']['rows'].sort(key=lambda row: row['id'], reverse=True)

    bundle = retamper(export_from(source), child_first)
    assert bundle['tables']['accounts']['rows'][0]['id'] == child_id

    import_into(target, bundle)

    with target.app_context():
        assert db.session.get(Account, child_id).parent_id == parent_id


def test_a_partial_snapshot_names_the_tables_it_leaves_out(source, target):
    plan = plan_for(target, export_from(source, exclude=['api_keys', 'users']))

    assert plan['importable'] is True
    assert {'api_keys', 'users'} <= set(plan['untouched_tables'])


def test_a_snapshot_that_replaces_a_table_another_one_points_at_warns(source, target):
    with target.app_context():
        db.session.execute(db.text(
            "INSERT INTO users (id, username, email, password_hash, is_active, is_admin, "
            "created_at) VALUES (1, 'local', 'local@example.com', 'x', 1, 1, "
            "'2026-01-01 00:00:00')"
        ))
        db.session.execute(db.text(
            "INSERT INTO api_keys (id, name, key_prefix, key_hash, is_active, created_by, "
            "created_at) VALUES (1, 'dev', 'sk_aaaaa', 'hash', 1, 1, '2026-01-01 00:00:00')"
        ))
        db.session.commit()

    plan = plan_for(target, export_from(source, exclude=['api_keys']))

    assert any('api_keys' in warning and 'replace' in warning for warning in plan['warnings'])

    # And the database refuses it, rather than leaving the key dangling.
    with pytest.raises(BundleError, match='api_keys'):
        import_into(target, export_from(source, exclude=['api_keys']), mode='replace')


def test_the_plan_reports_what_would_change(source, target):
    plan = plan_for(target, export_from(source), mode='replace')

    assert plan['importable'] is True
    assert plan['mode'] == 'replace'
    actions = {change['table']: change['action'] for change in plan['changes']}
    assert actions['accounts'] == 'insert'
    assert actions['invoices'] == 'insert'
    assert all(change['bundle_rows'] > 0 for change in plan['changes'] if change['table'] == 'invoices')


def test_a_snapshot_from_another_revision_warns_but_imports(source, target):
    bundle = export_from(source)
    bundle['source']['alembic_revision'] = 'd41c8e7f0a52'

    plan = plan_for(target, bundle)

    assert plan['importable'] is True
    assert any('never been stamped' in warning for warning in plan['warnings'])


def test_an_unknown_mode_is_refused(source):
    with pytest.raises(BundleError, match='Unknown import mode'):
        plan_for(source, export_from(source), mode='overwrite')


def test_import_is_repeatable(source, target):
    bundle = export_from(source)

    import_into(target, bundle)
    import_into(target, bundle, mode='merge')
    result = import_into(target, bundle, mode='replace')

    assert result['verification']['counts_match'] is True
    assert table_counts(target) == table_counts(source)
