"""The Data Transfer endpoints.

These routes can read out every row of the database and replace all of it, so the
tests are as much about who is refused as about what is written.
"""

import io
import json

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models import ApiKey, Customer, User
from backend.transfer.bundle import FORMAT_NAME, parse_bundle
from tests.auth_helpers import admin_headers
from tests.transfer_helpers import (
    SOURCE_ADMIN_PASSWORD,
    SOURCE_ADMIN_USERNAME,
    export_from,
    make_app,
    retamper,
    seed_books,
)


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.rollback()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers(client):
    return admin_headers(client)


@pytest.fixture
def snapshot():
    """A snapshot of a populated database, as the uploaded file's bytes."""
    source = make_app()
    seed_books(source)
    return json.dumps(export_from(source, environment='production')).encode()


def upload(data, mode='replace', confirm=None):
    """The multipart body the Data Transfer screen sends."""
    fields = {'file': (io.BytesIO(data), 'snapshot.json'), 'mode': mode}
    if confirm is not None:
        fields['confirm'] = confirm
    return {'data': fields, 'content_type': 'multipart/form-data'}


def test_summary_requires_authentication(client):
    assert client.get('/api/transfer/summary').status_code == 401


def test_summary_describes_the_database(client, auth_headers):
    response = client.get('/api/transfer/summary', headers=auth_headers)

    assert response.status_code == 200
    body = response.get_json()
    assert body['dialect'] == 'sqlite'
    assert body['database'] == ':memory:'
    assert body['environment'] == 'development'
    assert body['imports_allowed'] is True
    assert 'accounts' in body['counts']


def test_a_non_administrator_is_refused(client, app):
    with app.app_context():
        clerk = User(username='clerk', email='clerk@example.com', is_admin=False)
        clerk.set_password('clerk123')
        db.session.add(clerk)
        db.session.commit()

    token = client.post('/api/auth/login', json={
        "username": "clerk", "password": "clerk123",
    }).get_json()['access_token']
    headers = {"Authorization": f"Bearer {token}"}

    assert client.get('/api/transfer/summary', headers=headers).status_code == 403
    assert client.get('/api/transfer/export', headers=headers).status_code == 403


def test_an_api_key_cannot_transfer_data(client, app):
    """A machine credential must not be able to replace the books."""
    with app.app_context():
        owner = User(username='owner', email='owner@example.com', is_admin=True)
        owner.set_password('owner123')
        db.session.add(owner)
        db.session.commit()

        raw, prefix, key_hash = ApiKey.generate_key()
        db.session.add(ApiKey(name='mcp', key_prefix=prefix, key_hash=key_hash,
                              created_by=owner.id))
        db.session.commit()

    headers = {"Authorization": f"Bearer {raw}"}
    response = client.get('/api/transfer/summary', headers=headers)

    assert response.status_code == 403
    assert 'API key' in response.get_json()['message']


def test_export_downloads_a_snapshot(client, auth_headers):
    response = client.get('/api/transfer/export', headers=auth_headers)

    assert response.status_code == 200
    assert 'attachment; filename="surf-accounting-export-' in (
        response.headers['Content-Disposition']
    )
    assert response.headers['Cache-Control'] == 'no-store'

    bundle = parse_bundle(response.data)
    assert bundle['format'] == FORMAT_NAME
    assert 'customers' in bundle['tables']


def test_export_can_leave_a_table_out(client, auth_headers):
    response = client.get('/api/transfer/export?exclude=users,api_keys', headers=auth_headers)

    bundle = parse_bundle(response.data)
    assert 'users' not in bundle['tables']
    assert 'api_keys' not in bundle['tables']
    assert bundle['excluded_tables'] == ['api_keys', 'users']


def test_export_rejects_a_table_that_does_not_exist(client, auth_headers):
    response = client.get('/api/transfer/export?exclude=invoices2', headers=auth_headers)

    assert response.status_code == 400
    assert 'Unknown table' in response.get_json()['message']


def test_preview_reports_the_plan_without_writing(client, app, auth_headers, snapshot):
    response = client.post('/api/transfer/preview', headers=auth_headers,
                           **upload(snapshot))

    assert response.status_code == 200
    body = response.get_json()
    assert body['importable'] is True
    assert body['mode'] == 'replace'
    assert body['bundle']['environment'] == 'production'
    assert body['target']['dialect'] == 'sqlite'
    assert {change['table'] for change in body['changes']} >= {'invoices', 'accounts'}

    with app.app_context():
        assert Customer.query.count() == 0


