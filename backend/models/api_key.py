import hashlib
import secrets

from backend.extensions import db
from backend.utils.clock import utcnow

from .base import BaseModel

#: The scopes a key can carry. `read` is what an assistant or a dashboard needs;
#: `write` is what it takes to change anything (S-07).
READ_SCOPE = 'read'
WRITE_SCOPE = 'write'
KNOWN_SCOPES = (READ_SCOPE, WRITE_SCOPE)

#: What a key gets when the caller does not say. Least privilege: a key minted
#: for an AI assistant to read the ledger should not be able to pay an invoice,
#: so writing has to be asked for.
DEFAULT_SCOPES = (READ_SCOPE,)

#: Keys are created with an expiry rather than without one. A credential that
#: never expires is one that is still valid long after the integration that used
#: it was forgotten.
DEFAULT_EXPIRY_DAYS = 365


class ApiKey(db.Model, BaseModel):
    __tablename__ = 'api_keys'

    #: Every API key starts with this prefix. It is what lets a bearer token be
    #: recognised as an API key instead of a JWT access token, both of which
    #: travel in the `Authorization` header.
    KEY_PREFIX = 'sk_'

    name = db.Column(db.String(100), nullable=False)
    key_prefix = db.Column(db.String(8), nullable=False)
    key_hash = db.Column(db.String(64), unique=True, nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    #: Comma-separated subset of `KNOWN_SCOPES`. A column rather than a table:
    #: there are two scopes and they are read on every request.
    scopes = db.Column(db.String(100), nullable=False, default=','.join(DEFAULT_SCOPES),
                       server_default=','.join(DEFAULT_SCOPES))
    last_used_at = db.Column(db.DateTime, nullable=True)
    expires_at = db.Column(db.DateTime, nullable=True)
    created_by = db.Column(db.Integer, db.ForeignKey('users.id'), nullable=False)

    creator = db.relationship('User', backref='api_keys')

    @staticmethod
    def generate_key():
        """Generate a new API key. Returns (raw_key, prefix, hash)."""
        raw_key = f"{ApiKey.KEY_PREFIX}{secrets.token_hex(32)}"
        prefix = raw_key[:8]
        key_hash = hashlib.sha256(raw_key.encode()).hexdigest()
        return raw_key, prefix, key_hash

    @staticmethod
    def hash_key(raw_key):
        """Hash a raw API key for lookup."""
        return hashlib.sha256(raw_key.encode()).hexdigest()

    @staticmethod
    def extract_bearer_token(authorization_header):
        """Return the credentials of a ``Bearer`` Authorization header.

        API keys are bearer credentials, so clients present them as
        ``Authorization: Bearer sk_...`` — the same header, and the same
        challenge, as a JWT access token. Returns ``None`` when the header is
        missing or uses another scheme.
        """
        if not authorization_header:
            return None
        scheme, _, credentials = authorization_header.partition(' ')
        if scheme.lower() != 'bearer':
            return None
        return credentials.strip() or None

    @staticmethod
    def looks_like_key(value):
        """Whether ``value`` is an API key rather than some other bearer token."""
        return bool(value) and value.startswith(ApiKey.KEY_PREFIX)

    @staticmethod
    def normalise_scopes(scopes):
        """Validate and order a caller-supplied scope list.

        Raises `ValueError` for a scope this application does not have, so a
        typo cannot produce a key that quietly does less (or more) than intended.
        """
        if scopes is None:
            return list(DEFAULT_SCOPES)
        if isinstance(scopes, str):
            scopes = [part for part in scopes.split(',') if part.strip()]

        cleaned = []
        for scope in scopes:
            name = str(scope).strip().lower()
            if not name:
                continue
            if name not in KNOWN_SCOPES:
                raise ValueError(
                    f"Unknown scope '{scope}'. Known scopes: {', '.join(KNOWN_SCOPES)}."
                )
            if name not in cleaned:
                cleaned.append(name)

        return cleaned or list(DEFAULT_SCOPES)

    @property
    def scope_list(self):
        """The scopes this key carries, as a list."""
        return [part.strip() for part in (self.scopes or '').split(',') if part.strip()]

    def has_scope(self, scope):
        """Whether this key was minted with `scope`."""
        return scope in self.scope_list

    @classmethod
    def authenticate(cls, raw_key):
        """Return the key matching ``raw_key`` when it may be used, else ``None``.

        A returned key has had its ``last_used_at`` stamped; the caller commits
        the session, so the audit timestamp lands together with whatever else
        the request writes.
        """
        if not raw_key:
            return None
        api_key = cls.query.filter_by(key_hash=cls.hash_key(raw_key)).first()
        if api_key is None or not api_key.is_valid:
            return None
        api_key.last_used_at = utcnow()
        return api_key

    @property
    def is_expired(self):
        if self.expires_at is None:
            return False
        return utcnow() > self.expires_at

    @property
    def is_valid(self):
        return self.is_active and not self.is_expired

    def to_dict(self):
        data = super().to_dict()
        data['is_expired'] = self.is_expired
        data['scopes'] = self.scope_list
        if 'key_hash' in data:
            del data['key_hash']
        return data
