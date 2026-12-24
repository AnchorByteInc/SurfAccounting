"""Serialisation for quotes and their lines (M-14).

A quote is an invoice seen one step earlier, so this mirrors
`backend/invoices/schemas.py` and `backend/credit_notes/schemas.py`: a header with
a number, dates and a currency, priced lines that carry taxes, and a customer. What
differs is what the caller may set. The status is owned by the lifecycle endpoints
(`/send`, `/accept`, `/decline`, `/cancel`, `/convert`), so it is dump-only here;
the number is assigned by the model from the installation's quote series; the
totals are derived from the lines; and `invoice_id` / `converted_at` record what
the quote became, which is a fact about the conversion rather than a field.

Both dates are optional because the model dates the offer: an omitted `issue_date`
is today and an omitted `expiry_date` is the issue date plus the default validity,
so a caller that only prices a quote does not have to know what "valid for a
month" means in this installation.

Money leaves the API as a string, like every other amount in the application, so a
total cannot be rounded on the way through JSON (F-18).
"""

from marshmallow import (
    EXCLUDE,
    ValidationError,
    fields,
    post_load,
    validate,
    validates,
    validates_schema,
)

from ..customers.schemas import CustomerSchema
from ..extensions import db, ma
from ..models.account import Account
from ..models.customer import Customer
from ..models.document import RATE_SOURCES
from ..models.item import Item
from ..models.quote import Quote, QuoteLine
from ..models.tax import Tax
from ..taxes.schemas import TaxSchema


class QuoteLineSchema(ma.SQLAlchemyAutoSchema):
    line_total = fields.Decimal(as_string=True, dump_only=True)
    quote_id = fields.Integer(required=False, allow_none=True)
    item_id = fields.Integer(required=False, allow_none=True)
    account_id = fields.Integer(required=True)
    taxes = fields.Nested(TaxSchema, many=True, dump_only=True)
    #: The taxes on this line as ids, because a caller sends the rates it picked
    #: rather than a list of tax objects it would have to serialize itself.
    tax_ids = fields.List(fields.Integer(), load_only=True)

    class Meta:
        model = QuoteLine
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("quote_id")
    def validate_quote_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Quote, value):
            raise ValidationError("Quote does not exist")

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


class QuoteSchema(ma.SQLAlchemyAutoSchema):
    #: Optional: `prepare_document` numbers a new quote from the quote series, and
    #: a number the caller supplies (an imported one) is kept and counted past.
    quote_number = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=50)
    )
    #: Owned by the lifecycle endpoints (`/send`, `/accept`, `/decline`, `/cancel`,
    #: `/convert`), which validate the transition. Loadable here, a
    #: `PUT {"status": "accepted"}` would skip the offer being sent, agreed and
    #: converted through the endpoints that record those decisions.
    status = fields.String(dump_only=True)
    #: Optional: the model dates an offer that does not say when it was made.
    issue_date = fields.Date(required=False, allow_none=True)
    #: Optional: the model gives the offer its default validity, counted from the
    #: issue date, so a quote always stops standing at some point.
    expiry_date = fields.Date(required=False, allow_none=True)
    notes = fields.String(required=False, allow_none=True)
    terms = fields.String(required=False, allow_none=True)
    # The currency the offer is made in, and the rate it is converted at. A quote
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
    # a customer's quote has to add up in the customer's unit.
    currency_tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    total = fields.Decimal(as_string=True, dump_only=True)
    #: The currency the converted totals above are kept in, for display.
    base_currency = fields.String(dump_only=True)
    #: What the quote became, written by the convert endpoint and by nothing else.
    invoice_id = fields.Integer(dump_only=True)
    converted_at = fields.DateTime(dump_only=True)
    #: Whether the offer has run out of time, without the caller comparing dates.
    is_expired = fields.Method('get_is_expired', dump_only=True)

    lines = fields.Nested(QuoteLineSchema, many=True)
    customer = fields.Nested(CustomerSchema, dump_only=True)
    #: The invoice this quote became, as its number, so a list can show where an
    #: invoice came from without fetching every invoice separately.
    invoice_number = fields.Method('get_invoice_number', dump_only=True)

    class Meta:
        model = Quote
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates_schema
    def validate_expiry_after_issue(self, data, **kwargs):
        """Refuse an offer that expires before it was made.

        The database has the same check, but a constraint violation reaches the
        caller as an integrity error that says nothing about which of the two dates
        is wrong. Only the pair in this payload is compared here; an update that
        moves one date is checked against the stored other one by
        `services.quote_service.validate_quote_update`.
        """
        issue_date = data.get('issue_date')
        expiry_date = data.get('expiry_date')
        if issue_date and expiry_date and expiry_date < issue_date:
            raise ValidationError(
                {"expiry_date": ["Expiry date cannot be before the issue date."]}
            )

    @post_load
    def attach_customer(self, data, **kwargs):
        """Resolve the customer the offer is for, so its currency can follow theirs.

        `Quote.prepare_document` defaults the quote's currency to its customer's
        through the relationship, which is only populated once a quote is read back
        from the database — a quote loaded from a bare `customer_id` would otherwise
        be offered in the ledger's currency even when the customer is billed in
        another one. Resolving it here is what makes a quote print in the currency
        the invoice will be raised in.
        """
        customer_id = data.get('customer_id')
        if customer_id is not None and 'customer' not in data:
            customer = db.session.get(Customer, customer_id)
            if customer is not None:
                data['customer'] = customer
        return data

    def get_invoice_number(self, quote):
        """The number of the invoice this quote became, or None before that."""
        invoice = quote.invoice
        return invoice.invoice_number if invoice is not None else None

    def get_is_expired(self, quote):
        """Whether the offer's validity has run out as of today."""
        return quote.is_expired()


quote_schema = QuoteSchema()
quotes_schema = QuoteSchema(many=True)
quote_line_schema = QuoteLineSchema()
quote_lines_schema = QuoteLineSchema(many=True)
