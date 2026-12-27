"""Bank accounts, and the reconciliation that proves the ledger agrees with them.

A `BankAccount` is the bridge between the ledger and the real world: it names the
account the money moves through (`account_id`) and, optionally, the number the
institution knows it by. That account is an asset — a bank, cash or savings
account the money sits in — or the **credit-card liability** a card statement
belongs to (M-24). Everything that moves money — a payment, a vendor payment, a
journal entry, a statement fee entered by hand — posts to that ledger account, so
its balance is the ledger's opinion of what the bank holds or the card owes.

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

**Two signs, and the one place that maps between them.** The ledger keeps one
sign convention everywhere: `debit - credit`, so an asset the money sits in is
positive and a liability the money is owed on is negative. An institution prints
its statement the way it thinks about the account, and the two agree for a bank —
money in is positive — but not for a card, where a purchase is printed positive
because it *raises* what is owed and is a credit to the liability in the ledger.
`statement_sign` and the two `to_*_amount` helpers below are the whole of that
mapping: a figure crossing between a statement and the ledger is negated for a
card and untouched for a bank, on the way in (`to_ledger_amount`) and on the way
out (`to_statement_amount`). Nothing else in the application has to know.
"""

from decimal import Decimal

from ..extensions import db
from ..utils.audit import AuthoredMixin
from .base import BaseModel

#: Statuses a reconciliation can be in. A `draft` is a work in progress and may
#: be deleted, which releases the lines it cleared; a `completed` one is the
#: record of a month that was agreed with the bank and is kept.
RECONCILIATION_STATUSES = ('draft', 'completed')

#: What kind of institution sends the statement. Derived from the ledger account
#: rather than stored in a column of its own, because a stored kind could disagree
#: with the account it points at — and the sign of every figure depends on it.
BANK_KIND = 'bank'
CREDIT_CARD_KIND = 'credit_card'


def statement_sign(bank_account):
    """Which way this account's institution writes its figures: `+1` or `-1`.

    `+1` for a bank, where the statement and the ledger run the same way, and
    `-1` for a credit card, where they run opposite ways (see the module
    docstring). A bank account with no ledger account yet is treated as a bank:
    nothing is stored for it and no figure is shown.
    """
    account = bank_account.account if bank_account is not None else None
    return -1 if account is not None and account.is_credit_card() else 1


def _signed(bank_account, amount):
    """`amount` as a `Decimal` carrying this account's sign.

    Deliberately not rounded here: the caller rounds to the ledger currency's own
    minor unit (`utils.currency.to_base_money`), and rounding to two decimals on
    the way through would lose the third one a BHD ledger keeps.
    """
    value = amount if isinstance(amount, Decimal) else Decimal(str(amount))
    signed = value * statement_sign(bank_account)
    # Nothing negated is still nothing: a balanced period must read "0.00" and not
    # the "-0.00" a card's negative zero formats as.
    return abs(signed) if signed == 0 else signed


def to_ledger_amount(bank_account, amount):
    """A figure as the institution printed it, in the ledger's own sign.

    This is the direction an import goes: a statement row, or the closing balance
    a person typed off the statement, becomes the amount the ledger compares
    against.
    """
    return _signed(bank_account, amount)


def to_statement_amount(bank_account, amount):
    """A ledger amount as the account's institution would write it.

    The direction a payload goes. Negation is its own inverse, so this is the same
    arithmetic as `to_ledger_amount`; the two names exist so that a call site says
    which way the figure is travelling.
    """
    return _signed(bank_account, amount)


class BankAccount(db.Model, BaseModel):
    __tablename__ = 'bank_accounts'
    __table_args__ = (
        db.CheckConstraint(
            'credit_limit IS NULL OR credit_limit >= 0',
            name='check_bank_account_credit_limit_positive',
        ),
    )

    name = db.Column(db.String(100), nullable=False)
    account_number = db.Column(db.String(50))
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=False) # The ledger account
    #: The most the card may owe, as the issuer states it (M-24). Null means "not
    #: recorded", which is not the same as zero: an unrecorded limit does not block
    #: a charge, where a limit of zero blocks every one.
    credit_limit = db.Column(db.Numeric(precision=20, scale=4), nullable=True)

    # Relationships
    account = db.relationship('Account', backref='bank_account')

    @property
    def kind(self):
        """What kind of statement arrives for this account: `bank` or `credit_card`.

        Read from the ledger account rather than from a column, so the kind cannot
        drift away from the account whose sign depends on it.
        """
        account = self.account
        if account is not None and account.is_credit_card():
            return CREDIT_CARD_KIND
        return BANK_KIND

    @property
    def is_credit_card(self):
        """Whether a card statement, rather than a bank statement, is reconciled here."""
        return self.kind == CREDIT_CARD_KIND

    def __repr__(self):
        return f'<BankAccount {self.name}>'


class BankReconciliation(AuthoredMixin, db.Model, BaseModel):
    """One account's reconciliation over one date range.

    `starting_balance` is the ledger balance of the account just before
    `start_date`, captured when the reconciliation is opened so the arithmetic a
    person was shown does not move under them if an old entry is later edited.
    `ending_balance` is what the statement says the account held at `end_date`.

    Both are held in the ledger's sign, like every other amount in the database: a
    card's closing balance is therefore negative when the card is owed money. The
    API reports and accepts them in the statement's own terms instead (see the
    module docstring), so the figure a person types is the figure the statement
    prints.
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

    `amount` is held in the ledger's sign: positive for money in, negative for
    money out — the same sign as a journal line's `debit - credit` on the account,
    which is what makes matching the two a comparison rather than a translation.
    A statement that prints the opposite way (a card's, where a purchase is
    positive) is negated once on the way in by `to_ledger_amount`, so the stored
    row and the stored line agree and the matcher never has to ask what kind of
    account it is looking at.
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
