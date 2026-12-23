from marshmallow import EXCLUDE, fields, validate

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
        exclude = ('password_hash', 'reset_token_hash', 'reset_token_expiry')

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

    class Meta:
        model = Settings
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

settings_schema = SettingsSchema()
settings_list_schema = SettingsSchema(many=True)
