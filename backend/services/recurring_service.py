"""Recurring documents: turning a template into the next invoice or bill (M-14).

A retainer, a rent bill, a subscription: the same document every month. The
template keeps the lines once and this module turns it into the next document, so
nobody retypes a line or leaves last year's price on this year's invoice.

**The generated document is a draft, and that is the whole safety argument.** A
draft posts nothing, is not a receivable or a payable, and is not in the
counterparty's balance, so a run that fires on the wrong day costs an edit or a
delete and nothing has to be unwound in the ledger. The person who reviews it
posts it through the ordinary lifecycle, with the ordinary validation — which is
the only reason an unattended run is allowed to exist at all.

Two things make a run repeatable:

* each template advances its own `next_date` as it generates, so asking twice for
  the same period produces one document, not two;
* a generated document is dated `next_date` rather than the day the run happened,
  so catching up on three missed months produces the three documents those months
  were owed, each dated when it should have been raised.

There is no scheduler in this application (M-21). A run is therefore explicit:
the SPA presses "generate what is due", `POST /api/recurring/run` does it, and
`scripts/run_recurring.py` exists for a deployment that drives it from cron.
"""

import contextlib
from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.bill import Bill
from ..models.document_sequence import DocumentSequence
from ..models.invoice import Invoice
from ..models.priced_document import copy_lines
from ..models.recurring import RecurringDocument
from ..utils import calendar
from ..utils.clock import utcnow
from ..utils.configuration import effective_payment_terms

#: The series this application numbers its own bills with.
#:
#: Deliberately not `utils.configuration.document_prefix('bill')`: a bill is
#: normally numbered by the vendor, so there is no configurable bill prefix and
#: that helper would fall through to `DOC`. `BILL-0001` is the form the rest of
#: the application already shows for a bill (`services.document_pdf_service`),
#: and the counter lives in `document_sequences` under this same key so the
#: numbers a template hands out are never handed out again.
BILL_PREFIX = 'BILL'


# ---------------------------------------------------------------------------
# Validation
# ---------------------------------------------------------------------------

def validate_template(template):
    """Refuse a template that could not produce a usable document.

    Checked when the template is saved as well as when it runs, because a
    template with no lines or no counterparty is a mistake somebody can still
    see and fix — the run is the wrong moment to find out.

    Only the counterparty the template's own `kind` names is required: the other
    column is ignored, because `kind` is what decides whose document this is.
    """
    if template.kind == 'invoice':
        if not template.customer_id:
            raise ValueError(
                f"Recurring document '{template.name}' generates invoices, so it needs "
                "a customer to bill."
            )
    elif template.kind == 'bill':
        if not template.vendor_id:
            raise ValueError(
                f"Recurring document '{template.name}' generates bills, so it needs a "
                "vendor to bill you."
            )
    else:
        raise ValueError(
            f"'{template.kind}' is not a kind of recurring document. Use 'invoice' or "
            "'bill'."
        )

    if not template.all_lines():
        raise ValueError(
            f"Recurring document '{template.name}' has no lines, so there is nothing to "
            "put on the next document. Add at least one line before running it."
        )

    if (
        template.end_date is not None
        and template.start_date is not None
        and template.end_date < template.start_date
    ):
        raise ValueError(
            f"Recurring document '{template.name}' cannot end on {template.end_date}, "
            f"before it starts on {template.start_date}."
        )


def validate_template_update(template, payload):
    """Refuse an update that would rewrite what a run owns, or a finished record.

    A template is editable while it is `active` or `paused`: its lines are what
    the *next* document will contain, so correcting a price is the point of
    keeping them. A `finished` one is the record of a series that has ended and is
    left alone, and the status is owned by `/pause` and `/resume`, which validate
    the change.
    """
    if template.status == 'finished':
        raise ValueError(
            f"Recurring document '{template.name}' is finished: it is the record of the "
            "documents it generated, so it can no longer be changed. Create a new "
            "template for the next series."
        )

    if 'status' in payload and payload['status'] != template.status:
        raise ValueError(
            f"The status of recurring document '{template.name}' cannot be changed "
            "through an update. Pause it or resume it through its own endpoints, which "
            "validate the change."
        )


