"""Issuing, rotating and revoking the two tokens a session consists of (S-06).

A signed token is valid until it expires; the format has no way to take that
back. The session controls therefore live here rather than in the token:

* every token carries a `jti`, so one session can be ended by adding that id to
  the denylist (`models.token.RevokedToken`) — that is what signing out does;
* every token carries the account's `token_version`, and the request gate
  compares it with the row, so a password change or a reset ends *every* session
  of that account at once without writing a row per token;
* the access token is short lived and the refresh token is rotated on use, so a
  stolen refresh token is good for one exchange at most — the legitimate client
  notices its own token was spent and can end the session.
"""

from datetime import UTC, datetime

from flask_jwt_extended import create_access_token, create_refresh_token, decode_token

from ..models.token import RevokedToken


def claims_for(user):
    """The claims every token of `user` carries.

    `token_version` is the session generation; `is_admin` is a convenience for
    the client (the API re-reads the row on every request and never trusts this).
    """
    return {
        'token_version': user.token_version or 0,
        'is_admin': bool(user.is_admin),
    }


def issue_tokens(user):
    """Return `(access_token, refresh_token)` for `user`."""
    claims = claims_for(user)
    identity = user.username
    return (
        create_access_token(identity=identity, additional_claims=claims),
        create_refresh_token(identity=identity, additional_claims=claims),
    )


def expires_at(decoded):
    """The `exp` claim of a decoded token as a naive UTC datetime."""
    expiry = decoded.get('exp')
    if expiry is None:
        return datetime.now(UTC).replace(tzinfo=None)
    if isinstance(expiry, datetime):
        return expiry.astimezone(UTC).replace(tzinfo=None) if expiry.tzinfo else expiry
    return datetime.fromtimestamp(int(expiry), UTC).replace(tzinfo=None)


def revoke(decoded, token_type='access'):
    """Add a decoded token to the denylist."""
    return RevokedToken.revoke(
        decoded.get('jti'),
        expires_at(decoded),
        identity=decoded.get('sub'),
        token_type=token_type,
    )


def decode(raw_token, *, refresh=False):
    """Decode a token without raising, returning `None` when it is not usable.

    `refresh` says which *kind* of token the caller is holding. The two kinds are
    signed the same way, so a token that decodes but is the wrong kind is as
    useless to the caller as one that does not decode at all — and answering
    `None` for both is what the sign-out path relies on.
    """
    if not raw_token:
        return None
    try:
        decoded = decode_token(raw_token, allow_expired=False)
    except Exception:
        return None

    if bool(refresh) != (decoded.get('type') == 'refresh'):
        return None
    return decoded
