"""Invoice and bill ageing: the one place that sets `status = 'overdue'` (M-21, Q-10).

`overdue` was a status nothing ever assigned. It was in `LEDGER_STATUSES`, the
aging reports and the payment rules already treated it as a posted document, and
no code path ever moved a document into it — so the value was only ever read, and
"which documents are late" was a question each caller answered for itself from the
due date. This module is the missing writer: one sweep that marks every posted
document whose due date has passed and which still owes something.

**The sweep posts nothing.** `approved`, `sent` and `overdue` are all posted
states: the ledger entry was written when the document was approved, and a due
date passing changes neither the amounts on the document nor the entry that
carries them. `overdue` is a label a document earns by growing old, not a
transaction.

That stays true even though the flush which writes the status re-derives the
document's entry — `models/document.prepare_documents` calls `sync_ledger` for
every document a flush touches, and `models/invoice.after_flush_postexec` only
builds entries for invoices a flush *inserts*. The re-derivation is a no-op:
`utils.ledger.entry_is_current` compares what the entry should say with what it
already says and returns before anything is written, so the sweep creates no
entry and replaces no line — the rows the ledger already has are the rows it
keeps, with the ids it already gave them.

Three documents are deliberately left alone:

* a **draft** — it is not a receivable or a payable yet, so it has no due date it
  could miss;
* a **paid** or **cancelled** one — it owes nothing, so calling it overdue would
  be a lie, and `paid` says more about it than `overdue` would;
* one with a **zero balance** — a partly paid document is overdue for what is
  left, but one that is settled in full is not late at all.

The statuses a document is moved *out of* are the model's own vocabulary rather
than a list invented here: an invoice is `approved` or `sent` before its due date
passes, and a bill is `approved` (a bill is never sent). Both are in
`LEDGER_STATUSES`, and neither `paid` nor `overdue` is a starting point.

A run is idempotent. The second run of the day finds nothing in a status a due
date can move, writes nothing and returns an empty list. There is no scheduler in
this application (M-21): `scripts/run_scheduled.py` is the cron entry point and
`POST /api/dunning/run` sweeps before it sends its letters.
"""

from datetime import date

from ..extensions import db
from ..models.bill import Bill
from ..models.invoice import Invoice
from ..utils.currency import get_base_currency
from ..utils.money import money_str

#: The statuses a due date can move a document *out of*.
#:
#: An invoice sits in `approved` or `sent` until it is settled; a bill only ever
#: sits in `approved`, because a bill received from a vendor is never sent. Both
#: are posted statuses — a document in one of them is in the ledger and owes what
#: its balance says — which is what makes moving it a relabelling rather than a
#: posting. `paid` (owes nothing), `overdue` (already where the sweep would put it)
#: and `draft` (not posted at all) are therefore absent, and every status here is a
#: member of `models.document.LEDGER_STATUSES` — which the tests check, because a
#: status added to that tuple is exactly when this module would start moving
#: documents that are not in the ledger.
INVOICE_DUE_STATUSES = ('approved', 'sent')
BILL_DUE_STATUSES = ('approved',)


def mark_overdue(as_of=None):
    """Mark every posted document past its due date, and still owed, as overdue.

    Returns one small row per document moved — what it is, how late it is and how
    much is left on it — in the order the sweep worked (invoices, then bills, each
    by due date). A document that is not posted, owes nothing, is not past its due
    date yet, or is already overdue is neither moved nor reported.

    `as_of` is the day the sweep runs for, so a catch-up run can be dated and a
    test can be deterministic instead of always meaning "now".
    """
    as_of = as_of or date.today()
    moved = []

    for model, statuses in ((Invoice, INVOICE_DUE_STATUSES), (Bill, BILL_DUE_STATUSES)):
        documents = (
            model.query
            .filter(
                model.status.in_(statuses),
                model.due_date < as_of,
                model.balance > 0,
            )
            .order_by(model.due_date, model.id)
            .all()
        )
        for document in documents:
            document.status = 'overdue'
            moved.append(_moved(document, as_of))

    if moved:
        # Flushed here so the change — and the audit row the session hook writes
        # for it — lands in this transaction rather than at the caller's leisure.
        db.session.flush()

    return moved


def _moved(document, as_of):
    """One row of a sweep report: which document moved, and how late it is now."""
    return {
        'document_type': 'invoice' if isinstance(document, Invoice) else 'bill',
        'document_id': document.id,
        'document_number': document.document_number(),
        'due_date': document.due_date.isoformat(),
        'days_overdue': (as_of - document.due_date).days,
        'balance': money_str(document.balance or 0, get_base_currency()),
        'currency': get_base_currency(),
    }
