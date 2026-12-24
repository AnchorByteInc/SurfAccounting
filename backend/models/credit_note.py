"""Credit notes: correcting a posted invoice without erasing it.

A posted invoice is frozen (F-08), so the only way to take money off one used to
be voiding it — which removes the whole document from the ledger and asks the
customer to forget the number they were given. A credit note is the accounting
answer instead: a document of its own, with its own number, that posts the mirror
image of what it corrects (debit revenue, debit the sales tax, credit A/R) and
stays linked to the invoice it adjusts.

Two shapes, both legitimate:

* **Applied** — the note names an invoice (`invoice_id`) and settles part of that
  invoice's receivable, so the customer's statement shows the invoice and its
  correction next to each other.
* **Open** — the note names no invoice. It is a credit the customer holds: it
  reduces what they owe in total, and it is applied to a document later, when
  there is one to apply it to.

Statuses: `draft` (not in the ledger yet), `approved` (posted, unapplied),
`applied` (posted against an invoice) and `cancelled` (voided, with a reversing
entry). Only a draft may be edited; the rest is the same rule the invoices follow.
"""

import contextlib

from sqlalchemy import event

from ..extensions import db
from ..utils.audit import AuthoredMixin
from ..utils.money import to_decimal, zero
from .base import BaseModel
from .customer import Customer
from .document import (
    EDITABLE_STATUSES,
    CurrencyMixin,
    DocumentLineMixin,
    LineCollectionMixin,
    prepare_line,
)
from .document_sequence import DocumentSequence

#: Prefix of the numbers this application assigns to its own credit notes.
CREDIT_NOTE_NUMBER_PREFIX = 'CN'

#: Statuses in which a credit note has been posted to the ledger. `approved` is an
#: open credit and `applied` one that settles a specific invoice; both post the
#: same entry and both reduce what the customer owes.
POSTED_STATUSES = ('approved', 'applied')

#: Statuses a credit note can be in.
CREDIT_NOTE_STATUSES = ('draft', 'approved', 'applied', 'cancelled')


def _highest_credit_note_number():
    """The highest number the credit notes already carry, to seed the counter."""
    with db.session.no_autoflush:
        numbers = db.session.query(CreditNote.credit_note_number).filter(
            CreditNote.credit_note_number.like(f'{CREDIT_NOTE_NUMBER_PREFIX}-%')
        ).all()

    highest = 0
    for (number,) in numbers:
        with contextlib.suppress(ValueError, IndexError):
            highest = max(highest, int(number.split('-')[-1]))
    return highest


class CreditNote(AuthoredMixin, LineCollectionMixin, CurrencyMixin, db.Model, BaseModel):
    """A document that reduces what a customer owes.

    The currency conversion and the line arithmetic are shared with invoices and
    bills through `CurrencyMixin`/`DocumentLineMixin`; what is specific here is
    that the note has no lifecycle of its own beyond being posted, applied or
    voided, and that its balance is the part of it nobody has used yet.
    """

    __tablename__ = 'credit_notes'
    __table_args__ = (
        db.CheckConstraint('total >= 0', name='check_credit_note_total_positive'),
        db.CheckConstraint('balance >= 0', name='check_credit_note_balance_positive'),
        db.CheckConstraint('exchange_rate > 0', name='check_credit_note_exchange_rate_positive'),
    )

    document_relationship = 'credit_note'

    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False, index=True)
    #: The invoice this note corrects, when it corrects one. A note without one is
    #: an open credit the customer holds until it is applied.
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True, index=True)
    credit_note_number = db.Column(db.String(50), unique=True, nullable=False)
    issue_date = db.Column(db.Date, nullable=False, index=True)
    status = db.Column(db.String(20), default='draft', index=True)
    #: Why the credit was given — the reason printed on the document.
    reason = db.Column(db.Text, nullable=True)
    subtotal = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    tax = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    #: The part of this note no document has used yet. Zero once it is applied.
    balance = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    #: When the note was voided; the reversing entry is posted on this date.
    cancelled_date = db.Column(db.Date, nullable=True)

    # Relationships
    customer = db.relationship('Customer', backref='credit_notes')
    invoice = db.relationship('Invoice', backref='credit_notes')
    lines = db.relationship(
        'CreditNoteLine', backref='credit_note', cascade='all, delete-orphan'
    )

    def prepare_document(self):
        """Number a new credit note and default its currency, before it is written."""
        # A note built from a bare `customer_id` has no relationship loaded yet, and
        # the customer's currency is what a foreign note defaults to.
        customer = self.customer
        if customer is None and self.customer_id:
            customer = db.session.get(Customer, self.customer_id)
        self.apply_currency_defaults(customer)

        if self.credit_note_number:
            # A number the caller supplied is kept, and the counter is moved past
            # it so the next note cannot collide with it.
            prefix, _, suffix = self.credit_note_number.partition('-')
            if prefix == CREDIT_NOTE_NUMBER_PREFIX and suffix.isdigit():
                DocumentSequence.reserve(CREDIT_NOTE_NUMBER_PREFIX, int(suffix))
            return

        with db.session.no_autoflush:
            number = DocumentSequence.next_number(
                CREDIT_NOTE_NUMBER_PREFIX, _highest_credit_note_number
            )
        self.credit_note_number = f"{CREDIT_NOTE_NUMBER_PREFIX}-{number:04d}"

    def document_number(self):
        """This credit note's own number, as printed on it."""
        return self.credit_note_number

    def is_editable(self):
        """True while the credit note may still be changed through the API."""
        return self.status in EDITABLE_STATUSES

    def is_posted(self):
        """True once the note is in the ledger."""
        return self.status in POSTED_STATUSES

    def calculate_totals(self):
        """Recalculate subtotal, tax, total and the unused part of the credit."""
        lines = self.all_lines()
        self.record_currency_totals(lines)
        self.subtotal, self.tax, self.total = self.base_totals(lines)

        # A voided note is nothing any more, and a posted one is a credit the
        # customer holds only until a document uses it. A draft is not a credit
        # yet, so it holds no balance — its total is what it *would* credit.
        if self.status == 'cancelled':
            self.balance = zero()
        elif self.is_posted() and self.invoice_id is None:
            self.balance = self.total
        else:
            self.balance = zero()

        return self.total

    def __repr__(self):
        return f'<CreditNote {self.credit_note_number}>'


