"""The purchase order lifecycle: sending, receiving, cancelling and converting (M-14).

The mirror image of `services.quote_service`. An order is a commitment to buy, so
it posts no ledger entry, it is not in the vendor's balance and nothing is owed
until the goods arrive and a bill does. What this module owns is the small state
machine — an order is written, sent to the vendor, received and then billed, or
cancelled — and the one transition that produces another document, the conversion
into a draft bill.

That conversion is the one place the purchasing side differs from the selling side.
An invoice numbers itself from the installation's invoice series, but a bill is
normally numbered by the vendor: it arrives with their number on it and is recorded
as it came. A bill this application raises itself has nobody to get a number from,
so `next_generated_bill_number` invents one from its own `BILL` series — see the
docstring there.

The bill is a **draft**: nothing is posted and no payable is raised until somebody
posts it through the ordinary bill lifecycle, where the accounting period and the
approval limit are checked.
"""

import contextlib
from datetime import date

from ..extensions import db
from ..models.bill import Bill
from ..models.document_sequence import DocumentSequence
from ..models.priced_document import copy_lines
from ..models.purchase_order import PurchaseOrder
from ..utils.clock import utcnow
from ..utils.validation import (
    parse_date,
    validate_date_order,
    validate_field_is_unchanged,
)

#: The prefix a generated bill number carries. A bill received from a vendor
#: carries the vendor's own number instead; see `next_generated_bill_number`.
BILL_NUMBER_PREFIX = 'BILL'

#: The statuses each lifecycle step may start from, the status it leads to, the
#: verb its refusal reads with, and what the caller could do instead. Kept as data
#: so the three transitions cannot drift into three slightly different rules.
TRANSITIONS = {
    'send': (
        ('draft',),
        'sent',
        'sent',
        "Only a draft purchase order can be sent: an order is sent once, and what the "
        "vendor was sent is the record.",
    ),
    'receive': (
        ('draft', 'sent'),
        'received',
        'received',
        "Only a draft or a sent purchase order can be received, because receiving is "
        "the goods arriving against an order the vendor was given.",
    ),
    'cancel': (
        ('draft', 'sent', 'received'),
        'cancelled',
        'cancelled',
        "Only an open purchase order can be cancelled: a converted order has become a "
        "bill and a cancelled one is already cancelled.",
    ),
}


def _order_or_error(order_id):
    """The purchase order with `order_id`, or a refusal naming it."""
    order = db.session.get(PurchaseOrder, order_id)
    if order is None:
        raise ValueError(f"Purchase order with id {order_id} not found")
    return order


def _refuse_converted(order, action):
    """Refuse anything at all on an order that became a bill.

    A converted order is the record of what was committed to and the bill carries the
    same lines, so changing the order afterwards would leave two documents describing
    the same purchase differently. The refusal names the bill, because that is the
    document the caller actually wants.
    """
    if order.status != 'converted':
        return

    bill = order.bill
    became = bill.bill_number if bill is not None else order.bill_id
    raise ValueError(
        f"Purchase order {order.order_number} has been converted into bill {became}, "
        f"so it cannot be {action}. The bill is the document to work on now."
    )


def _apply_transition(order_id, action):
    """Move an order to the status `action` leads to, if it may go there."""
    order = _order_or_error(order_id)
    _refuse_converted(order, TRANSITIONS[action][2])

    allowed_from, target, verb, requirement = TRANSITIONS[action]
    if order.status not in allowed_from:
        raise ValueError(
            f"Purchase order {order.order_number} is {order.status}, so it cannot be "
            f"{verb}. {requirement}"
        )

    order.status = target
    db.session.flush()
    return order


def send_purchase_order(order_id):
    """Record that the order reached the vendor.

    Sending has no accounting effect: the order was not in the books as a draft and
    it is not in them now. It exists so that "what did we order, and when" has an
    answer, and so that an order that was sent is no longer editable.
    """
    return _apply_transition(order_id, 'send')


def receive_purchase_order(order_id):
    """Record that the goods or services arrived, which is what may be billed.

    Receiving is the vendor's side of what `accept` is on a quote: the commitment has
    been met. Nothing is posted — the payable exists when the bill does — and an order
    can be received before its bill arrives, which is the normal order of events when
    the vendor invoices late.
    """
    return _apply_transition(order_id, 'receive')


def cancel_purchase_order(order_id):
    """Withdraw an open order: no bill will come of it, and it stays on record.

    Cancelling rather than deleting is what keeps the number: an order that was sent
    and withdrawn is part of the history of the vendor relationship, and a gap in the
    order series is a question nobody can answer later.
    """
    return _apply_transition(order_id, 'cancel')


def _highest_generated_bill_number():
    """The highest number this application has already given a bill of its own.

    Only used to seed the counter the first time, so an installation that generated
    bill numbers before the counter existed continues where it left off instead of
    colliding with them.
    """
    with db.session.no_autoflush:
        numbers = db.session.query(Bill.bill_number).filter(
            Bill.bill_number.like(f'{BILL_NUMBER_PREFIX}-%')
        ).all()

    highest = 0
    for (number,) in numbers:
        with contextlib.suppress(AttributeError, ValueError, IndexError):
            highest = max(highest, int(number.split('-')[-1]))
    return highest


