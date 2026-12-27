from decimal import Decimal

from ..extensions import db
from ..models.bank import BankAccount
from ..models.bill import Bill
from ..models.credit_note import CreditNote
from ..models.invoice import Invoice
from ..models.journal import JournalEntry, JournalEntryLine
from ..models.payment import Payment, VendorPayment
from .money import to_decimal, zero
from .validation import validate_date_is_open

#: `JournalEntry.source_module` of the records the ledger is built from. The
#: `R`-suffixed pairs are the reversals a void posts against the original, so
#: each entry is found again on the next sync instead of being duplicated.
INVOICE_MODULE = 'INV'
INVOICE_REVERSAL_MODULE = 'INVR'
BILL_MODULE = 'BILL'
BILL_REVERSAL_MODULE = 'BILLR'
PAYMENT_MODULE = 'PAY'
VENDOR_PAYMENT_MODULE = 'VPAY'
CREDIT_NOTE_MODULE = 'CN'
CREDIT_NOTE_REVERSAL_MODULE = 'CNR'

#: Module -> the model holding the records that module refers to. Used to find
#: entries whose source has gone.
SOURCE_MODELS = {
    INVOICE_MODULE: Invoice,
    INVOICE_REVERSAL_MODULE: Invoice,
    BILL_MODULE: Bill,
    BILL_REVERSAL_MODULE: Bill,
    PAYMENT_MODULE: Payment,
    VENDOR_PAYMENT_MODULE: VendorPayment,
    CREDIT_NOTE_MODULE: CreditNote,
    CREDIT_NOTE_REVERSAL_MODULE: CreditNote,
}


def get_account_balance(account_id: int) -> Decimal:
    """Compute current balance for an account from journal lines: sum(debit - credit)."""
    result = db.session.query(
        db.func.coalesce(db.func.sum(JournalEntryLine.debit - JournalEntryLine.credit), 0)
    ).filter(JournalEntryLine.account_id == account_id).scalar()
    return Decimal(str(result))


def find_source_journal(source_module: str, source_id: int | None):
    """The ledger entry a source record (invoice, bill, payment) posted, if any.

    The session is searched before the database because a sync may be running
    inside a flush, where the entry it is about to rewrite is still pending. An
    entry that this transaction has already deleted is not returned: it no longer
    stands for the record, and handing it back would let a later sync rewrite a
    row that is about to disappear.
    """
    for obj in db.session.new | db.session.dirty:
        if (
            isinstance(obj, JournalEntry)
            and obj.source_module == source_module
            and obj.source_id == source_id
        ):
            return obj

    if source_id is None:
        return None

    entry = JournalEntry.query.filter_by(
        source_module=source_module, source_id=source_id
    ).first()
    if entry is None or entry in db.session.deleted:
        return None
    return entry


def entry_lines(rows):
    """`JournalEntryLine` objects for the rows a sync derived.

    A row is `(account_id, debit, credit, description)` — the shape `entry_is_current`
    compares, so an entry is built and compared through the same description of
    what it should say.
    """
    return [
        JournalEntryLine(
            account_id=account_id, debit=debit, credit=credit, description=description
        )
        for account_id, debit, credit, description in rows
    ]


def entry_is_current(journal_entry, rows, **header):
    """Whether `journal_entry` already says exactly what a sync is about to write.

    An entry is *derived* from the document it belongs to, and
    `models.document.prepare_documents` re-derives it on every flush that touches
    the document — which is what keeps an edit to a posted document's lines in step
    with the ledger. Most of those flushes change nothing the entry is built from:
    a status moving from `sent` to `overdue`, a document re-read and written back,
    the same invoice posted twice by two paths that agree.

    Writing the entry again in that case is not a harmless no-op. The lines are
    deleted and re-inserted, so their ids change, and anything that recorded one of
    those ids is then pointing at a row that no longer exists. An unattended run
    would rewrite every late document's entry every night to say exactly what it
    already said. So the derivation is compared with what is there and, when they
    agree, nothing is written.

    `rows` is the sequence of `(account_id, debit, credit, description)` lines the
    caller would write and `header` the entry's own columns (`date`, `memo`,
    `reference`, the counterparty). Returns False for an entry that is not in the
    database yet, so a real posting is always written.
    """
    if journal_entry is None or journal_entry.id is None:
        return False

    for field, value in header.items():
        if getattr(journal_entry, field) != value:
            return False

    current = [
        (line.account_id, _amount(line.debit), _amount(line.credit), line.description)
        for line in journal_entry.lines
    ]
    return current == [
        (account_id, _amount(debit), _amount(credit), description)
        for account_id, debit, credit, description in rows
    ]


def _amount(value):
    """An amount as a `Decimal`, so a stored 4dp value compares with a rounded one."""
    return Decimal(str(value)) if value is not None else Decimal(0)


