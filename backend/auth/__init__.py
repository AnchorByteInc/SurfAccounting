"""Sign-in, sign-out, token refresh and password recovery.

Everything a caller can reach without a session lives here, which is why this
module holds the three things Part B asks of it:

* **Throttling** (S-04) — a wrong password costs the address an attempt and the
  account a lockout that doubles, so guessing is slow and visible instead of free.
* **Password recovery that survives a database read** (S-05) — only a hash of the
  reset token is stored, it is single-use, it travels in a URL *fragment* (which
  a browser never sends to a server, so it cannot land in an access log or a
  `Referer`), and using it ends every existing session.
* **Session lifecycle** (S-06) — a short access token, a rotating refresh token,
  a `jti` denylist that sign-out writes to, and a `token_version` that a password
  change bumps so every token issued before it stops working.

The bootstrap credential that used to mint a token for a username with no `User`
row is gone (S-13); an installation is claimed through `backend/setup` instead.
"""

import secrets
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request
from flask_jwt_extended import get_jwt
from werkzeug.security import check_password_hash

from ..extensions import db
from ..models.user import User
from ..utils import send_email
from ..utils.audit import record
from ..utils.clock import utcnow
from ..utils.passwords import hash_reset_token, validate_password
from ..utils.throttle import (
    address_is_throttled,
    address_retry_after,
    lockout_seconds,
    record_address_attempt,
)
from ..utils.tokens import decode, issue_tokens, revoke

auth_bp = Blueprint('auth', __name__)

#: How long a password-reset link stays usable.
RESET_TOKEN_TTL = timedelta(hours=1)

#: Checked when the username does not exist, so a missing account and a wrong
#: password take about the same time to answer.
_DUMMY_HASH = (
    'scrypt:32768:8:1$dummy$4a8f4d3a0e0c8a2c9f5f3d1e7b6a5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f'
    '9a8b7c6d5e4f3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b'
)


def _client_address():
    """The address a request came from, preferring the proxy's view of it."""
    return request.headers.get('X-Real-IP') or request.remote_addr


def _throttled_response(message, retry_after):
    response = jsonify({"message": message, "error": "too_many_attempts"})
    response.headers['Retry-After'] = str(max(1, int(retry_after)))
    return response, 429


def _dummy_password_check(password):
    """Spend roughly the time a real hash comparison costs, and fail."""
    check_password_hash(_DUMMY_HASH, password or '')
    return False


def _register_failed_attempt(user):
    """Count a failure against the account and lock it when it runs out."""
    user.failed_login_attempts = (user.failed_login_attempts or 0) + 1
    wait = lockout_seconds(user.failed_login_attempts)
    if wait:
        user.locked_until = utcnow() + timedelta(seconds=wait)
    return wait


def _clear_failed_attempts(user):
    user.failed_login_attempts = 0
    user.locked_until = None


@auth_bp.route('/auth/login', methods=['POST'])
def login():
    data = request.get_json(silent=True) or {}
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    address = _client_address()

    if address_is_throttled(address):
        return _throttled_response(
            "Too many sign-in attempts from this address. Try again shortly.",
            address_retry_after(address),
        )
    record_address_attempt(address)

    # Every audit row this request writes is attributed to the account being
    # attempted, which is the useful answer when reading a failed-login trail.
    g.audit_actor = username or 'unknown'
    g.credential_type = 'password'

    user = User.query.filter_by(username=username).first()
    if user is None:
        _dummy_password_check(password)
        record('login_failed', 'users', None, {'username': username})
        db.session.commit()
        return jsonify({"msg": "Bad username or password"}), 401

    if user.locked_until and user.locked_until > utcnow():
        remaining = (user.locked_until - utcnow()).total_seconds()
        record('login_locked', 'users', user.id, {'username': username})
        db.session.commit()
        return _throttled_response(
            "This account is locked after too many failed attempts. Try again shortly.",
            remaining,
        )

    if not user.check_password(password):
        wait = _register_failed_attempt(user)
        db.session.commit()
        if wait:
            return _throttled_response(
                "This account is locked after too many failed attempts. Try again shortly.",
                wait,
            )
        return jsonify({"msg": "Bad username or password"}), 401

    if not user.is_active:
        record('login_disabled', 'users', user.id, {'username': username})
        db.session.commit()
        return jsonify({"msg": "User account is disabled"}), 403

    _clear_failed_attempts(user)
    user.last_login_at = utcnow()
    access_token, refresh_token = issue_tokens(user)
    payload = user.to_dict()
    db.session.commit()

    return jsonify(
        access_token=access_token,
        refresh_token=refresh_token,
        user=payload,
    ), 200


@auth_bp.route('/auth/refresh', methods=['POST'])
def refresh():
    """Exchange a refresh token for a new pair, spending the one presented.

    Rotation is the point: a refresh token that has been used is on the denylist
    immediately, so a copy of it is worth one exchange and the client that owns
    the session sees the theft the next time it refreshes.
    """
    user = g.current_user
    claims = get_jwt()
    revoke(claims, token_type='refresh')

    access_token, refresh_token = issue_tokens(user)
    db.session.commit()
    return jsonify(access_token=access_token, refresh_token=refresh_token), 200


