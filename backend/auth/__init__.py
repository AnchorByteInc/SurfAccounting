"""Sign-in, sign-out, token refresh, password recovery and the second factor.

Everything a caller can reach without a session lives here, which is why this
module holds the four things Part B asks of it:

* **Throttling** (S-04) — a wrong password costs the address an attempt and the
  account a lockout that doubles, so guessing is slow and visible instead of free.
* **Password recovery that survives a database read** (S-05) — only a hash of the
  reset token is stored, it is single-use, it travels in a URL *fragment* (which
  a browser never sends to a server, so it cannot land in an access log or a
  `Referer`), and using it ends every existing session.
* **Session lifecycle** (S-06) — a short access token, a rotating refresh token,
  a `jti` denylist that sign-out writes to, and a `token_version` that a password
  change bumps so every token issued before it stops working.
* **A second factor that is optional on purpose** (M-17) — TOTP (RFC 6238, in
  `utils/totp.py`) with one-time recovery codes. Optional because an installation
  is one small business's books and the person who runs it is the person who signs
  into it: a factor that could not be turned off would mean a lost phone closes
  the ledger until somebody edits the database. Enrolment is deliberately two
  steps — a secret is stored first and `mfa_enabled` only becomes true once a code
  from the device proves the secret arrived — so an abandoned enrolment locks
  nobody out.

Two decisions are worth stating, because they are not obvious from the code.

**The pending token.** A correct password on an account with a second factor mints
an *access token that carries `mfa_pending`*, and the request gate in `app.py`
refuses that token everywhere except `auth.verify_mfa`. The alternative — a
session that simply lacks a claim until the code is checked — would make every
endpoint decide for itself whether a half-signed-in session may do what it is
asking, and the one that answered wrong would be a way past the factor. One claim,
one rule, one place; it expires in five minutes.

**Hashed recovery codes.** A recovery code is a password that works once, so it is
stored the way a password is: the table holds SHA-256 hashes and nothing that can
be turned back into a code. The person who reads the `users` table — or a data
snapshot of it — gets no way in, which is the whole point of a second factor.

The bootstrap credential that used to mint a token for a username with no `User`
row is gone (S-13); an installation is claimed through `backend/setup` instead.
"""

import hmac
import secrets
from datetime import timedelta

from flask import Blueprint, current_app, g, jsonify, request
from flask_jwt_extended import create_access_token, decode_token, get_jwt
from marshmallow import ValidationError
from sqlalchemy import update
from werkzeug.security import check_password_hash

from ..extensions import db
from ..models.user import User
from ..utils import send_email, totp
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
from .schemas import mfa_code_schema, mfa_password_schema, mfa_verify_schema

auth_bp = Blueprint('auth', __name__)

#: How long a password-reset link stays usable.
RESET_TOKEN_TTL = timedelta(hours=1)

#: How long a pending sign-in stays usable (M-17): long enough to find the phone
#: and type six digits, short enough that a token lifted from a request body is
#: worth almost nothing.
MFA_TOKEN_TTL = timedelta(minutes=5)

#: The claim that marks a token as "the password was right, the code is still
#: missing". `app.py` refuses such a token everywhere except `auth.verify_mfa`.
MFA_PENDING_CLAIM = 'mfa_pending'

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


def _refuse(message, status=400):
    """A refusal as this module answers them: one sentence under `message`."""
    return jsonify({"message": message}), status


def _body(schema):
    """`(data, refusal)` for the request body, loaded through `schema`.

    A refusal rather than an exception, so a caller reads it the same way as
    `_second_factor_refusal()` — and one plain sentence rather than marshmallow's
    `{field: [messages]}`, because a caller that has to parse two error shapes for
    one endpoint will only ever parse one of them.
    """
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return None, _refuse("A JSON body is required.")

    try:
        return schema.load(data), None
    except ValidationError as error:
        return None, _refuse(_first_message(error.messages))


def _first_message(messages):
    """The first sentence out of a marshmallow error tree, in plain English."""
    if isinstance(messages, dict):
        for field, value in messages.items():
            detail = _first_message(value)
            if field == '_schema':
                return detail
            label = field.replace('_', ' ')
            if detail == 'Missing data for required field.':
                return f"The {label} is required."
            return f"The {label} is not valid: {detail}"
        return "That request is not valid."
    if isinstance(messages, list) and messages:
        return _first_message(messages[0])
    return str(messages)


