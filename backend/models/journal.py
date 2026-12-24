"""The general ledger: entries, their lines, and the rules both must satisfy.

The double-entry invariant is enforced here rather than in the API, because the
ledger is written from several places — the document services, the payment
service, the CSV import and the journal endpoints — and a rule that only the
endpoints apply is a rule every other path can skip. `check_journal_lines`
validates one posting, the `JournalEntry` mapper listeners refuse an unbalanced
entry on insert and update, and a session `before_flush` listener refuses a
*line* change that would leave its entry unbalanced (F-03).

The line listener is the part that was missing: the entry-level listener only
fires when the entry row itself is written, so editing, adding or deleting a
single line wrote straight through and left the trial balance permanently
non-zero. It looks at the lines the flush is about to leave behind — pending
additions included, removals excluded — so the check sees the entry as it will
be, not as it was.

Entries the ledger derived from a document or a payment are not the user's to
edit; those paths are guarded in `backend/journals/__init__.py`, which is also
where a correction is expressed as a reversing entry rather than a rewrite.
"""

from decimal import Decimal

from sqlalchemy import event, inspect

from ..extensions import db
from ..utils.audit import AuthoredMixin
from ..utils.money import to_decimal
from ..utils.validation import validate_date_is_open
from .base import BaseModel


def check_journal_lines(lines):
    """Refuse a set of journal lines that does not form a valid posting.

    One posting has at least one line, no negative amount, exactly one of debit
    and credit on each line, and debits that equal credits. Raising `ValueError`
    is what every caller — service, model listener, API — turns into a refusal.
    """
    lines = list(lines)
    if not lines:
        raise ValueError("Journal entry must have at least one line.")

    debits = Decimal('0.00')
    credits = Decimal('0.00')
    for line in lines:
        debit = to_decimal(line.debit or 0)
        credit = to_decimal(line.credit or 0)

        if debit < 0 or credit < 0:
            raise ValueError("Journal entry amounts cannot be negative.")
        if debit > 0 and credit > 0:
            raise ValueError("A single journal entry line cannot have both debit and credit.")
        if debit == 0 and credit == 0:
            raise ValueError("A journal entry line must have either a debit or a credit.")

        debits += debit
        credits += credit

    if debits != credits:
        raise ValueError(
            f"Journal entry is not balanced. Total Debits: {debits}, Total Credits: {credits}"
        )


class JournalEntry(AuthoredMixin, db.Model, BaseModel):
    __tablename__ = 'journal_entries'
    
    date = db.Column(db.Date, nullable=False, index=True)
    memo = db.Column(db.String(255))
    reference = db.Column(db.String(100))
    
    # New metadata columns
    transaction_type = db.Column(db.String(50)) # e.g., Expense, Journal Entry, Transfer, Deposit, Invoice, Payment, Credit Card Payment
    source_module = db.Column(db.String(20))    # e.g., "INV", "BILL", "PAY"
    source_id = db.Column(db.Integer)           # ID of the source record (Invoice ID, Bill ID, Payment ID, etc.)
    vendor_id = db.Column(db.Integer, db.ForeignKey('vendors.id'), nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=True)

    # Relationships
    lines = db.relationship('JournalEntryLine', backref='journal_entry', cascade='all, delete-orphan')
    vendor = db.relationship('Vendor', backref='journal_entries')
    customer = db.relationship('Customer', backref='journal_entries')

    def total_debit(self):
        """The size of this entry: the debit side, which equals the credit side.

        One number for "how big is this posting", which the approval limit needs
        and which the entry's own screen shows next to the balance.
        """
        return sum((to_decimal(line.debit or 0) for line in self.lines), Decimal('0.00'))

    def is_balanced(self):
        """2.2.14 Enforce debit/credit balance validation method"""
        debits = sum(to_decimal(line.debit or 0) for line in self.lines)
        credits = sum(to_decimal(line.credit or 0) for line in self.lines)
        return debits == credits

    def __repr__(self):
        return f'<JournalEntry {self.id} - {self.date}>'