def test_preview_rejects_a_file_that_is_not_a_snapshot(client, auth_headers):
    response = client.post('/api/transfer/preview', headers=auth_headers,
                           **upload(b'{"hello": "world"}'))

    assert response.status_code == 400
    assert 'not a Surf Accounting snapshot' in response.get_json()['message']


def test_import_requires_the_mode_to_be_confirmed(client, auth_headers, snapshot):
    response = client.post('/api/transfer/import', headers=auth_headers,
                           **upload(snapshot, mode='replace'))

    assert response.status_code == 400
    assert 'confirm=replace' in response.get_json()['message']


def test_import_applies_the_snapshot(client, auth_headers, snapshot):
    response = client.post('/api/transfer/import', headers=auth_headers,
                           **upload(snapshot, confirm='replace'))

    assert response.status_code == 200
    body = response.get_json()
    assert body['applied'] is True
    assert body['mode'] == 'replace'
    assert body['verification'] == {
        'counts_match': True,
        'mismatched_tables': {},
        'foreign_key_violations': 0,
        'journal_balanced': True,
        'journal_difference': '0.0000',
    }
    assert any(row['table'] == 'invoices' and row['inserted'] == 1 for row in body['tables'])

    # A replace import makes the target equal to the source, users included, so
    # the session that started it is gone: whoever imported signs in as the
    # source's administrator.
    source_headers = {
        'Authorization': 'Bearer ' + client.post('/api/auth/login', json={
            'username': SOURCE_ADMIN_USERNAME,
            'password': SOURCE_ADMIN_PASSWORD,
        }).get_json()['access_token']
    }

    customers = client.get('/api/customers', headers=source_headers).get_json()
    assert [customer['name'] for customer in customers['customers']] == ['Acme Widgets']


def test_import_can_merge(client, auth_headers, snapshot):
    response = client.post('/api/transfer/import', headers=auth_headers,
                           **upload(snapshot, mode='merge', confirm='merge'))

    assert response.status_code == 200
    assert response.get_json()['mode'] == 'merge'
    assert response.get_json()['verification']['counts_match'] is True


def test_import_is_refused_in_production(client, app, auth_headers, snapshot):
    app.config['ENV'] = 'production'

    response = client.post('/api/transfer/import', headers=auth_headers,
                           **upload(snapshot, confirm='replace'))
    assert response.status_code == 403
    assert 'disabled in this environment' in response.get_json()['message']

    app.config['DATA_TRANSFER_ALLOW_IMPORT'] = True
    allowed = client.post('/api/transfer/import', headers=auth_headers,
                          **upload(snapshot, confirm='replace'))
    assert allowed.status_code == 200


def test_exporting_stays_available_in_production(client, app, auth_headers):
    app.config['ENV'] = 'production'

    assert client.get('/api/transfer/export', headers=auth_headers).status_code == 200
    summary = client.get('/api/transfer/summary', headers=auth_headers).get_json()
    assert summary['imports_allowed'] is False


def test_a_snapshot_that_cannot_be_applied_is_refused_with_its_reasons(
    client, auth_headers, snapshot
):
    bundle = retamper(json.loads(snapshot), lambda tables: (
        tables['accounts']['columns'].append('reconciled_at'),
        [row.update({'reconciled_at': None}) for row in tables['accounts']['rows']],
    ))

    response = client.post('/api/transfer/import', headers=auth_headers,
                           **upload(json.dumps(bundle).encode(), confirm='replace'))

    assert response.status_code == 409
    assert 'newer version' in response.get_json()['message']


def test_import_leaves_the_database_alone_when_the_file_is_damaged(
    client, auth_headers, snapshot, app
):
    damaged = json.loads(snapshot)
    damaged['tables']['invoices']['rows'][0]['total'] = '1.0000'

    response = client.post('/api/transfer/import', headers=auth_headers,
                           **upload(json.dumps(damaged).encode(), confirm='replace'))

    assert response.status_code == 400
    assert 'checksum' in response.get_json()['message']
    with app.app_context():
        assert Customer.query.count() == 0
