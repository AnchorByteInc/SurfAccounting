"""The quote lifecycle: sending, accepting, declining, cancelling and converting (M-14).

A quote is an offer, so almost nothing here touches the books: it posts no ledger
entry, it is not in the customer's balance and no payment can be recorded against
it. What the service does own is the small state machine — an offer is written, sent
to the customer, then accepted, declined or cancelled — and the one transition that
produces another document, which is the conversion into a draft invoice.

Every status change goes through a function here rather than through the update
endpoint, for the same reason the invoice and credit note lifecycles do: the rules
are the same for the REST API, the MCP tools and a script, and a caller cannot reach
a status this module would not have allowed. A converted quote is the strictest
case — it is the record of an offer that became an invoice, so it is frozen and the
invoice is the document to work on.

The conversion deliberately produces a **draft**. Nothing is posted, no receivable
is raised and the invoice number is the only thing the books gain; the person who
converted it posts the invoice through the ordinary invoice lifecycle, where the
accounting period, the credit limit and the approval limit are checked.
"""

from datetime import date

from ..extensions import db
from ..models.invoice import Invoice
from ..models.priced_document import copy_lines
from ..models.quote import Quote
from ..utils.clock import utcnow
from ..utils.validation import (
    parse_date,
    validate_date_order,
    validate_field_is_unchanged,
)

#: The statuses each lifecycle step may start from, the status it leads to, the
#: verb its refusal reads with, and what the caller could do instead. Kept as data
#: so the four transitions cannot drift into four slightly different rules.
TRANSITIONS = {
    'send': (
        ('draft',),
        'sent',
        'sent',
        "Only a draft quote can be sent: a quote is sent once, and what the customer "
        "was sent is the record.",
    ),
    'accept': (
        ('draft', 'sent'),
        'accepted',
        'accepted',
        "Only a draft or a sent quote can be accepted, because acceptance is the "
        "customer agreeing to an offer they were made.",
    ),
    'decline': (
        ('draft', 'sent'),
        'declined',
        'declined',
        "Only a draft or a sent quote can be declined.",
    ),
    'cancel': (
        ('draft', 'sent', 'accepted', 'declined'),
        'cancelled',
        'cancelled',
        "Only an open quote can be cancelled: a converted quote has become an invoice "
        "and a cancelled one is already cancelled.",
    ),
}


def _quote_or_error(quote_id):
    """The quote with `quote_id`, or a refusal naming it."""
    quote = db.session.get(Quote, quote_id)
    if quote is None:
        raise ValueError(f"Quote with id {quote_id} not found")
    return quote


def _refuse_converted(quote, action):
    """Refuse anything at all on a quote that became an invoice.

    A converted quote is the record of what was offered and agreed, and the invoice
    carries the same lines, so changing the quote afterwards would leave two
    documents describing the same sale differently. The refusal names the invoice,
    because that is the document the caller actually wants.
    """
    if quote.status != 'converted':
        return

    invoice = quote.invoice
    became = invoice.invoice_number if invoice is not None else quote.invoice_id
    raise ValueError(
        f"Quote {quote.quote_number} has been converted into invoice {became}, so it "
        f"cannot be {action}. The invoice is the document to work on now."
    )


def _apply_transition(quote_id, action):
    """Move a quote to the status `action` leads to, if it may go there."""
    quote = _quote_or_error(quote_id)
    _refuse_converted(quote, TRANSITIONS[action][2])

    allowed_from, target, verb, requirement = TRANSITIONS[action]
    if quote.status not in allowed_from:
        raise ValueError(
            f"Quote {quote.quote_number} is {quote.status}, so it cannot be {verb}. "
            f"{requirement}"
        )

    quote.status = target
    db.session.flush()
    return quote


def send_quote(quote_id):
    """Record that the offer reached the customer.

    Sending has no accounting effect: the quote was not in the books as a draft and
    it is not in them now. It exists so that "what did we offer, and when" has an
    answer, and so that a quote that was sent is no longer editable.
    """
    return _apply_transition(quote_id, 'send')


def accept_quote(quote_id):
    """Record that the customer accepted the offer.

    Acceptance is the customer's decision, so it is recorded rather than inferred
    from a conversion: the quote may be accepted today and invoiced next month, and
    until then it is an agreed offer, not yet a receivable.

    An offer past its expiry date is still accepted. The expiry date is printed on
    the quote for the reader to judge; refusing the acceptance here would mean the
    application deciding that a customer's late agreement does not count, and the
    business that honours it has nowhere to record that.
    """
    return _apply_transition(quote_id, 'accept')


