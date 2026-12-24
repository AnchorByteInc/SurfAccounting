"""Opening balances: the figures a new set of books starts from (M-13).

A business that starts keeping books here already has a balance sheet: cash in the
bank, what customers owe, what the bank is owed, what the equipment is worth. The
only way to enter those figures used to be the CSV journal import, which asks the
person opening the books to know the internal shape of a journal entry — a date
column, an account-code column and a debit/credit pair on every line. That is a
developer's view of a posting, not a bookkeeper's view of a balance sheet.

This module is the guided version, and it holds the whole rule rather than the
route, so the API and any future importer or MCP tool cannot disagree about it:

* **Only balance-sheet accounts carry an opening figure.** Asset, Liability and
  Equity accounts are what a balance sheet is made of; a Revenue or Expense
  account starts the period at nil. An opening amount on one of those is a mistake
  about what the entry means, not a preference, so it is refused by name.
* **The set has to balance.** Debits equal credits or nothing is posted, and the
  refusal carries the difference so the person can see which side is short.
* **The books are opened once.** A second set is refused, and the refusal names
  the reversal route: correcting the figures is a reversal (dated in an open
  period) followed by the corrected set, which keeps both what was posted and what
  replaced it.
* **The result is an ordinary journal entry.** It is dated, it appears in the
  general journal, it posts through the same validations as every other entry and
  it reverses the same way. `source_module` marks it so the screen can find it
  again; it is deliberately absent from `utils.ledger.SOURCE_MODELS`, because no
  record posted it — the person who entered it owns it, and the ledger must not
  treat it as an orphan of a document that never existed.

Amounts are `Decimal` from end to end and leave as the ledger currency's own
strings, so no figure is rounded on the way through JSON (F-18).
"""

from datetime import date
from decimal import InvalidOperation

from ..extensions import db
from ..models.account import Account
from ..models.journal import JournalEntry, JournalEntryLine
from ..utils.authz import check_approval_limit
from ..utils.currency import money_json
from ..utils.ledger import get_account_balance
from ..utils.money import to_decimal, zero
from ..utils.validation import parse_date, validate_date_is_open
from .journal_service import find_reversal, reverse_journal_entry

#: `JournalEntry.source_module` of the opening entry. Deliberately absent from
#: `utils.ledger.SOURCE_MODELS`: an opening balance has no source record, so it
#: must not be reported as an orphan, and it stays the caller's to reverse.
OPENING_BALANCE_MODULE = 'OPENBAL'

#: What the entry calls itself in the general journal.
OPENING_BALANCE_TRANSACTION_TYPE = 'Opening Balance'

#: The account types a balance sheet is made of, and therefore the only ones an
#: opening figure can belong to.
BALANCE_SHEET_TYPES = ('Asset', 'Liability', 'Equity')

#: `JournalEntry.memo` is a 255-character column; a longer memo is refused rather
#: than quietly cut short, because a memo the caller did not write is worse than a
#: refusal.
MEMO_LENGTH = 255


def opening_reference(entry_date):
    """How the opening entry is recognised in the journal: `OPEN-<year>`."""
    return f'OPEN-{entry_date.year}'


def find_opening_entry():
    """The opening entry that stands, or `None` when the books are not open yet.

    Only the newest opening entry that has not been reversed counts. A reversed one
    is history: its figures net to nil, so the screen should offer the empty table
    again and the corrected set can be entered over it.
    """
    entries = (
        JournalEntry.query
        .filter_by(source_module=OPENING_BALANCE_MODULE)
        .order_by(JournalEntry.id.desc())
        .all()
    )

    for entry in entries:
        if find_reversal(entry) is None:
            return entry
    return None


def get_opening_balances():
    """The guided table: the opening entry, and every balance-sheet account.

    One request answers the whole screen — what the books were opened at, what each
    balance-sheet account carries today, and whether the set balances — so the
    table renders without a second call per account. The figures come from the
    entry rather than from anything stored on the account: an opening balance is a
    posting, and the ledger is the record of it.
    """
    entry = find_opening_entry()
    amounts = _opening_amounts(entry)

    rows = []
    debits = zero()
    credits = zero()

    for account in _balance_sheet_accounts():
        debit, credit = amounts.get(account.id, (zero(), zero()))
        debits += debit
        credits += credit
        rows.append({
            'account_id': account.id,
            'code': account.code,
            'name': account.name,
            'type': account.type,
            'debit': money_json(debit),
            'credit': money_json(credit),
            # Debit-positive, as the ledger keeps it: a liability's balance is
            # negative here, and the screen shows it on the credit side.
            'current_balance': money_json(get_account_balance(account.id)),
        })

    return {
        'entry': entry_payload(entry),
        'accounts': rows,
        'difference': money_json(debits - credits),
        'balanced': debits == credits,
    }


