from marshmallow import EXCLUDE, fields, validate

from ..extensions import db, ma
from ..models.customer import Customer
from ..utils.schema import OptionalEmail, OptionalString


class CustomerSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    primary_contact_name = OptionalString(validate=validate.Length(max=100))
    email = OptionalEmail()
    phone = OptionalString(validate=validate.Length(max=20))
    website = OptionalString(validate=validate.Length(max=255))
    billing_address = OptionalString()
    shipping_address = OptionalString()
    balance = fields.Decimal(dump_only=True)
    # The currency this customer is invoiced in; invoices default to it.
    currency = fields.String(allow_none=True, validate=validate.Length(equal=3))
    # Their own tax registration number, printed on the invoices we send them
    # (M-15), and the terms and ceiling this customer trades on (M-16).
    tax_id = OptionalString(validate=validate.Length(max=60))
    payment_terms_days = fields.Integer(allow_none=True, validate=validate.Range(min=0, max=365))
    credit_limit = fields.Decimal(allow_none=True, places=4, validate=validate.Range(min=0))

    class Meta:
        model = Customer
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

customer_schema = CustomerSchema()
customers_schema = CustomerSchema(many=True)
