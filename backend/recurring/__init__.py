"""Recurring document templates: the invoices and bills a business raises on a schedule (M-14).

The routes are deliberately thin: everything that decides *whether* a document is
generated and what it contains goes through `services.recurring_service`, so a
caller cannot produce a document the service would not have produced. What is here
is the HTTP shape of the resource — the filters the list takes, the pagination
every list in this API uses, and the mapping of a refusal to a 400 carrying a
sentence a person can act on.

Two things a reader of this file should not have to look up:

* a template generates a **draft**, so nothing here posts anything to the ledger;
* `/run` is explicit, because there is no scheduler in this application (M-21) —
  the SPA calls it, and `scripts/run_recurring.py` exists for cron.
"""

from datetime import date

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.recurring import RecurringDocument
from ..services.recurring_service import (
    pause_template,
    resume_template,
    run_due,
    run_one,
    validate_template,
    validate_template_update,
)
from ..utils.errors import describe_integrity_error
from ..utils.query import parse_flag, parse_status_filter
from ..utils.validation import parse_date
from .schemas import recurring_document_schema, recurring_documents_schema

recurring_bp = Blueprint('recurring', __name__)

#: The page a list takes when the caller does not say, and the most it may ask
#: for: an unbounded `per_page` is a way to make one request read the whole table.
DEFAULT_PER_PAGE = 10
MAX_PER_PAGE = 200


@recurring_bp.route('/recurring', methods=['GET'])
def get_recurring_documents():
    """List templates, optionally only those a run would act on right now.

    `?due=true` is the question the "generate what is due" screen asks: the same
    condition `run_due` applies — active, next date on or before today, and not
    past its end — expressed as a filter rather than as a second implementation.
    """
    kind = request.args.get('kind')
    statuses = parse_status_filter(request.args.get('status'))
    customer_id = request.args.get('customer_id', type=int)
    vendor_id = request.args.get('vendor_id', type=int)
    due_only = parse_flag(request.args.get('due'))

    query = RecurringDocument.query
    if kind:
        query = query.filter(RecurringDocument.kind == kind)
    if statuses:
        query = query.filter(RecurringDocument.status.in_(statuses))
    if customer_id:
        query = query.filter(RecurringDocument.customer_id == customer_id)
    if vendor_id:
        query = query.filter(RecurringDocument.vendor_id == vendor_id)
    if due_only:
        today = date.today()
        query = query.filter(
            RecurringDocument.status == 'active',
            RecurringDocument.next_date <= today,
            or_(
                RecurringDocument.end_date.is_(None),
                RecurringDocument.next_date <= RecurringDocument.end_date,
            ),
        )

    # Soonest first: the template that is most overdue is the one somebody is
    # looking for. The name and the id only break ties, so pages are stable.
    query = query.order_by(
        RecurringDocument.next_date, RecurringDocument.name, RecurringDocument.id
    )

    page, per_page = _page_window()
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return jsonify({
        "recurring_documents": recurring_documents_schema.dump(pagination.items),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page,
    }), 200


@recurring_bp.route('/recurring', methods=['POST'])
def create_recurring_document():
    """Create a template, with the lines the next document will be built from."""
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        template = recurring_document_schema.load(json_data)
        # A template that could never generate anything is refused now, while
        # somebody is looking at the form, rather than at 6am on the first run.
        validate_template(template)
        db.session.add(template)
        db.session.commit()
        return recurring_document_schema.jsonify(template), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Integrity error",
            "details": describe_integrity_error(e),
        }), 400


@recurring_bp.route('/recurring/run', methods=['POST'])
def run_due_recurring_documents():
    """Generate every document that is due, one per period owed.

    `?as_of=YYYY-MM-DD` moves the clock a run works from (a deployment catching up
    on a period it was down for), and `?dry_run=1` reports what would be generated
    and writes nothing — including no document numbers, because the counter moves
    inside the transaction that is rolled back.
    """
    try:
        as_of, dry_run = _run_options()
    except ValueError as err:
        return jsonify({"message": str(err)}), 400

    try:
        result = run_due(as_of, dry_run)
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return jsonify(result), 200