@auth_bp.route('/auth/logout', methods=['POST'])
def logout():
    """End the session the request was made with."""
    if getattr(g, 'api_key_auth', False):
        # An API key is not a session: it is ended by revoking it, which is an
        # administrator's job (S-07).
        return jsonify({
            "message": "Sign out from a signed-in session. An API key is revoked, not signed out."
        }), 403

    claims = get_jwt()
    revoke(claims, token_type='access')

    # A client that still holds its refresh token can end that half too, so
    # signing out is not merely "forget the access token".
    body = request.get_json(silent=True) or {}
    refresh_claims = decode(body.get('refresh_token'), refresh=True)
    if refresh_claims and refresh_claims.get('sub') == claims.get('sub'):
        revoke(refresh_claims, token_type='refresh')

    from ..models.token import RevokedToken

    RevokedToken.prune_expired()
    db.session.commit()
    return jsonify({"message": "Signed out."}), 200


@auth_bp.route('/auth/change-password', methods=['POST'])
def change_password():
    """Let a signed-in person change their own password (M-17's first half).

    There was no way to do this at all short of the e-mail reset flow. It also
    bumps `token_version`, so changing a password ends the sessions that were
    opened with the old one — including any an attacker is holding.
    """
    if getattr(g, 'api_key_auth', False):
        return jsonify({
            "message": "Change the password from a signed-in session, not an API key."
        }), 403

    user = g.current_user
    data = request.get_json(silent=True) or {}
    current_password = data.get('current_password') or ''
    new_password = data.get('new_password') or ''

    if not user.check_password(current_password):
        return jsonify({"message": "The current password is not correct."}), 400

    try:
        validate_password(new_password, username=user.username, email=user.email)
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    if current_password == new_password:
        return jsonify({"message": "The new password must be different."}), 400

    user.set_password(new_password)
    _clear_failed_attempts(user)
    access_token, refresh_token = issue_tokens(user)
    db.session.commit()

    # The caller's own token was just invalidated by the version bump, so the
    # new pair is what keeps them signed in rather than logging them out.
    return jsonify(
        message="Password changed.",
        access_token=access_token,
        refresh_token=refresh_token,
    ), 200


def _reset_link(raw_token):
    """The link a person clicks, with the token in the fragment (S-05).

    A fragment is never sent to the server, so the token cannot appear in an
    access log, in a proxy log or in the `Referer` of anything the page loads.
    """
    return f"{current_app.config['FRONTEND_URL']}/login#token={raw_token}"


@auth_bp.route('/auth/forgot-password', methods=['POST'])
def forgot_password():
    data = request.get_json(silent=True) or {}
    email = data.get('email')
    user = User.query.filter_by(email=email).first()

    if user:
        raw_token = secrets.token_urlsafe(32)
        user.reset_token_hash = hash_reset_token(raw_token)
        user.reset_token_expiry = utcnow() + RESET_TOKEN_TTL
        db.session.commit()

        reset_link = _reset_link(raw_token)
        subject = "Password Reset Link"
        text = (
            "Hello,\n\nYou requested a password reset for your Surf Accounting account. "
            f"Please use the link below to reset your password:\n\n{reset_link}\n\n"
            f"The link expires in {RESET_TOKEN_TTL.seconds // 60} minutes and can be used "
            "once. If you did not request a password reset, please ignore this email."
        )
        send_email(user.email, subject, text)
        record('password_reset_requested', 'users', user.id, {'email': email})
        db.session.commit()

    # The same answer either way: whether an address is registered is not
    # something an unauthenticated caller gets to ask.
    return jsonify({"msg": "If your email is in our system, you will receive a reset link."}), 200


@auth_bp.route('/auth/reset-password', methods=['POST'])
def reset_password():
    data = request.get_json(silent=True) or {}
    raw_token = (data.get('token') or '').strip()
    new_password = data.get('password')

    if not raw_token:
        return jsonify({"msg": "Invalid or expired token"}), 400

    user = User.query.filter(
        User.reset_token_hash == hash_reset_token(raw_token),
        User.reset_token_expiry > utcnow(),
    ).first()

    if user is None:
        record('password_reset_failed', 'users', None, {'reason': 'invalid_token'})
        db.session.commit()
        return jsonify({"msg": "Invalid or expired token"}), 400

    try:
        validate_password(new_password, username=user.username, email=user.email)
    except ValueError as error:
        return jsonify({"msg": str(error)}), 400

    user.set_password(new_password)
    # Single use: the token is consumed whatever happens next.
    user.reset_token_hash = None
    user.reset_token_expiry = None
    _clear_failed_attempts(user)
    db.session.commit()

    record('password_reset', 'users', user.id, {'username': user.username})
    db.session.commit()
    return jsonify({"msg": "Password has been reset successfully"}), 200


@auth_bp.route('/auth/me', methods=['GET'])
def me():
    """The signed-in identity, so the SPA knows the role it is showing."""
    user = g.current_user
    return jsonify(user.to_dict()), 200


@auth_bp.route('/auth/status', methods=['GET'])
def status():
    return jsonify({"status": "auth blueprint active"}), 200
