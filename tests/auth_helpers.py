"""Signing in as an administrator, the way a person would.

The suite used to rely on `AUTH_USER`/`AUTH_PASS` minting a token for a username
with no `User` row. That path is gone (S-13), so a test now claims the database
through the real setup endpoint and signs in with the real login endpoint — which
means every test that touches the API also exercises the flow a first-run
installation goes through.
"""

from backend.models.user import User

#: The administrator every test signs in as. Long enough to satisfy the policy.
ADMIN_USERNAME = 'admin'
ADMIN_EMAIL = 'admin@example.com'
ADMIN_PASSWORD = 'Sup3r-Secret-Passphrase!'

#: A second, ordinary member: no administrator rights.
MEMBER_USERNAME = 'member'
MEMBER_EMAIL = 'member@example.com'
MEMBER_PASSWORD = 'Ordinary-Member-Passphrase!'


def setup_payload(username=ADMIN_USERNAME, email=ADMIN_EMAIL, password=ADMIN_PASSWORD):
    return {'username': username, 'email': email, 'password': password}


def ensure_admin(client, username=ADMIN_USERNAME, email=ADMIN_EMAIL,
                 password=ADMIN_PASSWORD):
    """Claim the database, unless it has already been claimed."""
    response = client.get('/api/setup/status')
    if response.status_code == 200 and not response.get_json().get('required'):
        return response

    created = client.post('/api/setup', json=setup_payload(username, email, password))
    assert created.status_code == 201, created.get_json()
    return created


def login(client, username=ADMIN_USERNAME, password=ADMIN_PASSWORD):
    """Sign in and return the whole response."""
    return client.post('/api/auth/login', json={'username': username, 'password': password})


def token_headers(client, username=ADMIN_USERNAME, password=ADMIN_PASSWORD):
    """An `Authorization` header for `username`.

    The administrator is created on the way in when the database is still
    unclaimed, so a test that only needs a token does not have to remember to set
    the installation up first.
    """
    if username == ADMIN_USERNAME and password == ADMIN_PASSWORD:
        ensure_admin(client)
    response = login(client, username, password)
    assert response.status_code == 200, response.get_json()
    return {'Authorization': f"Bearer {response.get_json()['access_token']}"}


def admin_headers(client):
    """Claim the database and return an administrator's headers.

    The one-liner every test module's `auth_headers` fixture delegates to.
    """
    ensure_admin(client)
    return token_headers(client)


def ensure_member(client, app=None):
    """Create an ordinary member account (idempotently) and return its id."""
    from backend.extensions import db

    existing = User.query.filter_by(username=MEMBER_USERNAME).first()
    if existing is not None:
        return existing.id

    member = User(username=MEMBER_USERNAME, email=MEMBER_EMAIL, is_admin=False, is_active=True)
    member.set_password(MEMBER_PASSWORD)
    db.session.add(member)
    db.session.commit()
    return member.id


def member_headers(client):
    """Headers for an ordinary member, creating the account if it is missing."""
    ensure_member(client)
    return token_headers(client, MEMBER_USERNAME, MEMBER_PASSWORD)
