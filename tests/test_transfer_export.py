"""Export: the snapshot is a faithful, verifiable copy of every table.

The property that matters is not "the exporter ran" but "what came out is the
database". These tests check the two ways that can fail silently: a table left
out of the file, and a value that JSON turned into something else.
"""

import base64
import json
from decimal import Decimal

import pytest

from backend.extensions import db
from backend.models import Invoice, Logo
from backend.transfer.bundle import (
    FORMAT_NAME,
    SYSTEM_TABLES,
    BundleError,
    checksum_of,
    describe_bundle,
    parse_bundle,
)
from backend.transfer.exporter import (
    application_tables,
    load_snapshot,
    save_snapshot,
    snapshot_filename,
)
from tests.transfer_helpers import export_from, make_app, seed_books


@pytest.fixture
def source():
    app = make_app()
    seed_books(app)
    return app


def test_export_covers_every_application_table(source):
    bundle = export_from(source)

    expected = {table.name for table in db.metadata.sorted_tables} - set(SYSTEM_TABLES)
    assert set(bundle['tables']) == expected
    assert 'alembic_version' not in bundle['tables']
    assert bundle['excluded_tables'] == []


def test_export_carries_every_row_of_every_table(source):
    bundle = export_from(source)

    for name, table in bundle['tables'].items():
        with source.app_context():
            assert len(table['rows']) == db.session.execute(
                db.text(f'SELECT COUNT(*) FROM {name}')
            ).scalar_one(), name


def test_values_are_json_scalars_the_target_column_can_read(source):
    bundle = export_from(source)

    invoice = bundle['tables']['invoices']['rows'][0]
    assert isinstance(invoice['issue_date'], str)
    assert invoice['issue_date'] == '2026-01-05'
    # A Decimal would not survive json.dumps, and a float would lose the scale.
    assert isinstance(invoice['total'], str)
    assert invoice['total'] == '113.0000'
    assert isinstance(invoice['created_at'], str)

    logo = bundle['tables']['logos']['rows'][0]
    assert base64.b64decode(logo['data']).startswith(b'\x89PNG')

    # The whole payload has to be writable as plain JSON, which is the point.
    assert json.loads(json.dumps(bundle))['checksum'] == bundle['checksum']


def test_snapshot_validates_its_own_checksum(source):
    bundle = export_from(source)

    assert bundle['checksum'] == checksum_of(bundle['tables'])
    assert bundle['format'] == FORMAT_NAME
    assert parse_bundle(bundle) is bundle


def test_a_truncated_snapshot_is_refused(source):
    bundle = export_from(source)
    bundle['tables']['invoices']['rows'][0]['total'] = '1.0000'

    with pytest.raises(BundleError, match='checksum'):
        parse_bundle(bundle)


def test_an_unrelated_json_file_is_refused():
    with pytest.raises(BundleError, match='not a Surf Accounting snapshot'):
        parse_bundle({'tables': {}})


def test_a_newer_format_version_is_refused(source):
    bundle = export_from(source)
    bundle['format_version'] = 99

    with pytest.raises(BundleError, match='format version'):
        parse_bundle(bundle)


def test_a_table_can_be_left_out_on_purpose(source):
    bundle = export_from(source, exclude=['users'])

    assert 'users' not in bundle['tables']
    assert bundle['excluded_tables'] == ['users']
    # Everything else is still there: a partial snapshot is partial, not broken.
    assert 'customers' in bundle['tables']
    parse_bundle(bundle)


def test_excluding_a_table_that_does_not_exist_says_so(source):
    with pytest.raises(BundleError, match='Unknown table'):
        export_from(source, exclude=['customer'])  # the real table is 'customers'


def test_the_snapshot_records_where_it_came_from(source):
    bundle = export_from(source, environment='production')
    manifest = describe_bundle(bundle)

    assert manifest['dialect'] == 'sqlite'
    assert manifest['database'] == ':memory:'
    assert manifest['environment'] == 'production'
    assert manifest['tables'] == len(bundle['tables'])
    assert manifest['total_rows'] == bundle['total_rows'] == sum(bundle['counts'].values())
    assert manifest['format_version'] == bundle['format_version']


def test_two_exports_of_unchanged_data_have_the_same_checksum(source):
    assert export_from(source)['checksum'] == export_from(source)['checksum']


def test_a_snapshot_round_trips_through_a_compressed_file(source, tmp_path):
    bundle = export_from(source)
    path = save_snapshot(bundle, tmp_path / 'snapshot.json.gz')

    assert path.read_bytes()[:2] == b'\x1f\x8b'
    with open(path, 'rb') as handle:
        restored = load_snapshot(handle)

    assert restored['tables'] == bundle['tables']
    assert restored['checksum'] == bundle['checksum']
    assert restored['counts'] == bundle['counts']


def test_a_plain_file_is_read_back_too(source, tmp_path):
    bundle = export_from(source)
    path = save_snapshot(bundle, tmp_path / 'snapshot.json')

    with open(path, 'rb') as handle:
        assert load_snapshot(handle)['total_rows'] == bundle['total_rows']


def test_compression_is_detected_from_the_bytes_not_the_name(source, tmp_path):
    bundle = export_from(source)
    path = tmp_path / 'mislabelled.json'
    save_snapshot(bundle, path, compress=True)

    with open(path, 'rb') as handle:
        assert load_snapshot(handle)['checksum'] == bundle['checksum']


def test_the_file_name_says_when_it_was_taken(source):
    bundle = export_from(source)

    assert snapshot_filename(bundle).startswith('surf-accounting-export-')
    assert snapshot_filename(bundle).endswith('Z.json')
    assert snapshot_filename(bundle, compress=True).endswith('Z.json.gz')
    assert snapshot_filename(bundle, prefix='pre-import').startswith('pre-import-')


def test_application_tables_are_ordered_parents_first():
    names = [table.name for table in application_tables()]

    assert names.index('customers') < names.index('invoices')
    assert names.index('invoices') < names.index('invoice_lines')
    assert names.index('invoices') < names.index('payments')
    assert names.index('journal_entries') < names.index('journal_entry_lines')


def test_the_exported_rows_are_the_application_s_own(source):
    bundle = export_from(source)

    with source.app_context():
        invoice = db.session.get(Invoice, 1)
        row = next(r for r in bundle['tables']['invoices']['rows'] if r['id'] == invoice.id)
        assert row['invoice_number'] == invoice.invoice_number
        assert Decimal(row['balance']) == invoice.balance
        assert row['status'] == invoice.status

        logo = Logo.query.one()
        assert base64.b64decode(
            bundle['tables']['logos']['rows'][0]['data']
        ) == logo.data
