"""Bank reconciliation: proving the ledger agrees with the statement (M-01).

A reconciliation covers one date range of one bank account — an asset account, or
the credit card liability a card statement belongs to (M-24). It holds two things
the ledger cannot derive on its own — the closing balance the *statement* claims
and the statement's own rows — and it answers one question: is the difference
between them zero, and if not, which item explains it?

Three rules shape this module.

* **The starting balance is captured, not recomputed.** It is the ledger balance
  of the bank's account immediately before `start_date`, taken once when the
  reconciliation is opened, so an entry posted into an earlier period afterwards
  cannot quietly move the figure a person was shown.
* **Clearing is a pointer, not a copy.** A ledger line is cleared by setting
  `JournalEntryLine.reconciliation_id`, which is what makes "the bank has not
  reported this yet" a fact about the ledger rather than a tick box on a screen.
  A line cleared by a *later* period is history and is not offered again; a line
  cleared by *this* period but dated before it is an outstanding item from an
  earlier period, and it is deliberately excluded from `cleared_total`.
* **Nothing is thrown away that explains a difference.** An imported statement
  row stays until somebody explains it, because the unexplained row is the reason
  a reconciliation is not finished. Matching is a proposal the person confirms
  through `set_cleared_lines`.

Everything in here is in the ledger's sign — the sign `_figures` and
`complete_reconciliation` do their arithmetic in. A statement does not always use
that sign, so the boundary translates: `to_ledger_amount` on the way in (an
imported row, a closing balance a person typed) and `to_statement_amount` on the
way out (everything `summary` reports). A card's figures are therefore negated
once in each direction and a bank's are not, which is what makes the payload a
person reads say what their statement says (M-24).

Every refusal is a `ValueError` with a sentence a bookkeeper can act on, and the
routes turn it into a `400`. Nothing is written before the checks pass, so a
refused import or completion leaves the session exactly as it was.
"""

import csv
import io
import re
from datetime import date
from decimal import Decimal, InvalidOperation

from sqlalchemy import func, or_

from ..extensions import db
from ..models.bank import (
    BankAccount,
    BankReconciliation,
    BankStatementLine,
    to_ledger_amount,
    to_statement_amount,
)
from ..models.journal import JournalEntry, JournalEntryLine
from ..utils.currency import money_json, to_base_money
from ..utils.ledger import get_account_balance
from ..utils.money import to_decimal, zero
from ..utils.validation import parse_date

#: How far a statement row and a ledger line may be apart in date and still be
#: the same transaction. A cheque clears the bank days after it is posted, so the
#: match is on the amount and the *nearest* date, not on an exact day.
MATCH_WINDOW_DAYS = 7

#: Amounts are compared with a tolerance rather than for equality: an export that
#: rounds to the cent must still match the ledger's exact amount.
MATCH_TOLERANCE = Decimal('0.005')

#: The widths `BankStatementLine` declares. A statement's text is copied in as far
#: as it fits rather than refused, because it describes a transaction that has
#: already happened.
DESCRIPTION_LENGTH = 255
REFERENCE_LENGTH = 100

#: Marks a field the caller did not send, which is not the same as sending `null`
#: to clear it: a note can be emptied, a closing balance cannot.
UNSET = object()

#: The header names a bank's export may use for each column we read. The same
#: three columns are labelled differently by every bank, and somebody pasting an
#: export should not have to rename them first.
_DATE_COLUMNS = ('date', 'transaction_date', 'posted_date', 'value_date')
_AMOUNT_COLUMNS = ('amount',)
_DEBIT_COLUMNS = ('debit',)
_CREDIT_COLUMNS = ('credit',)
_DESCRIPTION_COLUMNS = ('description', 'details', 'narrative', 'memo')
_REFERENCE_COLUMNS = ('reference', 'ref')


# ---------------------------------------------------------------------------
# Opening and maintaining a reconciliation
# ---------------------------------------------------------------------------

def _ledger_balance_before(bank_account, before_date):
    """The ledger's opinion of the bank account immediately before `before_date`.

    Taken once, when the reconciliation is opened (see the module docstring), and
    from the journal lines rather than the account's stored balance, because the
    balance is only as fresh as the last flush.
    """
    total = (
        db.session.query(
            func.coalesce(func.sum(JournalEntryLine.debit - JournalEntryLine.credit), 0)
        )
        .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
        .filter(JournalEntryLine.account_id == bank_account.account_id)
        .filter(JournalEntry.date < before_date)
        .scalar()
    )
    return to_decimal(total or 0)