def entry_payload(entry):
    """The opening entry as the API describes it, or `None` when there is none.

    The same field names `GET /api/journal_entries/<id>` answers with, so the
    screen can hand the entry straight to the journal view, with the amounts as the
    ledger currency's strings rather than the raw four-decimal column (F-18).
    """
    if entry is None:
        return None

    return {
        'id': entry.id,
        'date': entry.date.isoformat() if entry.date else None,
        'memo': entry.memo,
        'reference': entry.reference,
        'transaction_type': entry.transaction_type,
        'source_module': entry.source_module,
        'source_id': entry.source_id,
        'lines': [
            {
                'id': line.id,
                'journal_entry_id': line.journal_entry_id,
                'account_id': line.account_id,
                'debit': money_json(line.debit or 0),
                'credit': money_json(line.credit or 0),
                'description': line.description,
            }
            for line in entry.lines
        ],
    }


def post_opening_balances(entry_date, lines, memo=None):
    """Post a set of opening figures as one dated journal entry and return it.

    Every refusal is a `ValueError` carrying a sentence a bookkeeper can act on,
    and nothing is written before the checks pass, so a refused set leaves the
    session exactly as it was. The caller commits.
    """
    entry_date = parse_date(entry_date, 'date')
    if entry_date is None:
        raise ValueError(
            "An opening balance needs a date: the day the books open, which is the "
            "date every figure in the set is as at."
        )

    existing = find_opening_entry()
    if existing is not None:
        raise ValueError(
            f"The books already have an opening entry — journal entry {existing.id}, "
            f"dated {existing.date.isoformat()} and referenced "
            f"{existing.reference or 'without a reference'}. The books are opened "
            "once: correct the figures by reversing that entry with "
            f"POST /api/journal_entries/{existing.id}/reverse, then post the "
            "corrected set."
        )

    # The entry is a posting like any other, so it lands in an open period: a set
    # of figures dated into a month that has been signed off would restate it.
    validate_date_is_open(entry_date)

    normalised = _normalise_lines(lines)
    debits, credits = _totals(normalised)
    if debits != credits:
        _refuse_unbalanced(debits, credits)

    # An opening balance is a commitment of its own, like any other manual journal
    # entry, so an account with an approval limit may not post one above it (M-11).
    check_approval_limit(debits, "opening balance")

    entry = JournalEntry(
        date=entry_date,
        memo=_memo(memo, entry_date),
        reference=opening_reference(entry_date),
        transaction_type=OPENING_BALANCE_TRANSACTION_TYPE,
        source_module=OPENING_BALANCE_MODULE,
    )
    entry.lines = [
        JournalEntryLine(
            account_id=account.id,
            debit=debit,
            credit=credit,
            description=f"Opening balance {account.code} {account.name}",
        )
        for account, debit, credit in normalised
    ]

    db.session.add(entry)
    db.session.flush()
    return entry


def reverse_opening_balances(reversal_date=None):
    """Take the opening figures back out, leaving the entry where it is.

    This is the correction path the "opened once" rule points at. A reversal dated
    in an open period mirrors the entry, so what was posted stays visible in its own
    period and its net effect is nil; the corrected set can then be entered.
    `reversal_date` defaults to today.
    """
    entry = find_opening_entry()
    if entry is None:
        raise ValueError(
            "The books have no opening entry to reverse. Either they have not been "
            "opened yet, or the opening entry has already been reversed."
        )

    reversal_date = parse_date(reversal_date, 'date') or date.today()
    return reverse_journal_entry(entry, reversal_date)


# ---------------------------------------------------------------------------
# The rules, one at a time
# ---------------------------------------------------------------------------

def _balance_sheet_accounts():
    """Every Asset, Liability and Equity account, in chart order.

    Inactive accounts are included: an account deactivated after the books were
    opened still carries the figure it was opened at, and leaving it out would make
    the table disagree with the ledger.
    """
    return (
        Account.query
        .filter(Account.type.in_(BALANCE_SHEET_TYPES))
        .order_by(Account.code)
        .all()
    )


