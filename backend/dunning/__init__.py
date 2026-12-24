"""Dunning: who is overdue, how often they have been chased, and chasing them (M-14).

The routes are thin on purpose. Which invoices are overdue, whether one may be
reminded today, and what the letter says all live in
`services.dunning_service`, so the list, the single reminder and the bulk run
cannot disagree about any of it — they ask the same function.

Two things worth knowing before reading further:

* **nothing here posts to the ledger.** A reminder is a request, not a
  transaction: the receivable is unchanged by sending one, so no entry is written.
* the list is computed rather than stored. "Overdue" is a question about today's
  date, not a status somebody has to remember to set, which is why
  `status = 'overdue'` is never assigned by anything.
"""

from datetime import date

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..models.invoice import Invoice
from ..services.dunning_service import (
    overdue_invoices,
    run_reminders,
    send_reminder,
)
from ..services.dunning_service import (
    state as dunning_state,
)
from ..utils.query import parse_flag
from ..utils.validation import parse_date
from .schemas import dunning_letter_schema, dunning_letters_schema

dunning_bp = Blueprint('dunning', __name__)

#: The page a list takes when the caller does not say, and the most it may ask
#: for: an unbounded `per_page` is a way to make one request read the whole table.
DEFAULT_PER_PAGE = 10
MAX_PER_PAGE = 200


@dunning_bp.route('/dunning', methods=['GET'])
def get_dunning():
    """Every overdue invoice, most overdue first, with its reminders.

    `?as_of=YYYY-MM-DD` asks the question on another day — an aging review, a run
    that is being caught up — and defaults to today.
    """
    try:
        as_of = _as_of()
    except ValueError as err:
        return jsonify({"message": str(err)}), 400

    overdue = overdue_invoices(as_of)
    page, per_page = _page_window()
    start = (page - 1) * per_page
    rows = [
        _serialize(invoice, as_of)
        for invoice in overdue[start:start + per_page]
    ]
    total = len(overdue)

    return jsonify({
        "as_of": as_of.isoformat(),
        "invoices": rows,
        "total": total,
        "pages": (total + per_page - 1) // per_page,
        "current_page": page,
        "per_page": per_page,
    }), 200


@dunning_bp.route('/dunning/<int:invoice_id>', methods=['GET'])
def get_invoice_dunning(invoice_id):
    """One invoice's reminders and state, overdue or not.

    An invoice that is not overdue answers too, with `can_send` false and the
    reason in a sentence — the screen that opened it is entitled to know why the
    button is disabled.
    """
    invoice = db.get_or_404(Invoice, invoice_id)
    try:
        as_of = _as_of()
    except ValueError as err:
        return jsonify({"message": str(err)}), 400

    return jsonify(_serialize(invoice, as_of)), 200


@dunning_bp.route('/dunning/<int:invoice_id>/remind', methods=['POST'])
def remind_invoice(invoice_id):
    """Send the next reminder for one invoice, with the invoice attached.

    A refusal is a 400 with the reason: not overdue, nothing outstanding, all
    `MAX_DUNNING_LEVEL` reminders already sent, or too soon after the last one —
    in which case the message names the date it becomes possible.

    A reminder that could not be e-mailed (no address, no mail provider) is still
    recorded and answers 201 with `delivered: false` and a sentence saying so. The
    level it used is spent either way, and pretending nothing happened would let a
    caller retry it into a duplicate letter.
    """
    invoice = db.get_or_404(Invoice, invoice_id)
    payload = request.get_json(silent=True) or {}
    message = payload.get('message') if isinstance(payload.get('message'), str) else None

    try:
        letter, note = send_reminder(invoice.id, message)
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

    if note is not None:
        response_message = note
    else:
        response_message = (
            f"Reminder {letter.level} for invoice {invoice.invoice_number} was e-mailed "
            f"to {letter.recipient}."
        )

    return jsonify({
        "message": response_message,
        "delivered": letter.delivered,
        "letter": dunning_letter_schema.dump(letter),
        "invoice": _serialize(invoice, date.today()),
    }), 201


@dunning_bp.route('/dunning/run', methods=['POST'])
def run_dunning():
    """Remind every invoice that can be reminded, one savepoint per invoice.

    `?dry_run=1` writes nothing and sends nothing: it reports what a run would do,
    which is what an operator wants before an unattended run writes to customers.
    `?as_of=YYYY-MM-DD` dates the letters rather than always meaning today.
    """
    payload = request.get_json(silent=True) or {}
    try:
        as_of = _as_of(payload)
    except ValueError as err:
        return jsonify({"message": str(err)}), 400
    dry_run = parse_flag(request.args.get('dry_run')) or parse_flag(payload.get('dry_run'))

    result = run_reminders(as_of, dry_run)

    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return jsonify(result), 200


def _serialize(invoice, as_of):
    """One row of the list: the service's state, with its letters serialized."""
    row = dunning_state(invoice, as_of)
    row['letters'] = dunning_letters_schema.dump(row['letters'])
    return row


def _as_of(payload=None):
    """The day the question is asked on, from the query string or the body."""
    payload = payload or {}
    return parse_date(request.args.get('as_of') or payload.get('as_of'), "as_of") or date.today()


def _page_window():
    """The `(page, per_page)` a list request asked for, clamped to something sane."""
    page = max(request.args.get('page', 1, type=int), 1)
    per_page = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    return page, min(max(per_page, 1), MAX_PER_PAGE)
