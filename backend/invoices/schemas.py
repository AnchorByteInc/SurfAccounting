from marshmallow import EXCLUDE, ValidationError, fields, post_load, validate, validates

from ..customers.schemas import CustomerSchema
from ..extensions import db, ma
from ..models.account import Account
from ..models.customer import Customer
from ..models.document import RATE_SOURCES
from ..models.invoice import Invoice, InvoiceLine
from ..models.tax import Tax
from ..taxes.schemas import TaxSchema


class InvoiceLineSchema(ma.SQLAlchemyAutoSchema):
    line_total = fields.Decimal(dump_only=True)
    invoice_id = fields.Integer(required=False, allow_none=True)
    item_id = fields.Integer(required=False, allow_none=True)
    account_id = fields.Integer(required=True)
    taxes = fields.Nested(TaxSchema, many=True, dump_only=True)
    tax_ids = fields.List(fields.Integer(), load_only=True)
    
    class Meta:
        model = InvoiceLine
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("invoice_id")
    def validate_invoice_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Invoice, value):
            raise ValidationError("Invoice does not exist")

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
        # Record which fields the caller actually supplied so the item-default
        # pre-fill in models/invoice.py can tell "field omitted" apart from
        # "field intentionally emptied" (e.g. a user unticking the taxes a line
        # inherited from its item).
        data['explicit_fields'] = frozenset(data)
        return data

class InvoiceSchema(ma.SQLAlchemyAutoSchema):
    invoice_number = fields.String(required=False, allow_none=True, validate=validate.Length(max=50))
    #: Owned by the lifecycle endpoints (`/post`, `/send`, `/mark-paid`, `/void`),
    #: which validate the change and keep the ledger in step. Loadable here, a
    #: `PUT {"status": "approved"}` would post an invoice with no date, line or
    #: payment validation at all (F-02).
    status = fields.String(dump_only=True)
    notes = fields.String(required=False, allow_none=True)
    #: Optional: an invoice left without one falls due on the customer's payment
    #: terms, counted from its issue date (M-16).
    due_date = fields.Date(required=False, allow_none=True)
    #: Set by the void endpoint, which is what dates the reversing entry.
    cancelled_date = fields.Date(dump_only=True)
    # The currency the customer was billed in, and the rate it is converted at.
    # An invoice is entered in the currency its customer is billed in; the totals
    # above are the same amounts converted to the ledger's currency.
    currency = fields.String(validate=validate.Regexp(r'^[A-Za-z]{3}$'))
    exchange_rate = fields.Decimal(as_string=True, allow_none=True)
    rate_source = fields.String(validate=validate.OneOf(RATE_SOURCES))
    rate_date = fields.Date(allow_none=True)
    currency_subtotal = fields.Decimal(dump_only=True)
    currency_tax = fields.Decimal(dump_only=True)
    currency_total = fields.Decimal(dump_only=True)
    subtotal = fields.Decimal(dump_only=True)
    tax = fields.Decimal(dump_only=True)
    tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    # The same breakdown in the document's own currency, for the printed
    # document: a customer's invoice has to add up in the customer's unit.
    currency_tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    total = fields.Decimal(dump_only=True)
    balance = fields.Decimal(dump_only=True)
    #: The currency the converted totals above are kept in, for display.
    base_currency = fields.String(dump_only=True)
    
    lines = fields.Nested(InvoiceLineSchema, many=True)
    customer = fields.Nested(CustomerSchema, dump_only=True)
    
    class Meta:
        model = Invoice
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("customer_id")
    def validate_customer_id(self, value, **kwargs):
        """Refuse an invoice for a customer that does not exist.

        The same rule the line's `account_id` gets, and for the same reason: the
        foreign key would refuse the row at INSERT, which surfaces as a database
        error rather than as a sentence the caller can act on — and it is the one
        check the MCP tool used to make by hand, so leaving it to the constraint
        would have made the two doors disagree (Q-03).
        """
        if value is None:
            return
        if not db.session.get(Customer, value):
            raise ValidationError("Customer does not exist")

invoice_schema = InvoiceSchema()
invoices_schema = InvoiceSchema(many=True)
invoice_line_schema = InvoiceLineSchema()
invoice_lines_schema = InvoiceLineSchema(many=True)
