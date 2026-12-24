import contextlib

from sqlalchemy import event

from ..extensions import db
from ..utils.audit import AuthoredMixin
from ..utils.money import to_decimal, zero
from .base import BaseModel
from .document import DocumentLineMixin, DocumentMixin, prepare_documents
from .document_sequence import DocumentSequence
from .payment import Payment

#: Session-info key under which `before_flush` stashes the invoices it is about
#: to insert, so their ledger entry can be written once they have an id.
NEW_INVOICES_INFO_KEY = 'invoices_pending_gl_sync'

#: Prefix of the numbers this application assigns to its own invoices.
INVOICE_NUMBER_PREFIX = 'INV'


def _highest_invoice_number():
    """The highest number the invoices already carry.

    Only used to seed the counter the first time, so an installation that
    numbered its invoices before the counter existed continues where it left off.
    """
    with db.session.no_autoflush:
        numbers = db.session.query(Invoice.invoice_number).filter(
            Invoice.invoice_number.like(f'{INVOICE_NUMBER_PREFIX}-%')
        ).all()

    highest = 0
    for (number,) in numbers:
        with contextlib.suppress(ValueError, IndexError):
            highest = max(highest, int(number.split('-')[-1]))
    return highest


class Invoice(AuthoredMixin, DocumentMixin, db.Model, BaseModel):
    """A customer invoice.

    The totals (3.2.1 subtotal, 3.2.2 tax), the balance rules and the currency
    conversion are shared with bills in `DocumentMixin`; this class adds what is
    specific to invoicing: the document number and the ledger entry that posting
    creates.
    """

    __tablename__ = 'invoices'
    __table_args__ = (
        db.CheckConstraint('total >= 0', name='check_invoice_total_positive'),
        db.CheckConstraint('balance >= 0', name='check_invoice_balance_positive'),
        db.CheckConstraint('due_date >= issue_date', name='check_invoice_due_date_after_issue'),
        db.CheckConstraint('exchange_rate > 0', name='check_invoice_exchange_rate_positive'),
    )

    document_relationship = 'invoice'
    counterparty_relationship = 'customer'
    number_field = 'invoice_number'

    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False, index=True)
    invoice_number = db.Column(db.String(50), unique=True, nullable=False)
    issue_date = db.Column(db.Date, nullable=False, index=True)
    due_date = db.Column(db.Date, nullable=False)
    status = db.Column(db.String(20), default='draft', index=True) # draft, approved, sent, paid, overdue, cancelled
    subtotal = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    balance = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    # Free-form notes shown on the printed / PDF invoice when not empty.
    notes = db.Column(db.Text, nullable=True)
    # When the invoice was voided. The reversing entry is posted on this date, so
    # a void lands in the period that is still open instead of restating the one
    # the invoice was reported in.
    cancelled_date = db.Column(db.Date, nullable=True)

    # 2.2.9 Relationships and cascade rules
    customer = db.relationship('Customer', backref='invoices')
    lines = db.relationship('InvoiceLine', backref='invoice', cascade='all, delete-orphan')

    def prepare_document(self):
        """Number a new invoice and default its currency, so both precede the write."""
        super().prepare_document()

        if self.invoice_number:
            # A number the caller supplied is kept — an invoice imported from
            # another system has one already — and the counter is moved past it,
            # so the next invoice this application numbers cannot collide with it.
            prefix, _, suffix = self.invoice_number.partition('-')
            if prefix == INVOICE_NUMBER_PREFIX and suffix.isdigit():
                DocumentSequence.reserve(INVOICE_NUMBER_PREFIX, int(suffix))
            return

        with db.session.no_autoflush:
            number = DocumentSequence.next_number(
                INVOICE_NUMBER_PREFIX, _highest_invoice_number
            )
        self.invoice_number = f"{INVOICE_NUMBER_PREFIX}-{number:04d}"

    def sync_ledger(self, delete=False):
        """Create, update or remove this invoice's ledger entry (3.2.4)."""
        # Imported here: the service reads the models, so importing it at module
        # level would close the cycle.
        from ..services.invoice_service import sync_invoice_journal

        sync_invoice_journal(self, delete=delete)

    def applied_credits_total(self):
        """What posted credit notes have taken off this invoice.

        A credit note that names this invoice settles part of the receivable it
        raised, so the invoice's balance follows the note the same way it follows
        a payment — including one this flush is about to write, which is why the
        pending notes are collected from the session as well.
        """
        from .credit_note import POSTED_STATUSES, CreditNote

        notes = []
        if self.id:
            with db.session.no_autoflush:
                notes = db.session.query(CreditNote).filter_by(invoice_id=self.id).all()
        for obj in db.session.new:
            if (
                isinstance(obj, CreditNote)
                and (obj.invoice is self or (self.id and obj.invoice_id == self.id))
                and obj not in notes
            ):
                notes.append(obj)

        return sum(
            (
                to_decimal(note.total or 0)
                for note in notes
                if note.status in POSTED_STATUSES and note not in db.session.deleted
            ),
            zero(),
        )

    def __repr__(self):
        return f'<Invoice {self.invoice_number}>'


