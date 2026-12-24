import json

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

    #: The modules this account may *write* (M-11). Stored as a JSON list of the
    #: keys in `utils.authz.WRITE_MODULES`; `NULL` means every module, which is
    #: what every account had before permissions existed, so an installation
    #: upgrading into this column keeps working unchanged. An administrator is
    #: never restricted — the role is the wider grant, not a module of its own.
    permissions = db.Column(db.Text, nullable=True)

    #: The largest amount this account may commit on its own (M-11): posting a
    #: document, recording a payment or posting a journal entry above it needs an
    #: administrator. `NULL` means no limit.
    approval_limit = db.Column(db.Numeric(precision=20, scale=4), nullable=True)

    #: The second factor (M-17). The secret is stored in the clear — it has to be
    #: readable to check a code — but it is never serialised, and it is only ever
    #: returned once, to the person enrolling. `mfa_enabled` is separate from the
    #: secret so an enrolment that was never confirmed cannot lock anyone out.
    mfa_secret = db.Column(db.String(64), nullable=True)
    mfa_enabled = db.Column(db.Boolean, nullable=False, default=False, server_default='0')
    #: JSON list of SHA-256 hashes of the one-time recovery codes. Hashed, because
    #: a recovery code is a password by another name.
    mfa_recovery_codes = db.Column(db.Text, nullable=True)
    mfa_enrolled_at = db.Column(db.DateTime, nullable=True)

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

    def permission_list(self):
        """The module keys this account may write, or `None` for every module."""
        if self.is_admin or self.permissions is None:
            return None
        try:
            modules = json.loads(self.permissions)
        except (TypeError, ValueError):
            return None
        if not isinstance(modules, list):
            return None
        return [str(module) for module in modules]

    def set_permissions(self, modules):
        """Restrict this account to `modules`, or to everything when `None`."""
        if modules is None:
            self.permissions = None
            return
        self.permissions = json.dumps(sorted({str(module) for module in modules}))

    def can_write(self, module):
        """Whether this account may change `module` (M-11).

        An administrator may write everything: the role is what makes somebody
        responsible for the installation, and a per-module grant cannot be wider
        than it.
        """
        if self.is_admin:
            return True
        modules = self.permission_list()
        return modules is None or module in modules

    def approval_limit_value(self):
        """The largest amount this account may commit alone, or `None` for any."""
        if self.is_admin or self.approval_limit is None:
            return None
        return self.approval_limit

    def may_commit(self, amount):
        """Whether this account may commit `amount` without an administrator."""
        limit = self.approval_limit_value()
        if limit is None or amount is None:
            return True
        from decimal import Decimal

        return Decimal(str(amount)) <= Decimal(str(limit))

    def mfa_recovery_code_hashes(self):
        """The hashes of the recovery codes that have not been used yet."""
        if not self.mfa_recovery_codes:
            return []
        try:
            codes = json.loads(self.mfa_recovery_codes)
        except (TypeError, ValueError):
            return []
        return [str(code) for code in codes] if isinstance(codes, list) else []

    def set_mfa_recovery_code_hashes(self, hashes):
        """Store the recovery code hashes, or clear them when `hashes` is empty."""
        self.mfa_recovery_codes = json.dumps(list(hashes)) if hashes else None

    def to_dict(self):
        data = super().to_dict()
        for field in ('password_hash', 'reset_token_hash', 'token_version',
                      'failed_login_attempts', 'locked_until', 'mfa_secret',
                      'mfa_recovery_codes'):
            data.pop(field, None)
        return data