def _require_draft(reconciliation, action):
    """Refuse to `action` a reconciliation that has already been agreed."""
    if reconciliation.is_editable():
        return
    raise ValueError(
        f"Reconciliation {reconciliation.id} is {reconciliation.status}, so you cannot "
        f"{action} it. A completed reconciliation is the record of a period that was "
        "agreed with the bank; open a new one for the next period."
    )


def open_reconciliation(bank_account_id, start_date, end_date, ending_balance, notes=None):
    """Start reconciling one bank account over one period.

    Only one draft per account may exist at a time: two open reconciliations would
    offer the same uncleared line to both, and the first to be completed would
    decide what the second is allowed to see. A completed one does not block a new
    period, which is what lets the next month be started on the same day.
    """
    bank_account = db.session.get(BankAccount, bank_account_id)
    if bank_account is None:
        raise ValueError(f"Bank account with id {bank_account_id} not found")

    start_date = parse_date(start_date, 'start_date')
    end_date = parse_date(end_date, 'end_date')
    if start_date is None or end_date is None:
        raise ValueError("A reconciliation needs a start date and an end date.")
    if end_date < start_date:
        raise ValueError(
            f"The end date {end_date.isoformat()} is before the start date "
            f"{start_date.isoformat()}."
        )

    draft = BankReconciliation.query.filter_by(
        bank_account_id=bank_account.id, status='draft'
    ).first()
    if draft is not None:
        raise ValueError(
            f"Bank account '{bank_account.name}' already has an unfinished "
            f"reconciliation (id {draft.id}, {draft.start_date.isoformat()} to "
            f"{draft.end_date.isoformat()}). Complete or delete it first."
        )

    reconciliation = BankReconciliation(
        bank_account_id=bank_account.id,
        start_date=start_date,
        end_date=end_date,
        starting_balance=_ledger_balance_before(bank_account, start_date),
        # The caller sent the figure the statement prints; the ledger holds it in
        # its own sign (M-24).
        ending_balance=to_base_money(to_ledger_amount(bank_account, ending_balance or 0)),
        status='draft',
        notes=notes,
    )
    db.session.add(reconciliation)
    db.session.flush()
    return reconciliation


def update_reconciliation(reconciliation, ending_balance=UNSET, notes=UNSET):
    """Correct the statement balance or the note on a draft.

    These are the only two fields a person may set after the reconciliation is
    opened. Everything else is either derived (the starting balance, the cleared
    total, the difference) or comes from the statement, and moving any of them
    after the arithmetic has been shown would make it a memory rather than a
    record.
    """
    _require_draft(reconciliation, 'change')

    if ending_balance is not UNSET:
        if ending_balance is None:
            raise ValueError(
                "The statement's closing balance cannot be cleared: it is the figure "
                "the difference is measured against. Set it to what the bank reports."
            )
        reconciliation.ending_balance = to_base_money(
            to_ledger_amount(reconciliation.bank_account, ending_balance)
        )
    if notes is not UNSET:
        reconciliation.notes = notes or None

    db.session.flush()
    return reconciliation


def delete_reconciliation(reconciliation):
    """Throw away a draft, releasing the lines and statement rows it held.

    Only a draft may go. A completed reconciliation is the record that a period
    agreed with the bank, and deleting it would release lines that a later period
    has already treated as settled — so the answer to "this one is wrong" is to
    correct the ledger and reconcile again, not to erase the agreement.
    """
    _require_draft(reconciliation, 'delete')

    for line in _cleared_lines(reconciliation):
        line.reconciliation_id = None

    # The statement rows belong to the reconciliation, so the relationship's
    # delete-orphan cascade removes them with it.
    db.session.delete(reconciliation)
    db.session.flush()
    return reconciliation


# ---------------------------------------------------------------------------
# The two sides: the ledger lines and the statement rows
# ---------------------------------------------------------------------------