@recurring_bp.route('/recurring/<int:id>', methods=['GET'])
def get_recurring_document(id):
    template = db.get_or_404(RecurringDocument, id)
    return recurring_document_schema.jsonify(template), 200


@recurring_bp.route('/recurring/<int:id>', methods=['PUT'])
def update_recurring_document(id):
    """Change a template that is still running: its lines are the next document."""
    template = db.get_or_404(RecurringDocument, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        validate_template_update(template, json_data)
        updated = recurring_document_schema.load(json_data, instance=template, partial=True)
        validate_template(updated)
        db.session.commit()
        return recurring_document_schema.jsonify(updated), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Integrity error",
            "details": describe_integrity_error(e),
        }), 400


@recurring_bp.route('/recurring/<int:id>', methods=['DELETE'])
def delete_recurring_document(id):
    """Delete a template. The documents it already generated stay where they are.

    Those are ordinary invoices and bills by now, reviewed and posted like any
    other; deleting the template only stops the series. The audit trail keeps the
    record of what the template was.
    """
    template = db.get_or_404(RecurringDocument, id)
    db.session.delete(template)
    db.session.commit()
    return jsonify({"message": "Recurring document deleted"}), 200


@recurring_bp.route('/recurring/<int:id>/pause', methods=['POST'])
def pause_recurring_document(id):
    """Suspend a template without ending it: resuming picks the series up."""
    template = db.get_or_404(RecurringDocument, id)
    try:
        pause_template(template)
        db.session.commit()
        return recurring_document_schema.jsonify(template), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400


@recurring_bp.route('/recurring/<int:id>/resume', methods=['POST'])
def resume_recurring_document(id):
    """Let a paused template generate again, unless its end date has passed."""
    template = db.get_or_404(RecurringDocument, id)
    try:
        resume_template(template)
        db.session.commit()
        return recurring_document_schema.jsonify(template), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400


@recurring_bp.route('/recurring/<int:id>/run', methods=['POST'])
def run_recurring_document(id):
    """Generate the next document from one template, if it is due.

    Answers `{"generated": {...}|null, "skipped": "<reason>"|null}`. A template
    that is paused, finished or not due yet is a 400 whose message names the
    reason (and, when it is simply early, the date it becomes due), because a
    person pressed a button and is owed an answer.
    """
    template = db.get_or_404(RecurringDocument, id)
    try:
        as_of, dry_run = _run_options()
    except ValueError as err:
        return jsonify({"message": str(err)}), 400

    summary, reason = run_one(template, as_of, dry_run)
    if reason is not None:
        db.session.rollback()
        return jsonify({
            "message": reason,
            "generated": None,
            "skipped": reason,
        }), 400

    if dry_run:
        db.session.rollback()
    else:
        db.session.commit()
    return jsonify({
        "as_of": as_of.isoformat(),
        "dry_run": dry_run,
        "generated": summary,
        "skipped": None,
    }), 200


def _page_window():
    """The `(page, per_page)` a list request asked for, clamped to something sane."""
    page = max(request.args.get('page', 1, type=int), 1)
    per_page = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    return page, min(max(per_page, 1), MAX_PER_PAGE)


def _run_options():
    """`as_of` and `dry_run` from the query string or the body, whichever came.

    A cron script passes them as query parameters and the SPA sends them in the
    body, so both are read rather than one being the "wrong" way to ask.
    """
    payload = request.get_json(silent=True) or {}
    as_of = parse_date(
        request.args.get('as_of') or payload.get('as_of'), "as_of"
    ) or date.today()
    dry_run = parse_flag(request.args.get('dry_run')) or parse_flag(payload.get('dry_run'))
    return as_of, dry_run
