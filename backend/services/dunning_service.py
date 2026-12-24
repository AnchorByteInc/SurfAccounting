"""Dunning: the reminders for invoices nobody has paid (M-14).

Being overdue used to be a judgement somebody made by reading an aging report and
a reminder typed by hand. This module answers it: which invoices are overdue, how
many times each has been chased, and whether it can be chased again today. The
question is asked from the due date rather than from the status, because "overdue"
is what today's date makes of a document — `services.ageing_service` keeps the
status itself fresh, and `/run` sweeps before it sends.

**A letter is not a ledger entry.** A reminder is a request, not a transaction:
nothing about the receivable changes when one goes out, so nothing is posted. What
recording it buys is that a second reminder is a *second* reminder rather than the
same one sent twice, and that "we chased this three times" is a query rather than
somebody's memory.

The rules are the model's own, applied here:

* `MAX_DUNNING_LEVEL` reminders, and then the next step is a person's decision — a
  phone call, a payment plan, or writing the debt off. An application that keeps
  sending letters forever is not doing anybody a favour.
* at least `DUNNING_INTERVAL_DAYS` between one letter and the next, so a customer
  is not chased twice in an afternoon because somebody pressed the button twice.

There is no scheduler in this application (M-21), so a run is explicit:
`POST /api/dunning/run` from the SPA, or `scripts/run_scheduled.py` from cron —
which sweeps the statuses, raises the recurring drafts and sends these letters in
one run.

A letter is recorded even when it cannot be delivered — no e-mail address on the
customer, or a deployment with no mail provider. The level it used is then still
spent, which is the honest record: somebody decided to chase this invoice today.
"""

from datetime import date, timedelta

from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.document import LEDGER_STATUSES
from ..models.dunning import DUNNING_INTERVAL_DAYS, MAX_DUNNING_LEVEL, DunningLetter
from ..models.invoice import Invoice
from ..utils.configuration import settings_row
from ..utils.currency import get_base_currency
from ..utils.mailer import is_configured, send_email
from ..utils.money import money_str, to_decimal
from .document_pdf_service import invoice_pdf

# ---------------------------------------------------------------------------
# Who is overdue
# ---------------------------------------------------------------------------

def overdue_invoices(as_of=None):
    """Every posted invoice with something left on it, most overdue first.

    `as_of` is the day the question is asked on, so a run can be dated (or a test
    made deterministic) rather than always meaning "now". "Overdue" is three
    conditions that all have to hold: the invoice is posted — a draft is not a
    receivable and a cancelled one is not either — it still owes something, and its
    due date has passed.
    """
    as_of = as_of or date.today()
    return (
        Invoice.query
        .filter(
            Invoice.status.in_(LEDGER_STATUSES),
            Invoice.balance > 0,
            Invoice.due_date < as_of,
        )
        .order_by(Invoice.due_date, Invoice.id)
        .all()
    )


def letters_for(invoice):
    """The reminders recorded for `invoice`, oldest first.

    Read through the session rather than through the loaded relationship, because
    a letter recorded earlier in *this* transaction is already a row while the
    relationship on the invoice still looks empty: a run that asked the invoice
    would see no letters and send level 1 a second time, which is the one mistake
    an unattended run must not make.
    """
    return sorted(
        DunningLetter.query.filter_by(invoice_id=invoice.id).all(),
        key=lambda letter: letter.level,
    )


def state(invoice, as_of=None):
    """Where one invoice stands: how late, how much, how often chased, what next.

    `letters` is returned as the records themselves so the route can serialize
    them; everything else is plain data, which is what the list screen and the
    "send the next reminder" button both need.
    """
    as_of = as_of or date.today()
    letters = letters_for(invoice)
    reason = _refusal(invoice, letters, as_of)
    customer = invoice.customer
    last = letters[-1] if letters else None

    return {
        'invoice_id': invoice.id,
        'invoice_number': invoice.invoice_number,
        'customer_id': invoice.customer_id,
        'customer_name': customer.name if customer is not None else None,
        'issue_date': invoice.issue_date.isoformat(),
        'due_date': invoice.due_date.isoformat(),
        # Never negative: an invoice that is not late yet is zero days late.
        'days_overdue': max((as_of - invoice.due_date).days, 0),
        # In the ledger's currency, which is the figure the books hold.
        'balance': money_str(invoice.balance or 0, get_base_currency()),
        'currency': get_base_currency(),
        'level': len(letters),
        'next_level': len(letters) + 1 if len(letters) < MAX_DUNNING_LEVEL else None,
        'can_send': reason is None,
        'reason': reason,
        'last_sent_date': last.sent_date.isoformat() if last is not None else None,
        'letters': letters,
    }


