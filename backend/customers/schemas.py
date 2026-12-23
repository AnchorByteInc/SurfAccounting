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

    class Meta:
        model = Customer
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

customer_schema = CustomerSchema()
customers_schema = CustomerSchema(many=True)
