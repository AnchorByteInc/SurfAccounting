from werkzeug.security import check_password_hash, generate_password_hash

from backend.extensions import db

from .base import BaseModel


class User(db.Model, BaseModel):
    __tablename__ = 'users'

    username = db.Column(db.String(80), unique=True, nullable=False)
    email = db.Column(db.String(120), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    is_active = db.Column(db.Boolean, default=True)
    is_admin = db.Column(db.Boolean, default=False)

    #: Incremented every time the password changes. It travels in the access
    #: token as a claim and is compared on every request, so a password change,
    #: a reset or an administrator forcing a new password ends every session
    #: that was opened with the old one (S-06).
    token_version = db.Column(db.Integer, nullable=False, default=0, server_default='0')

    #: For "forgot password". Only the hash of the token is stored, so the table
    #: cannot be used to reset an account (S-05).
    reset_token_hash = db.Column(db.String(64), nullable=True)
    reset_token_expiry = db.Column(db.DateTime, nullable=True)

    #: Sign-in throttling (S-04). Kept on the row so the lockout is shared by
    #: every worker process and survives a restart.
    failed_login_attempts = db.Column(db.Integer, nullable=False, default=0, server_default='0')
    locked_until = db.Column(db.DateTime, nullable=True)
    last_login_at = db.Column(db.DateTime, nullable=True)

    def set_password(self, password):
        """Store `password` and end every session opened with the old one."""
        self.password_hash = generate_password_hash(password)
        self.token_version = (self.token_version or 0) + 1

    def check_password(self, password):
        return check_password_hash(self.password_hash, password)

    def to_dict(self):
        data = super().to_dict()
        for field in ('password_hash', 'reset_token_hash', 'token_version',
                      'failed_login_attempts', 'locked_until'):
            data.pop(field, None)
        return data