def _pending_token(user):
    """A token that says the password was right and the code is still missing.

    It carries the account's `token_version` like any other token, so a password
    change or a reset ends a pending sign-in as well. `verify_mfa` is the one
    place that compares it, because the endpoint is public and the request gate in
    `app.py` therefore never sees this token.
    """
    return create_access_token(
        identity=user.username,
        additional_claims={
            MFA_PENDING_CLAIM: True,
            'token_version': user.token_version or 0,
        },
        expires_delta=MFA_TOKEN_TTL,
    )


def _pending_claims(raw_token):
    """The claims of a valid pending token, or `None`.

    `decode_token` checks the signature and the expiry and raises otherwise. What
    is left to check is that this is a *pending* token at all rather than an
    ordinary access token pasted into the wrong field: an access token would
    otherwise be a way to skip the factor it was already granted.
    """
    if not raw_token:
        return None
    try:
        claims = decode_token(raw_token)
    except Exception:
        return None
    return claims if claims.get(MFA_PENDING_CLAIM) else None


def _second_factor_method(user, code):
    """`'totp'`, `'recovery'` or `None`, spending a recovery code that matched.

    A recovery code is removed from the account the moment it is accepted, so the
    list is a list of chances: eight codes, eight sign-ins. Every stored hash is
    compared in constant time so the loop does not say which position matched.
    """
    if totp.verify(user.mfa_secret, code):
        return 'totp'

    digest = totp.hash_recovery_code(code)
    hashes = user.mfa_recovery_code_hashes()
    expected = digest.encode('ascii')
    matched = None
    for stored in hashes:
        # Bytes on both sides: `compare_digest` raises on a non-ASCII string, and
        # a row that has been edited by hand should be a non-match, not a 500.
        if hmac.compare_digest(str(stored).encode('utf-8'), expected):
            matched = stored
    if matched is None:
        return None

    user.set_mfa_recovery_code_hashes([code_hash for code_hash in hashes
                                       if code_hash != matched])
    return 'recovery'


def _set_mfa_secret(user, secret):
    """Store (or clear) the TOTP secret without copying it into the audit trail.

    `utils.audit` records the field-level before and after of every ORM change and
    redacts the columns it knows hold a secret; `mfa_secret` is not one of them,
    so setting it through the model would put a working second-factor secret into
    `audit_log` — a table an administrator can read at `GET /api/audit-log`, and
    the one place a second factor must never end up. A Core UPDATE leaves no
    attribute history for the hook to describe, so the change is written here and
    described by the audit entry below instead: that a secret was issued for this
    account, never what it is.
    """
    db.session.execute(
        update(User)
        .where(User.id == user.id)
        .values(mfa_secret=secret)
        .execution_options(synchronize_session=False)
    )
    # The in-memory copy is re-read from the row the UPDATE wrote, so the rest of
    # this request — and anything that serialises the account — sees the new value.
    db.session.expire(user)
    record(
        'mfa_secret_issued' if secret else 'mfa_secret_cleared',
        'users',
        user.id,
        {'mfa_secret': 'issued' if secret else None},
    )


def _second_factor_refusal():
    """The response for a second-factor change made with an API key, or `None`.

    A second factor belongs to a person: an API key has no password to prove and
    no authenticator to read a code from. Letting a key enrol or remove one would
    mean a stolen write key could quietly turn the protection off, which is the
    one thing the factor exists to prevent.
    """
    if getattr(g, 'api_key_auth', False):
        return jsonify({
            "message": (
                "Change two-factor authentication from a signed-in session, not an API key."
            )
        }), 403
    return None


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

    # The password was right and the code is missing, so this is not a session
    # yet: the only thing issued is a token that is good for `verify_mfa` and
    # nothing else (M-17). An account with the factor on is challenged even if the
    # stored secret has somehow gone missing, because a factor that quietly stops
    # being asked for is worse than one that needs a recovery code.
    #
    # The failure counter is deliberately *not* cleared here. Clearing it would
    # mean that somebody who already has the password could guess six digits by
    # signing in again after every wrong code, which is the one thing the lockout
    # exists to stop; it is cleared in `verify_mfa`, when the sign-in completes.
    if user.mfa_enabled:
        record('login_mfa_challenge', 'users', user.id, {'username': username})
        db.session.commit()
        return jsonify(
            mfa_required=True,
            mfa_token=_pending_token(user),
            expires_in=int(MFA_TOKEN_TTL.total_seconds()),
        ), 200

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


