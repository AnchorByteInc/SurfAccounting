from decimal import Decimal

from sqlalchemy import event
from sqlalchemy.orm import validates

from ..extensions import db
from ..utils.currency import get_base_currency, normalize_currency
from .base import BaseModel
from .document import DocumentLineMixin, DocumentMixin, prepare_documents
from .payment import VendorPayment

#: How a bill's exchange rate was obtained. The rate on a foreign bill is usually
#: not printed by the vendor, so it is either taken from the card statement that
#: settled it, entered by hand, or estimated while waiting for the statement.
RATE_SOURCES = ('manual', 'statement', 'estimated')


class Bill(DocumentMixin, db.Model, BaseModel):
    """A bill received from a vendor.

    The totals (3.4.1) and the balance rules are shared with invoices in
    `DocumentMixin`. Bills are numbered by the vendor and posted to the ledger by
    `bill_service` on approval, so this class only declares the relationships.

    A bill keeps two sets of amounts. `subtotal`/`tax`/`total`/`balance` are in
    the ledger's functional currency — the amounts that are posted and that the
    vendor balance and the reports are built from — while
    `currency_subtotal`/`currency_tax`/`currency_total` repeat them in the
    currency the vendor billed in, which is what the lines are denominated in.
    For a bill in the ledger's own currency the two sets are equal.
    """

    __tablename__ = 'bills'
    __table_args__ = (
        db.CheckConstraint('total >= 0', name='check_bill_total_positive'),
        db.CheckConstraint('balance >= 0', name='check_bill_balance_positive'),
        db.CheckConstraint('due_date >= issue_date', name='check_bill_due_date_after_issue'),
        db.CheckConstraint('exchange_rate > 0', name='check_bill_exchange_rate_positive'),
    )

    document_relationship = 'bill'
    counterparty_relationship = 'vendor'
    number_field = 'bill_number'

    vendor_id = db.Column(db.Integer, db.ForeignKey('vendors.id'), nullable=False, index=True)
    bill_number = db.Column(db.String(50), unique=True, nullable=False)
    issue_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), default='draft', index=True) # draft, approved, paid, overdue, cancelled
    subtotal = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    balance = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    # When the bill was voided; the reversing entry is posted on this date, so a
    # void lands in the period that is still open (see `Invoice.cancelled_date`).
    cancelled_date = db.Column(db.Date, nullable=True)

    # Currency of the bill and the rate used to convert it to the functional
    # currency. The rate is stored at full precision; only the converted amounts
    # are rounded, so re-reading a bill always reproduces the same totals. A
    # foreign bill may be saved with no rate yet — the statement that reveals it
    # often arrives later — and `post_bill` refuses to approve it until one is
    # entered.
    currency = db.Column(db.String(3), nullable=False, default='USD')
    exchange_rate = db.Column(db.Numeric(precision=20, scale=10), nullable=True)
    rate_source = db.Column(db.String(20), default='manual')
    rate_date = db.Column(db.Date)
    currency_subtotal = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    currency_tax = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    currency_total = db.Column(db.Numeric(precision=20, scale=2), default=0.0)

    # Relationships
    vendor = db.relationship('Vendor', backref='bills')
    lines = db.relationship('BillLine', backref='bill', cascade='all, delete-orphan')

    @validates('currency')
    def normalize_currency_code(self, key, value):
        """Store the code in the upper case form the rest of the app compares against."""
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
        return value

    def prepare_document(self):
        """Default the currency and rate from the vendor before totals are built.

        A bill is normally entered in the currency its vendor bills in, so that
        is the default. A bill in the ledger's own currency is always converted at
        a factor of one — the rate column is only meaningful for a foreign one.
        """
        if not self.currency:
            vendor = self.counterparty()
            self.currency = vendor.currency if vendor else None
        self.currency = normalize_currency(self.currency)
        self.rate_source = self.rate_source or 'manual'

        if self.currency == get_base_currency():
            self.exchange_rate = Decimal('1')
        elif self.exchange_rate is not None and Decimal(str(self.exchange_rate)) <= 0:
            # Nothing sensible to convert with; treat it as "not known yet" so the
            # bill can still be saved as a draft.
            self.exchange_rate = None

        if self.rate_date is None:
            self.rate_date = self.issue_date

    def currency_factor(self):
        """The rate to convert at, treating an unknown rate as a placeholder of one.

        A foreign draft without a rate still has to show a total; it is marked as
        provisional in the UI and cannot be approved until a real rate is entered.
        """
        if self.exchange_rate is None:
            return Decimal('1')
        return Decimal(str(self.exchange_rate))

    def record_currency_totals(self, lines):
        """Keep the totals as the vendor printed them, next to the converted ones."""
        subtotal = sum(
            (line.calculate_line_total() for line in lines), Decimal('0.00')
        )
        tax = sum((line.calculate_tax_amount() for line in lines), Decimal('0.00'))
        self.currency_subtotal = subtotal
        self.currency_tax = tax
        self.currency_total = subtotal + tax

    @property
    def base_currency(self):
        """The ledger's functional currency, shown next to this bill's own."""
        return get_base_currency()

    def sync_ledger(self, delete=False):
        """Create, update, void or remove this bill's ledger entry (3.4.2)."""
        # Imported here: the service reads the models, so importing it at module
        # level would close the cycle.
        from ..services.bill_service import sync_bill_gl

        sync_bill_gl(self.id, delete=delete)

    def __repr__(self):
        return f'<Bill {self.bill_number}>'


class BillLine(DocumentLineMixin, db.Model, BaseModel):
    __tablename__ = 'bill_lines'
    __table_args__ = (
        db.CheckConstraint('quantity > 0', name='check_bill_line_quantity_positive'),
        db.CheckConstraint('unit_cost >= 0', name='check_bill_line_unit_cost_positive'),
    )

    unit_amount_field = 'unit_cost'
    item_account_field = 'expense_account_id'

    bill_id = db.Column(db.Integer, db.ForeignKey('bills.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_cost = db.Column(db.Numeric(precision=20, scale=2))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False) # The expense/asset account
    line_total = db.Column(db.Numeric(precision=20, scale=2), default=0.0)

    # Relationships
    item = db.relationship('Item', backref='bill_lines')
    account = db.relationship('Account', backref='bill_lines')
    taxes = db.relationship('Tax', secondary='bill_line_taxes')

    def __repr__(self):
        return f'<BillLine {self.id} - {self.description}>'


# The line model is defined below the header it belongs to, so the models each
# header drives are attached once both exist.
Bill.line_model = BillLine
Bill.payment_model = VendorPayment


# 3.4.1 Auto-update bill totals on line changes
@event.listens_for(db.session, 'before_flush')
def before_flush(session, flush_context, instances):
    prepare_documents(session, Bill)
