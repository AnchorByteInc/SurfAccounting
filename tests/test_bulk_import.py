"""Importing a CSV, row by row (Q-02).

Four endpoints take a CSV — customers, vendors, products & services and the chart
of accounts — and they share one shape: an unreadable upload is a 400 with a
sentence, a bad row costs that row and not the file, and nothing internal ever
reaches the answer. These tests pin down the last two, because they are the two
the code got wrong: a row that failed used to answer with `str(exception)`, which
is how a database message naming a table and a constraint got to a browser, and
every row of the file used to share one transaction, so a duplicate on row 400
undid rows 1 to 399.

The response shape is asserted too. It is what the SPA reads, and a refactor that
renamed `errors` would break the screen without breaking anything else.
"""

import io

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.item import Item
from backend.models.settings import Settings
from backend.models.vendor import Vendor
from tests.auth_helpers import admin_headers


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        db.session.add(Settings(business_name="Import Test Business"))
        db.session.add(Account(name="Cash", code="1000", type="Asset", subtype="Bank"))
        db.session.add(Account(name="Sales", code="4000", type="Revenue"))
        db.session.add(Account(name="Rent", code="5000", type="Expense"))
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


def _upload(client, auth_headers, endpoint, body, filename='rows.csv'):
    return client.post(
        f'/api/{endpoint}/bulk-import',
        data={'file': (io.BytesIO(body.encode()), filename)},
        content_type='multipart/form-data',
        headers=auth_headers,
    )


# --- A bad row costs that row ------------------------------------------------

def test_a_row_without_a_name_is_reported_and_the_rest_import(client, auth_headers, app):
    body = (
        "name,email\n"
        "Alpha Trading,alpha@example.com\n"
        ",nobody@example.com\n"
        "Gamma Holdings,gamma@example.com\n"
    )

    response = _upload(client, auth_headers, 'vendors', body)

    assert response.status_code == 201
    payload = response.get_json()
    assert set(payload) == {'message', 'count', 'errors'}
    assert payload['count'] == 2
    assert payload['errors'] == ['Row 3: Missing required field (name)']
    with app.app_context():
        assert sorted(vendor.name for vendor in Vendor.query.all()) == [
            'Alpha Trading', 'Gamma Holdings',
        ]


def test_a_duplicate_row_does_not_undo_the_rows_before_it(client, auth_headers, app):
    body = (
        "name,code,type\n"
        "Advertising,6100,Expense\n"
        "Duplicate advertising,6100,Expense\n"
        "Bank fees,6101,Expense\n"
    )

    response = _upload(client, auth_headers, 'accounts', body)

    assert response.status_code == 201
    payload = response.get_json()
    # The chart of accounts keeps its own shape: `failed` alongside `errors`.
    assert set(payload) == {'message', 'count', 'failed', 'errors'}
    assert payload['count'] == 2
    assert payload['failed'] == 1
    assert payload['errors'][0].startswith('Row 3: ')
    with app.app_context():
        assert sorted(
            account.code for account in Account.query.filter(Account.code >= '6000').all()
        ) == ['6100', '6101']


def test_an_integrity_refusal_is_described_and_not_quoted(client, auth_headers, app):
    body = (
        "name,email\n"
        "Alpha Trading,shared@example.com\n"
        "Beta Trading,shared@example.com\n"
    )

    response = _upload(client, auth_headers, 'customers', body)

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['count'] == 1
    assert payload['errors'] == [
        'Row 3: This record already exists. Check for a duplicate entry.'
    ]
    # The constraint that refused it names a table and a column; none of that
    # belongs in an answer a person reads (S-14).
    assert 'UNIQUE' not in str(payload)
    assert 'customers.email' not in str(payload)
    with app.app_context():
        assert Customer.query.count() == 1


def test_a_mistyped_price_is_a_sentence_about_the_row(client, auth_headers, app):
    body = (
        "name,price\n"
        "Consulting,100.00\n"
        "Retainer,not a number\n"
    )

    response = _upload(client, auth_headers, 'items', body)

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['count'] == 1
    assert payload['errors'] == ['Row 3: price must be a number, e.g. 12.50']
    assert 'could not convert' not in str(payload)
    with app.app_context():
        assert [item.name for item in Item.query.all()] == ['Consulting']


# --- An unexpected failure describes nothing ---------------------------------

def test_an_internal_failure_on_one_row_keeps_the_others_and_says_nothing_internal(
    client, auth_headers, app, monkeypatch
):
    """A bug in the row handler is logged, not quoted.

    `Customer` is replaced by something that raises, which is what a broken
    handler looks like from the outside: the row fails for a reason that is not
    the caller's fault and not the caller's business.
    """
    def exploding_customer(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr('backend.customers.Customer', exploding_customer)

    body = "name\nAlpha Trading\n"
    response = _upload(client, auth_headers, 'customers', body)

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['count'] == 0
    assert payload['errors'] == ['Row 2: this row could not be imported.']
    assert 'boom' not in str(payload)
    assert 'RuntimeError' not in str(payload)
    with app.app_context():
        assert Customer.query.count() == 0


def test_a_failure_of_the_whole_import_answers_a_sentence_and_rolls_back(
    client, auth_headers, app, monkeypatch
):
    def exploding_import(*args, **kwargs):
        raise RuntimeError("boom")

    monkeypatch.setattr('backend.utils.csv_import._import_rows', exploding_import)

    body = "name\nAlpha Trading\n"
    response = _upload(client, auth_headers, 'vendors', body)

    assert response.status_code == 500
    payload = response.get_json()
    assert set(payload) == {'message'}
    assert payload['message'] == (
        "The file could not be processed. Check the rows it lists and try again."
    )
    assert 'boom' not in str(payload)
    with app.app_context():
        assert Vendor.query.count() == 0


# --- The upload itself -------------------------------------------------------

@pytest.mark.parametrize('endpoint', ['customers', 'vendors', 'items', 'accounts'])
def test_an_upload_that_is_not_a_csv_is_refused_by_every_importer(
    client, auth_headers, endpoint
):
    response = _upload(client, auth_headers, endpoint, "name\nAlpha\n", filename='rows.txt')

    assert response.status_code == 400
    assert response.get_json()['message'] == 'File must be a CSV'


@pytest.mark.parametrize('endpoint', ['customers', 'vendors', 'items', 'accounts'])
def test_an_empty_upload_is_refused_by_every_importer(client, auth_headers, endpoint):
    response = client.post(
        f'/api/{endpoint}/bulk-import',
        data={},
        content_type='multipart/form-data',
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert response.get_json()['message'] == 'No file part'


def test_a_file_that_is_not_utf8_is_refused_with_a_sentence(client, auth_headers):
    response = client.post(
        '/api/customers/bulk-import',
        data={'file': (io.BytesIO(b'name\n\xff\xfe Alpha\n'), 'rows.csv')},
        content_type='multipart/form-data',
        headers=auth_headers,
    )

    assert response.status_code == 400
    assert response.get_json()['message'] == 'The file is not valid UTF-8 text.'
