"""Dunning: who is overdue, how often they have been chased, and chasing them (M-14).

The routes are thin on purpose. Which invoices are overdue, whether one may be
reminded today, and what the letter says all live in
`services.dunning_service`, so the list, the single reminder and the bulk run
cannot disagree about any of it — they ask the same function.

Two things worth knowing before reading further:

* **nothing here posts to the ledger.** A reminder is a request, not a
  transaction: the receivable is unchanged by sending one, so no entry is written.
* the list is computed rather than stored. "Overdue" is a question about today's
  date, not a status somebody has to remember to set, so `overdue_invoices` asks
  it from the due date and never from the status. The status is kept fresh
  alongside it: `/run` sweeps first (`services.ageing_service.mark_overdue`), so a
  document that has passed its due date is labelled `overdue` by the same request
  that chases it, and `scripts/run_scheduled.py` does the same before it sends.
"""

from datetime import date

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..models.invoice import Invoice
from ..services.ageing_service import mark_overdue
from ..services.dunning_service import (
    overdue_invoices,
    run_reminders,
    send_reminder,
)
from ..services.dunning_service import (
    state as dunning_state,
)
from ..utils.export import csv_response, enforce_row_cap, export_requested
from ..utils.query import pagination_args, pagination_body, parse_flag
from ..utils.validation import parse_date
from .schemas import dunning_letter_schema, dunning_letters_schema

dunning_bp = Blueprint('dunning', __name__)

#: The columns an export of the list carries. `letters` is left out: it is a
#: nested array, and a CSV has one value per cell — the counts in `level` and
#: `next_level` are what a spreadsheet can work with (M-22).
DUNNING_COLUMNS = (
    ('invoice_id', 'invoice_id'),
    ('invoice_number', 'invoice_number'),
    ('customer_id', 'customer_id'),
    ('customer_name', 'customer_name'),
    ('issue_date', 'issue_date'),
    ('due_date', 'due_date'),
    ('days_overdue', 'days_overdue'),
    ('balance', 'balance'),
    ('currency', 'currency'),
    ('level', 'level'),
    ('next_level', 'next_level'),
    ('can_send', 'can_send'),
    ('last_sent_date', 'last_sent_date'),
    ('reason', 'reason'),
)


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

    # `?format=csv` is the whole list, not the page — the rule every list
    # follows (M-22) — and it is bounded rather than truncated.
    if export_requested():
        rows = [_serialize(invoice, as_of) for invoice in overdue]
        try:
            enforce_row_cap(len(rows))
        except ValueError as error:
            return jsonify({"message": str(error)}), 400
        return csv_response('dunning.csv', DUNNING_COLUMNS, rows)

    # Overdue is computed, not stored, so this list is sliced in memory rather
    # than paginated by the database. The window itself is still the API's one
    # rule — `pagination_args` — so `?per_page=0` is the default page here too.
    page, per_page = pagination_args()
    start = (page - 1) * per_page
    rows = [
        _serialize(invoice, as_of)
        for invoice in overdue[start:start + per_page]
    ]

    return jsonify({
        "as_of": as_of.isoformat(),
        **pagination_body('invoices', rows, len(overdue), page, per_page),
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
    """Mark what is overdue, then remind every invoice that can be reminded.

    The sweep runs first (`services.ageing_service`), so the button that chases
    customers also keeps the statuses the screens show in step with the dates —
    one request, one answer, no second job to remember to press. It posts nothing:
    `approved`, `sent` and `overdue` are all posted states, and moving between them
    changes no amount.

    Reminders are sent one savepoint per invoice, so a customer record with
    something wrong with it costs that invoice and not the rest of the run.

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

    mark_overdue(as_of)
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


