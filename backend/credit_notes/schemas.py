"""Serialisation for credit notes and their lines.

Mirrors `backend/invoices/schemas.py`, because a credit note is a document of the
same shape as an invoice: a header with a number, a date and a currency, priced
lines that carry taxes, and a customer. What differs is what the caller may set.
The status is owned by the lifecycle endpoints (`/post`, `/apply`, `/void`), so it
is dump-only here; the number is assigned by the model unless the caller supplies
one; and the balance is derived, never written.

Money leaves the API as a string, like every other amount in the application, so a
total cannot be rounded on the way through JSON (F-18).
"""

from marshmallow import EXCLUDE, ValidationError, fields, post_load, validate, validates

from ..customers.schemas import CustomerSchema
from ..extensions import db, ma
from ..models.account import Account
from ..models.credit_note import CreditNote, CreditNoteLine
from ..models.customer import Customer
from ..models.document import RATE_SOURCES
from ..models.item import Item
from ..models.tax import Tax
from ..taxes.schemas import TaxSchema


class CreditNoteLineSchema(ma.SQLAlchemyAutoSchema):
    line_total = fields.Decimal(as_string=True, dump_only=True)
    credit_note_id = fields.Integer(required=False, allow_none=True)
    item_id = fields.Integer(required=False, allow_none=True)
    account_id = fields.Integer(required=True)
    taxes = fields.Nested(TaxSchema, many=True, dump_only=True)
    #: The taxes on this line as ids, because a caller sends the rates it picked
    #: rather than a list of tax objects it would have to serialize itself.
    tax_ids = fields.List(fields.Integer(), load_only=True)

    class Meta:
        model = CreditNoteLine
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("credit_note_id")
    def validate_credit_note_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(CreditNote, value):
            raise ValidationError("Credit note does not exist")

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Account, value):
            raise ValidationError("Account does not exist")

    @validates("item_id")
    def validate_item_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Item, value):
            raise ValidationError("Item does not exist")

    @post_load
    def handle_taxes(self, data, **kwargs):
        tax_ids = data.pop('tax_ids', None)
        if tax_ids is not None:
            data['taxes'] = Tax.query.filter(Tax.id.in_(tax_ids)).all()
        # Record which fields the caller actually supplied so the item-default
        # pre-fill in models/document.py can tell "field omitted" apart from
        # "field intentionally emptied" (e.g. a user unticking the taxes a line
        # inherited from its item).
        data['explicit_fields'] = frozenset(data)
        return data


class CreditNoteSchema(ma.SQLAlchemyAutoSchema):
    #: Optional: `prepare_document` numbers a new note from the CN sequence, and a
    #: number the caller supplies (an imported one) is kept and counted past.
    credit_note_number = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=50)
    )
    #: Owned by the lifecycle endpoints (`/post`, `/apply`, `/void`), which validate
    #: the change and keep the ledger in step. Loadable here, a
    #: `PUT {"status": "approved"}` would post a credit note with no date, line or
    #: value validation at all (F-02).
    status = fields.String(dump_only=True)
    #: Set by the void endpoint, which is what dates the reversing entry.
    cancelled_date = fields.Date(dump_only=True)
    # The currency the credit is given in, and the rate it is converted at. A note
    # follows its customer's currency by default; the totals below are the same
    # amounts converted to the ledger's currency.
    currency = fields.String(validate=validate.Regexp(r'^[A-Za-z]{3}$'))
    exchange_rate = fields.Decimal(as_string=True, allow_none=True)
    rate_source = fields.String(validate=validate.OneOf(RATE_SOURCES))
    rate_date = fields.Date(allow_none=True)
    currency_subtotal = fields.Decimal(as_string=True, dump_only=True)
    currency_tax = fields.Decimal(as_string=True, dump_only=True)
    currency_total = fields.Decimal(as_string=True, dump_only=True)
    subtotal = fields.Decimal(as_string=True, dump_only=True)
    tax = fields.Decimal(as_string=True, dump_only=True)
    tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    # The same breakdown in the document's own currency, for the printed document:
    # a customer's credit note has to add up in the customer's unit.
    currency_tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    total = fields.Decimal(as_string=True, dump_only=True)
    #: The part of the credit nobody has used yet: the total while the note is an
    #: open credit, zero once it is applied or voided.
    balance = fields.Decimal(as_string=True, dump_only=True)
    #: The currency the converted totals above are kept in, for display.
    base_currency = fields.String(dump_only=True)

    lines = fields.Nested(CreditNoteLineSchema, many=True)
    customer = fields.Nested(CustomerSchema, dump_only=True)
    #: The invoice this note corrects, as its number, so a list can show what the
    #: credit belongs to without fetching every invoice separately.
    invoice_number = fields.Method('get_invoice_number', dump_only=True)

    class Meta:
        model = CreditNote
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @post_load
    def attach_customer(self, data, **kwargs):
        """Resolve the customer the note is for, so its currency can follow theirs.

        `CreditNote.prepare_document` defaults the note's currency to its customer's
        through the relationship, which is only populated once a note is read back
        from the database — a note loaded from a bare `customer_id` would otherwise
        be given the ledger's currency even when the customer is billed in another
        one. Resolving it here is what makes a credit note printed in the same
        currency as the invoice it answers (F-25).
        """
        customer_id = data.get('customer_id')
        if customer_id is not None and 'customer' not in data:
            customer = db.session.get(Customer, customer_id)
            if customer is not None:
                data['customer'] = customer
        return data

    def get_invoice_number(self, note):
        """The number of the invoice this note corrects, or None for an open credit."""
        invoice = note.invoice
        return invoice.invoice_number if invoice is not None else None


credit_note_schema = CreditNoteSchema()
credit_notes_schema = CreditNoteSchema(many=True)
credit_note_line_schema = CreditNoteLineSchema()
credit_note_lines_schema = CreditNoteLineSchema(many=True)
