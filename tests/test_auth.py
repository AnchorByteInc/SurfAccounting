"""Sign-in, sessions and the first-run setup door.

The suite used to lean on `AUTH_USER`/`AUTH_PASS` minting a token for a username
with no `User` row (S-13). These tests are about the flow that replaced it: an
empty database reports that it needs claiming, the setup screen creates the
administrator with a password the policy accepts, and sign-in is the only way in
afterwards.
"""

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.user import User
from tests.auth_helpers import (
    ADMIN_EMAIL,
    ADMIN_PASSWORD,
    ADMIN_USERNAME,
    ensure_admin,
    login,
    token_headers,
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


def test_login_success(client):
    ensure_admin(client)
    response = login(client)

    assert response.status_code == 200
    body = response.get_json()
    assert body['access_token']
    assert body['refresh_token']
    assert body['user']['username'] == ADMIN_USERNAME


def test_login_failure(client):
    ensure_admin(client)
    response = login(client, password='wrongpassword')

    assert response.status_code == 401
    assert 'access_token' not in response.get_json()


def test_login_with_an_unknown_user_answers_the_same_way(client):
    ensure_admin(client)
    response = login(client, username='nobody', password='whatever-it-is')

    assert response.status_code == 401
    assert response.get_json()['msg'] == 'Bad username or password'


def test_protected_route_without_token(client):
    # /api/customers/status is a protected route
    response = client.get('/api/customers/status')
    assert response.status_code == 401
    assert response.get_json()['msg'] is not None


def test_protected_route_with_valid_token(client):
    headers = token_headers(client)

    response = client.get('/api/customers/status', headers=headers)
    assert response.status_code == 200
    assert response.get_json() == {"status": "customers blueprint active"}


def test_protected_route_with_invalid_token(client):
    response = client.get('/api/customers/status', headers={
        "Authorization": "Bearer invalidtoken"
    })
    assert response.status_code in [401, 422]


def test_public_health_route(client):
    response = client.get('/health')
    assert response.status_code == 200
    assert response.get_json()['status'] == "healthy"


class TestSetup:
    def test_an_empty_database_reports_that_it_needs_setting_up(self, client):
        response = client.get('/api/setup/status')

        assert response.status_code == 200
        assert response.get_json()['required'] is True

    def test_setup_creates_the_first_administrator(self, client, app):
        response = client.post('/api/setup', json={
            'username': ADMIN_USERNAME,
            'email': ADMIN_EMAIL,
            'password': ADMIN_PASSWORD,
        })

        assert response.status_code == 201
        assert response.get_json()['user']['username'] == ADMIN_USERNAME
        assert 'password_hash' not in response.get_json()['user']

        with app.app_context():
            user = User.query.filter_by(username=ADMIN_USERNAME).one()
            assert user.is_admin is True
            assert user.check_password(ADMIN_PASSWORD)
            assert user.token_version == 1

        assert client.get('/api/setup/status').get_json()['required'] is False

    def test_setup_is_refused_once_an_account_exists(self, client):
        ensure_admin(client)

        response = client.post('/api/setup', json={
            'username': 'second',
            'email': 'second@example.com',
            'password': 'Another-Long-Passphrase!',
        })

        assert response.status_code == 409
        assert response.get_json()['error'] == 'already_set_up'

    def test_setup_applies_the_password_policy(self, client):
        response = client.post('/api/setup', json={
            'username': ADMIN_USERNAME,
            'email': ADMIN_EMAIL,
            'password': 'short',
        })

        assert response.status_code == 400
        assert 'at least' in response.get_json()['message']

    def test_setup_refuses_a_password_containing_the_username(self, client):
        response = client.post('/api/setup', json={
            'username': 'admin',
            'email': ADMIN_EMAIL,
            'password': 'admin-and-more-characters',
        })

        assert response.status_code == 400
        assert 'username' in response.get_json()['message']

    def test_setup_requires_an_email_address(self, client):
        response = client.post('/api/setup', json={
            'username': ADMIN_USERNAME,
            'email': '',
            'password': ADMIN_PASSWORD,
        })

        assert response.status_code == 400
        assert 'e-mail' in response.get_json()['message']

    def test_the_setup_route_is_public_but_the_rest_is_not(self, client):
        assert client.get('/api/setup/status').status_code == 200
        assert client.get('/api/users').status_code == 401

    def test_setup_is_throttled_per_address(self, client):
        from backend.utils import throttle

        for _ in range(throttle.ADDRESS_MAX_ATTEMPTS):
            throttle.record_address_attempt('127.0.0.1')

        response = client.post('/api/setup', json={
            'username': ADMIN_USERNAME,
            'email': ADMIN_EMAIL,
            'password': ADMIN_PASSWORD,
        })

        assert response.status_code == 429
        assert response.headers['Retry-After']


class TestSessions:
    def test_the_access_token_carries_a_jti_and_the_session_generation(self, client, app):
        from flask_jwt_extended import decode_token

        ensure_admin(client)
        body = login(client).get_json()

        claims = decode_token(body['access_token'])
        assert claims['jti']
        assert claims['token_version'] == 1

    def test_logout_ends_the_session(self, client):
        headers = token_headers(client)
        assert client.get('/api/customers', headers=headers).status_code == 200

        assert client.post('/api/auth/logout', headers=headers).status_code == 200

        assert client.get('/api/customers', headers=headers).status_code == 401

    def test_a_refresh_token_is_rotated(self, client):
        ensure_admin(client)
        tokens = login(client).get_json()

        first = client.post('/api/auth/refresh', headers={
            'Authorization': f"Bearer {tokens['refresh_token']}"
        })
        assert first.status_code == 200
        rotated = first.get_json()
        assert rotated['refresh_token'] != tokens['refresh_token']

        # The spent refresh token is on the denylist, so a copy of it is worthless.
        replay = client.post('/api/auth/refresh', headers={
            'Authorization': f"Bearer {tokens['refresh_token']}"
        })
        assert replay.status_code == 401

        assert client.get('/api/customers', headers={
            'Authorization': f"Bearer {rotated['access_token']}"
        }).status_code == 200

    def test_an_access_token_is_not_accepted_where_a_refresh_token_belongs(self, client):
        headers = token_headers(client)

        response = client.post('/api/auth/refresh', headers=headers)

        assert response.status_code == 401

    def test_a_password_change_ends_every_other_session(self, client):
        headers = token_headers(client)
        second = token_headers(client)

        changed = client.post('/api/auth/change-password', headers=headers, json={
            'current_password': ADMIN_PASSWORD,
            'new_password': 'A-Different-Passphrase!',
        })
        assert changed.status_code == 200

        # The session that made the change is handed a fresh pair...
        assert client.get('/api/customers', headers={
            'Authorization': f"Bearer {changed.get_json()['access_token']}"
        }).status_code == 200

        # ...and every token issued before it is dead.
        assert client.get('/api/customers', headers=second).status_code == 401

        assert client.get('/api/customers', headers=headers).status_code == 401

    def test_a_disabled_account_is_refused_immediately(self, client, app):
        headers = token_headers(client)

        with app.app_context():
            user = User.query.filter_by(username=ADMIN_USERNAME).one()
            user.is_active = False
            db.session.commit()

        assert client.get('/api/customers', headers=headers).status_code == 401

    def test_the_me_endpoint_reports_the_role(self, client):
        headers = token_headers(client)

        body = client.get('/api/auth/me', headers=headers).get_json()

        assert body['username'] == ADMIN_USERNAME
        assert body['is_admin'] is True


class TestPasswordPolicy:
    def test_a_short_password_is_refused(self, client):
        headers = token_headers(client)

        response = client.post('/api/auth/change-password', headers=headers, json={
            'current_password': ADMIN_PASSWORD,
            'new_password': 'short',
        })

        assert response.status_code == 400
        assert 'at least' in response.get_json()['message']

    def test_a_common_password_is_refused(self, client):
        headers = token_headers(client)

        response = client.post('/api/auth/change-password', headers=headers, json={
            'current_password': ADMIN_PASSWORD,
            'new_password': 'passwordpassword',
        })

        assert response.status_code == 400
        assert 'too common' in response.get_json()['message']

    def test_the_wrong_current_password_is_refused(self, client):
        headers = token_headers(client)

        response = client.post('/api/auth/change-password', headers=headers, json={
            'current_password': 'not-the-password',
            'new_password': 'A-Different-Passphrase!',
        })

        assert response.status_code == 400
        assert 'current password' in response.get_json()['message']

    def test_an_api_key_cannot_change_the_password(self, client):
        headers = token_headers(client)
        created = client.post('/api/api-keys', headers=headers,
                              json={'name': 'integration', 'scopes': ['read', 'write']})
        raw_key = created.get_json()['key']

        response = client.post('/api/auth/change-password', json={
            'current_password': ADMIN_PASSWORD,
            'new_password': 'A-Different-Passphrase!',
        }, headers={'Authorization': f'Bearer {raw_key}'})

        assert response.status_code == 403


class TestPasswordReset:
    def test_the_token_is_stored_as_a_hash(self, client, app, monkeypatch):
        from backend import auth as auth_module

        sent = {}
        monkeypatch.setattr(auth_module, 'send_email',
                            lambda to, subject, text, html=None: sent.update(
                                {'text': text}) or True)

        ensure_admin(client)
        client.post('/api/auth/forgot-password', json={'email': ADMIN_EMAIL})

        raw_token = sent['text'].split('#token=')[1].split()[0]
        with app.app_context():
            user = User.query.filter_by(username=ADMIN_USERNAME).one()
            # The stored value is not the token, so reading the table is not
            # enough to reset an account.
            assert user.reset_token_hash != raw_token
            assert len(user.reset_token_hash) == 64

    def test_the_link_puts_the_token_in_the_fragment(self, client, monkeypatch):
        from backend import auth as auth_module

        sent = {}
        monkeypatch.setattr(auth_module, 'send_email',
                            lambda to, subject, text, html=None: sent.update(
                                {'text': text}) or True)

        ensure_admin(client)
        client.post('/api/auth/forgot-password', json={'email': ADMIN_EMAIL})

        assert '#token=' in sent['text']
        assert '?token=' not in sent['text']

    def test_a_reset_ends_the_sessions_that_existed_before_it(self, client, monkeypatch):
        from backend import auth as auth_module

        sent = {}
        monkeypatch.setattr(auth_module, 'send_email',
                            lambda to, subject, text, html=None: sent.update(
                                {'text': text}) or True)

        headers = token_headers(client)
        client.post('/api/auth/forgot-password', json={'email': ADMIN_EMAIL})
        raw_token = sent['text'].split('#token=')[1].split()[0]

        reset = client.post('/api/auth/reset-password', json={
            'token': raw_token,
            'password': 'A-Brand-New-Passphrase!',
        })
        assert reset.status_code == 200

        assert client.get('/api/customers', headers=headers).status_code == 401

    def test_a_token_can_only_be_used_once(self, client, monkeypatch):
        from backend import auth as auth_module

        sent = {}
        monkeypatch.setattr(auth_module, 'send_email',
                            lambda to, subject, text, html=None: sent.update(
                                {'text': text}) or True)

        ensure_admin(client)
        client.post('/api/auth/forgot-password', json={'email': ADMIN_EMAIL})
        raw_token = sent['text'].split('#token=')[1].split()[0]

        first = client.post('/api/auth/reset-password', json={
            'token': raw_token, 'password': 'A-Brand-New-Passphrase!',
        })
        second = client.post('/api/auth/reset-password', json={
            'token': raw_token, 'password': 'Another-Brand-New-One!',
        })

        assert first.status_code == 200
        assert second.status_code == 400

    def test_a_reset_cannot_set_an_empty_password(self, client, monkeypatch):
        from backend import auth as auth_module

        sent = {}
        monkeypatch.setattr(auth_module, 'send_email',
                            lambda to, subject, text, html=None: sent.update(
                                {'text': text}) or True)

        ensure_admin(client)
        client.post('/api/auth/forgot-password', json={'email': ADMIN_EMAIL})
        raw_token = sent['text'].split('#token=')[1].split()[0]

        response = client.post('/api/auth/reset-password', json={
            'token': raw_token, 'password': '',
        })

        assert response.status_code == 400

    def test_an_unknown_address_is_answered_the_same_way(self, client):
        response = client.post('/api/auth/forgot-password',
                               json={'email': 'nobody@example.com'})

        assert response.status_code == 200
        assert 'you will receive a reset link' in response.get_json()['msg']


class TestLoginThrottling:
    def test_repeated_failures_lock_the_account(self, client):
        ensure_admin(client)

        # The attempt that reaches the limit is the one that locks the account.
        for _ in range(Config.LOGIN_MAX_ATTEMPTS - 1):
            assert login(client, password='wrong').status_code == 401

        locked = login(client, password='wrong')

        assert locked.status_code == 429
        assert locked.headers['Retry-After']

        # ...and the right password does not get in while the lock is on.
        assert login(client).status_code == 429

    def test_the_lock_does_not_leak_into_another_account(self, client, app):
        from tests.auth_helpers import MEMBER_EMAIL, MEMBER_PASSWORD, MEMBER_USERNAME

        ensure_admin(client)
        member = User(username=MEMBER_USERNAME, email=MEMBER_EMAIL, is_admin=False)
        member.set_password(MEMBER_PASSWORD)
        db.session.add(member)
        db.session.commit()

        for _ in range(Config.LOGIN_MAX_ATTEMPTS):
            login(client, username=ADMIN_USERNAME, password='wrong')

        assert login(client, username=MEMBER_USERNAME,
                     password=MEMBER_PASSWORD).status_code == 200

    def test_a_failed_attempt_is_recorded_in_the_trail(self, client, app):
        from backend.models.audit import AuditLog

        ensure_admin(client)
        login(client, password='wrong')

        with app.app_context():
            entries = AuditLog.query.filter_by(entity='users').all()
            assert any(
                'failed_login_attempts' in (entry.changes or '')
                for entry in entries
            )
