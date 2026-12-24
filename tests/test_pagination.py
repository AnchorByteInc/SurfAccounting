"""One pagination rule for every list in the API (Q-01).

`?per_page=0` used to mean "no pagination": twenty-two list routes each had their
own copy of the same eight lines, and the copies handed back the whole table. On
the invoice list that was every invoice in the installation in one response, and
nothing capped `?per_page=1000000` at all.

The rule now lives in `utils.query.pagination_args`, and these tests hold every
list endpoint to it rather than one endpoint at a time, because the bug was that
there were twenty-two rules and not that one of them was wrong:

* a page size that is missing, unparsable or not a positive integer is **not** a
  request for everything — it is the default page;
* a page size above the ceiling is the ceiling;
* a page number below 1 is page 1.
"""

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.settings import Settings
from tests.auth_helpers import admin_headers

#: Every list route that reads `?page`/`?per_page`. A route added without the
#: shared helper belongs in this list, and its absence is what the ceiling test
#: would catch.
LIST_ENDPOINTS = [
    '/api/customers',
    '/api/vendors',
    '/api/invoices',
    '/api/invoice_lines',
    '/api/bills',
    '/api/bill_lines',
    '/api/credit_notes',
    '/api/credit_note_lines',
    '/api/payments',
    '/api/vendor_payments',
    '/api/journal_entries',
    '/api/journal_entry_lines',
    '/api/accounts',
    '/api/taxes',
    '/api/items',
    '/api/bank_accounts',
    '/api/reconciliations',
    '/api/quotes',
    '/api/purchase_orders',
    '/api/recurring',
    '/api/settings',
    '/api/audit-log',
    '/api/dunning',
]


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        db.session.add(Settings(business_name="Pagination Test Business"))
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


@pytest.mark.parametrize('endpoint', LIST_ENDPOINTS)
def test_a_page_size_above_the_ceiling_is_the_ceiling(client, auth_headers, endpoint):
    response = client.get(f'{endpoint}?per_page=1000000', headers=auth_headers)

    assert response.status_code == 200, response.get_data(as_text=True)
    assert response.get_json()['per_page'] == 200


@pytest.mark.parametrize('endpoint', LIST_ENDPOINTS)
@pytest.mark.parametrize('asked', ['0', '-1', 'lots'])
def test_a_page_size_that_is_not_a_positive_integer_is_the_default(
    client, auth_headers, endpoint, asked
):
    response = client.get(f'{endpoint}?per_page={asked}', headers=auth_headers)

    assert response.status_code == 200, response.get_data(as_text=True)
    body = response.get_json()
    # The default is ten everywhere except the audit trail, which reads in
    # screensful of 25. Either way it is a page, never the whole table.
    assert body['per_page'] in (10, 25)


def test_a_page_below_one_is_the_first_page(client, auth_headers):
    for index in range(3):
        client.post('/api/customers', json={'name': f'Customer {index}'}, headers=auth_headers)

    for asked in ('0', '-4', 'nonsense'):
        body = client.get(
            f'/api/customers?page={asked}', headers=auth_headers
        ).get_json()
        assert body['current_page'] == 1


def test_the_body_keeps_the_shape_every_route_already_had(client, auth_headers):
    body = client.get('/api/customers', headers=auth_headers).get_json()

    assert set(body) == {'customers', 'total', 'pages', 'current_page', 'per_page'}
    assert body['pages'] == 0
    assert body['per_page'] == 10


def test_a_page_size_of_zero_does_not_return_the_whole_table(client, auth_headers, app):
    for index in range(25):
        client.post('/api/customers', json={'name': f'Customer {index:02d}'},
                    headers=auth_headers)

    body = client.get('/api/customers?per_page=0', headers=auth_headers).get_json()

    assert body['total'] == 25
    assert body['per_page'] == 10
    assert len(body['customers']) == 10
    assert body['pages'] == 3
    with app.app_context():
        assert Customer.query.count() == 25
