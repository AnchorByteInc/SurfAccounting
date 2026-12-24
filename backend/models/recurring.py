"""Recurring documents: the invoices and bills a business raises every month (M-14).

A retainer, a rent bill, a subscription: the same document on a schedule. Entering
it by hand every month is both work and a source of drift — a line is forgotten,
a price is last year's — so the lines are kept once as a template and a run turns
the template into the next document.

The generated document is a **draft**. That is the whole safety argument: a draft
posts nothing, is not a receivable and is not in a customer's balance, so a run
can be repeated or corrected without touching the ledger. A person reviews it and
posts it through the same path as any other invoice or bill.

There is no scheduler in this application (M-21), so a run is explicit: the SPA
offers "generate what is due", `POST /api/recurring/run` does it, and
`scripts/run_recurring.py` exists for a deployment that drives it from cron. Each
template advances its own `next_date` when it generates, so a run is idempotent —
asking twice for the same period produces one document, not two.
"""

from decimal import Decimal

from sqlalchemy import event

from ..extensions import db
from .base import BaseModel
from .document import DocumentLineMixin, LineCollectionMixin
from .priced_document import prepare_priced_documents

#: How often a template generates a document.
RECURRING_FREQUENCIES = ('weekly', 'monthly', 'quarterly', 'yearly')

#: Which document a template produces. The two differ only in which counterparty
#: they name and which way the money goes.
RECURRING_KINDS = ('invoice', 'bill')

#: `active` templates generate; `paused` ones wait; `finished` ones are done.
RECURRING_STATUSES = ('active', 'paused', 'finished')


class RecurringDocument(LineCollectionMixin, db.Model, BaseModel):
    """A template that generates an invoice or a bill on a schedule."""

    __tablename__ = 'recurring_documents'
    __table_args__ = (
        db.CheckConstraint(
            "kind IN ('invoice', 'bill')", name='check_recurring_document_kind'
        ),
        db.CheckConstraint(
            "frequency IN ('weekly', 'monthly', 'quarterly', 'yearly')",
            name='check_recurring_document_frequency',
        ),
        db.CheckConstraint(
            "status IN ('active', 'paused', 'finished')",
            name='check_recurring_document_status',
        ),
        db.CheckConstraint(
            'end_date IS NULL OR end_date >= start_date',
            name='check_recurring_document_end_after_start',
        ),
    )

    #: The relationship on `RecurringDocumentLine` pointing back at its template,
    #: so the shared line-pricing helper can find the header it belongs to.
    document_relationship = 'recurring_document'

    #: What the template is called in the list — "Office rent", "Retainer".
    name = db.Column(db.String(120), nullable=False)
    kind = db.Column(db.String(10), nullable=False, default='invoice')
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=True, index=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey('vendors.id'), nullable=True, index=True)

    frequency = db.Column(db.String(20), nullable=False, default='monthly')
    start_date = db.Column(db.Date, nullable=False)
    #: The date the next document is due. It moves forward on every run, which is
    #: what makes a run repeatable without producing the same document twice.
    next_date = db.Column(db.Date, nullable=False, index=True)
    end_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), nullable=False, default='active', index=True)

    #: The currency the generated document is raised in. Unset means the
    #: counterparty's, then the ledger's — the same defaulting an invoice uses.
    currency = db.Column(db.String(3), nullable=True)
    #: Overrides the customer/vendor/installation payment terms when set.
    payment_terms_days = db.Column(db.Integer, nullable=True)
    notes = db.Column(db.Text, nullable=True)
    terms = db.Column(db.Text, nullable=True)

    last_generated_at = db.Column(db.DateTime, nullable=True)
    generated_count = db.Column(db.Integer, nullable=False, default=0, server_default='0')

    # Relationships
    customer = db.relationship('Customer', backref='recurring_documents')
    vendor = db.relationship('Vendor', backref='recurring_documents')
    lines = db.relationship(
        'RecurringDocumentLine', backref='recurring_document', cascade='all, delete-orphan'
    )

    def counterparty(self):
        """The customer an invoice template bills, or the vendor a bill one owes."""
        if self.kind == 'invoice':
            if self.customer is None and self.customer_id:
                from .customer import Customer

                self.customer = db.session.get(Customer, self.customer_id)
            return self.customer
        if self.vendor is None and self.vendor_id:
            from .vendor import Vendor

            self.vendor = db.session.get(Vendor, self.vendor_id)
        return self.vendor

    def calculate_totals(self):
        """Re-price the template's lines; a template stores no total of its own."""
        for line in self.all_lines():
            line.calculate_line_total(self.document_currency())

    def document_currency(self):
        """The currency a document generated from this template is raised in."""
        from ..utils.currency import get_base_currency, normalize_currency

        if self.currency:
            return normalize_currency(self.currency)
        counterparty = self.counterparty()
        if counterparty is not None and counterparty.currency:
            return normalize_currency(counterparty.currency)
        return get_base_currency()

    @property
    def total(self):
        """What one document generated from this template is worth.

        Read from the lines rather than stored: the template is not a document in
        the books, so there is no figure to keep — but the screen that lists the
        templates has to show what each one will raise.
        """
        return sum(
            (line.calculate_line_total(self.document_currency()) for line in self.all_lines()),
            Decimal('0.00'),
        )

    def is_due(self, as_of=None):
        """True when this template owes a document on or before `as_of`."""
        if self.status != 'active':
            return False
        today = as_of or self.start_date
        if self.end_date is not None and self.next_date > self.end_date:
            return False
        return self.next_date <= today

    def __repr__(self):
        return f'<RecurringDocument {self.name} ({self.frequency})>'


class RecurringDocumentLine(DocumentLineMixin, db.Model, BaseModel):
    """One priced line of a template, copied onto each generated document."""

    __tablename__ = 'recurring_document_lines'
    __table_args__ = (
        db.CheckConstraint('quantity > 0', name='check_recurring_line_quantity_positive'),
        db.CheckConstraint('unit_price >= 0', name='check_recurring_line_unit_price_positive'),
    )

    unit_amount_field = 'unit_price'
    item_account_field = 'income_account_id'
    document_backref = 'recurring_document'

    recurring_document_id = db.Column(
        db.Integer, db.ForeignKey('recurring_documents.id'), nullable=False
    )
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_price = db.Column(db.Numeric(precision=20, scale=4))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    line_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

    # Relationships
    item = db.relationship('Item', backref='recurring_document_lines')
    account = db.relationship('Account', backref='recurring_document_lines')
    taxes = db.relationship('Tax', secondary='recurring_document_line_taxes')

    def prefill_from_item(self, item):
        """Fill the blanks of the line from its item, taxes included."""
        super().prefill_from_item(item)
        if not self.taxes and item.sales_taxes and not self.was_provided('taxes'):
            self.taxes = list(item.sales_taxes)

    def __repr__(self):
        return f'<RecurringDocumentLine {self.id} - {self.description}>'


RecurringDocument.line_model = RecurringDocumentLine


@event.listens_for(db.session, 'before_flush')
def before_flush(session, flush_context, instances):
    prepare_priced_documents(session, RecurringDocument)
