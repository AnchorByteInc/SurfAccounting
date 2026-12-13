from sqlalchemy import event

from ..extensions import db
from .base import BaseModel
from .document import DocumentLineMixin, DocumentMixin, prepare_documents
from .payment import VendorPayment


class Bill(DocumentMixin, db.Model, BaseModel):
    """A bill received from a vendor.

    The totals (3.4.1) and the balance rules are shared with invoices in
    `DocumentMixin`. Bills are numbered by the vendor and posted to the ledger by
    `bill_service` on approval, so this class only declares the relationships.
    """

    __tablename__ = 'bills'
    __table_args__ = (
        db.CheckConstraint('total >= 0', name='check_bill_total_positive'),
        db.CheckConstraint('balance >= 0', name='check_bill_balance_positive'),
        db.CheckConstraint('due_date >= issue_date', name='check_bill_due_date_after_issue'),
    )

    document_relationship = 'bill'
    counterparty_relationship = 'vendor'

    vendor_id = db.Column(db.Integer, db.ForeignKey('vendors.id'), nullable=False, index=True)
    bill_number = db.Column(db.String(50), unique=True, nullable=False)
    issue_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), default='draft', index=True) # draft, approved, paid, overdue, cancelled
    subtotal = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=2), default=0.0)
    balance = db.Column(db.Numeric(precision=20, scale=2), default=0.0)

    # Relationships
    vendor = db.relationship('Vendor', backref='bills')
    lines = db.relationship('BillLine', backref='bill', cascade='all, delete-orphan')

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
