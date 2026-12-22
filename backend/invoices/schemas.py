from marshmallow import EXCLUDE, ValidationError, fields, post_load, validate, validates

from ..customers.schemas import CustomerSchema
from ..extensions import db, ma
from ..models.account import Account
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
    #: Set by the void endpoint, which is what dates the reversing entry.
    cancelled_date = fields.Date(dump_only=True)
    subtotal = fields.Decimal(dump_only=True)
    tax = fields.Decimal(dump_only=True)
    tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    total = fields.Decimal(dump_only=True)
    balance = fields.Decimal(dump_only=True)
    
    lines = fields.Nested(InvoiceLineSchema, many=True)
    customer = fields.Nested(CustomerSchema, dump_only=True)
    
    class Meta:
        model = Invoice
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

invoice_schema = InvoiceSchema()
invoices_schema = InvoiceSchema(many=True)
invoice_line_schema = InvoiceLineSchema()
invoice_lines_schema = InvoiceLineSchema(many=True)
