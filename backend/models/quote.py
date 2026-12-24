"""Estimates and quotes: what an invoice is before the customer agrees (M-14).

The application could issue an invoice but not offer one. A quote is the same
priced document one step earlier — the customer has not accepted it, so it is not
a receivable, it posts nothing and it is not in the customer's balance — and the
reason to keep it as a record of its own rather than a draft invoice is that a
draft invoice is already numbered in the invoice series. Offering a customer three
options should not consume three invoice numbers.

Lifecycle: `draft` (being written) → `sent` (with the customer) → `accepted`,
`declined` or `expired`, and an accepted quote is `converted` into a draft invoice
once. Only a draft may be edited, and a quote that was converted keeps a link to
the invoice it became, so "where did INV-0042 come from?" has an answer.
"""

from datetime import date, timedelta

from sqlalchemy import event

from ..extensions import db
from ..utils.audit import AuthoredMixin
from .base import BaseModel
from .document import DocumentLineMixin
from .priced_document import PricedDocumentMixin, prepare_priced_documents

#: Statuses a quote can be in.
QUOTE_STATUSES = (
    'draft', 'sent', 'accepted', 'declined', 'expired', 'converted', 'cancelled',
)

#: Statuses in which a quote is still waiting on somebody.
OPEN_STATUSES = ('draft', 'sent')

#: How long a quote is offered for, when the caller does not say.
DEFAULT_VALIDITY_DAYS = 30


class Quote(AuthoredMixin, PricedDocumentMixin, db.Model, BaseModel):
    """An offer to a customer, priced like an invoice and posted nowhere."""

    __tablename__ = 'quotes'
    __table_args__ = (
        db.CheckConstraint('total >= 0', name='check_quote_total_positive'),
        db.CheckConstraint('exchange_rate > 0', name='check_quote_exchange_rate_positive'),
        db.CheckConstraint(
            'expiry_date IS NULL OR expiry_date >= issue_date',
            name='check_quote_expiry_after_issue',
        ),
    )

    document_relationship = 'quote'
    counterparty_relationship = 'customer'
    number_field = 'quote_number'
    number_column = 'quote_number'
    prefix_kind = 'quote'

    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False, index=True)
    quote_number = db.Column(db.String(50), unique=True, nullable=False)
    issue_date = db.Column(db.Date, nullable=False, index=True)
    #: The day the offer stops standing. A quote past it is `expired` rather than
    #: silently still valid.
    expiry_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), default='draft', index=True)
    subtotal = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    notes = db.Column(db.Text, nullable=True)
    #: The terms printed under the offer, defaulted from the settings row.
    terms = db.Column(db.Text, nullable=True)

    #: The invoice this quote became, once it was converted.
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True, index=True)
    converted_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    customer = db.relationship('Customer', backref='quotes')
    invoice = db.relationship('Invoice', backref='quotes')
    lines = db.relationship('QuoteLine', backref='quote', cascade='all, delete-orphan')

    def prepare_document(self):
        """Number the quote and default its expiry date before it is written."""
        super().prepare_document()
        if self.expiry_date is None:
            self.expiry_date = self.issue_date_value() + timedelta(days=DEFAULT_VALIDITY_DAYS)

    def is_expired(self, as_of=None):
        """True when the offer's validity has run out."""
        if self.expiry_date is None or self.status not in OPEN_STATUSES:
            return False
        return self.expiry_date < (as_of or date.today())

    def __repr__(self):
        return f'<Quote {self.quote_number}>'


class QuoteLine(DocumentLineMixin, db.Model, BaseModel):
    __tablename__ = 'quote_lines'
    __table_args__ = (
        db.CheckConstraint('quantity > 0', name='check_quote_line_quantity_positive'),
        db.CheckConstraint('unit_price >= 0', name='check_quote_line_unit_price_positive'),
    )

    unit_amount_field = 'unit_price'
    item_account_field = 'income_account_id'
    document_backref = 'quote'

    quote_id = db.Column(db.Integer, db.ForeignKey('quotes.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_price = db.Column(db.Numeric(precision=20, scale=4))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    line_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

    # Relationships
    item = db.relationship('Item', backref='quote_lines')
    account = db.relationship('Account', backref='quote_lines')
    taxes = db.relationship('Tax', secondary='quote_line_taxes')

    def prefill_from_item(self, item):
        """Fill the blanks of the line from its item, sales taxes included."""
        super().prefill_from_item(item)
        if not self.taxes and item.sales_taxes and not self.was_provided('taxes'):
            self.taxes = list(item.sales_taxes)

    def __repr__(self):
        return f'<QuoteLine {self.id} - {self.description}>'


Quote.line_model = QuoteLine


@event.listens_for(db.session, 'before_flush')
def before_flush(session, flush_context, instances):
    prepare_priced_documents(session, Quote)