def _refusal(invoice, letters, as_of):
    """Why this invoice cannot be reminded today, or None when it can.

    One function, so the reason the list shows, the refusal `/remind` returns and
    the line `/run` reports are the same sentence.
    """
    number = invoice.invoice_number

    if invoice.status not in LEDGER_STATUSES:
        return (
            f"Invoice {number} is {invoice.status}, so it is not a receivable yet. "
            "Post it before chasing the customer for it."
        )

    if invoice.due_date >= as_of:
        return f"Invoice {number} is not overdue: it falls due on {invoice.due_date}."

    if to_decimal(invoice.balance or 0) <= 0:
        return (
            f"Invoice {number} has nothing outstanding, so there is nothing to remind "
            "the customer about."
        )

    if len(letters) >= MAX_DUNNING_LEVEL:
        return (
            f"Invoice {number} has already been chased {MAX_DUNNING_LEVEL} times, which "
            "is as many reminders as this application sends. The next step is a "
            "person's decision: a phone call, a payment plan, or writing the debt off."
        )

    if letters:
        last = letters[-1]
        allowed_on = last.sent_date + timedelta(days=DUNNING_INTERVAL_DAYS)
        if as_of < allowed_on:
            return (
                f"The last reminder for invoice {number} was sent on {last.sent_date}; "
                f"the next one becomes possible on {allowed_on}."
            )

    return None


# ---------------------------------------------------------------------------
# Sending
# ---------------------------------------------------------------------------

def send_reminder(invoice_id, message=None, as_of=None):
    """Record the next reminder for one invoice, and try to deliver it.

    Returns `(letter, note)`: the letter is the record, and `note` says in a
    sentence why it was not e-mailed (None when it was). A delivery that cannot
    happen is not a failure of the reminder — the level is spent either way — so
    the letter is still written and the caller is told rather than handed an error.

    The message defaults to a plain, polite letter naming the invoice, its due
    date, how late it is and how much is outstanding. A caller may send its own
    words instead, which are then what the record keeps.
    """
    invoice = db.session.get(Invoice, invoice_id)
    if invoice is None:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    as_of = as_of or date.today()
    letters = letters_for(invoice)
    reason = _refusal(invoice, letters, as_of)
    if reason is not None:
        raise ValueError(reason)

    level = len(letters) + 1
    days_overdue = (as_of - invoice.due_date).days
    amount = to_decimal(invoice.balance or 0)
    recipient = _recipient(invoice)
    subject = _subject(invoice, level)
    text = message.strip() if isinstance(message, str) and message.strip() else (
        _default_message(invoice, days_overdue, amount)
    )

    letter = DunningLetter(
        invoice_id=invoice.id,
        level=level,
        # Dated the day the reminder is being sent on, which is the day the run
        # works from rather than the day a queued job happened to wake up.
        sent_date=as_of,
        days_overdue=days_overdue,
        amount=amount,
        recipient=recipient or None,
        subject=subject,
        message=text,
        delivered=False,
    )
    note = _deliver(letter, invoice, text)

    db.session.add(letter)
    db.session.flush()
    return letter, note


def run_reminders(as_of=None, dry_run=False):
    """Remind every invoice that can be reminded, one savepoint per invoice.

    Each invoice is its own savepoint, so a customer record with something wrong
    with it costs that invoice and not the rest of the run; the ones that could not
    be reminded are reported in `skipped` with the sentence `/remind` would have
    returned.

    `dry_run` writes nothing and sends nothing: it reports which invoices a run
    would chase, at which level, and for how much, so an operator can look before
    an unattended run posts letters to customers.
    """
    as_of = as_of or date.today()
    sent, skipped = [], []

    for invoice in overdue_invoices(as_of):
        if dry_run:
            letters = letters_for(invoice)
            reason = _refusal(invoice, letters, as_of)
            if reason is not None:
                skipped.append(_skipped(invoice, reason))
            else:
                sent.append(_sent(invoice, letters, as_of))
            continue

        savepoint = db.session.begin_nested()
        try:
            letter, note = send_reminder(invoice.id, as_of=as_of)
            db.session.flush()
            entry = _sent(invoice, None, as_of, letter=letter, note=note)
        except (ValueError, IntegrityError) as error:
            savepoint.rollback()
            skipped.append(_skipped(invoice, str(error)))
            continue
        savepoint.commit()
        sent.append(entry)

    return {
        'as_of': as_of.isoformat(),
        'dry_run': dry_run,
        'sent': sent,
        'skipped': skipped,
    }


