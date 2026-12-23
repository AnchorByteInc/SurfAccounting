from backend.extensions import db
from backend.utils.clock import utcnow

from .base import BaseModel


class RevokedToken(db.Model, BaseModel):
    """A token that was signed correctly but must no longer be accepted (S-06).

    Signing a token makes it valid until it expires, and nothing in the format
    can take that back. A denylist is the smallest thing that can: logout writes
    the token's `jti` here, and `token_in_blocklist_loader` refuses it from then
    on. Rows are only useful until the token would have expired anyway, so
    `prune_expired` clears them out and the table stays small.

    This is the *fast* revocation path for one session. Ending *every* session of
    an account — a password change, a reset, a disabled user — is
    `User.token_version`, which needs no row per token.
    """

    __tablename__ = 'revoked_tokens'

    #: The `jti` claim of the revoked token. Unique, so a replayed logout is a
    #: no-op rather than a second row.
    jti = db.Column(db.String(36), unique=True, nullable=False, index=True)
    #: When the revoked token would have expired on its own.
    expires_at = db.Column(db.DateTime, nullable=False, index=True)
    #: Who the token belonged to, for the record.
    identity = db.Column(db.String(120), nullable=True)
    #: `access` or `refresh`.
    token_type = db.Column(db.String(20), nullable=False, default='access')

    @classmethod
    def revoke(cls, jti, expires_at, identity=None, token_type='access'):
        """Add `jti` to the denylist. Revoking twice is not an error."""
        if not jti or cls.query.filter_by(jti=jti).first() is not None:
            return None

        token = cls(
            jti=jti,
            expires_at=expires_at or utcnow(),
            identity=identity,
            token_type=token_type,
        )
        db.session.add(token)
        return token

    @classmethod
    def is_revoked(cls, jti):
        if not jti:
            return False
        return cls.query.filter_by(jti=jti).first() is not None

    @classmethod
    def prune_expired(cls):
        """Delete entries for tokens that have expired on their own."""
        removed = cls.query.filter(cls.expires_at <= utcnow()).delete(synchronize_session=False)
        return removed or 0
