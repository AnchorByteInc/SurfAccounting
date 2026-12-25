"""Who may do what, and what a credential may do it with (S-02, S-07, S-13, S-14).

`is_admin` existed on the user model and was never consulted: any authenticated
user — or any API key — could create other users *including administrators*, mint
and revoke API keys, and rewrite settings. API keys were unscoped master
credentials on top of that.
"""

from io import BytesIO

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.api_key import ApiKey
from backend.models.user import User
from tests.auth_helpers import (
    ADMIN_PASSWORD,
    MEMBER_PASSWORD,
    MEMBER_USERNAME,
    admin_headers,
    member_headers,
    token_headers,
)

#: The smallest thing the logo upload will accept: the PNG signature followed by
#: filler. The check that matters here is the role, and the upload validates the
#: bytes before it looks at them (S-09), so a real image is not needed.
PNG_BYTES = b'\x89PNG\r\n\x1a\n' + b'\x00' * 32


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
def admin(client):
    return admin_headers(client)


@pytest.fixture
def member(client):
    return member_headers(client)


class TestUserManagementIsAdministratorOnly:
    def test_a_member_cannot_list_users(self, client, member):
        assert client.get('/api/users', headers=member).status_code == 403

    def test_a_member_cannot_create_a_user(self, client, member):
        response = client.post('/api/users', headers=member, json={
            'username': 'eve',
            'email': 'eve@example.com',
            'password': 'An-Ordinary-Passphrase!',
            'is_admin': True,
        })

        assert response.status_code == 403
        assert response.get_json()['error'] == 'admin_required'

    def test_a_member_cannot_promote_themselves(self, client, member, app):
        """The reported privilege escalation: create an admin, then use it."""
        with app.app_context():
            member_id = User.query.filter_by(username=MEMBER_USERNAME).one().id

        response = client.put(f'/api/users/{member_id}', headers=member,
                              json={'is_admin': True})

        assert response.status_code in (403, 405)

        with app.app_context():
            assert User.query.filter_by(username=MEMBER_USERNAME).one().is_admin is False

    def test_a_member_cannot_delete_a_user(self, client, admin, member, app):
        with app.app_context():
            admin_id = User.query.filter_by(username='admin').one().id

        assert client.delete(f'/api/users/{admin_id}', headers=member).status_code == 403

    def test_an_administrator_can_manage_users(self, client, admin):
        created = client.post('/api/users', headers=admin, json={
            'username': 'bookkeeper',
            'email': 'bookkeeper@example.com',
            'password': 'Ledger-Keeper-Passphrase!',
        })
        assert created.status_code == 201

        listed = client.get('/api/users', headers=admin)
        assert listed.status_code == 200
        assert any(user['username'] == 'bookkeeper' for user in listed.get_json())

    def test_the_last_administrator_cannot_be_deleted(self, client, admin, app):
        with app.app_context():
            admin_id = User.query.filter_by(username='admin').one().id

        response = client.delete(f'/api/users/{admin_id}', headers=admin)

        assert response.status_code == 400
        assert 'only administrator' in response.get_json()['message']


class TestConfigurationIsAdministratorOnly:
    def test_a_member_cannot_write_settings(self, client, member):
        response = client.post('/api/settings', headers=member,
                               json={'business_name': 'Not Mine'})

        assert response.status_code == 403

    def test_a_member_can_still_read_the_business_settings(self, client, member):
        """Every page of the SPA needs the branding, so reading stays open."""
        response = client.get('/api/settings', headers=member)

        assert response.status_code == 200

    def test_a_member_cannot_close_a_period(self, client, member):
        response = client.post('/api/accounting_periods', headers=member, json={
            'name': '2026', 'start_date': '2026-01-01', 'end_date': '2026-12-31',
        })

        assert response.status_code == 403

    def test_a_member_cannot_export_the_database(self, client, member):
        assert client.get('/api/transfer/export', headers=member).status_code == 403

    def test_a_member_cannot_replace_the_branding_logo(self, client, member):
        """Branding is configuration, so the upload is administrator-only too.

        The screen that does this is behind `meta.requiresAdmin` in the SPA and
        the settings row it points at refuses a member's write, so the upload that
        writes that row refusing one as well is what makes the UI honest *and* the
        API true. It used to answer `201`: a member could replace the logo on
        every document through the API while the UI told them they may not.
        """
        response = client.post(
            '/api/settings/upload-logo',
            headers=member,
            data={'kind': 'app', 'file': (BytesIO(PNG_BYTES), 'logo.png')},
            content_type='multipart/form-data',
        )

        assert response.status_code == 403
        assert response.get_json()['error'] == 'admin_required'

    def test_an_administrator_can_replace_the_branding_logo(self, client, admin):
        response = client.post(
            '/api/settings/upload-logo',
            headers=admin,
            data={'kind': 'app', 'file': (BytesIO(PNG_BYTES), 'logo.png')},
            content_type='multipart/form-data',
        )

        assert response.status_code == 201, response.get_json()


class TestApiKeysAreAdministratorOnly:
    def test_a_member_cannot_list_keys(self, client, member):
        assert client.get('/api/api-keys', headers=member).status_code == 403

    def test_a_member_cannot_mint_a_key(self, client, member):
        assert client.post('/api/api-keys', headers=member,
                           json={'name': 'mine'}).status_code == 403

    def test_a_key_cannot_list_keys(self, client, admin):
        """A stolen key used to be able to enumerate every other key."""
        created = client.post('/api/api-keys', headers=admin,
                              json={'name': 'integration', 'scopes': ['read', 'write']})
        raw_key = created.get_json()['key']

        response = client.get('/api/api-keys', headers={'Authorization': f'Bearer {raw_key}'})

        assert response.status_code == 403
        assert 'administrator' in response.get_json()['message']

    def test_a_key_cannot_mint_another_key(self, client, admin):
        created = client.post('/api/api-keys', headers=admin,
                              json={'name': 'integration', 'scopes': ['read', 'write']})
        raw_key = created.get_json()['key']

        response = client.post('/api/api-keys', headers={'Authorization': f'Bearer {raw_key}'},
                               json={'name': 'replacement'})

        assert response.status_code == 403


