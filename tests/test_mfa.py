"""The second factor: enrolment, the two-step sign-in and recovery (M-17).

A password was the only thing between somebody and the whole ledger. These tests
are about the flow that adds the second one, and about the four things that make
it safe to offer:

* **Enrolment is two steps.** The secret is stored first and the factor only
  switches on when a code proves the device received it, so a tab closed halfway
  through enrolment cannot lock anybody out of their own books.
* **A correct password is not a session.** Signing in returns a pending token and
  nothing else, and that token is refused everywhere except the endpoint that
  checks the code — so the factor cannot be skipped by calling the API directly.
* **Recovery codes are single use and stored hashed.** They are the way back in
  when the phone is lost, which means they must not be a second copy of the
  password sitting in the database in the clear.
* **Removing the factor costs the password.** A stolen session must not be able to
  turn off the protection it exists to give.

The codes themselves are computed with `backend.utils.totp`, the same module the
API uses, from the secret the enrolment returned — the tests stand where an
authenticator app stands.
"""

from datetime import timedelta

import pytest
from flask_jwt_extended import create_access_token

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.audit import AuditLog
from backend.models.user import User
from backend.utils import totp
from tests.auth_helpers import ADMIN_PASSWORD, ADMIN_USERNAME, admin_headers, login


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