def _ledger_lines(reconciliation):
    """The ledger lines this reconciliation may clear, as `(line, entry)` pairs.

    Every line on the bank account's ledger account dated on or before the end
    date that is still outstanding, plus the ones this reconciliation has already
    cleared. A line cleared by an *earlier* reconciliation is not offered: it is
    settled history, and offering it again would let one period claim another's
    items. The entry is returned alongside the line because its date decides both
    ordering and which period an item belongs to.
    """
    return (
        db.session.query(JournalEntryLine, JournalEntry)
        .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
        .filter(JournalEntryLine.account_id == reconciliation.bank_account.account_id)
        .filter(JournalEntry.date <= reconciliation.end_date)
        .filter(or_(
            JournalEntryLine.reconciliation_id.is_(None),
            JournalEntryLine.reconciliation_id == reconciliation.id,
        ))
        .order_by(JournalEntry.date, JournalEntryLine.id)
        .all()
    )


def _cleared_lines(reconciliation):
    """The ledger lines this reconciliation currently holds."""
    return JournalEntryLine.query.filter_by(reconciliation_id=reconciliation.id).all()


def _statement_lines(reconciliation):
    """This reconciliation's imported rows, oldest first and stable within a day."""
    return sorted(reconciliation.statement_lines, key=lambda row: (row.date, row.id))


def _figures(reconciliation):
    """The arithmetic of a reconciliation, in `Decimal`s.

    `summary` renders these and `complete_reconciliation` judges them, so the
    figure a person is shown and the figure that gates completion cannot differ.
    """
    rows = _ledger_lines(reconciliation)
    cleared_total = sum(
        (
            line.signed_amount
            for line, entry in rows
            if line.reconciliation_id == reconciliation.id
            and reconciliation.start_date <= entry.date <= reconciliation.end_date
        ),
        zero(),
    )

    starting_balance = to_decimal(reconciliation.starting_balance or 0)
    cleared_balance = starting_balance + cleared_total
    difference = to_decimal(reconciliation.ending_balance or 0) - cleared_balance

    statement_lines = _statement_lines(reconciliation)

    return {
        'rows': rows,
        'starting_balance': starting_balance,
        'cleared_total': cleared_total,
        'cleared_balance': cleared_balance,
        'difference': difference,
        'statement_lines': statement_lines,
        'statement_total': sum(
            (to_decimal(row.amount or 0) for row in statement_lines), zero()
        ),
        'unmatched_statement_lines': sum(1 for row in statement_lines if not row.is_matched),
    }


def summary(reconciliation, include_lines=True):
    """One reconciliation as the API describes it: the arithmetic and the detail.

    The arithmetic is `starting_balance + cleared_total = cleared_balance`, which
    the statement's `ending_balance` is compared with to give `difference`. Only
    the lines cleared *inside* the period count towards `cleared_total`: a line
    dated before the period is an outstanding item carried over, so it is shown in
    `lines` (it is cleared, and the next period must not offer it again) but it
    does not explain this period's movement.

    Every amount is reported in the statement's own terms — what the bank holds or
    what the card owes — rather than in the ledger's sign, because the payload is
    what a person compares against the paper in their hand (M-24). Negating every
    term of the arithmetic leaves it true, so the five figures stay consistent with
    each other and `difference` still reaches zero when the period agrees.

    `include_lines=False` leaves out the two per-line arrays for the list
    endpoint, which shows many reconciliations at once and needs only the figures.
    """
    bank_account = reconciliation.bank_account
    account = bank_account.account
    figures = _figures(reconciliation)

    def statement_terms(amount):
        """One figure of this reconciliation as the institution writes it."""
        return money_json(to_statement_amount(bank_account, amount))

    payload = {
        "id": reconciliation.id,
        "bank_account_id": reconciliation.bank_account_id,
        "bank_account": {
            "id": bank_account.id,
            "name": bank_account.name,
            "account_number": bank_account.account_number,
            "account_id": bank_account.account_id,
            "account_code": account.code if account else None,
            "account_name": account.name if account else None,
            "kind": bank_account.kind,
            "balance": statement_terms(get_account_balance(bank_account.account_id)),
        },
        "start_date": reconciliation.start_date.isoformat(),
        "end_date": reconciliation.end_date.isoformat(),
        "status": reconciliation.status,
        "completed_date": (
            reconciliation.completed_date.isoformat() if reconciliation.completed_date else None
        ),
        "notes": reconciliation.notes,
        "starting_balance": statement_terms(figures['starting_balance']),
        "ending_balance": statement_terms(reconciliation.ending_balance or 0),
        "cleared_total": statement_terms(figures['cleared_total']),
        "cleared_balance": statement_terms(figures['cleared_balance']),
        "difference": statement_terms(figures['difference']),
        "statement_total": statement_terms(figures['statement_total']),
        "unmatched_statement_lines": figures['unmatched_statement_lines'],
    }

    if include_lines:
        payload["lines"] = [
            {
                "journal_entry_line_id": line.id,
                "journal_entry_id": line.journal_entry_id,
                "date": entry.date.isoformat(),
                "reference": entry.reference,
                "memo": entry.memo,
                "description": line.description,
                "amount": statement_terms(line.signed_amount),
                "cleared": line.reconciliation_id == reconciliation.id,
            }
            for line, entry in figures['rows']
        ]
        payload["statement_lines"] = [
            {
                "id": row.id,
                "date": row.date.isoformat(),
                "description": row.description,
                "reference": row.reference,
                "amount": statement_terms(row.amount or 0),
                "matched": row.is_matched,
                "journal_entry_line_id": row.journal_entry_line_id,
            }
            for row in figures['statement_lines']
        ]

    return payload


