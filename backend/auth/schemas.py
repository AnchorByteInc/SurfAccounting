"""Request bodies for the second-factor endpoints (M-17).

The five routes take three shapes between them — a pending token with a code, a
code on its own, and a password — and they are declared here rather than read out
of `request.get_json()` by hand so a missing field is answered with the same
sentence whatever the caller sent. Every field is a `String`: a code arrives from
a form, so `123456` may well come as a number, and marshmallow's `String` is what
turns either into the text `totp.verify` compares.

`unknown = EXCLUDE` because the SPA posts whole form objects; a field this version
of the API does not know about is not an error.
"""

from marshmallow import EXCLUDE, Schema, fields, validate

#: Longest code accepted. Six digits or one recovery code (ten characters plus its
#: dash) fit easily; the bound is there so a pathological body is refused before it
#: reaches a hash.
MAX_CODE_LENGTH = 32


class MfaVerifySchema(Schema):
    """`POST /auth/mfa/verify` — the pending token and the code for it."""

    mfa_token = fields.String(required=True, validate=validate.Length(min=1))
    code = fields.String(required=True, validate=validate.Length(min=1, max=MAX_CODE_LENGTH))

    class Meta:
        unknown = EXCLUDE


class MfaCodeSchema(Schema):
    """`POST /auth/mfa/confirm` — one code from the authenticator app."""

    code = fields.String(required=True, validate=validate.Length(min=1, max=MAX_CODE_LENGTH))

    class Meta:
        unknown = EXCLUDE


class MfaPasswordSchema(Schema):
    """`POST /auth/mfa/disable` and `/auth/mfa/recovery-codes` — the password.

    A second factor is removed and its recovery codes are reissued by proving the
    password again, so the body is the same shape for both.
    """

    password = fields.String(required=True, validate=validate.Length(min=1, max=256))

    class Meta:
        unknown = EXCLUDE


mfa_verify_schema = MfaVerifySchema()
mfa_code_schema = MfaCodeSchema()
mfa_password_schema = MfaPasswordSchema()
