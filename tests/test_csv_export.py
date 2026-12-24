"""Exporting a list or a report as a file (M-22).

Every list endpoint and every report answers JSON, and the figures could only get
into a spreadsheet by copying them off the screen. `?format=csv` turns the same
answer into a file, and these tests are about the three things that makes it
usable rather than merely present:

* **the same filters.** A file that ignored the filter would be a different
  answer from the one on screen, and nobody would notice until a reconciliation
  came out wrong;
* **the same spelling of money.** An amount is the string the API already
  returns — "100.00" — never a float a spreadsheet renders as 99.99999999999999;
* **a bounded file.** Past the row ceiling the answer is a 400 that says to
  narrow the filter, never a file that silently stops short.
"""

import csv
import io
from datetime import date

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.settings import Settings
from tests.auth_helpers import admin_headers
from tests.test_pagination import LIST_ENDPOINTS


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        db.session.add(Settings(business_name="Export Test Business"))
        db.session.add(Account(name="Cash", code="1000", type="Asset", subtype="Bank"))
        db.session.add(Account(name="Sales", code="4000", type="Revenue"))
        db.session.commit()
        yield app
        db.session.rollback()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers(client):
    return admin_headers(client)


def _rows(response):
    """The CSV answer as a list of dicts, keyed by its own header row."""
    assert response.status_code == 200, response.get_data(as_text=True)
    return list(csv.DictReader(io.StringIO(response.get_data(as_text=True))))


def _header(response):
    """The CSV answer's header row."""
    return next(csv.reader(io.StringIO(response.get_data(as_text=True))))


def _customer(client, auth_headers, name):
    created = client.post('/api/customers', json={'name': name}, headers=auth_headers)
    assert created.status_code == 201, created.get_json()
    return created.get_json()


def _invoice(client, auth_headers, app, number, unit_price='100.00'):
    with app.app_context():
        customer_id = Customer.query.first().id
        account_id = Account.query.filter_by(code='4000').first().id

    created = client.post('/api/invoices', json={
        'customer_id': customer_id,
        'invoice_number': number,
        'issue_date': date.today().isoformat(),
        'lines': [{
            'description': 'Consulting',
            'quantity': 1,
            'unit_price': unit_price,
            'account_id': account_id,
        }],
    }, headers=auth_headers)
    assert created.status_code == 201, created.get_json()
    return created.get_json()


def _journal_entry(client, auth_headers, app, amount='100.00'):
    with app.app_context():
        debit_id = Account.query.filter_by(code='1000').first().id
        credit_id = Account.query.filter_by(code='4000').first().id

    created = client.post('/api/journal_entries', json={
        'date': date.today().isoformat(),
        'reference': 'JE-CSV',
        'lines': [
            {'account_id': debit_id, 'debit': amount},
            {'account_id': credit_id, 'credit': amount},
        ],
    }, headers=auth_headers)
    assert created.status_code == 201, created.get_json()


# --- A list ------------------------------------------------------------------

def test_a_list_export_honours_the_filter_the_screen_applied(client, auth_headers):
    _customer(client, auth_headers, 'Alpha Trading')
    _customer(client, auth_headers, 'Beta Trading')
    _customer(client, auth_headers, 'Gamma Holdings')

    rows = _rows(client.get('/api/customers?format=csv&name=Alpha', headers=auth_headers))

    assert [row['name'] for row in rows] == ['Alpha Trading']


def test_a_list_export_is_a_named_csv_attachment(client, auth_headers):
    _customer(client, auth_headers, 'Alpha Trading')

    response = client.get('/api/customers?format=csv', headers=auth_headers)

    assert response.status_code == 200
    assert response.content_type == 'text/csv; charset=utf-8'
    assert response.headers['Content-Disposition'] == 'attachment; filename="customers.csv"'
    # The columns are the schema's own fields, in the order it declares them.
    assert _header(response)[:3] == ['name', 'primary_contact_name', 'email']


def test_the_export_is_the_whole_filtered_list_not_the_page(client, auth_headers):
    for index in range(12):
        _customer(client, auth_headers, f'Customer {index:02d}')

    rows = _rows(client.get('/api/customers?format=csv&per_page=2', headers=auth_headers))

    # The page size belongs to the screen; a download is the list.
    assert len(rows) == 12


def test_money_leaves_as_the_string_the_api_already_returns(client, auth_headers, app):
    with app.app_context():
        db.session.add(Customer(name='Money Co'))
        db.session.commit()
    _invoice(client, auth_headers, app, 'INV-CSV-1', unit_price='100.00')

    listed = client.get('/api/invoices', headers=auth_headers).get_json()['invoices'][0]
    rows = _rows(client.get('/api/invoices?format=csv', headers=auth_headers))

    assert len(rows) == 1
    assert rows[0]['invoice_number'] == 'INV-CSV-1'
    # The file spells an amount exactly as the JSON answer does, so a total read
    # out of the spreadsheet and one read off the screen are the same number.
    assert isinstance(listed['total'], str)
    assert rows[0]['total'] == listed['total']
    assert rows[0]['subtotal'] == listed['subtotal']
    assert '.' in rows[0]['total']