# ---------------------------------------------------------------------------
# Clearing lines
# ---------------------------------------------------------------------------

def set_cleared_lines(reconciliation, line_ids):
    """Replace the set of ledger lines this reconciliation has cleared.

    The ids *replace* the set rather than add to it, because the screen shows
    every line with a tick box: what the caller sends is what the person sees
    ticked, and a line left out is one they un-ticked. Both sides are kept in
    step — a line that is no longer cleared releases the statement row that was
    matched to it, and a line that becomes cleared claims an unexplained row of
    the same amount — so the ledger and the statement can never disagree about
    what has been accounted for.
    """
    _require_draft(reconciliation, 'change the cleared lines of')
    account_id = reconciliation.bank_account.account_id

    wanted = []
    for raw_id in line_ids or []:
        try:
            line_id = int(raw_id)
        except (TypeError, ValueError):
            raise ValueError(f"{raw_id!r} is not a journal entry line id.") from None

        line = db.session.get(JournalEntryLine, line_id)
        if line is None:
            raise ValueError(f"Journal entry line {line_id} not found.")

        if line.account_id != account_id:
            raise ValueError(
                f"Journal entry line {line_id} is not on the ledger account of bank "
                f"account '{reconciliation.bank_account.name}', so it cannot be cleared "
                "against this statement."
            )

        entry = line.journal_entry
        if entry is None or entry.date > reconciliation.end_date:
            raise ValueError(
                f"Journal entry line {line_id} is dated after "
                f"{reconciliation.end_date.isoformat()}, the end of this reconciliation. "
                "A later entry belongs to a later reconciliation."
            )

        if line.reconciliation_id not in (None, reconciliation.id):
            raise ValueError(
                f"Journal entry line {line_id} was already cleared by reconciliation "
                f"{line.reconciliation_id}. A line is cleared once, by the period that "
                "explained it."
            )

        wanted.append(line)

    wanted_ids = {line.id for line in wanted}
    for line in _cleared_lines(reconciliation):
        if line.id in wanted_ids:
            continue
        line.reconciliation_id = None
        _release_statement_lines(reconciliation, line)

    for line in wanted:
        if line.reconciliation_id == reconciliation.id:
            continue
        line.reconciliation_id = reconciliation.id
        _claim_statement_line(reconciliation, line)

    db.session.flush()
    return reconciliation


def _release_statement_lines(reconciliation, line):
    """Un-match the statement rows that pointed at a line nobody has cleared."""
    for statement_line in _statement_lines(reconciliation):
        if statement_line.journal_entry_line_id == line.id:
            statement_line.journal_entry_line_id = None


def _claim_statement_line(reconciliation, line):
    """Point an unexplained statement row of the same amount at a cleared line."""
    statement_line = _closest_statement_line(reconciliation, line)
    if statement_line is not None:
        statement_line.journal_entry_line_id = line.id


def _closest_statement_line(reconciliation, line):
    """The unexplained statement row that best explains one ledger line."""
    best = None
    best_distance = None
    for statement_line in _statement_lines(reconciliation):
        if statement_line.journal_entry_line_id is not None:
            continue
        if abs(to_decimal(statement_line.amount or 0) - line.signed_amount) > MATCH_TOLERANCE:
            continue
        distance = abs((line.journal_entry.date - statement_line.date).days)
        if distance > MATCH_WINDOW_DAYS:
            continue
        if best is None or distance < best_distance:
            best, best_distance = statement_line, distance
    return best


