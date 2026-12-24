"""API key management.

A key is a credential an integration holds on somebody's behalf, so it is
deliberately weaker than a session (S-07):

* it carries **scopes** — `read` by default, `write` when it was asked for — and
  a request that changes anything is refused for a key without `write`;
* it always has an **expiry**, because a credential that never expires outlives
  the integration it was minted for;
* it can only be created, listed and revoked by an **administrator signed in with
  their own session**, never by another key. Key management through a key was how
  a stolen key could mint itself a replacement.

Every write the key makes is attributed to it in the audit trail by its id, so
"which integration did this" is answerable.
"""

from datetime import datetime, timedelta

from flask import Blueprint, g, jsonify, request

from ..extensions import db
from ..models.api_key import DEFAULT_EXPIRY_DAYS, ApiKey
from ..utils.clock import utcnow

api_keys_bp = Blueprint('api_keys', __name__)


@api_keys_bp.route('/api-keys', methods=['GET'])
def list_api_keys():
    """Every key on the installation, newest first, as a bare array.

    Deliberately not paginated (Q-01): the screen is an administrator's list of
    the credentials that exist, which is a handful by nature, and the SPA reads
    the array itself. There is no query parameter here that could be turned into
    a request for more rows than this already answers with.
    """
    keys = ApiKey.query.order_by(ApiKey.created_at.desc()).all()
    return jsonify([k.to_dict() for k in keys]), 200


def _parse_expiry(data):
    """The expiry for a new key: the one asked for, or a year from now."""
    raw = data.get('expires_at')
    if not raw:
        return utcnow() + timedelta(days=DEFAULT_EXPIRY_DAYS)

    try:
        expires_at = datetime.fromisoformat(str(raw).replace('Z', '+00:00'))
    except (ValueError, TypeError) as error:
        raise ValueError("Invalid expires_at format. Use ISO format.") from error

    # A key that is already expired when it is created is a mistake, not a
    # configuration.
    comparable = expires_at.replace(tzinfo=None) if expires_at.tzinfo else expires_at
    if comparable <= utcnow():
        raise ValueError("The expiry of a new key has to be in the future.")
    return expires_at


@api_keys_bp.route('/api-keys', methods=['POST'])
def create_api_key():
    data = request.get_json(silent=True) or {}
    if not data.get('name'):
        return jsonify({"message": "Name is required"}), 400

    try:
        scopes = ApiKey.normalise_scopes(data.get('scopes'))
        expires_at = _parse_expiry(data)
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    raw_key, prefix, key_hash = ApiKey.generate_key()

    api_key = ApiKey(
        name=data['name'],
        key_prefix=prefix,
        key_hash=key_hash,
        scopes=','.join(scopes),
        created_by=g.current_user.id,
        expires_at=expires_at,
    )
    db.session.add(api_key)
    # The audit hook records the insert — the key, the scopes and who minted it —
    # so there is no second row to write here.
    db.session.commit()

    result = api_key.to_dict()
    # Return the raw key only on creation — it cannot be retrieved later, and it
    # is handed over in the response body rather than in a URL (S-15).
    result['key'] = raw_key

    return jsonify(result), 201


@api_keys_bp.route('/api-keys/<int:id>', methods=['DELETE'])
def revoke_api_key(id):
    api_key = db.get_or_404(ApiKey, id)
    api_key.is_active = False
    # The audit hook records the change (`is_active: [true, false]`) against the
    # administrator who made it, so revoking needs no row of its own.
    db.session.commit()
    return jsonify({"message": "API key revoked"}), 200
