from marshmallow import EXCLUDE, fields, validate

from ..extensions import db, ma
from ..models.vendor import Vendor


class VendorSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    primary_contact_name = fields.String(allow_none=True, validate=validate.Length(max=100))
    email = fields.Email(allow_none=True)
    phone = fields.String(allow_none=True, validate=validate.Length(max=20))
    address = fields.String(allow_none=True)
    balance = fields.Decimal(dump_only=True)
    # Currency this vendor bills in; new bills default to it.
    currency = fields.String(validate=validate.Regexp(r'^[A-Za-z]{3}$'))

    class Meta:
        model = Vendor
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

vendor_schema = VendorSchema()
vendors_schema = VendorSchema(many=True)