class CreditNoteLine(DocumentLineMixin, db.Model, BaseModel):
    __tablename__ = 'credit_note_lines'
    __table_args__ = (
        db.CheckConstraint('quantity > 0', name='check_credit_note_line_quantity_positive'),
        db.CheckConstraint('unit_price >= 0', name='check_credit_note_line_unit_price_positive'),
    )

    unit_amount_field = 'unit_price'
    item_account_field = 'income_account_id'
    document_backref = 'credit_note'

    credit_note_id = db.Column(db.Integer, db.ForeignKey('credit_notes.id'), nullable=False)
    item_id = db.Column(db.Integer, db.ForeignKey('items.id'), nullable=True)
    description = db.Column(db.String(255))
    quantity = db.Column(db.Numeric(precision=20, scale=2), default=1.0)
    unit_price = db.Column(db.Numeric(precision=20, scale=4))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False)
    line_total = db.Column(db.Numeric(precision=20, scale=4), default=0.0)

    # Relationships
    item = db.relationship('Item', backref='credit_note_lines')
    account = db.relationship('Account', backref='credit_note_lines')
    taxes = db.relationship('Tax', secondary='credit_note_line_taxes')

    def prefill_from_item(self, item):
        """Fill the blanks of the line from its item, sales taxes included."""
        super().prefill_from_item(item)
        if not self.taxes and item.sales_taxes and not self.was_provided('taxes'):
            self.taxes = list(item.sales_taxes)

    def __repr__(self):
        return f'<CreditNoteLine {self.id} - {self.description}>'


# The line model is defined below the header it belongs to, so it is attached
# once both exist.
CreditNote.line_model = CreditNoteLine


def _parent_credit_note(session, line):
    """The credit note a line belongs to, loaded through its key if needed."""
    note = line.credit_note
    if note is None and line.credit_note_id:
        note = session.get(CreditNote, line.credit_note_id)
    return note


@event.listens_for(db.session, 'before_flush')
def prepare_credit_notes(session, flush_context, instances):
    """Keep every credit note a flush touches — and its invoice — in step.

    The mirror of `prepare_documents` for invoices and bills: a line added,
    changed or removed reprices the note, and a note that is posted, applied or
    voided restates the invoice it corrects, so the invoice's balance and the
    customer's balance follow the credit without any route having to remember to
    ask them to.
    """
    notes = set()
    invoices = set()

    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, CreditNoteLine):
            note = _parent_credit_note(session, obj)
            if note is not None:
                prepare_line(session, obj, note)
                notes.add(note)
        elif isinstance(obj, CreditNote):
            obj.prepare_document()
            notes.add(obj)

    for obj in list(session.deleted):
        if isinstance(obj, CreditNoteLine):
            note = _parent_credit_note(session, obj)
            if note is not None:
                notes.add(note)
        elif isinstance(obj, CreditNote):
            invoices.add(obj.invoice)

    notes.discard(None)
    for note in notes:
        if note in session.deleted:
            continue
        note.calculate_totals()
        invoices.add(note.invoice)

    for invoice in invoices:
        if invoice is not None and invoice not in session.deleted:
            with session.no_autoflush:
                invoice.calculate_totals()


def credit_note_balance(customer):
    """The open credit a customer holds, in the ledger's currency.

    Only posted notes count: a draft is not a credit yet, and a note that has been
    applied to an invoice has already reduced that invoice's balance, so counting
    it again here would take the money off twice.

    Pending notes are included, because a customer balance is recalculated in the
    same flush that records the credit.
    """
    # A vendor has no credit notes, so the caller that recalculates either kind of
    # counterparty can ask this of both without a branch of its own.
    if not hasattr(customer, 'credit_notes'):
        return zero()

    notes = list(customer.credit_notes)
    for obj in db.session.new:
        if not isinstance(obj, CreditNote) or obj in notes:
            continue
        if obj.customer is customer or (customer.id and obj.customer_id == customer.id):
            notes.append(obj)

    total = zero()
    for note in notes:
        if note in db.session.deleted:
            continue
        if note.is_posted() and note.invoice_id is None:
            total += to_decimal(note.total or 0)
    return total
