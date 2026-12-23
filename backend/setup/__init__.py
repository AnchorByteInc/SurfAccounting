"""First-run setup: the administrator's password is chosen, never shipped (S-01).

The application used to seed `admin` / `admin123` and the container seeded it by
default, so every fresh `docker compose up` came up with a published password and
nothing forced a change. Printing a generated password to the log is not much
better: a log is a file that gets pasted into a support ticket.

So there is no seeded account at all. A database with no users reports
`required: true` here, the SPA sends the person who opens it to a setup screen,
and the account is created with the password they choose — which is then subject
to the same policy as every other password (`utils.passwords`). Once one user
exists this endpoint refuses everything, so it is a first-run door and not a
second front door.

For a deployment that has to be provisioned without a browser, the same thing is
`scripts/create_admin.py`.
"""

from flask import Blueprint, current_app, g, jsonify, request

from ..extensions import db
from ..models.user import User
from ..utils.passwords import validate_password
from ..utils.throttle import (
    address_is_throttled,
    address_retry_after,
    record_address_attempt,
)

setup_bp = Blueprint('setup', __name__)

#: The username the setup screen offers when none is given.
DEFAULT_USERNAME = 'admin'


def setup_is_required():
    """Whether this database still has to be claimed.

    One query, and the one definition the API, the SPA and the tests share.
    """
    return User.query.count() == 0


def _username_taken(username):
    return User.query.filter_by(username=username).first() is not None


def _email_taken(email):
    return User.query.filter_by(email=email).first() is not None


@setup_bp.route('/setup/status', methods=['GET'])
def setup_status():
    """Whether the first-run screen has to be shown. Public by design.

    It answers one boolean about an empty database; there is nothing to protect
    until an account exists, and the SPA needs it before it has a token.
    """
    return jsonify({
        "required": setup_is_required(),
        "default_username": DEFAULT_USERNAME,
    }), 200


@setup_bp.route('/setup', methods=['POST'])
def complete_setup():
    """Create the first administrator account."""
    if not setup_is_required():
        return jsonify({
            "message": "This installation has already been set up.",
            "error": "already_set_up",
        }), 409

    # The setup screen is public, so it is also a login-shaped thing an
    # unauthenticated caller can hammer. One address gets a handful of tries.
    address = request.headers.get('X-Real-IP') or request.remote_addr
    if address_is_throttled(address):
        response = jsonify({
            "message": "Too many attempts. Try again in a few minutes.",
            "error": "too_many_attempts",
        })
        response.headers['Retry-After'] = str(address_retry_after(address))
        return response, 429
    record_address_attempt(address)

    data = request.get_json(silent=True) or {}
    username = (data.get('username') or DEFAULT_USERNAME).strip()
    email = (data.get('email') or '').strip()
    password = data.get('password')

    if not username:
        return jsonify({"message": "A username is required."}), 400
    if not email or '@' not in email:
        return jsonify({"message": "A valid e-mail address is required."}), 400
    if _username_taken(username) or _email_taken(email):
        return jsonify({
            "message": "That username or e-mail address is already in use.",
        }), 400

    try:
        validate_password(password, username=username, email=email)
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    admin = User(
        username=username,
        email=email,
        is_admin=True,
        is_active=True,
    )
    admin.set_password(password)

    # The request carries no credential yet, so the trail is told who this is:
    # the row that creates the account then names the person who claimed the
    # installation rather than "system".
    g.audit_actor = username
    g.credential_type = 'none'
    db.session.add(admin)

    try:
        db.session.commit()
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not create the first administrator")
        # The likeliest cause is the race this endpoint cannot fully close: two
        # setup requests arriving at once, both seeing an empty table.
        return jsonify({
            "message": "This installation has already been set up.",
            "error": "already_set_up",
        }), 409

    return jsonify({
        "user": admin.to_dict(),
        "message": "Setup complete. Sign in with the password you chose.",
    }), 201
