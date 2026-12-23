"""Who is making this request, for the audit columns that record it.

The period close is the first control in the application that has to say *who*
did it: an accounting period is locked and unlocked by a person, and "closed"
with no name against it is not an audit trail. `current_actor` is the one place
that answers the question for both kinds of credential the API accepts — a JWT,
which carries the username, and an API key, which carries the user it was minted
for.
"""

from flask import g
from flask_jwt_extended import get_jwt_identity
from flask_jwt_extended.exceptions import JWTExtendedException


def current_actor():
    """The identity behind the request: a username, or `api-key:<user id>`.

    Falls back to `"unknown"` rather than raising: an audit column is not worth
    failing a request over, and a request that reached a service has already
    passed the authentication gate.
    """
    if getattr(g, 'api_key_auth', False):
        return f"api-key:{getattr(g, 'api_key_user_id', 'unknown')}"

    try:
        return get_jwt_identity() or 'unknown'
    except JWTExtendedException:
        return 'unknown'