def next_generated_bill_number():
    """A number for a bill this application raised itself: `BILL-0001`.

    Everywhere else a bill carries the number the **vendor** printed on it — that is
    what the paper in the drawer says, and rewriting it would make the two
    impossible to match. A bill generated from a purchase order has no such paper
    yet: nobody sent it, so there is no number to record and the column cannot be
    left empty. Inventing one from the application's own series is the honest
    answer — it says "this bill was raised here", it cannot collide with a vendor's
    number, and when the vendor's own bill does arrive the two can be reconciled by
    hand rather than by guessing which of the two numbers is the real one.

    The counter is the same `DocumentSequence` every other document number uses, so
    a generated number is never handed out twice, even if the bill it belonged to is
    deleted afterwards.
    """
    with db.session.no_autoflush:
        number = DocumentSequence.next_number(
            BILL_NUMBER_PREFIX, _highest_generated_bill_number
        )
    return f'{BILL_NUMBER_PREFIX}-{number:04d}'


def convert_purchase_order(order_id):
    """Turn a received purchase order into a draft bill and link the two.

    The bill is dated today, not on the order's order date: it is the document that
    records the purchase once the goods arrived, and dating it back would land it in
    a period that may already be closed. It is raised in the currency and at the rate
    the order was placed at, so the vendor is billed what was ordered rather than
    what today's rate would make of it.

    Nothing is posted and no payable is raised — the bill is a draft — so the ledger,
    the vendor's balance and the reports are untouched until somebody posts it
    through the ordinary bill lifecycle.

    The order's notes and terms stay on the order: a bill has no column for either
    (what a bill says is what the vendor printed), and the order remains linked to
    the bill it became, so the commitment that produced it is still there to read.
    """
    order = _order_or_error(order_id)
    _refuse_converted(order, 'converted again')

    if order.status != 'received':
        raise ValueError(
            f"Purchase order {order.order_number} is {order.status}, so it cannot be "
            "converted into a bill. Receive it first: a bill records what arrived, and "
            "the order records that it did."
        )

    lines = order.all_lines()
    if not lines:
        raise ValueError(
            f"Purchase order {order.order_number} has no lines, so there is nothing to "
            "bill. Add the priced lines that were ordered first."
        )

    bill = Bill(
        vendor_id=order.vendor_id,
        bill_number=next_generated_bill_number(),
        issue_date=date.today(),
        currency=order.currency,
        exchange_rate=order.exchange_rate,
        rate_source=order.rate_source,
        rate_date=order.rate_date,
    )
    for line in copy_lines(order.all_lines(), bill, unit_amount_field='unit_cost'):
        bill.lines.append(line)

    db.session.add(bill)
    # The bill is numbered and given an id by the flush, and both are needed before
    # the order can point at it.
    db.session.flush()

    order.bill_id = bill.id
    order.converted_at = utcnow()
    order.status = 'converted'
    db.session.flush()

    return order, bill


def validate_purchase_order_update(order, payload):
    """Refuse an update that would bypass the lifecycle above.

    The status is owned by `/send`, `/receive`, `/cancel` and `/convert`, and the
    number is assigned once, so neither may be changed by a plain update. And only a
    draft may be edited at all: once an order has been sent it is the record of what
    the vendor was asked to supply, so a change is a new order rather than an edit of
    the one they are working to.
    """
    validate_field_is_unchanged(
        order, payload, 'status', "The status",
        "It is set by the purchase order's own endpoints (/send, /receive, /cancel, "
        "/convert), which validate the transition.",
    )
    validate_field_is_unchanged(
        order, payload, 'order_number', "The number",
        "A purchase order number is assigned when the order is created and is never "
        "rewritten.",
    )

    # An update may move only one of the two dates, so the pair is compared as it
    # would be after the change rather than as it is in the payload.
    order_date = (
        parse_date(payload['order_date'], "Order date")
        if 'order_date' in payload else order.order_date
    )
    expected_date = (
        parse_date(payload['expected_date'], "Expected date")
        if 'expected_date' in payload else order.expected_date
    )
    validate_date_order(order_date, expected_date, "Order date", "Expected date")

    if not order.is_editable():
        raise ValueError(
            f"Purchase order {order.order_number} cannot be edited because it is "
            f"{order.status}. An order that has left draft is a record of what was "
            "ordered, so a change is a new order rather than an edit of this one."
        )


def delete_purchase_order(order):
    """Delete a purchase order that never left draft.

    A sent order is what the vendor was asked to supply, a received one is what
    arrived and a converted one is where a bill came from, so those are cancelled
    instead of deleted: the number, the lines and the dates are the answer to "what
    did we order?". Nothing in the ledger points at an order, so deleting a draft
    takes nothing else with it.
    """
    if not order.is_editable():
        raise ValueError(
            f"Purchase order {order.order_number} is {order.status}, so it cannot be "
            "deleted. Only a draft can be: cancel it instead, which keeps the order "
            "and its number on record."
        )

    db.session.delete(order)
    return order
