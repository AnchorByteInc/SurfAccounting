"""Closing a fiscal year into retained earnings.

Until now the balance sheet's equity section was "all-time net income": there was
no way to tell what this year had earned from what earlier years left behind, and
no way to zero the revenue and expense accounts at all (F-18, M-13).

Closing a year is an ordinary journal entry, which is the point — it is visible,
it is dated, it is reversible, and it posts through the same validations as
everything else. It debits every revenue account for its credit balance, credits
every expense account for its debit balance, and puts the difference on retained
earnings, so the profit and loss accounts start the next year at nil while the
equity section carries the result forward.

The entry is dated the last day of the fiscal year and has to fall in an open
accounting period, exactly like any other posting: close the year first, then
close its periods. Closing the same year twice is refused rather than silently
double-counted.
"""

from decimal import Decimal

from sqlalchemy import func

from ..extensions import db
from ..models.account import Account
from ..models.journal import JournalEntry, JournalEntryLine
from ..utils.calendar import fiscal_year_bounds
from ..utils.money import to_decimal
from ..utils.validation import validate_date_is_open

#: `JournalEntry.source_module` of the closing entry. Deliberately absent from
#: `utils.ledger.SOURCE_MODELS`: a closing entry has no source record, so it must
#: not be reported as an orphan.
YEAR_END_MODULE = 'YECLOSE'

#: The account types a close zeroes.
CLOSED_ACCOUNT_TYPES = ('Revenue', 'Expense')

#: Where the year's result lands. `seed.py` gives the default chart this code.
RETAINED_EARNINGS_CODE = '3100'


def retained_earnings_account():
    """The equity account a fiscal year's result is rolled into."""
    account = Account.query.filter_by(code=RETAINED_EARNINGS_CODE).first()
    if account is None:
        account = Account.query.filter(
            func.lower(Account.name) == 'retained earnings'
        ).first()
    if account is None:
        raise ValueError(
            "Closing a fiscal year needs a Retained Earnings equity account. "
            f"Create one (the default chart of accounts uses {RETAINED_EARNINGS_CODE})."
        )
    return account


def year_end_reference(year):
    """How the closing entry of `year` is found again."""
    return f"YEC-{year}"


def find_year_end_entry(year):
    return JournalEntry.query.filter_by(
        source_module=YEAR_END_MODULE, source_id=year
    ).first()


def _profit_and_loss_balances(start, end):
    """`account -> (debit - credit)` for the revenue and expense accounts in range."""
    rows = (
        db.session.query(
            JournalEntryLine.account_id,
            func.sum(JournalEntryLine.debit - JournalEntryLine.credit),
        )
        .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
        .filter(JournalEntry.date >= start, JournalEntry.date <= end)
        .group_by(JournalEntryLine.account_id)
        .all()
    )

    accounts = {
        account.id: account
        for account in Account.query.filter(Account.type.in_(CLOSED_ACCOUNT_TYPES)).all()
    }

    balances = {}
    for account_id, net in rows:
        account = accounts.get(account_id)
        if account is None:
            continue
        amount = Decimal(str(net or 0))
        if amount != 0:
            balances[account] = amount
    return balances


def close_fiscal_year(year, actor=None):
    """Post the closing entry for fiscal year `year` and return it.

    Idempotent in the sense that matters: a year that has already been closed is
    refused, with a message naming the entry that did it, rather than closed a
    second time on top of the first.
    """
    existing = find_year_end_entry(year)
    if existing is not None:
        raise ValueError(
            f"Fiscal year {year} has already been closed by journal entry "
            f"{existing.id}. Reverse that entry if the close was wrong."
        )

    start, end = fiscal_year_bounds(year)

    # The close is a posting like any other, so it lands in an open period. A
    # locked year has to be reopened first, which keeps the sequence auditable.
    validate_date_is_open(end)

    balances = _profit_and_loss_balances(start, end)
    if not balances:
        raise ValueError(
            f"Fiscal year {year} has no revenue or expense activity to close."
        )

    retained = retained_earnings_account()

    entry = JournalEntry(
        date=end,
        memo=f"Close fiscal year {year}" + (f" ({actor})" if actor else ''),
        reference=year_end_reference(year),
        transaction_type='Year End Close',
        source_module=YEAR_END_MODULE,
        source_id=year,
    )

    revenue_closed = Decimal('0.00')
    expenses_closed = Decimal('0.00')

    for account, net in sorted(balances.items(), key=lambda row: row[0].code):
        if net < 0:
            # A revenue account carries a credit balance, so closing it is a debit.
            amount = to_decimal(-net)
            entry.lines.append(JournalEntryLine(
                account_id=account.id,
                debit=amount,
                credit=Decimal('0.00'),
                description=f"Close {account.code} {account.name}",
            ))
            revenue_closed += amount
        else:
            # An expense account carries a debit balance, so closing it is a credit.
            amount = to_decimal(net)
            entry.lines.append(JournalEntryLine(
                account_id=account.id,
                debit=Decimal('0.00'),
                credit=amount,
                description=f"Close {account.code} {account.name}",
            ))
            expenses_closed += amount

    result = revenue_closed - expenses_closed
    if result > 0:
        entry.lines.append(JournalEntryLine(
            account_id=retained.id,
            debit=Decimal('0.00'),
            credit=result,
            description=f"Retained earnings for {year}",
        ))
    elif result < 0:
        entry.lines.append(JournalEntryLine(
            account_id=retained.id,
            debit=-result,
            credit=Decimal('0.00'),
            description=f"Retained earnings for {year}",
        ))

    db.session.add(entry)
    db.session.flush()
    return entry