def _sent(invoice, letters, as_of, letter=None, note=None):
    """One line of a run report for an invoice that was (or would be) reminded."""
    return {
        'invoice_id': invoice.id,
        'invoice_number': invoice.invoice_number,
        'level': letter.level if letter is not None else len(letters) + 1,
        'recipient': (letter.recipient if letter is not None else _recipient(invoice)) or None,
        'amount': money_str(invoice.balance or 0, get_base_currency()),
        'days_overdue': (as_of - invoice.due_date).days,
        # Nothing was written or sent by a dry run, so there is no letter to point
        # at and no delivery to report.
        'letter_id': letter.id if letter is not None else None,
        'delivered': letter.delivered if letter is not None else None,
        'note': note,
    }


def _skipped(invoice, reason):
    """One line of a run report for an invoice that could not be reminded."""
    return {
        'invoice_id': invoice.id,
        'invoice_number': invoice.invoice_number,
        'reason': reason,
    }


def _deliver(letter, invoice, text):
    """E-mail the reminder with the invoice attached, and say why if it could not.

    The PDF is the invoice itself rather than a second document: the customer is
    being reminded of a document they were sent, and a reminder that arrives
    without it is a letter they have to go and look something up to answer.
    """
    if not letter.recipient:
        return (
            "The reminder was recorded but not e-mailed: the customer has no e-mail "
            "address. Set one on the customer to have the next one sent."
        )

    if not is_configured():
        return (
            "The reminder was recorded but not e-mailed: e-mail delivery is not "
            "configured in this deployment. Set MAILGUN_URL, MAILGUN_KEY and "
            "MAILGUN_SEND_FROM_ADDRESS to have the next one sent."
        )

    delivered = send_email(
        letter.recipient,
        letter.subject,
        text,
        attachments=[
            (f"{invoice.invoice_number}.pdf", 'application/pdf', invoice_pdf(invoice)),
        ],
    )
    letter.delivered = bool(delivered)
    if not delivered:
        return (
            "The reminder was recorded but the mail provider did not accept it. Check "
            "its configuration; the letter is on file either way."
        )
    return None


def _recipient(invoice):
    """The address a reminder goes to: the customer's, when they have one."""
    customer = invoice.customer
    return ((customer.email or '').strip() if customer is not None else '')


def _subject(invoice, level):
    return f"Reminder {level}: invoice {invoice.invoice_number} from {_business_name()}"


def _default_message(invoice, days_overdue, amount):
    """The words of a reminder nobody wrote by hand.

    Deliberately plain and identical at every level — the level is in the subject
    line, and a letter that changes its tone by template is a letter somebody
    should have written themselves (which they can, by passing `message`).
    """
    customer = invoice.customer
    name = getattr(customer, 'primary_contact_name', None) or (
        customer.name if customer is not None else None
    ) or 'Sir or Madam'
    currency = get_base_currency()

    return (
        f"Dear {name},\n\n"
        f"Our records show that invoice {invoice.invoice_number}, issued on "
        f"{invoice.issue_date} and due on {invoice.due_date}, is {days_overdue} days "
        f"overdue. {money_str(amount, currency)} {currency} is still outstanding.\n\n"
        "If you have already paid it, please ignore this reminder and accept our "
        "apology for the crossed letters. Otherwise we would be grateful for payment, "
        "or for a word about when it will arrive.\n\n"
        f"Kind regards,\n{_business_name()}"
    )


def _business_name():
    """The name a reminder is sent on behalf of, or the product's own when unset."""
    settings = settings_row()
    name = getattr(settings, 'business_name', None) if settings is not None else None
    return name or 'Surf Accounting'
