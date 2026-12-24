from marshmallow import EXCLUDE, fields, validate

from ..extensions import db, ma
from ..models.vendor import Vendor
from ..utils.schema import OptionalEmail, OptionalString


class VendorSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    primary_contact_name = OptionalString(validate=validate.Length(max=100))
    email = OptionalEmail()
    phone = OptionalString(validate=validate.Length(max=20))
    address = OptionalString()
    balance = fields.Decimal(dump_only=True)
    # Currency this vendor bills in; new bills default to it. Unset (null) means
    # the ledger's own currency, which is what a vendor in the same currency as
    # the books should carry — a hard-coded default would put a yen ledger's
    # bills in dollars.
    currency = fields.String(
        allow_none=True, validate=validate.Regexp(r'^[A-Za-z]{3}$')
    )
    # Their tax registration number, kept for the purchase side of a return
    # (M-15), and the terms and ceiling this vendor trades on (M-16).
    tax_id = OptionalString(validate=validate.Length(max=60))
    payment_terms_days = fields.Integer(allow_none=True, validate=validate.Range(min=0, max=365))
    credit_limit = fields.Decimal(allow_none=True, places=4, validate=validate.Range(min=0))

    class Meta:
        model = Vendor
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

vendor_schema = VendorSchema()
vendors_schema = VendorSchema(many=True)