def _enrol(client, headers):
    """Start an enrolment and return the secret the API handed out."""
    response = client.post('/api/auth/mfa/enroll', headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()['secret']


def _enable(client, headers):
    """Enrol, confirm, and return `(secret, recovery codes)`."""
    secret = _enrol(client, headers)
    confirmed = client.post('/api/auth/mfa/confirm', headers=headers,
                            json={'code': totp.code_for(secret)})
    assert confirmed.status_code == 200, confirmed.get_json()
    return secret, confirmed.get_json()['recovery_codes']


def _pending(client):
    """Sign in with the password only and return the pending body."""
    response = login(client)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _verify(client, mfa_token, code):
    return client.post('/api/auth/mfa/verify',
                       json={'mfa_token': mfa_token, 'code': code})


def _row():
    """The administrator's row, as the database currently holds it."""
    return User.query.filter_by(username=ADMIN_USERNAME).one()


class TestTotp:
    """The algorithm itself, against the vectors RFC 6238 publishes."""

    #: The RFC's seed, `"12345678901234567890"`, in base32 without padding.
    RFC_SEED = 'GEZDGNBVGY3TQOJQGEZDGNBVGY3TQOJQ'

    def test_the_rfc_6238_vectors_for_sha1(self):
        # Six digits, which is the last six of the eight the RFC prints.
        assert totp.code_for(self.RFC_SEED, at=59) == '287082'
        assert totp.code_for(self.RFC_SEED, at=1111111109) == '081804'
        assert totp.code_for(self.RFC_SEED, at=1111111111) == '050471'
        assert totp.code_for(self.RFC_SEED, at=1234567890) == '005924'
        assert totp.code_for(self.RFC_SEED, at=2000000000) == '279037'
        assert totp.code_for(self.RFC_SEED, at=20000000000) == '353130'

    def test_a_secret_is_base32_without_padding(self):
        secret = totp.generate_secret()

        assert len(secret) == 32
        assert '=' not in secret
        assert set(secret) <= set('ABCDEFGHIJKLMNOPQRSTUVWXYZ234567')
        assert secret != totp.generate_secret()

    def test_the_window_absorbs_a_step_of_clock_drift(self):
        secret = totp.generate_secret()
        at = 1_700_000_000

        # The step before and the step after are accepted...
        assert totp.verify(secret, totp.code_for(secret, at=at - 30), at=at)
        assert totp.verify(secret, totp.code_for(secret, at=at + 30), at=at)
        # ...and the one after that is not.
        assert not totp.verify(secret, totp.code_for(secret, at=at + 60), at=at)

    def test_a_code_that_is_not_six_digits_is_refused(self):
        secret = totp.generate_secret()

        assert not totp.verify(secret, '')
        assert not totp.verify(secret, None)
        assert not totp.verify(secret, '12345')
        assert not totp.verify(secret, '1234567')
        assert not totp.verify(secret, 'abcdef')

    def test_a_secret_that_is_not_base32_is_refused_rather_than_raising(self):
        assert not totp.verify('not a secret !!!', '123456')

    def test_the_provisioning_uri_carries_the_issuer_and_the_secret(self):
        secret = totp.generate_secret()
        uri = totp.provisioning_uri(secret, 'admin', 'Surf Accounting')

        assert uri.startswith('otpauth://totp/')
        assert f'secret={secret}' in uri
        assert 'issuer=Surf%20Accounting' in uri
        assert 'algorithm=SHA1' in uri
        assert 'digits=6' in uri
        assert 'period=30' in uri

    def test_recovery_codes_are_readable_and_hash_to_a_stable_value(self):
        codes = totp.generate_recovery_codes(4)

        assert len(codes) == 4
        assert len(set(codes)) == 4
        assert all(len(code) == 11 and code[5] == '-' for code in codes)
        # The formatting is presentation: the same code typed without the dash,
        # in either case, is the same code.
        assert totp.hash_recovery_code(codes[0]) == totp.hash_recovery_code(
            codes[0].replace('-', '').lower()
        )
        assert len(totp.hash_recovery_code(codes[0])) == 64


class TestEnrolment:
    def test_enrolling_returns_a_secret_and_a_provisioning_uri(self, client):
        headers = admin_headers(client)

        response = client.post('/api/auth/mfa/enroll', headers=headers)

        assert response.status_code == 200
        body = response.get_json()
        assert body['secret']
        assert body['otpauth_uri'].startswith('otpauth://totp/')
        assert body['secret'] in body['otpauth_uri']
        assert body['issuer'] == totp.ISSUER
        assert body['account'] == ADMIN_USERNAME

    def test_enrolling_does_not_turn_the_factor_on(self, client, app):
        headers = admin_headers(client)

        _enrol(client, headers)

        with app.app_context():
            user = _row()
            assert user.mfa_secret
            assert user.mfa_enabled is False
            assert user.mfa_recovery_codes is None

        # ...and signing in is still one step, so an abandoned enrolment cannot
        # lock the person out of their own books.
        assert login(client).get_json()['access_token']

    def test_confirming_with_a_wrong_code_is_refused_and_leaves_it_off(self, client, app):
        headers = admin_headers(client)
        _enrol(client, headers)

        response = client.post('/api/auth/mfa/confirm', headers=headers,
                               json={'code': '000000'})

        assert response.status_code == 400
        assert 'not correct' in response.get_json()['message']
        with app.app_context():
            assert _row().mfa_enabled is False

    def test_confirming_without_an_enrolment_is_refused(self, client):
        headers = admin_headers(client)

        response = client.post('/api/auth/mfa/confirm', headers=headers,
                               json={'code': '123456'})

        assert response.status_code == 400
        assert 'no enrolment' in response.get_json()['message']

    def test_confirming_with_the_right_code_turns_it_on_and_returns_codes(self, client, app):
        headers = admin_headers(client)
        secret = _enrol(client, headers)

        response = client.post('/api/auth/mfa/confirm', headers=headers,
                               json={'code': totp.code_for(secret)})

        assert response.status_code == 200
        body = response.get_json()
        assert body['mfa_enabled'] is True
        assert len(body['recovery_codes']) == totp.RECOVERY_CODE_COUNT
        assert 'not be shown again' in body['message']

        with app.app_context():
            user = _row()
            assert user.mfa_enabled is True
            assert user.mfa_enrolled_at is not None

    def test_the_recovery_codes_are_stored_as_hashes(self, client, app):
        headers = admin_headers(client)
        _, codes = _enable(client, headers)

        with app.app_context():
            stored = _row().mfa_recovery_codes

            assert stored
            for code in codes:
                assert code not in stored
                assert totp.hash_recovery_code(code) in stored
            assert len(_row().mfa_recovery_code_hashes()) == len(codes)

    def test_enrolling_again_while_it_is_on_is_refused(self, client):
        headers = admin_headers(client)
        _enable(client, headers)

        response = client.post('/api/auth/mfa/enroll', headers=headers)

        assert response.status_code == 400
        assert 'already on' in response.get_json()['message']

    def test_the_secret_never_reaches_the_audit_trail(self, client, app):
        headers = admin_headers(client)
        secret, _ = _enable(client, headers)

        with app.app_context():
            entries = AuditLog.query.filter_by(entity='users').all()

            assert entries
            # The change is visible — a secret was issued for this account — but
            # not the secret, which would be a working second factor in a table an
            # administrator can read.
            assert any('mfa_secret' in (entry.changes or '') for entry in entries)
            assert all(secret not in (entry.changes or '') for entry in entries)

    def test_the_secret_is_never_serialised(self, client):
        headers = admin_headers(client)
        secret = _enrol(client, headers)

        me = client.get('/api/auth/me', headers=headers).get_json()

        assert 'mfa_secret' not in me
        assert 'mfa_recovery_codes' not in me
        assert secret not in str(me)


class TestTwoStepSignIn:
    def test_signing_in_asks_for_the_second_factor(self, client):
        headers = admin_headers(client)
        _enable(client, headers)

        response = login(client)

        assert response.status_code == 200
        body = response.get_json()
        assert body['mfa_required'] is True
        assert body['mfa_token']
        assert body['expires_in'] == 300
        assert 'access_token' not in body
        assert 'refresh_token' not in body
        assert 'user' not in body

    def test_a_wrong_password_is_still_a_wrong_password(self, client):
        headers = admin_headers(client)
        _enable(client, headers)

        response = login(client, password='not-the-password')

        assert response.status_code == 401
        assert 'mfa_token' not in response.get_json()

    def test_the_pending_token_is_refused_on_an_ordinary_endpoint(self, client):
        headers = admin_headers(client)
        _enable(client, headers)

        pending = _pending(client)['mfa_token']
        response = client.get('/api/customers', headers={
            'Authorization': f'Bearer {pending}'
        })

        assert response.status_code == 401
        assert response.get_json()['error'] == 'mfa_required'

    def test_an_ordinary_access_token_is_not_accepted_as_a_pending_one(self, client):
        headers = admin_headers(client)
        _enable(client, headers)
        access_token = headers['Authorization'].split()[1]

        response = _verify(client, access_token, '123456')

        assert response.status_code == 401
        assert response.get_json()['error'] == 'mfa_token_invalid'

    def test_an_expired_pending_token_is_refused(self, client, app):
        headers = admin_headers(client)
        _enable(client, headers)

        with app.app_context():
            expired = create_access_token(
                identity=ADMIN_USERNAME,
                additional_claims={'mfa_pending': True},
                expires_delta=timedelta(seconds=-1),
            )

        response = _verify(client, expired, '123456')

        assert response.status_code == 401
        assert response.get_json()['error'] == 'mfa_token_invalid'

    def test_verifying_with_a_valid_code_returns_a_working_session(self, client):
        headers = admin_headers(client)
        secret, _ = _enable(client, headers)

        response = _verify(client, _pending(client)['mfa_token'], totp.code_for(secret))

        assert response.status_code == 200
        body = response.get_json()
        assert body['access_token']
        assert body['refresh_token']
        assert body['user']['username'] == ADMIN_USERNAME

        # The tokens are a real session, not just a payload.
        session = {'Authorization': f"Bearer {body['access_token']}"}
        assert client.get('/api/customers', headers=session).status_code == 200
        assert client.post('/api/auth/refresh', headers={
            'Authorization': f"Bearer {body['refresh_token']}"
        }).status_code == 200

    def test_verifying_with_a_wrong_code_is_refused(self, client):
        headers = admin_headers(client)
        _enable(client, headers)

        response = _verify(client, _pending(client)['mfa_token'], '000000')

        assert response.status_code == 400
        assert 'not correct' in response.get_json()['message']
        assert 'access_token' not in response.get_json()

    def test_wrong_codes_are_counted_against_the_account(self, client):
        headers = admin_headers(client)
        _enable(client, headers)

        # The attempt that reaches the limit is the one that locks the account,
        # exactly as a run of wrong passwords would.
        for _ in range(Config.LOGIN_MAX_ATTEMPTS - 1):
            assert _verify(client, _pending(client)['mfa_token'], '000000').status_code == 400

        locked = _verify(client, _pending(client)['mfa_token'], '000000')

        assert locked.status_code == 429
        assert locked.headers['Retry-After']

    def test_signing_in_again_does_not_clear_the_failure_counter(self, client, app):
        headers = admin_headers(client)
        secret, _ = _enable(client, headers)

        _verify(client, _pending(client)['mfa_token'], '000000')
        # A correct password in between must not wipe the count, or six digits
        # could be walked by signing in again after every guess.
        _pending(client)

        with app.app_context():
            assert _row().failed_login_attempts == 1

        assert _verify(client, _pending(client)['mfa_token'],
                       totp.code_for(secret)).status_code == 200
        with app.app_context():
            assert _row().failed_login_attempts == 0


class TestRecoveryCodes:
    def test_a_recovery_code_works_once_and_only_once(self, client):
        headers = admin_headers(client)
        _, codes = _enable(client, headers)

        first = _verify(client, _pending(client)['mfa_token'], codes[0])

        assert first.status_code == 200
        assert first.get_json()['access_token']

        again = _verify(client, _pending(client)['mfa_token'], codes[0])

        assert again.status_code == 400
        assert 'not correct' in again.get_json()['message']

    def test_a_spent_code_is_removed_from_the_account(self, client, app):
        headers = admin_headers(client)
        _, codes = _enable(client, headers)

        _verify(client, _pending(client)['mfa_token'], codes[0])

        with app.app_context():
            stored = _row().mfa_recovery_code_hashes()
            assert len(stored) == len(codes) - 1
            assert totp.hash_recovery_code(codes[0]) not in stored

    def test_regenerating_invalidates_the_old_codes(self, client):
        headers = admin_headers(client)
        _, old_codes = _enable(client, headers)

        response = client.post('/api/auth/mfa/recovery-codes', headers=headers,
                               json={'password': ADMIN_PASSWORD})

        assert response.status_code == 200
        new_codes = response.get_json()['recovery_codes']
        assert new_codes != old_codes

        assert _verify(client, _pending(client)['mfa_token'], old_codes[0]).status_code == 400
        assert _verify(client, _pending(client)['mfa_token'], new_codes[0]).status_code == 200

    def test_regenerating_without_the_password_is_refused(self, client):
        headers = admin_headers(client)
        _, codes = _enable(client, headers)

        response = client.post('/api/auth/mfa/recovery-codes', headers=headers,
                               json={'password': 'not-the-password'})

        assert response.status_code == 400
        assert 'not changed' in response.get_json()['message']
        # The codes that existed before still work.
        assert _verify(client, _pending(client)['mfa_token'], codes[0]).status_code == 200

    def test_regenerating_while_the_factor_is_off_is_refused(self, client):
        headers = admin_headers(client)

        response = client.post('/api/auth/mfa/recovery-codes', headers=headers,
                               json={'password': ADMIN_PASSWORD})

        assert response.status_code == 400
        assert 'not on' in response.get_json()['message']


class TestDisabling:
    def test_disabling_without_a_password_is_refused(self, client, app):
        headers = admin_headers(client)
        _enable(client, headers)

        response = client.post('/api/auth/mfa/disable', headers=headers, json={})

        assert response.status_code == 400
        assert 'password' in response.get_json()['message'].lower()
        with app.app_context():
            assert _row().mfa_enabled is True

    def test_disabling_with_the_wrong_password_is_refused(self, client, app):
        headers = admin_headers(client)
        _enable(client, headers)

        response = client.post('/api/auth/mfa/disable', headers=headers,
                               json={'password': 'not-the-password'})

        assert response.status_code == 400
        assert 'not correct' in response.get_json()['message']
        with app.app_context():
            user = _row()
            assert user.mfa_enabled is True
            assert user.mfa_secret
            assert user.mfa_recovery_code_hashes()

    def test_disabling_with_the_password_turns_it_off(self, client, app):
        headers = admin_headers(client)
        _enable(client, headers)

        response = client.post('/api/auth/mfa/disable', headers=headers,
                               json={'password': ADMIN_PASSWORD})

        assert response.status_code == 200
        assert response.get_json()['mfa_enabled'] is False

        with app.app_context():
            user = _row()
            assert user.mfa_enabled is False
            assert user.mfa_secret is None
            assert user.mfa_recovery_codes is None
            assert user.mfa_enrolled_at is None

        # Signing in is one step again.
        body = login(client).get_json()
        assert body['access_token']
        assert 'mfa_required' not in body

    def test_disabling_while_the_factor_is_off_is_refused(self, client):
        headers = admin_headers(client)

        response = client.post('/api/auth/mfa/disable', headers=headers,
                               json={'password': ADMIN_PASSWORD})

        assert response.status_code == 400
        assert 'not on' in response.get_json()['message']


class TestUnaffectedAccounts:
    def test_an_account_without_the_factor_signs_in_in_one_step(self, client):
        admin_headers(client)

        body = login(client).get_json()

        assert body['access_token']
        assert 'mfa_required' not in body
        assert 'mfa_token' not in body

    def test_an_api_key_cannot_change_the_second_factor(self, client):
        headers = admin_headers(client)
        created = client.post('/api/api-keys', headers=headers,
                              json={'name': 'integration', 'scopes': ['read', 'write']})
        key_headers = {'Authorization': f"Bearer {created.get_json()['key']}"}

        for path in ('/api/auth/mfa/enroll', '/api/auth/mfa/confirm',
                     '/api/auth/mfa/disable', '/api/auth/mfa/recovery-codes'):
            response = client.post(path, headers=key_headers,
                                   json={'code': '123456', 'password': ADMIN_PASSWORD})
            assert response.status_code == 403, path
            assert response.get_json()['message']