def test_format_is_read_case_insensitively(client, auth_headers):
    _customer(client, auth_headers, 'Alpha Trading')

    response = client.get('/api/customers?format=CSV', headers=auth_headers)

    assert response.content_type == 'text/csv; charset=utf-8'


@pytest.mark.parametrize('endpoint', LIST_ENDPOINTS)
def test_every_list_endpoint_can_export(client, auth_headers, endpoint):
    """One rule, so no list can be the one that forgot to offer the file."""
    response = client.get(f'{endpoint}?format=csv', headers=auth_headers)

    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.content_type == 'text/csv; charset=utf-8'
    assert response.headers['Content-Disposition'].startswith('attachment; filename="')


# --- A report ----------------------------------------------------------------

def test_a_report_export_has_a_header_row_plus_its_rows(client, auth_headers, app):
    _journal_entry(client, auth_headers, app, amount='100.00')

    response = client.get('/api/reports/trial-balance?format=csv', headers=auth_headers)

    assert response.status_code == 200
    assert response.content_type == 'text/csv; charset=utf-8'
    assert response.headers['Content-Disposition'] == (
        'attachment; filename="trial-balance.csv"'
    )

    header = _header(response)
    assert header[:4] == ['account_code', 'account_name', 'account_type', 'opening_balance']
    assert {'debit', 'credit', 'balance'} <= set(header)

    rows = _rows(response)
    assert {row['account_code'] for row in rows} == {'1000', '4000'}
    by_code = {row['account_code']: row for row in rows}
    assert by_code['1000']['debit'] == '100.00'
    assert by_code['4000']['credit'] == '100.00'


def test_a_sectioned_report_carries_the_section_as_a_column(client, auth_headers, app):
    _journal_entry(client, auth_headers, app, amount='100.00')

    response = client.get(
        '/api/reports/income-statement'
        f'?start_date={date.today().isoformat()}&end_date={date.today().isoformat()}'
        '&format=csv',
        headers=auth_headers,
    )

    rows = _rows(response)

    # A CSV has no headings in the middle of it, so the section is a column.
    assert [(row['section'], row['account_code']) for row in rows] == [('Revenue', '4000')]


def test_the_integrity_check_exports_one_row_per_check(client, auth_headers):
    rows = _rows(
        client.get('/api/reports/integrity-check?format=csv', headers=auth_headers)
    )

    assert [row['check'] for row in rows] == [
        'Trial balance',
        'Balance sheet',
        'A/R subsidiary ledger',
        'A/P subsidiary ledger',
        'Unbalanced journal entries',
        'Orphaned journal entries',
    ]
    assert {row['status'] for row in rows} == {'pass'}


# --- The ceiling -------------------------------------------------------------

def test_an_export_over_the_row_cap_is_refused_rather_than_truncated(
    client, auth_headers, monkeypatch
):
    _customer(client, auth_headers, 'Alpha Trading')
    _customer(client, auth_headers, 'Beta Trading')
    monkeypatch.setattr('backend.utils.export.MAX_EXPORT_ROWS', 1)

    response = client.get('/api/customers?format=csv', headers=auth_headers)

    assert response.status_code == 400
    message = response.get_json()['message']
    assert 'Narrow the filters' in message
    assert '2 rows' in message


def test_a_report_over_the_row_cap_is_refused_the_same_way(client, auth_headers, monkeypatch):
    monkeypatch.setattr('backend.utils.export.MAX_EXPORT_ROWS', 1)

    response = client.get('/api/reports/integrity-check?format=csv', headers=auth_headers)

    assert response.status_code == 400
    assert 'Narrow the filters' in response.get_json()['message']


# --- And the JSON is untouched ----------------------------------------------

def test_no_format_and_format_json_answer_exactly_as_before(client, auth_headers):
    _customer(client, auth_headers, 'Alpha Trading')

    plain = client.get('/api/customers', headers=auth_headers)
    explicit = client.get('/api/customers?format=json', headers=auth_headers)

    assert plain.status_code == 200
    assert plain.get_json() == explicit.get_json()
    assert set(plain.get_json()) == {
        'customers', 'total', 'pages', 'current_page', 'per_page',
    }
    assert plain.get_json()['customers'][0]['name'] == 'Alpha Trading'


def test_a_report_without_a_format_is_still_json(client, auth_headers):
    response = client.get('/api/reports/integrity-check', headers=auth_headers)

    assert response.status_code == 200
    assert response.get_json()['trial_balance']['status'] == 'pass'
