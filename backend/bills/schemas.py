from marshmallow import EXCLUDE, ValidationError, fields, post_load, validate, validates

from ..extensions import db, ma
from ..models.account import Account
from ..models.bill import Bill, BillLine
from ..models.document import RATE_SOURCES
from ..models.tax import Tax
from ..models.vendor import Vendor
from ..taxes.schemas import TaxSchema
from ..vendors.schemas import VendorSchema


class BillLineSchema(ma.SQLAlchemyAutoSchema):
    line_total = fields.Decimal(dump_only=True)
    bill_id = fields.Integer(required=False, allow_none=True)
    item_id = fields.Integer(required=False, allow_none=True)
    account_id = fields.Integer(required=True)
    taxes = fields.Nested(TaxSchema, many=True, dump_only=True)
    tax_ids = fields.List(fields.Integer(), load_only=True)
    
    class Meta:
        model = BillLine
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("bill_id")
    def validate_bill_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Bill, value):
            raise ValidationError("Bill does not exist")

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Account, value):
            raise ValidationError("Account does not exist")

    @post_load
    def handle_taxes(self, data, **kwargs):
        tax_ids = data.pop('tax_ids', None)
        if tax_ids is not None:
            data['taxes'] = Tax.query.filter(Tax.id.in_(tax_ids)).all()
        return data

class BillSchema(ma.SQLAlchemyAutoSchema):
    bill_number = fields.String(required=True, validate=validate.Length(min=1, max=50))
    #: Owned by the lifecycle endpoints (`/post`, `/void`); see `InvoiceSchema`.
    status = fields.String(dump_only=True)
    #: Optional: a bill left without one falls due on the vendor's payment terms,
    #: counted from its issue date (M-16).
    due_date = fields.Date(required=False, allow_none=True)
    notes = fields.String(required=False, allow_none=True)
    #: Set by the void endpoint, which is what dates the reversing entry.
    cancelled_date = fields.Date(dump_only=True)
    subtotal = fields.Decimal(dump_only=True)
    tax = fields.Decimal(dump_only=True)
    tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    # The same breakdown in the document's own currency, for the printed
    # document: a customer's invoice has to add up in the customer's unit.
    currency_tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    total = fields.Decimal(dump_only=True)
    balance = fields.Decimal(dump_only=True)

    # A bill is entered in the currency the vendor bills in; the totals above are
    # the same amounts converted to the ledger's currency.
    currency = fields.String(validate=validate.Regexp(r'^[A-Za-z]{3}$'))
    exchange_rate = fields.Decimal(as_string=True, allow_none=True)
    rate_source = fields.String(validate=validate.OneOf(RATE_SOURCES))
    rate_date = fields.Date(allow_none=True)
    currency_subtotal = fields.Decimal(dump_only=True)
    currency_tax = fields.Decimal(dump_only=True)
    currency_total = fields.Decimal(dump_only=True)
    #: The currency the converted totals above are kept in, for display.
    base_currency = fields.String(dump_only=True)
    
    lines = fields.Nested(BillLineSchema, many=True)
    #: The vendor the bill is from, nested so a screen can name it — the list, the
    #: form and the printed document all ask "who billed us" — without fetching
    #: every vendor separately. Mirrors `InvoiceSchema.customer`.
    vendor = fields.Nested(VendorSchema, dump_only=True)

    class Meta:
        model = Bill
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("exchange_rate")
    def validate_exchange_rate(self, value, **kwargs):
        # A draft may be saved before the rate is known; approval refuses to post
        # a foreign bill without one (see `bill_service.post_bill`).
        if value is not None and value <= 0:
            raise ValidationError("Exchange rate must be greater than 0")

    @validates("vendor_id")
    def validate_vendor_id(self, value, **kwargs):
        """Refuse a bill from a vendor that does not exist.

        The same rule the line's `account_id` gets: the foreign key would refuse
        the row at INSERT, which surfaces as a database error rather than as a
        sentence the caller can act on (see `InvoiceSchema.validate_customer_id`).
        """
        if value is None:
            return
        if not db.session.get(Vendor, value):
            raise ValidationError("Vendor does not exist")

bill_schema = BillSchema()
bills_schema = BillSchema(many=True)
bill_line_schema = BillLineSchema()
bill_lines_schema = BillLineSchema(many=True)