class TestApiKeyScopes:
    def test_a_key_is_read_only_unless_write_was_asked_for(self, client, admin, app):
        created = client.post('/api/api-keys', headers=admin, json={'name': 'reader'})

        assert created.get_json()['scopes'] == ['read']

        with app.app_context():
            assert ApiKey.query.filter_by(name='reader').one().has_scope('write') is False

    def test_a_read_only_key_cannot_write(self, client, admin):
        created = client.post('/api/api-keys', headers=admin, json={'name': 'reader'})
        raw_key = created.get_json()['key']

        response = client.post('/api/customers', headers={'Authorization': f'Bearer {raw_key}'},
                               json={'name': 'Should Not Exist'})

        assert response.status_code == 403
        assert response.get_json()['error'] == 'scope_required'

    def test_a_read_only_key_can_still_read(self, client, admin):
        created = client.post('/api/api-keys', headers=admin, json={'name': 'reader'})
        raw_key = created.get_json()['key']

        response = client.get('/api/customers', headers={'Authorization': f'Bearer {raw_key}'})

        assert response.status_code == 200

    def test_a_write_key_can_write(self, client, admin):
        created = client.post('/api/api-keys', headers=admin,
                              json={'name': 'writer', 'scopes': ['read', 'write']})
        raw_key = created.get_json()['key']

        response = client.post('/api/customers', headers={'Authorization': f'Bearer {raw_key}'},
                               json={'name': 'Written by a key'})

        assert response.status_code == 201

    def test_an_unknown_scope_is_refused(self, client, admin):
        response = client.post('/api/api-keys', headers=admin,
                               json={'name': 'odd', 'scopes': ['read', 'admin']})

        assert response.status_code == 400
        assert 'Unknown scope' in response.get_json()['message']

    def test_a_key_always_has_an_expiry(self, client, admin):
        created = client.post('/api/api-keys', headers=admin, json={'name': 'no-expiry-given'})

        assert created.get_json()['expires_at'] is not None

    def test_an_expiry_in_the_past_is_refused(self, client, admin):
        response = client.post('/api/api-keys', headers=admin, json={
            'name': 'stale', 'expires_at': '2000-01-01T00:00:00',
        })

        assert response.status_code == 400
        assert 'future' in response.get_json()['message']

    def test_a_key_of_a_disabled_user_stops_working(self, client, admin, app):
        created = client.post('/api/api-keys', headers=admin,
                              json={'name': 'theirs', 'scopes': ['read', 'write']})
        raw_key = created.get_json()['key']

        with app.app_context():
            user = User.query.filter_by(username='admin').one()
            user.is_active = False
            db.session.commit()

        response = client.get('/api/customers', headers={'Authorization': f'Bearer {raw_key}'})

        assert response.status_code == 401


class TestPasswordPolicyOnUserCreation:
    def test_a_short_password_is_refused(self, client, admin):
        response = client.post('/api/users', headers=admin, json={
            'username': 'shorty', 'email': 'shorty@example.com', 'password': 'abc',
        })

        assert response.status_code == 400
        assert 'at least' in response.get_json()['message']

    def test_an_empty_password_is_refused(self, client, admin):
        response = client.post('/api/users', headers=admin, json={
            'username': 'empty', 'email': 'empty@example.com', 'password': '',
        })

        assert response.status_code == 400

    def test_an_internal_error_is_not_returned_to_the_caller(self, client, admin):
        """A database message is a schema, not an answer (S-14)."""
        response = client.post('/api/users', headers=admin, json={
            'username': 'admin',
            'email': 'another@example.com',
            'password': 'A-Reasonable-Passphrase!',
        })

        assert response.status_code == 400
        body = response.get_json()
        message = body.get('message') or str(body)
        assert 'UNIQUE' not in message
        assert 'sqlalchemy' not in message.lower()


class TestNoBootstrapCredential:
    def test_the_configured_bootstrap_credentials_are_gone(self, app):
        """A token is never minted for a username with no `User` row (S-13)."""
        assert not hasattr(Config, 'AUTH_USER')
        assert not hasattr(Config, 'AUTH_PASS')

    def test_an_api_key_cannot_be_minted_by_a_phantom_identity(self, client, app):
        """The placeholder user with an empty password hash is gone too."""
        ensure = token_headers(client)  # claims the database
        assert ensure

        with app.app_context():
            users = User.query.all()
            assert len(users) == 1
            assert all(user.password_hash for user in users)

    def test_a_password_is_required_to_sign_in(self, client):
        client.post('/api/setup', json={
            'username': 'admin',
            'email': 'admin@example.com',
            'password': ADMIN_PASSWORD,
        })

        # The bootstrap fallback used to accept these from the environment.
        assert client.post('/api/auth/login', json={
            'username': 'admin', 'password': ADMIN_PASSWORD,
        }).status_code == 200
        assert client.post('/api/auth/login', json={
            'username': 'admin', 'password': 'admin123',
        }).status_code == 401
        assert client.post('/api/auth/login', json={
            'username': MEMBER_USERNAME, 'password': MEMBER_PASSWORD,
        }).status_code == 401
