from decimal import Decimal

from ..extensions import db
from ..models.bank import BankAccount
from ..models.journal import JournalEntry, JournalEntryLine
from .money import to_decimal, zero


def get_account_balance(account_id: int) -> Decimal:
    """Compute current balance for an account from journal lines: sum(debit - credit)."""
    result = db.session.query(
        db.func.coalesce(db.func.sum(JournalEntryLine.debit - JournalEntryLine.credit), 0)
    ).filter(JournalEntryLine.account_id == account_id).scalar()
    return Decimal(str(result))


def find_source_journal(source_module: str, source_id: int | None):
    """The ledger entry a source record (invoice, bill, payment) posted, if any.

    The session is searched before the database because a sync may be running
    inside a flush, where the entry it is about to rewrite is still pending.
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
    return JournalEntry.query.filter_by(
        source_module=source_module, source_id=source_id
    ).first()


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


def ensure_sufficient_cash(account, outflow):
    """Refuse an outflow that would overdraw the account it leaves (10.1.5).

    This is the one place the negative-cash control lives, so every path that
    credits a bank, cash or card account applies it identically. It is enforced
    only when a `BankAccount` is linked to the ledger account: an installation
    that tracks cash without bank accounts is not blocked from recording what
    actually happened.
    """
    if account is None:
        return

    linked_bank = BankAccount.query.filter_by(account_id=account.id).first()
    if linked_bank is None:
        return

    outflow = to_decimal(outflow)
    if get_account_balance(account.id) - outflow < zero():
        raise ValueError(
            f"Insufficient balance in {account.name} to pay {outflow}."
        )