@event.listens_for(JournalEntry, 'before_insert')
@event.listens_for(JournalEntry, 'before_update')
def validate_journal_entry_balance(mapper, connection, target):
    """3.1.2 Prevent journal entry save if unbalanced"""
    if not target.is_balanced():
        debits = sum(to_decimal(line.debit or 0) for line in target.lines)
        credits = sum(to_decimal(line.credit or 0) for line in target.lines)
        raise ValueError(f"Journal entry is not balanced. Total Debits: {debits}, Total Credits: {credits}")


class JournalEntryLine(db.Model, BaseModel):
    __tablename__ = 'journal_entry_lines'
    __table_args__ = (
        db.CheckConstraint('debit >= 0', name='check_journal_line_debit_positive'),
        db.CheckConstraint('credit >= 0', name='check_journal_line_credit_positive'),
    )
    
    journal_entry_id = db.Column(db.Integer, db.ForeignKey('journal_entries.id'), nullable=False, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False, index=True)
    debit = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    credit = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    description = db.Column(db.Text)
    #: The bank reconciliation that matched this line to a statement row. A line
    #: on a bank account that is still `None` is outstanding: the ledger has it
    #: and the bank has not reported it (or nobody has looked yet).
    reconciliation_id = db.Column(
        db.Integer, db.ForeignKey('bank_reconciliations.id'), nullable=True, index=True
    )

    # Relationships
    account = db.relationship('Account', backref='journal_lines')
    reconciliation = db.relationship('BankReconciliation', backref='cleared_journal_lines')

    @property
    def signed_amount(self):
        """This line as the bank sees it: money in is positive, money out negative."""
        return to_decimal(self.debit or 0) - to_decimal(self.credit or 0)

    def __repr__(self):
        return f'<JournalEntryLine {self.id}: Account {self.account_id} D:{self.debit} C:{self.credit}>'


def _parent_entry(session, line):
    """The entry `line` belongs to, loaded through its key when the link is bare."""
    entry = line.journal_entry
    if entry is None and line.journal_entry_id:
        entry = session.get(JournalEntry, line.journal_entry_id)
    return entry


def lines_after_flush(session, entry):
    """The lines `entry` will have once the flush in progress is done.

    The loaded collection plus the lines this flush is about to insert, minus the
    ones it is about to remove. A line created with only `journal_entry_id` set
    never lands in the collection, which is exactly how a single line used to
    bypass the balance check — so it is collected from the session here.
    """
    lines = [line for line in entry.lines if line not in session.deleted]
    for obj in session.new:
        if not isinstance(obj, JournalEntryLine) or obj in lines:
            continue
        if obj.journal_entry is entry or (entry.id and obj.journal_entry_id == entry.id):
            lines.append(obj)
    return lines


def _date_is_new_or_changed(entry):
    """Whether this flush is posting `entry` into a period for the first time.

    Re-deriving an entry on its own date — which the document syncs do on every
    flush that touches a posted document — restates nothing, so the closed-period
    lock is not re-applied to it. A new entry, or one whose date is being moved,
    is a posting and has to fall in an open period.
    """
    if entry.id is None:
        return True
    return inspect(entry).attrs.date.history.has_changes()


@event.listens_for(db.session, 'before_flush')
def validate_journal_entry_lines(session, flush_context, instances):
    """Refuse a line change that would leave its entry invalid (F-03).

    This is the gap the entry-level listeners left open: they fire when the entry
    row is written, and changing, adding or deleting a single line does not write
    the entry row. Every entry whose lines this flush touches is validated as it
    will stand afterwards.
    """
    entries = set()

    for obj in list(session.new) + list(session.dirty):
        if isinstance(obj, JournalEntryLine):
            entry = _parent_entry(session, obj)
            if entry is not None:
                entries.add(entry)

    for obj in list(session.deleted):
        if isinstance(obj, JournalEntryLine):
            entry = _parent_entry(session, obj)
            if entry is not None:
                entries.add(entry)

    for entry in entries:
        # An entry being removed takes its lines with it; there is nothing left
        # to keep balanced.
        if entry in session.deleted:
            continue

        check_journal_lines(lines_after_flush(session, entry))

        if _date_is_new_or_changed(entry):
            validate_date_is_open(entry.date)