def decline_quote(quote_id):
    """Record that the customer turned the offer down, keeping the quote on record."""
    return _apply_transition(quote_id, 'decline')


def cancel_quote(quote_id):
    """Withdraw an open quote: no invoice will come of it, and it stays on record.

    Cancelling rather than deleting is what keeps the number: an offer that was sent
    and withdrawn is part of the history of the customer relationship, and a gap in
    the quote series is a question nobody can answer later.
    """
    return _apply_transition(quote_id, 'cancel')


def convert_quote(quote_id):
    """Turn an accepted quote into a draft invoice and link the two.

    The invoice is dated today, not on the quote's issue date: it is a document
    raised when the sale was agreed, in today's invoice series, and dating it back
    would land it in a period that may already be closed. It is raised in the
    currency and at the rate the quote was offered at, so the customer is billed
    what they were quoted rather than what today's rate would make of it.

    Nothing is posted and no receivable is raised — the invoice is a draft — so the
    ledger, the customer's balance and the reports are untouched until somebody
    posts it through the ordinary invoice lifecycle.

    The quote's notes carry over to the invoice. Its terms do not: an invoice prints
    the installation's own terms (M-15), and the quote stays linked to the invoice it
    became, so what was offered is still there to read.
    """
    quote = _quote_or_error(quote_id)
    _refuse_converted(quote, 'converted again')

    if quote.status != 'accepted':
        raise ValueError(
            f"Quote {quote.quote_number} is {quote.status}, so it cannot be converted "
            "into an invoice. Accept it first: an invoice is raised for an offer the "
            "customer agreed to, and the quote records that they did."
        )

    lines = quote.all_lines()
    if not lines:
        raise ValueError(
            f"Quote {quote.quote_number} has no lines, so there is nothing to invoice. "
            "Add the priced lines the customer was offered first."
        )

    invoice = Invoice(
        customer_id=quote.customer_id,
        issue_date=date.today(),
        notes=quote.notes,
        currency=quote.currency,
        exchange_rate=quote.exchange_rate,
        rate_source=quote.rate_source,
        rate_date=quote.rate_date,
    )
    for line in copy_lines(lines, invoice, unit_amount_field='unit_price'):
        invoice.lines.append(line)

    db.session.add(invoice)
    # The invoice is numbered and given an id by the flush, and both are needed
    # before the quote can point at it.
    db.session.flush()

    quote.invoice_id = invoice.id
    quote.converted_at = utcnow()
    quote.status = 'converted'
    db.session.flush()

    return quote, invoice


def validate_quote_update(quote, payload):
    """Refuse an update that would bypass the lifecycle above.

    The status is owned by `/send`, `/accept`, `/decline`, `/cancel` and
    `/convert`, and the number is assigned once, so neither may be changed by a
    plain update. And only a draft may be edited at all: once a quote has been sent
    it is the record of what the customer was offered, so a change is a new quote
    rather than an edit of the one they are holding.
    """
    validate_field_is_unchanged(
        quote, payload, 'status', "The status",
        "It is set by the quote's own endpoints (/send, /accept, /decline, /cancel, "
        "/convert), which validate the transition.",
    )
    validate_field_is_unchanged(
        quote, payload, 'quote_number', "The number",
        "A quote number is assigned when the quote is created and is never rewritten.",
    )

    # An update may move only one of the two dates, so the pair is compared as it
    # would be after the change rather than as it is in the payload.
    issue_date = (
        parse_date(payload['issue_date'], "Issue date")
        if 'issue_date' in payload else quote.issue_date
    )
    expiry_date = (
        parse_date(payload['expiry_date'], "Expiry date")
        if 'expiry_date' in payload else quote.expiry_date
    )
    validate_date_order(issue_date, expiry_date, "Issue date", "Expiry date")

    if not quote.is_editable():
        raise ValueError(
            f"Quote {quote.quote_number} cannot be edited because it is {quote.status}. "
            "A quote that has left draft is a record of what was offered, so a change "
            "is a new quote rather than an edit of this one."
        )


def delete_quote(quote):
    """Delete a quote that never left draft.

    A sent quote is what the customer was offered, an accepted one is what they
    agreed to and a converted one is where an invoice came from, so those are
    cancelled instead of deleted: the number, the lines and the dates are the answer
    to "what did we offer them?". Nothing in the ledger points at a quote, so
    deleting a draft takes nothing else with it.
    """
    if not quote.is_editable():
        raise ValueError(
            f"Quote {quote.quote_number} is {quote.status}, so it cannot be deleted. "
            "Only a draft can be: cancel it instead, which keeps the offer and its "
            "number on record."
        )

    db.session.delete(quote)
    return quote
