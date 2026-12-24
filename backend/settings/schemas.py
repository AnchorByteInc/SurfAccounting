from marshmallow import EXCLUDE, ValidationError, fields, post_dump, post_load, validate

from ..extensions import db, ma
from ..models.settings import Settings
from ..models.user import User
from ..utils.schema import OptionalEmail, OptionalString


class UserSchema(ma.SQLAlchemyAutoSchema):
    class Meta:
        model = User
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE
        exclude = (
            'password_hash', 'reset_token_hash', 'reset_token_expiry',
            # The second factor is not part of a user record's payload: the secret
            # is a credential and the recovery codes are password hashes (M-17).
            'mfa_secret', 'mfa_recovery_codes',
        )

    #: The modules this account may write (M-11); `null` means every module. The
    #: column holds JSON text and the API speaks a list of keys, so the two hooks
    #: below translate between them — neither side sees the other's form.
    permissions = fields.Raw(allow_none=True)
    #: The largest amount this account may commit alone; `null` means no limit.
    approval_limit = fields.Decimal(allow_none=True, places=4, validate=validate.Range(min=0))

    @post_load
    def encode_permissions(self, data, **kwargs):
        """Turn the module list into the JSON the column stores.

        An unknown key is refused rather than stored: a permission that matches no
        module would read as "granted" on the screen and enforce nothing, which is
        worse than a typo the caller is told about.
        """
        if not isinstance(data, dict) or 'permissions' not in data:
            return data

        from ..utils.authz import WRITE_MODULES

        modules = data.pop('permissions')
        if modules is None:
            data['permissions'] = None
            return data
        if not isinstance(modules, list):
            raise ValidationError({'permissions': ['Send a list of module keys, or null.']})

        unknown = [module for module in modules if module not in WRITE_MODULES]
        if unknown:
            raise ValidationError({
                'permissions': [
                    f"Unknown module(s): {', '.join(sorted(str(m) for m in unknown))}. "
                    f"Known modules: {', '.join(sorted(WRITE_MODULES))}."
                ]
            })

        data['permissions'] = _encode_modules(modules)
        return data

    @post_dump
    def expand_permissions(self, data, **kwargs):
        """Answer the module list, not the JSON text the column holds."""
        data['permissions'] = _decode_modules(data.get('permissions'))
        return data


def _encode_modules(modules):
    """The JSON text a module list is stored as, or `None` for "every module"."""
    import json

    if modules is None:
        return None
    return json.dumps(sorted({str(module) for module in modules}))


def _decode_modules(raw):
    """The module list a stored value stands for, or `None` for "every module"."""
    import json

    if not isinstance(raw, str):
        return None
    try:
        modules = json.loads(raw)
    except ValueError:
        return None
    return [str(module) for module in modules] if isinstance(modules, list) else None


user_schema = UserSchema()
user_list_schema = UserSchema(many=True)

class SettingsSchema(ma.SQLAlchemyAutoSchema):
    business_name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    # Every field below is optional, so the form may send it blank.
    address = OptionalString()
    city = OptionalString(validate=validate.Length(max=100))
    state = OptionalString(validate=validate.Length(max=100))
    zip = OptionalString(validate=validate.Length(max=20))
    email = OptionalEmail(validate=validate.Length(max=100))
    default_currency = fields.String(validate=validate.Length(equal=3))
    app_logo_url = OptionalString(validate=validate.Length(max=255))
    invoice_logo_url = OptionalString(validate=validate.Length(max=255))

    # What the documents have to carry to be valid invoices (M-15).
    tax_registration_number = OptionalString(validate=validate.Length(max=60))
    payment_terms_days = fields.Integer(validate=validate.Range(min=0, max=365))
    invoice_terms = OptionalString()
    invoice_footer = OptionalString()
    fiscal_year_start_month = fields.Integer(validate=validate.Range(min=1, max=12))

    # The series each document type is numbered in. A prefix is printed on the
    # document and parsed back off it, so it is alphanumeric and carries no
    # separator of its own.
    invoice_number_prefix = fields.String(
        validate=[validate.Length(min=1, max=10), validate.Regexp(r'^[A-Za-z0-9]+$')]
    )
    credit_note_number_prefix = fields.String(
        validate=[validate.Length(min=1, max=10), validate.Regexp(r'^[A-Za-z0-9]+$')]
    )
    quote_number_prefix = fields.String(
        validate=[validate.Length(min=1, max=10), validate.Regexp(r'^[A-Za-z0-9]+$')]
    )
    purchase_order_number_prefix = fields.String(
        validate=[validate.Length(min=1, max=10), validate.Regexp(r'^[A-Za-z0-9]+$')]
    )

    class Meta:
        model = Settings
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

settings_schema = SettingsSchema()
settings_list_schema = SettingsSchema(many=True)