# ---------------------------------------------------------------------------
# The statement
# ---------------------------------------------------------------------------

def import_statement(reconciliation, rows):
    """Store the rows of an imported statement and propose matches for them.

    `rows` are in the statement's own terms, whether they came from the bank's CSV
    or from a caller that parsed it itself: a figure as the institution printed it.
    They are translated into the ledger's sign once, here (M-24), so a card's
    purchase is stored as the credit to the liability that it is and matching a row
    to a line stays a comparison rather than a translation.

    The rows are kept even when nothing matches: an unexplained statement row is
    the reason a reconciliation is not finished, so dropping it would hide the
    one thing a person still has to explain. Matching runs afterwards and is only
    a proposal — the person confirms it through `set_cleared_lines` — because two
    identical amounts can be two different transactions.

    Returns how many rows were imported. The whole list is validated before
    anything is added, so a bad row costs the import rather than half of it.
    """
    _require_draft(reconciliation, 'import a statement into')

    rows = list(rows or [])
    if not rows:
        raise ValueError("The statement has no rows to import.")

    bank_account = reconciliation.bank_account
    statement_lines = []
    for position, row in enumerate(rows, start=1):
        amount = _row_amount(row, position)
        if amount == zero():
            raise ValueError(
                f"Row {position} has an amount of zero. A statement row of nothing "
                "cannot be matched to the ledger; remove it from the file and import "
                "the rest."
            )
        statement_lines.append(BankStatementLine(
            reconciliation_id=reconciliation.id,
            date=_row_date(row, position),
            description=_row_text(row.get('description'), DESCRIPTION_LENGTH),
            reference=_row_text(row.get('reference'), REFERENCE_LENGTH),
            amount=to_ledger_amount(bank_account, amount),
        ))

    db.session.add_all(statement_lines)
    db.session.flush()

    match_statement_lines(reconciliation)
    return len(statement_lines)


def _row_date(row, position):
    """The date of one statement row, or a refusal that names the row."""
    value = row.get('date')
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"Row {position} has no date. Every statement line needs one.")
    try:
        return parse_date(value)
    except ValueError:
        raise ValueError(
            f"Row {position}: {value!r} is not a date (YYYY-MM-DD)."
        ) from None


def _row_amount(row, position):
    """The amount of one statement row, or a refusal that names the row."""
    value = row.get('amount')
    if value is None or (isinstance(value, str) and not value.strip()):
        raise ValueError(f"Row {position} has no amount. Every statement line needs one.")
    try:
        return to_base_money(value)
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(f"Row {position}: {value!r} is not an amount.") from None


def _row_text(value, length):
    """A statement cell as text, truncated to the column that will hold it."""
    if value is None:
        return None
    text = str(value).strip()
    return text[:length] or None