def _due_refusal(template, as_of):
    """Why `template` has nothing to generate at `as_of`, or None when it has.

    One function, so the refusal a caller sees from `/run` and the reason the bulk
    run reports for the same template are the same sentence.
    """
    if template.status == 'paused':
        return (
            f"Recurring document '{template.name}' is paused, so it generates nothing. "
            f"Resume it to carry on from {template.next_date}."
        )
    if template.status == 'finished':
        return (
            f"Recurring document '{template.name}' is finished: its last document has "
            "been raised and nothing more is due."
        )
    if template.end_date is not None and template.next_date > template.end_date:
        return (
            f"Recurring document '{template.name}' ended on {template.end_date}, so "
            "there is no further document to raise."
        )
    if template.next_date > as_of:
        return (
            f"Recurring document '{template.name}' is not due until "
            f"{template.next_date}."
        )
    return None


# ---------------------------------------------------------------------------
# Lifecycle
# ---------------------------------------------------------------------------

def pause_template(template):
    """Stop a template generating, without ending it.

    Pausing is how a retainer is suspended for a month and then carried on: the
    next date is left where it is, so resuming picks the series up rather than
    skipping the period nobody was billed for. Pausing a paused template is not an
    error — it is already where the caller wants it.
    """
    if template.status == 'paused':
        return template
    if template.status == 'finished':
        raise ValueError(
            f"Recurring document '{template.name}' is finished, so it cannot be paused."
        )
    template.status = 'paused'
    return template


def resume_template(template, as_of=None):
    """Let a paused template generate again, if it has not run out of time.

    A template whose `end_date` has passed has nothing left to give, and resuming
    it would only produce a document dated inside a series that is over — so it is
    refused and the caller is told to move the end date or start a new template.
    """
    today = as_of or date.today()
    if template.status == 'active':
        return template
    if template.status == 'finished':
        raise ValueError(
            f"Recurring document '{template.name}' is finished, so it cannot be "
            "resumed. Create a new template for the next series."
        )
    if template.end_date is not None and template.end_date < today:
        raise ValueError(
            f"Recurring document '{template.name}' ended on {template.end_date}, which "
            "has passed, so it cannot be resumed. Move its end date forward, or create "
            "a new template."
        )
    template.status = 'active'
    return template


def generate_document(template, as_of=None):
    """Create the next draft invoice or bill from `template`, and move it on.

    The document is a **draft**: a draft posts nothing, so the ledger, the
    counterparty's balance and the reports are untouched until a person reviews it
    and posts it through the same lifecycle as any other document. That is what
    makes an unattended run safe — the worst outcome is a draft somebody deletes.

    One call makes exactly one document, dated `template.next_date` (not the day
    the run happened), and then advances the template: `next_date` steps forward
    by one `frequency`, `generated_count` goes up, `last_generated_at` records when
    it last produced something, and a template whose new next date falls past its
    `end_date` is `finished` — there is nothing after the end.

    Refuses a template that is paused or finished, that is not due yet (naming the
    date it becomes due), or that could not produce a usable document.
    """
    as_of = as_of or date.today()

    reason = _due_refusal(template, as_of)
    if reason is not None:
        raise ValueError(reason)
    validate_template(template)

    issue_date = template.next_date
    document = _build_document(template, issue_date)

    db.session.add(document)
    _advance(template)
    db.session.flush()
    return document


def run_due(as_of=None, dry_run=False):
    """Generate every document that is due on or before `as_of`.

    Each due template is caught up to `as_of`: a template that was missed for two
    months produces the two documents those months were owed, one per period,
    rather than one document standing in for all of them. The dates matter — a
    January retainer and a February retainer are two invoices — so the loop repeats
    `generate_document` while the template is still due.

    Every template gets its own savepoint, so one template that cannot generate
    (no lines, a currency with no rate, an integrity error) costs that template and
    leaves the rest of the run alone; it is reported in `skipped` with the sentence
    a caller would have got from `/run`.

    `dry_run` takes exactly the same path and rolls the whole thing back at the
    end: what it reports is what a real run would do, including the numbers the
    documents would carry, because the counter advances inside the transaction and
    is rolled back with it.
    """
    as_of = as_of or date.today()
    generated, skipped = [], []
    outer = db.session.begin_nested() if dry_run else None

    try:
        for template in _templates_in_order():
            reason = _due_refusal(template, as_of)
            if reason is not None:
                skipped.append(_skip(template, reason))
                continue

            while _still_due(template, as_of):
                savepoint = db.session.begin_nested()
                try:
                    document = generate_document(template, as_of)
                    db.session.flush()
                    generated.append(_summary(template, document, dry_run))
                except (ValueError, IntegrityError) as error:
                    savepoint.rollback()
                    skipped.append(_skip(template, str(error)))
                    break
                savepoint.commit()
    finally:
        if outer is not None:
            outer.rollback()

    return {
        'as_of': as_of.isoformat(),
        'dry_run': dry_run,
        'generated': generated,
        'skipped': skipped,
    }