@auth_bp.route('/auth/mfa/verify', methods=['POST'])
def verify_mfa():
    """The second half of signing in: a pending token and a code for a session.

    Public, because there is no session yet — the caller holds a token that proves
    the password and nothing more. The code is either the six digits the
    authenticator app is showing or one of the recovery codes handed out at
    enrolment, and a recovery code is spent by being used.

    A wrong code is counted exactly the way a wrong password is (S-04): the
    account's failure counter goes up, the lockout doubles, and the per-address
    counter moves too. Six digits is a million possibilities, which is nothing to
    a script and out of reach behind a lockout that doubles from one minute.

    **What this does not do: detect a replayed code.** A code is valid for its own
    thirty-second step plus one either side, so one read off a screen over
    somebody's shoulder works for up to ninety seconds. Closing that needs the
    step that was last accepted stored on the account, which is a column this
    change did not add; what does limit the damage is that the window is short, a
    code only ever travels over TLS in a request body, and the pending token it is
    presented with is good for five minutes.
    """
    data, refusal = _body(mfa_verify_schema)
    if refusal is not None:
        return refusal

    claims = _pending_claims(data['mfa_token'])
    if claims is None:
        return jsonify({
            "message": "That sign-in attempt has expired. Sign in with your password again.",
            "error": "mfa_token_invalid",
        }), 401

    address = _client_address()
    if address_is_throttled(address):
        return _throttled_response(
            "Too many sign-in attempts from this address. Try again shortly.",
            address_retry_after(address),
        )
    record_address_attempt(address)

    user = User.query.filter_by(username=claims.get('sub')).first()
    if (user is None
            or not user.is_active
            or claims.get('token_version', 0) != (user.token_version or 0)):
        # One answer for a token whose account is gone, disabled or has changed
        # its password since: the caller's next move is the same in all three.
        return jsonify({
            "message": "That sign-in attempt has expired. Sign in with your password again.",
            "error": "mfa_token_invalid",
        }), 401

    g.audit_actor = user.username
    g.credential_type = 'password'

    if user.locked_until and user.locked_until > utcnow():
        remaining = (user.locked_until - utcnow()).total_seconds()
        record('login_locked', 'users', user.id, {'username': user.username})
        db.session.commit()
        return _throttled_response(
            "This account is locked after too many failed attempts. Try again shortly.",
            remaining,
        )

    method = _second_factor_method(user, data['code'])
    if method is None:
        wait = _register_failed_attempt(user)
        db.session.commit()
        if wait:
            return _throttled_response(
                "This account is locked after too many failed attempts. Try again shortly.",
                wait,
            )
        return jsonify({
            "message": "That code is not correct. Enter the code the app is showing now."
        }), 400

    _clear_failed_attempts(user)
    user.last_login_at = utcnow()
    access_token, refresh_token = issue_tokens(user)
    payload = user.to_dict()
    # Worth a row of its own: "this sign-in used a recovery code" is the one thing
    # in the trail that says somebody lost their device.
    record('login_mfa', 'users', user.id, {'method': method})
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


@auth_bp.route('/auth/mfa/enroll', methods=['POST'])
def enroll_mfa():
    """Issue a secret for a new authenticator device (M-17).

    The secret is stored and `mfa_enabled` stays false until `confirm` has seen a
    code the device produced from it. That is what makes an abandoned enrolment
    harmless: somebody who scans the QR code and then closes the tab has not
    locked themselves out of their own books, they have simply not turned
    anything on. Enrolling again before confirming replaces the pending secret,
    which is how a half-finished enrolment is restarted.

    This response is the only copy of the secret outside the person's app — it is
    not in `/auth/me`, not in `to_dict()`, and not in the audit trail.
    """
    refusal = _second_factor_refusal()
    if refusal is not None:
        return refusal

    user = g.current_user
    if user.mfa_enabled:
        return _refuse(
            "Two-factor authentication is already on for this account. Turn it off "
            "with your password first if you want to enrol a new device."
        )

    secret = totp.generate_secret()
    _set_mfa_secret(user, secret)
    db.session.commit()

    return jsonify(
        secret=secret,
        otpauth_uri=totp.provisioning_uri(secret, user.username),
        issuer=totp.ISSUER,
        account=user.username,
        message=(
            "Add this secret to your authenticator app, then confirm with the code it "
            "shows. Two-factor authentication is not on until you do."
        ),
    ), 200