def delete_source_journal(source_module: str, source_id: int) -> bool:
    """Remove the ledger entry a source record posted, so nothing is orphaned.

    Every path that deletes a record the ledger was built from must call this:
    an entry whose source is gone keeps debits and credits alive in the reports
    that nothing explains any more, and no later sync will ever clean it up.
    Returns whether an entry was found.
    """
    entry = find_source_journal(source_module, source_id)
    if entry is None or entry in db.session.deleted:
        return False

    db.session.delete(entry)
    return True


def reverse_source_journal(source_module, reversal_module, source_id, reversal_date, memo,
                           reference):
    """Post the mirror image of an entry, leaving the original where it is.

    Voiding a posted document must not erase what was already reported: the
    original entry keeps its place in its own period, and a reversal is posted
    against it on `reversal_date` — the date the document was voided — so the
    void lands in the period that is still open. `source_module` /
    `reversal_module` keep the two entries apart, so each is found again on the
    next sync instead of being duplicated.

    Returns the reversal entry, or `None` when nothing was posted to reverse
    (a draft, or a document issued with no value).
    """
    original = find_source_journal(source_module, source_id)
    if original is None:
        delete_source_journal(reversal_module, source_id)
        return None

    entry = find_source_journal(reversal_module, source_id)
    if entry is None:
        entry = JournalEntry(
            source_module=reversal_module,
            source_id=source_id,
            transaction_type='Reversal',
        )
        db.session.add(entry)
    elif entry.date == reversal_date and entry.lines:
        # Already reversed on this date; re-deriving it would only rewrite the
        # same lines, and would fail the closed-period check below for no reason.
        return entry

    # A reversal is a new posting, so its date has to be in a period that is
    # still open: putting it in a closed one would restate a signed-off month.
    validate_date_is_open(reversal_date)

    entry.date = reversal_date
    entry.memo = memo
    entry.reference = reference
    entry.customer_id = original.customer_id
    entry.vendor_id = original.vendor_id
    entry.lines = [
        JournalEntryLine(
            account_id=line.account_id,
            debit=to_decimal(line.credit or 0),
            credit=to_decimal(line.debit or 0),
            description=f"Reversal: {line.description}" if line.description else "Reversal",
        )
        for line in original.lines
    ]
    return entry


def orphaned_journal_entries():
    """Ledger entries whose source record no longer exists.

    Every path that deletes a record the ledger was built from removes the entry
    it posted, so this should always be empty. It is reported anyway: a control
    that can be checked is what turns "nothing is orphaned" from an assumption
    into something the integrity check can confirm.
    """
    orphans = []

    with db.session.no_autoflush:
        for module, model in SOURCE_MODELS.items():
            entries = JournalEntry.query.filter_by(source_module=module).all()
            if not entries:
                continue

            claimed = {
                entry.source_id for entry in entries if entry.source_id is not None
            }
            alive = set()
            if claimed:
                alive = {
                    row[0]
                    for row in db.session.query(model.id)
                    .filter(model.id.in_(claimed))
                    .all()
                }

            orphans.extend(
                {
                    'id': entry.id,
                    'date': entry.date.isoformat() if entry.date else None,
                    'reference': entry.reference,
                    'memo': entry.memo,
                    'source_module': module,
                    'source_id': entry.source_id,
                }
                for entry in entries
                if entry.source_id not in alive
            )

    return orphans


def ensure_sufficient_cash(account, outflow):
    """Refuse an outflow the account cannot cover (10.1.5).

    This is the one place the negative-cash control lives, so every path that
    credits a bank, cash or card account applies it identically. It is enforced
    only when a `BankAccount` is linked to the ledger account: an installation
    that tracks cash without bank accounts is not blocked from recording what
    actually happened.

    What "can cover it" means depends on what the account is (M-24). A bank account
    holds money, so its balance may not go below zero. A credit card *owes* money —
    its ledger balance is negative by design — and what is left to spend is the
    credit limit less what is already owed, so a charge may take the balance down
    to the limit and no further. A card with no limit recorded is not blocked: an
    unknown ceiling is not a ceiling of zero, and refusing there would stop the
    payment the card exists to make.
    """
    if account is None:
        return

    linked_bank = BankAccount.query.filter_by(account_id=account.id).first()
    if linked_bank is None:
        return

    outflow = to_decimal(outflow)
    balance = get_account_balance(account.id)

    if linked_bank.is_credit_card:
        if linked_bank.credit_limit is None:
            return
        limit = to_decimal(linked_bank.credit_limit)
        available = limit + balance
        if available - outflow < zero():
            raise ValueError(
                f"Charging {outflow} to {account.name} would exceed its credit limit "
                f"of {limit} by {to_decimal(outflow - available)}."
            )
        return

    if balance - outflow < zero():
        raise ValueError(
            f"Insufficient balance in {account.name} to pay {outflow}."
        )
