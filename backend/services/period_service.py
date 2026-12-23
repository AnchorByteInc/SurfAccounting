"""Closing and reopening accounting periods.

A period is the lock that says "the books for these dates have been reported on".
The lock is only worth having if it is a control rather than a flag: the range has
to make sense, two periods must not cover the same date, closing has to be
recorded against a name and a time, the period has to be internally consistent
when it is closed, and a mistaken close has to be undoable by an audited reopen
instead of by deleting the row and losing the protection with it (F-24).

`validate_date_is_open` in `utils.validation` is the enforcement point, and it is
called from every path that posts: the document syncs, the payment service, the
journal service and the CSV import. Nothing here has to be consulted by them; this
module only decides when a date becomes locked.
"""

from ..extensions import db
from ..models.accounting_period import AccountingPeriod
from ..models.journal import JournalEntry
from ..utils.clock import utcnow


def overlapping_period(period):
    """An existing period that shares any date with `period`, if there is one."""
    query = AccountingPeriod.query.filter(
        AccountingPeriod.start_date <= period.end_date,
        AccountingPeriod.end_date >= period.start_date,
    )
    if period.id is not None:
        query = query.filter(AccountingPeriod.id != period.id)
    return query.first()


def validate_period(period):
    """Refuse a period whose range is impossible or already covered (F-24).

    An overlap used to be accepted, which let two *closed* periods cover the same
    date: reopening one then silently unlocked dates the other had signed off.
    """
    if period.start_date is None or period.end_date is None:
        raise ValueError("An accounting period needs a start date and an end date.")

    if period.start_date > period.end_date:
        raise ValueError(
            f"The period starts on {period.start_date} and ends on "
            f"{period.end_date}; the start date cannot be after the end date."
        )

    existing = overlapping_period(period)
    if existing is not None:
        raise ValueError(
            f"{period.start_date} to {period.end_date} overlaps the existing "
            f"period '{existing.name}' ({existing.start_date} to "
            f"{existing.end_date}). Periods must not share a date."
        )
    return period


def unbalanced_entries(period):
    """Journal entries dated inside `period` that do not balance.

    Every posting path enforces the invariant, so this should always be empty. It
    is checked anyway: closing a period is the moment the books are declared
    final, and a final set of books that does not add up is worse than a period
    that stays open until someone looks at it.
    """
    entries = JournalEntry.query.filter(
        JournalEntry.date >= period.start_date,
        JournalEntry.date <= period.end_date,
    ).all()
    return [entry for entry in entries if not entry.is_balanced()]


def close_period(period, actor):
    """Lock `period`, recording who closed it and when (F-24)."""
    if period.is_closed:
        return period

    broken = unbalanced_entries(period)
    if broken:
        ids = ", ".join(str(entry.id) for entry in broken)
        noun = "journal entry" if len(broken) == 1 else "journal entries"
        raise ValueError(
            f"The period cannot be closed while {noun} {ids} "
            f"{'is' if len(broken) == 1 else 'are'} out of balance. Correct the "
            "entry, or reverse it and post a corrected one."
        )

    period.is_closed = True
    period.closed_at = utcnow()
    period.closed_by = actor
    db.session.add(period)
    return period


def reopen_period(period, actor):
    """Unlock `period`, recording who reopened it and when (F-24).

    Reopening is the supported correction for a mistaken close. It is audited
    because it is the one action that makes a signed-off period writable again,
    and it is the reason deleting a closed period is no longer necessary — or
    allowed.
    """
    if not period.is_closed:
        return period

    period.is_closed = False
    period.reopened_at = utcnow()
    period.reopened_by = actor
    db.session.add(period)
    return period


def delete_period(period):
    """Delete a period that has never been closed (F-24).

    A period that was closed and reopened keeps its audit trail and stays: the
    record that the books were once signed off is exactly what deleting it would
    destroy.
    """
    if period.is_closed:
        raise ValueError(
            "Cannot delete a closed accounting period. Reopen it first if the "
            "close was a mistake."
        )

    if period.closed_at is not None:
        raise ValueError(
            f"'{period.name}' has been closed before (by {period.closed_by}), so "
            "it is part of the audit trail and cannot be deleted. Leave it open "
            "instead, or narrow its range."
        )

    db.session.delete(period)
    return period
