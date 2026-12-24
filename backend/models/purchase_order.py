"""Purchase orders: what a bill is before the vendor delivers (M-14).

The purchasing side had the same hole as the selling side: a bill could be
recorded once it arrived, but there was no way to commit to buying anything. A
purchase order is a priced document with a vendor, an expected delivery date and
no ledger entry — nothing is owed until the goods arrive and the bill does — and
it is numbered in its own series so ordering does not consume bill numbers.

Lifecycle: `draft` → `sent` (with the vendor) → `received` (the goods came) →
`converted` into a draft bill, or `cancelled`. A converted order keeps a link to
the bill it became, so a bill can always be traced back to what was ordered.
"""

from sqlalchemy import event

from ..extensions import db
from ..utils.audit import AuthoredMixin
from .base import BaseModel
from .document import DocumentLineMixin
from .priced_document import PricedDocumentMixin, prepare_priced_documents

#: Statuses a purchase order can be in.
PURCHASE_ORDER_STATUSES = ('draft', 'sent', 'received', 'converted', 'cancelled')

#: Statuses in which an order is still outstanding with the vendor.
OPEN_STATUSES = ('draft', 'sent', 'received')


class PurchaseOrder(AuthoredMixin, PricedDocumentMixin, db.Model, BaseModel):
    """A commitment to buy, priced like a bill and posted nowhere."""

    __tablename__ = 'purchase_orders'
    __table_args__ = (
        db.CheckConstraint('total >= 0', name='check_purchase_order_total_positive'),
        db.CheckConstraint(
            'exchange_rate > 0', name='check_purchase_order_exchange_rate_positive'
        ),
        db.CheckConstraint(
            'expected_date IS NULL OR expected_date >= order_date',
            name='check_purchase_order_expected_after_order',
        ),
    )

    document_relationship = 'purchase_order'
    counterparty_relationship = 'vendor'
    number_field = 'order_number'
    number_column = 'order_number'
    prefix_kind = 'purchase_order'
    issue_date_field = 'order_date'

    vendor_id = db.Column(db.Integer, db.ForeignKey('vendors.id'), nullable=False, index=True)
    order_number = db.Column(db.String(50), unique=True, nullable=False)
    order_date = db.Column(db.Date, nullable=False, index=True)
    #: When the vendor is expected to deliver.
    expected_date = db.Column(db.Date, nullable=True)
    status = db.Column(db.String(20), default='draft', index=True)
    subtotal = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    notes = db.Column(db.Text, nullable=True)
    terms = db.Column(db.Text, nullable=True)

    #: The bill this order became, once it was converted.
    bill_id = db.Column(db.Integer, db.ForeignKey('bills.id'), nullable=True, index=True)
    converted_at = db.Column(db.DateTime, nullable=True)

    # Relationships
    vendor = db.relationship('Vendor', backref='purchase_orders')
    bill = db.relationship('Bill', backref='purchase_orders')
    lines = db.relationship(
        'PurchaseOrderLine', backref='purchase_order', cascade='all, delete-orphan'
    )

    def __repr__(self):
        return f'<PurchaseOrder {self.order_number}>'


class PurchaseOrderLine(DocumentLineMixin, db.Model, BaseModel):
    __tablename__ = 'purchase_order_lines'
    __table_args__ = (
        db.CheckConstraint('quantity > 0', name='check_purchase_order_line_quantity_positive'),
        db.CheckConstraint('unit_cost >= 0', name='check_purchase_order_line_unit_cost_positive'),
    )


    #: Named like a bill's line, because that is what this line becomes when the
    #: order is converted: the copy needs no renaming step.
    unit_amount_field = 'unit_cost'
    item_account_field = 'expense_account_id'
    document_backref = 'purchase_order'

    purchase_order_id = db.Column(
        db.Integer, db.ForeignKey('purchase_orders.id'), nullable=False
    )
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_cost = db.Column(db.Numeric(precision=20, scale=4))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    line_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

    # Relationships
    item = db.relationship('Item', backref='purchase_order_lines')
    account = db.relationship('Account', backref='purchase_order_lines')
    taxes = db.relationship('Tax', secondary='purchase_order_line_taxes')

    def prefill_from_item(self, item):
        """Fill the blanks of the line from its item, taxes included.

        An item carries one tax list, which both sides of a trade use, so an
        order line is prefilled from it exactly as an invoice line is.
        """
        super().prefill_from_item(item)
        if not self.taxes and item.sales_taxes and not self.was_provided('taxes'):
            self.taxes = list(item.sales_taxes)

    def __repr__(self):
        return f'<PurchaseOrderLine {self.id} - {self.description}>'


PurchaseOrder.line_model = PurchaseOrderLine


@event.listens_for(db.session, 'before_flush')
def before_flush(session, flush_context, instances):
    prepare_priced_documents(session, PurchaseOrder)
