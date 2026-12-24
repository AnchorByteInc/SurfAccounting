from sqlalchemy import event

from ..extensions import db
from ..utils.audit import AuthoredMixin
from .base import BaseModel
from .document import DocumentLineMixin, DocumentMixin, prepare_documents
from .payment import VendorPayment


class Bill(AuthoredMixin, DocumentMixin, db.Model, BaseModel):
    """A bill received from a vendor.

    The totals (3.4.1), the balance rules and the currency conversion are shared
    with invoices in `DocumentMixin`. Bills are numbered by the vendor and posted
    to the ledger by `bill_service` on approval, so this class declares only the
    relationships.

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
    subtotal = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    balance = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    # Free-form notes printed on the bill's PDF: what the purchase was for, a
    # delivery reference, or what the order it came from said (M-14).
    notes = db.Column(db.Text, nullable=True)
    # When the bill was voided; the reversing entry is posted on this date, so a
    # void lands in the period that is still open (see `Invoice.cancelled_date`).
    cancelled_date = db.Column(db.Date, nullable=True)

    # Relationships
    vendor = db.relationship('Vendor', backref='bills')
    lines = db.relationship('BillLine', backref='bill', cascade='all, delete-orphan')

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
    document_backref = 'bill'

    bill_id = db.Column(db.Integer, db.ForeignKey('bills.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_cost = db.Column(db.Numeric(precision=20, scale=4))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False) # The expense/asset account
    line_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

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
