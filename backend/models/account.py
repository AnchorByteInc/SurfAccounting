from ..extensions import db
from .base import BaseModel

#: What a statement of cash flows does with an account's movement. `cash` marks
#: the accounts the statement is *about*; the other three are the sections its
#: movements are reported in. An account may leave the column empty, in which case
#: `cash_flow_section()` derives one from its type and subtype — the same guess the
#: reports used to make inline, kept in one place so the dashboard, the statement
#: and the account form cannot disagree (F-15).
CASH_FLOW_CATEGORIES = ('cash', 'operating', 'investing', 'financing')

#: The subtype that marks the one liability account a statement arrives for and a
#: payment moves through. It is a liability because the money is owed rather than
#: held, but it behaves like a bank account: an institution sends a statement for
#: it and the ledger has to agree with that statement (M-24). Matched exactly and
#: case-insensitively, which is the same test the `?type=payment` filter applies
#: in `backend/accounts`, so "an account you can pay from" and "an account a
#: statement can be reconciled against" agree on what a credit card is.
CREDIT_CARD_SUBTYPE = 'Credit Card'

#: Subtype patterns the fallback matches, lower-cased and prefix-matched. They
#: exist so an existing chart of accounts classifies sensibly without being
#: edited; anything not matched is operating, which is where most of a business's
#: accounts belong.
_CASH_SUBTYPES = (
    'bank', 'cash', 'savings', 'chequing', 'checking', 'undeposited funds',
    'petty cash', 'money market',
)
_INVESTING_SUBTYPES = (
    'accumulated amortization', 'accumulated depreciation', 'machinery',
    'furniture', 'leasehold', 'property, plant', 'fixed asset', 'equipment',
    'vehicle', 'building', 'land', 'investments',
)
_FINANCING_SUBTYPES = (
    'bank loan', 'long-term liabilit', 'long term liabilit', 'mortgage',
    'partner contribution', 'partner distribution', 'share capital',
    'owner', 'opening balance equity', 'accumulated adjustment',
    'retained earnings', 'dividend', 'equity',
)


def _matches(subtype, patterns):
    return bool(subtype) and any(subtype.startswith(pattern) for pattern in patterns)


class Account(db.Model, BaseModel):
    __tablename__ = 'accounts'
    
    name = db.Column(db.String(100), nullable=False)
    code = db.Column(db.String(20), unique=True, nullable=False) # 2.2.2
    type = db.Column(db.String(50), nullable=False) # e.g. Asset, Liability, Equity, Revenue, Expense
    subtype = db.Column(db.String(50)) # e.g. Bank, Accounts Receivable, etc.
    parent_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True)
    is_active = db.Column(db.Boolean, default=True)
    is_system = db.Column(db.Boolean, default=False)
    # Which section of the statement of cash flows this account's movement belongs
    # in: cash / operating / investing / financing. Empty means "derive it", which
    # `cash_flow_section()` does from the type and subtype (F-15).
    cash_flow_category = db.Column(db.String(20), nullable=True)
    
    # 2.2.3 Relationship for parent/child accounts
    parent = db.relationship('Account', remote_side='Account.id', backref='children')

    def is_cash(self):
        """Whether this account holds cash the statement of cash flows is about."""
        return self.cash_flow_section() == 'cash'

    def is_credit_card(self):
        """Whether this is the liability a card statement belongs to (M-24).

        A card is deliberately *not* cash for the statement of cash flows: card
        debt is not money held, so counting it there would make the cash position
        include a liability. What it shares with a bank account is the thing that
        matters here — an institution sends a statement for it, and payments move
        through it.
        """
        return (
            (self.type or '').strip().lower() == 'liability'
            and (self.subtype or '').strip().lower() == CREDIT_CARD_SUBTYPE.lower()
        )

    def cash_flow_section(self):
        """The statement section this account's movement belongs to (F-15).

        A stored category always wins, except for a revenue or expense account:
        those *are* net income, and moving one out of operating would break the
        statement's reconciliation against the income statement. Without a stored
        category the answer comes from the type and subtype — cash for a bank or
        cash account, investing for a fixed asset, financing for debt and equity,
        operating for everything else.
        """
        if self.type in ('Revenue', 'Expense'):
            return 'operating'

        if self.cash_flow_category in CASH_FLOW_CATEGORIES:
            return self.cash_flow_category

        subtype = (self.subtype or '').strip().lower()

        if self.type == 'Asset' and _matches(subtype, _CASH_SUBTYPES):
            return 'cash'
        if self.type == 'Asset' and _matches(subtype, _INVESTING_SUBTYPES):
            return 'investing'
        if _matches(subtype, _FINANCING_SUBTYPES):
            return 'financing'
        if self.type in ('Liability', 'Equity') and _matches(subtype, ('loan', 'note payable')):
            return 'financing'

        return 'operating'

    def __repr__(self):
        return f'<Account {self.code} - {self.name}>'