def parse_statement_csv(stream_or_text, bank_account=None):
    """The rows of a bank's CSV export, read from its own header (M-01).

    Two layouts are in common use and both are accepted. Either the file has a
    `date` and an `amount` column, where the sign carries the direction, or it has
    a `date` with separate `debit` and `credit` columns, where a debit is money
    out. Description and reference columns are picked up when they are there
    (`description`/`details`/`narrative`/`memo`, `reference`/`ref`), and header
    names are matched case-insensitively.

    `bank_account` is the account the statement belongs to, and it decides one
    thing: which way round a *card's* figures go (M-24). The two layouts disagree
    about that, and the disagreement is real. An `amount` column is printed the way
    the institution thinks about the account — money in for a bank, a purchase for
    a card — so it arrives already in the statement's terms. A `debit`/`credit`
    pair is the issuer's own bookkeeping of the account: a debit takes money out of
    a bank account and a debit is a purchase on a card, so `credit - debit` is the
    ledger's sign for both, and a card's has to be turned round. With no account
    given the parser reads a bank's file, which is what it did before cards.

    Amounts are read the way statements print them: thousands separators, a
    currency symbol, parentheses for a negative and a trailing minus all appear in
    real exports and all mean the same number. Every refusal names the 1-based
    data row (the first row after the header), so a person can find it in the file
    the bank sent.

    Returns a list of `{date, description, reference, amount}` dicts in the
    statement's own terms, which is exactly what `import_statement` takes.
    """
    reader = csv.DictReader(io.StringIO(_read_text(stream_or_text), newline=None))
    if not reader.fieldnames:
        raise ValueError(
            "The file has no header row. A statement needs a header naming its date "
            "and amount columns."
        )
    reader.fieldnames = [_normalize_header(name) for name in reader.fieldnames]

    date_column = _first_column(reader.fieldnames, _DATE_COLUMNS)
    if date_column is None:
        raise ValueError(
            "The file has no date column. A statement needs a 'date' column so each "
            f"row can be placed in the period. Columns found: "
            f"{', '.join(reader.fieldnames) or 'none'}."
        )

    amount_column = _first_column(reader.fieldnames, _AMOUNT_COLUMNS)
    debit_column = _first_column(reader.fieldnames, _DEBIT_COLUMNS)
    credit_column = _first_column(reader.fieldnames, _CREDIT_COLUMNS)
    if amount_column is None and not (debit_column and credit_column):
        raise ValueError(
            "The file has no amount column. A statement needs either an 'amount' "
            "column or both a 'debit' and a 'credit' column. Columns found: "
            f"{', '.join(reader.fieldnames) or 'none'}."
        )

    description_column = _first_column(reader.fieldnames, _DESCRIPTION_COLUMNS)
    reference_column = _first_column(reader.fieldnames, _REFERENCE_COLUMNS)

    rows = []
    for position, raw in enumerate(reader, start=1):
        if amount_column is not None:
            amount = _parse_amount(raw.get(amount_column), position, amount_column)
        else:
            # Money out is negative, money in positive — the same sign as a ledger
            # line's debit minus credit on the account. That is the ledger's sign
            # for a card as well as for a bank, so a card's is turned round to the
            # statement's own terms here (see the docstring).
            debit = _parse_amount(raw.get(debit_column), position, debit_column)
            credit = _parse_amount(raw.get(credit_column), position, credit_column)
            amount = to_statement_amount(
                bank_account, (credit or zero()) - (debit or zero())
            )

        rows.append({
            'date': _parse_row_date(raw.get(date_column), position, date_column),
            'description': _cell(raw, description_column),
            'reference': _cell(raw, reference_column),
            'amount': amount,
        })

    if not rows:
        raise ValueError("The file has a header but no rows.")

    return rows


def _read_text(stream_or_text):
    """The text of a statement, from an open file, a stream or a string."""
    data = stream_or_text.read() if hasattr(stream_or_text, 'read') else stream_or_text
    if isinstance(data, bytes):
        try:
            data = data.decode('utf-8-sig')
        except UnicodeDecodeError:
            raise ValueError("The file is not valid UTF-8 text.") from None
    return str(data).lstrip('\ufeff')


def _normalize_header(name):
    """A CSV header as the column name this module looks for."""
    return (name or '').strip().lower().replace(' ', '_')


def _first_column(headers, names):
    """The header that matches one of `names`, or None."""
    for name in names:
        if name in headers:
            return name
    return None


def _cell(row, column):
    """A text cell of one statement row, or None when it is absent or empty."""
    if column is None:
        return None
    value = row.get(column)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _parse_row_date(raw, position, column):
    """A date cell of one statement row, or a refusal that names the row."""
    text = '' if raw is None else str(raw).strip()
    if not text:
        raise ValueError(f"Row {position} has no date in the '{column}' column.")
    try:
        return parse_date(text)
    except ValueError:
        raise ValueError(
            f"Row {position}: {text!r} in the '{column}' column is not a date (YYYY-MM-DD)."
        ) from None


def _parse_amount(raw, position, column):
    """An amount cell of one statement row, as a Decimal, or None when empty.

    None rather than zero for an empty cell, because a blank `debit` or `credit`
    column means "not this direction" while a blank `amount` is a row with nothing
    in it — `import_statement` decides what that means.
    """
    text = '' if raw is None else str(raw).strip()
    if not text:
        return None

    negative = False
    if text.startswith('(') and text.endswith(')'):
        negative = True
        text = text[1:-1].strip()
    if text.endswith('-'):
        negative = True
        text = text[:-1].strip()
    if text.startswith('-'):
        negative = True
        text = text[1:].strip()
    elif text.startswith('+'):
        text = text[1:].strip()

    try:
        amount = to_base_money(_numeric_text(text))
    except (InvalidOperation, TypeError, ValueError):
        raise ValueError(
            f"Row {position}: {raw!r} in the '{column}' column is not an amount."
        ) from None

    return -amount if negative else amount


