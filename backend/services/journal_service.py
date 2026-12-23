from datetime import date

from ..extensions import db
from ..models.journal import JournalEntry, JournalEntryLine, check_journal_lines
from ..utils.money import to_decimal
from ..utils.validation import validate_date_is_open

#: `JournalEntry.transaction_type` of the mirror image a reversal posts. It is
#: also what marks the entry as a correction rather than a posting of its own.
REVERSAL_TRANSACTION_TYPE = 'Reversal'


def validate_journal_entry(journal_entry: JournalEntry) -> bool:
    """
    3.1.1 Implement function to validate debit == credit
    Ensures that the total debits of a journal entry equal the total credits.
    Also validates that the date is not in a closed period (10.1.6)
    and line-level non-negative amounts (10.1.1).

    The line rules themselves live in `models.journal.check_journal_lines`, which
    the model listeners apply to every write, so the service and the ORM cannot
    disagree about what a valid posting is (F-03).
    """
    validate_date_is_open(journal_entry.date)
    check_journal_lines(journal_entry.lines)
    return True

def save_journal_entry(journal_entry: JournalEntry) -> JournalEntry:
    """
    3.1.2 Prevent journal entry save if unbalanced
    Validates and saves a journal entry to the database.
    Does NOT commit; caller must commit. Flushes to generate ID.
    """
    validate_journal_entry(journal_entry)
    db.session.add(journal_entry)
    db.session.flush()
    return journal_entry


def reversal_reference(entry):
    """The reference a reversal of `entry` carries, and which finds it again."""
    return f"REV-{entry.id}"


def find_reversal(entry):
    """The reversal already posted against `entry`, if there is one."""
    return JournalEntry.query.filter_by(
        transaction_type=REVERSAL_TRANSACTION_TYPE,
        reference=reversal_reference(entry),
    ).first()


def reverse_journal_entry(entry, reversal_date=None):
    """Post the mirror image of `entry`, leaving the original where it is (F-03).

    A journal entry that has been reported on is not rewritten: the correction is
    a second posting that swaps every debit for a credit and lands in a period
    that is still open, so the original stays exactly as it was reported and the
    net effect of the pair is nil. Reversing an entry twice is refused, because
    the second reversal would undo the correction.
    """
    if entry.id is None:
        raise ValueError("A journal entry has to be saved before it can be reversed.")

    existing = find_reversal(entry)
    if existing is not None:
        raise ValueError(
            f"Journal entry {entry.id} has already been reversed by entry "
            f"{existing.id}."
        )

    reversal_date = reversal_date or date.today()
    validate_date_is_open(reversal_date)

    if not entry.lines:
        raise ValueError("A journal entry with no lines has nothing to reverse.")

    reversal = JournalEntry(
        date=reversal_date,
        memo=(
            f"Reversal of journal entry {entry.id}"
            + (f": {entry.memo}" if entry.memo else "")
        ),
        reference=reversal_reference(entry),
        transaction_type=REVERSAL_TRANSACTION_TYPE,
        vendor_id=entry.vendor_id,
        customer_id=entry.customer_id,
    )
    reversal.lines = [
        JournalEntryLine(
            account_id=line.account_id,
            debit=to_decimal(line.credit or 0),
            credit=to_decimal(line.debit or 0),
            description=f"Reversal: {line.description}" if line.description else "Reversal",
        )
        for line in entry.lines
    ]

    db.session.add(reversal)
    db.session.flush()
    return reversal