def run_one(template, as_of=None, dry_run=False):
    """Generate one document for one template, inside a savepoint.

    Returns `(summary, None)` or `(None, reason)`, so the route can answer with the
    documented shape either way. `dry_run` rolls the savepoint back, which also
    puts the template's next date and count back where they were.
    """
    as_of = as_of or date.today()
    savepoint = db.session.begin_nested()
    try:
        document = generate_document(template, as_of)
        db.session.flush()
        summary = _summary(template, document, dry_run)
    except (ValueError, IntegrityError) as error:
        savepoint.rollback()
        return None, str(error)

    if dry_run:
        savepoint.rollback()
    else:
        savepoint.commit()
    return summary, None


# ---------------------------------------------------------------------------
# Building the document
# ---------------------------------------------------------------------------

def _templates_in_order():
    """Every template, soonest first, so a run reports in the order it worked."""
    return RecurringDocument.query.order_by(
        RecurringDocument.next_date, RecurringDocument.name, RecurringDocument.id
    ).all()


def _still_due(template, as_of):
    """Whether another document is owed after the one just generated."""
    if template.next_date > as_of:
        return False
    return template.end_date is None or template.next_date <= template.end_date


def _document_model(kind):
    return Invoice if kind == 'invoice' else Bill


def _build_document(template, issue_date):
    """The draft document a template describes, priced and dated but not saved."""
    document_cls = _document_model(template.kind)
    counterparty = template.counterparty()

    document = document_cls(
        issue_date=issue_date,
        due_date=_due_date(template, counterparty, issue_date),
        currency=template.document_currency(),
    )

    if template.kind == 'invoice':
        document.customer_id = template.customer_id
    else:
        document.vendor_id = template.vendor_id
        # A bill is normally numbered by the vendor; one this application raises
        # itself has to number itself, and `Bill` has no `prepare_document` of its
        # own to do it (the API always takes a number from the caller).
        document.bill_number = _next_bill_number()

    # `notes` and `terms` are carried over where the document has the column:
    # an invoice prints notes, a bill has no such column at all.
    for field in ('notes', 'terms'):
        if hasattr(document_cls, field):
            setattr(document, field, getattr(template, field))

    document.lines = copy_lines(
        template.all_lines(),
        document,
        unit_amount_field='unit_price' if template.kind == 'invoice' else 'unit_cost',
    )
    return document


def _due_date(template, counterparty, issue_date):
    """When the generated document falls due.

    The template's own terms win — a retainer billed on 30-day terms says so once —
    then the counterparty's, then the installation's default, which is the same
    order every other document uses.
    """
    days = template.payment_terms_days
    if not isinstance(days, int) or days < 0:
        days = effective_payment_terms(counterparty)
    return issue_date + timedelta(days=days)


def _next_bill_number():
    """The next `BILL-####` number, from the counter the rest of the app shares."""
    with db.session.no_autoflush:
        number = DocumentSequence.next_number(BILL_PREFIX, _highest_bill_number)
    return f'{BILL_PREFIX}-{number:04d}'


def _highest_bill_number():
    """The highest number the bills already carry, to seed the counter once.

    Mirrors `models.invoice._highest_invoice_number`: an installation that
    numbered its bills before the counter existed continues from where it got to
    instead of colliding with a number already printed.
    """
    with db.session.no_autoflush:
        numbers = db.session.query(Bill.bill_number).filter(
            Bill.bill_number.like(f'{BILL_PREFIX}-%')
        ).all()

    highest = 0
    for (number,) in numbers:
        with contextlib.suppress(ValueError, IndexError):
            highest = max(highest, int(number.split('-')[-1]))
    return highest


def _advance(template):
    """Move the template on to its next occurrence, and finish it when it is over."""
    template.next_date = calendar.advance(template.next_date, template.frequency)
    template.generated_count = int(template.generated_count or 0) + 1
    template.last_generated_at = utcnow()
    if template.end_date is not None and template.next_date > template.end_date:
        template.status = 'finished'


def _summary(template, document, dry_run):
    """One line of a run report: what was (or would be) generated.

    A dry run reports the number the document would carry but no id, because the
    row it would have is rolled back with the rest of the run and an id that does
    not exist is worse than none.
    """
    return {
        'recurring_document_id': template.id,
        'name': template.name,
        'document_type': template.kind,
        'document_id': None if dry_run else document.id,
        'document_number': document.document_number(),
    }


def _skip(template, reason):
    """One line of a run report for a template that generated nothing."""
    return {
        'recurring_document_id': template.id,
        'name': template.name,
        'reason': reason,
    }