def _numeric_text(text):
    """The digits of an amount, with the punctuation a statement puts in it removed.

    `$1,234.56`, `1 234,56`, `(45.00)` and `45.00-` are the same number written
    four ways, and a bank picks whichever one it prefers. When both separators
    appear the last one is the decimal point; a lone comma is a thousands
    separator when it groups three digits and a decimal comma otherwise.
    """
    cleaned = re.sub(r'[^0-9.,]', '', text)

    if ',' in cleaned and '.' in cleaned:
        if cleaned.rfind(',') > cleaned.rfind('.'):
            return cleaned.replace('.', '').replace(',', '.')
        return cleaned.replace(',', '')

    if ',' in cleaned:
        whole, _, fraction = cleaned.rpartition(',')
        if whole and len(fraction) == 3:
            return cleaned.replace(',', '')
        return cleaned.replace(',', '.')

    return cleaned


# ---------------------------------------------------------------------------
# Matching and completing
# ---------------------------------------------------------------------------

def match_statement_lines(reconciliation):
    """Propose a ledger line for every statement row still unexplained.

    The pairing is one-to-one and drawn only from the lines this reconciliation
    may still clear, so one ledger line cannot settle two statement rows. Among
    candidates with the same amount the nearest date wins, because two identical
    amounts a month apart are two different transactions; anything further than
    `MATCH_WINDOW_DAYS` away is left alone rather than guessed at.

    Returns how many pairs were proposed. Nothing here is a decision: it fills in
    the ticks a person then confirms, which is why an ambiguous statement can be
    corrected instead of silently mis-reconciled.
    """
    available = [
        (line, entry)
        for line, entry in _ledger_lines(reconciliation)
        if line.reconciliation_id is None
    ]

    matched = 0
    for statement_line in _statement_lines(reconciliation):
        if statement_line.journal_entry_line_id is not None:
            continue
        candidate = _nearest_line(statement_line, available)
        if candidate is None:
            continue
        line, _entry = candidate
        available.remove(candidate)
        line.reconciliation_id = reconciliation.id
        statement_line.journal_entry_line_id = line.id
        matched += 1

    db.session.flush()
    return matched


def _nearest_line(statement_line, candidates):
    """The unclaimed ledger line that best explains one statement row."""
    best = None
    best_distance = None
    amount = to_decimal(statement_line.amount or 0)

    for line, entry in candidates:
        if abs(line.signed_amount - amount) > MATCH_TOLERANCE:
            continue
        distance = abs((entry.date - statement_line.date).days)
        if distance > MATCH_WINDOW_DAYS:
            continue
        if best is None or distance < best_distance:
            best, best_distance = (line, entry), distance

    return best


def complete_reconciliation(reconciliation, completed_date=None):
    """Agree the period, once the arithmetic and the statement both do.

    Both conditions are the point of the exercise: a difference of zero says the
    ledger explains the closing balance, and no unexplained statement row says
    everything the bank reported has been accounted for. A missing entry — a bank
    fee, for example — fails both at once, which is why the refusal names what is
    still wrong and says that the entry has to be posted first. Completing a
    reconciliation that does not reconcile would turn the control into a
    formality.
    """
    _require_draft(reconciliation, 'complete')

    figures = _figures(reconciliation)
    problems = []

    if figures['difference'] != zero():
        problems.append(
            f"the cleared balance is out by {money_json(figures['difference'])}"
        )

    unmatched = figures['unmatched_statement_lines']
    if unmatched:
        problems.append(
            f"{unmatched} statement line{'s' if unmatched != 1 else ''} "
            f"{'have' if unmatched != 1 else 'has'} not been matched to the ledger"
        )

    if problems:
        raise ValueError(
            f"Reconciliation {reconciliation.id} cannot be completed: "
            + " and ".join(problems)
            + ". A difference is either an entry that has not been posted yet — a "
            "bank fee, for example — or a line that has not been cleared. Post the "
            "missing entry first, then clear the lines the statement explains."
        )

    reconciliation.status = 'completed'
    reconciliation.completed_date = parse_date(completed_date) or date.today()
    db.session.flush()
    return reconciliation