@auth_bp.route('/auth/mfa/confirm', methods=['POST'])
def confirm_mfa():
    """Turn the factor on once a code proves the secret reached the device.

    The recovery codes are generated here, stored as hashes, and returned in plain
    text exactly once. No endpoint shows them again, on purpose: a list that can
    be re-read is a list that is only as safe as the session reading it.
    """
    refusal = _second_factor_refusal()
    if refusal is not None:
        return refusal

    user = g.current_user
    data, refusal = _body(mfa_code_schema)
    if refusal is not None:
        return refusal

    if user.mfa_enabled:
        return _refuse(
            "Two-factor authentication is already on for this account. Turn it off "
            "with your password first if you want to enrol a new device."
        )
    if not user.mfa_secret:
        return _refuse(
            "There is no enrolment in progress for this account. Start one, then "
            "confirm with the code your authenticator app shows."
        )
    if not totp.verify(user.mfa_secret, data['code']):
        return _refuse(
            "That code is not correct. Check the clock on the device and enter the "
            "code the app is showing now."
        )

    codes = totp.generate_recovery_codes()
    user.mfa_enabled = True
    user.mfa_enrolled_at = utcnow()
    user.set_mfa_recovery_code_hashes([totp.hash_recovery_code(code) for code in codes])
    db.session.commit()

    return jsonify(
        message=(
            "Two-factor authentication is on. Store these recovery codes somewhere "
            "safe: each one signs you in once, and they will not be shown again."
        ),
        mfa_enabled=True,
        mfa_enrolled_at=user.mfa_enrolled_at.isoformat(),
        recovery_codes=codes,
    ), 200


@auth_bp.route('/auth/mfa/disable', methods=['POST'])
def disable_mfa():
    """Turn the factor off, with the password as proof that the owner asked.

    The session alone is not enough. A session can be taken from a browser that
    was left open, and a second factor exists precisely because the person holding
    the session is not necessarily the person who owns the account — so removing
    it costs the password, which whoever stole the session does not have.

    `token_version` is deliberately not bumped. Nothing about the credentials
    changed in a way another session has to be told about, and ending every
    session here would sign the person out of the browser they are standing in for
    no gain.
    """
    refusal = _second_factor_refusal()
    if refusal is not None:
        return refusal

    user = g.current_user
    data, refusal = _body(mfa_password_schema)
    if refusal is not None:
        return refusal

    if not user.mfa_enabled and not user.mfa_secret:
        return _refuse("Two-factor authentication is not on for this account.")
    if not user.check_password(data['password']):
        return _refuse(
            "That password is not correct. Two-factor authentication was not changed."
        )

    _set_mfa_secret(user, None)
    user.mfa_enabled = False
    user.mfa_enrolled_at = None
    user.set_mfa_recovery_code_hashes([])
    db.session.commit()

    return jsonify(
        message="Two-factor authentication is off. Signing in asks for your password only.",
        mfa_enabled=False,
    ), 200


@auth_bp.route('/auth/mfa/recovery-codes', methods=['POST'])
def regenerate_recovery_codes():
    """Replace the recovery codes, invalidating the ones handed out before.

    The password is required for the same reason as on `disable`: a stolen session
    must not be able to hand itself a fresh set of ways in. The old list is
    replaced rather than extended, so a set that was photographed, e-mailed or
    left in a drawer stops working.
    """
    refusal = _second_factor_refusal()
    if refusal is not None:
        return refusal

    user = g.current_user
    data, refusal = _body(mfa_password_schema)
    if refusal is not None:
        return refusal

    if not user.mfa_enabled:
        return _refuse(
            "Two-factor authentication is not on for this account, so there are no "
            "recovery codes to replace."
        )
    if not user.check_password(data['password']):
        return _refuse(
            "That password is not correct. The recovery codes were not changed."
        )

    codes = totp.generate_recovery_codes()
    user.set_mfa_recovery_code_hashes([totp.hash_recovery_code(code) for code in codes])
    db.session.commit()

    return jsonify(
        message=(
            "New recovery codes. The ones you had no longer work. Store these "
            "somewhere safe: they will not be shown again."
        ),
        recovery_codes=codes,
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