def _opening_amounts(entry):
    """`account_id -> (debit, credit)` as the opening entry posts them."""
    amounts = {}
    if entry is None:
        return amounts

    for line in entry.lines:
        debit, credit = amounts.get(line.account_id, (zero(), zero()))
        amounts[line.account_id] = (
            debit + to_decimal(line.debit or 0),
            credit + to_decimal(line.credit or 0),
        )
    return amounts


def _memo(memo, entry_date):
    """The entry's memo: the caller's, or a sentence naming what the set is."""
    if memo is None:
        return f"Opening balances at {entry_date.isoformat()}"

    memo = str(memo).strip()
    if not memo:
        return f"Opening balances at {entry_date.isoformat()}"
    if len(memo) > MEMO_LENGTH:
        raise ValueError(
            f"The memo is {len(memo)} characters; the longest a memo can be is "
            f"{MEMO_LENGTH}."
        )
    return memo


def _amount(payload, key, position):
    """One side of a line, as a `Decimal`, or a refusal naming the line."""
    raw = payload.get(key)
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        return zero()

    try:
        return to_decimal(raw)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError(
            f"Line {position}: '{key}' must be an amount, not {raw!r}."
        ) from error


def _normalise_lines(lines):
    """The set as `(account, debit, credit)` triples, or a refusal naming the line.

    A line carries one side and a figure, because that is what a posting line is:
    the guided table fills in the accounts that have an amount and leaves the rest
    out, so an all-zero line is a mistake about which row it is rather than an
    account that opens at nil.
    """
    if not lines:
        raise ValueError(
            "An opening balance needs at least one account with an amount. Enter "
            "the balance-sheet figures the books open at."
        )

    normalised = []
    seen = set()

    for position, payload in enumerate(lines, start=1):
        if not isinstance(payload, dict):
            raise ValueError(f"Line {position} must be an object with an account_id.")

        raw_account_id = payload.get('account_id')
        try:
            account_id = int(raw_account_id)
        except (TypeError, ValueError) as error:
            raise ValueError(f"Line {position} has no account_id.") from error

        # `int(1.7)` is 1, and an opening figure landing on the account next door
        # is not a rounding error to shrug at.
        if isinstance(raw_account_id, float) and not raw_account_id.is_integer():
            raise ValueError(
                f"Line {position}: account_id must be a whole number, not "
                f"{raw_account_id!r}."
            )

        account = db.session.get(Account, account_id)
        if account is None:
            raise ValueError(f"Line {position}: account {account_id} does not exist.")

        if account_id in seen:
            raise ValueError(
                f"Line {position}: {account.code} {account.name} appears more than "
                "once. Give each account one figure — combine them into the net "
                "amount you meant to open it at."
            )
        seen.add(account_id)

        if account.type not in BALANCE_SHEET_TYPES:
            raise ValueError(
                f"Line {position}: {account.code} {account.name} is a "
                f"{account.type} account. Opening balances are balance-sheet "
                "figures — Asset, Liability and Equity — because the profit and "
                "loss accounts start the period at nil."
            )

        debit = _amount(payload, 'debit', position)
        credit = _amount(payload, 'credit', position)

        if debit < 0 or credit < 0:
            raise ValueError(
                f"Line {position}: an opening balance cannot be negative. Put the "
                "amount on the side it belongs on — debit what is owned, credit what "
                "is owed or what the owners have in."
            )
        if debit > 0 and credit > 0:
            raise ValueError(
                f"Line {position}: {account.code} {account.name} has both a debit "
                "and a credit. A line is one or the other."
            )
        if debit == 0 and credit == 0:
            raise ValueError(
                f"Line {position}: {account.code} {account.name} has no amount. "
                "Leave the accounts that open at nil out of the set."
            )

        normalised.append((account, debit, credit))

    return normalised


def _totals(normalised):
    """The two sides of the set, as Decimals."""
    debits = sum((debit for _, debit, _ in normalised), zero())
    credits = sum((credit for _, _, credit in normalised), zero())
    return debits, credits


def _refuse_unbalanced(debits, credits):
    """Refuse a set whose two sides differ, saying by how much and on which side."""
    difference = debits - credits
    side = 'debit' if difference > 0 else 'credit'

    raise ValueError(
        f"The opening balances do not balance: debits total {money_json(debits)} "
        f"and credits total {money_json(credits)}, a difference of "
        f"{money_json(abs(difference))} more on the {side} side. Every set of "
        "opening figures has two sides — what the business owns on the debit side, "
        "and what it owes and is worth on the credit side."
    )
