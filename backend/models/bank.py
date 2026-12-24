"""Bank accounts, and the reconciliation that proves the ledger agrees with them.

A `BankAccount` is the bridge between the ledger and the real world: it names the
asset account the money actually sits in (`account_id`) and, optionally, the
number the bank knows it by. Everything that moves cash — a payment, a vendor
payment, a journal entry, a statement fee entered by hand — posts to that ledger
account, so its balance is the ledger's opinion of what the bank holds.

A `BankReconciliation` is how that opinion is tested. It covers one date range of
one account and holds the closing balance the *statement* claims
(`ending_balance`). The ledger side of the test is the lines that have been
*cleared*: each `JournalEntryLine` on the account carries a `reconciliation_id`
once a reconciliation has matched it, so a line that never appears on a statement
stays visibly uncleared instead of quietly being assumed correct.

`BankStatementLine` is the statement itself, as imported. Keeping the imported
rows — rather than only the resulting tick marks — is what makes a half-finished
reconciliation resumable and an auto-match reviewable: the difference between
"the bank said this" and "the ledger says that" is then a query, not a memory of
what somebody pasted into a spreadsheet.
"""

from ..extensions import db
from ..utils.audit import AuthoredMixin
from .base import BaseModel

#: Statuses a reconciliation can be in. A `draft` is a work in progress and may
#: be deleted, which releases the lines it cleared; a `completed` one is the
#: record of a month that was agreed with the bank and is kept.
RECONCILIATION_STATUSES = ('draft', 'completed')


class BankAccount(db.Model, BaseModel):
    __tablename__ = 'bank_accounts'
    
    name = db.Column(db.String(100), nullable=False)
    account_number = db.Column(db.String(50))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False) # The ledger account
    
    # Relationships
    account = db.relationship('Account', backref='bank_account')

    def __repr__(self):
        return f'<BankAccount {self.name}>'


class BankReconciliation(AuthoredMixin, db.Model, BaseModel):
    """One account's reconciliation over one date range.

    `starting_balance` is the ledger balance of the account just before
    `start_date`, captured when the reconciliation is opened so the arithmetic a
    person was shown does not move under them if an old entry is later edited.
    `ending_balance` is what the statement says the account held at `end_date`.
    """

    __tablename__ = 'bank_reconciliations'
    __table_args__ = (
        db.CheckConstraint(
            'end_date >= start_date', name='check_reconciliation_end_after_start'
        ),
    )

    bank_account_id = db.Column(db.Integer, db.ForeignKey('bank_accounts.id'), nullable=False, index=True)
    start_date = db.Column(db.Date, nullable=False)
    end_date = db.Column(db.Date, nullable=False)
    #: The ledger balance of the bank's account immediately before `start_date`.
    starting_balance = db.Column(db.Numeric(precision=20, scale=4), nullable=False, default=0)
    #: The closing balance the bank statement reports at `end_date`.
    ending_balance = db.Column(db.Numeric(precision=20, scale=4), nullable=False, default=0)
    status = db.Column(db.String(20), default='draft', index=True) # draft, completed
    completed_date = db.Column(db.Date, nullable=True)
    notes = db.Column(db.Text, nullable=True)

    # Relationships
    bank_account = db.relationship('BankAccount', backref='reconciliations')
    statement_lines = db.relationship(
        'BankStatementLine',
        backref='reconciliation',
        cascade='all, delete-orphan',
        order_by='BankStatementLine.date',
    )

    def is_editable(self):
        """True while the reconciliation is still a work in progress."""
        return self.status == 'draft'

    def cleared_lines(self):
        """The ledger lines this reconciliation has matched to the statement."""
        return list(self.cleared_journal_lines)

    def __repr__(self):
        return f'<BankReconciliation {self.id} for {self.bank_account_id}>'


class BankStatementLine(db.Model, BaseModel):
    """One row of an imported bank statement.

    `amount` is signed the way the statement reads it: positive for money in,
    negative for money out. That is the same sign as a ledger line's
    `debit - credit` on an asset account, which is what makes matching the two a
    comparison rather than a translation.
    """

    __tablename__ = 'bank_statement_lines'

    reconciliation_id = db.Column(
        db.Integer, db.ForeignKey('bank_reconciliations.id'), nullable=False, index=True
    )
    date = db.Column(db.Date, nullable=False, index=True)
    description = db.Column(db.String(255))
    reference = db.Column(db.String(100))
    amount = db.Column(db.Numeric(precision=20, scale=4), nullable=False)
    #: The ledger line this statement row was matched to, if any.
    journal_entry_line_id = db.Column(
        db.Integer, db.ForeignKey('journal_entry_lines.id'), nullable=True, index=True
    )

    journal_entry_line = db.relationship('JournalEntryLine', backref='statement_lines')

    @property
    def is_matched(self):
        """True once this statement row has been paired with a ledger line."""
        return self.journal_entry_line_id is not None

    def __repr__(self):
        return f'<BankStatementLine {self.id} {self.date} {self.amount}>'