class InvoiceLine(DocumentLineMixin, db.Model, BaseModel):
    __tablename__ = 'invoice_lines'
    __table_args__ = (
        db.CheckConstraint('quantity > 0', name='check_invoice_line_quantity_positive'),
        db.CheckConstraint('unit_price >= 0', name='check_invoice_line_unit_price_positive'),
    )

    unit_amount_field = 'unit_price'
    item_account_field = 'income_account_id'
    document_backref = 'invoice'

    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_price = db.Column(db.Numeric(precision=20, scale=4))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    line_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

    # Relationships
    item = db.relationship('Item', backref='invoice_lines')
    account = db.relationship('Account', backref='invoice_lines')
    taxes = db.relationship('Tax', secondary='invoice_line_taxes')

    def prefill_from_item(self, item):
        """Fill the blanks of the line from its item, sales taxes included."""
        super().prefill_from_item(item)
        if not self.taxes and item.sales_taxes and not self.was_provided('taxes'):
            self.taxes = list(item.sales_taxes)

    def __repr__(self):
        return f'<InvoiceLine {self.id} - {self.description}>'


# The line model is defined below the header it belongs to, so the models each
# header drives are attached once both exist.
Invoice.line_model = InvoiceLine
Invoice.payment_model = Payment


# 3.2.3 Auto-update invoice totals on line changes
@event.listens_for(db.session, 'before_flush')
def before_flush(session, flush_context, instances):
    # Invoices inserted by this flush still have no primary key, which their
    # journal entry needs as `source_id`; `after_flush_postexec` finishes the job.
    session.info.setdefault(NEW_INVOICES_INFO_KEY, set()).update(
        obj for obj in session.new if isinstance(obj, Invoice)
    )

    prepare_documents(session, Invoice)


@event.listens_for(db.session, 'after_flush_postexec')
def after_flush_postexec(session, flush_context):
    """Create the ledger entry for the invoices the flush just inserted.

    A journal entry references its invoice through `source_id`, so it can only be
    built once the invoice has an id. `after_flush_postexec` is the point where
    the flush is complete and the session may still be changed: the entries added
    here are written by the next flush, and `Session.commit()` repeats the flush
    until the session is clean, so they land in the same transaction.

    This deliberately does not use the `after_insert` mapper event, which fires
    while the flush is still executing statements — a stage where adding objects
    to the session is unsupported and SQLAlchemy warns that the results may be
    inconsistent.
    """
    new_invoices = session.info.pop(NEW_INVOICES_INFO_KEY, None)
    if not new_invoices:
        return

    for invoice in new_invoices:
        # A rolled-back insert leaves the instance transient (and id-less), and an
        # invoice dropped in the same flush must not be posted to the ledger.
        if invoice.id is None or invoice in session.deleted:
            continue
        invoice.sync_ledger()
