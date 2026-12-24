"""Credit notes: correcting a posted invoice without erasing it (M-03).

The routes are deliberately thin: every status change goes through
`services.credit_note_service`, which validates it and keeps the ledger in step, so
a caller cannot reach a state this module would not have allowed. What is here is
the HTTP shape of the resource — the filters a list takes, the pagination every
list in this API uses, and the mapping of a refusal to a 400 with a sentence a
person can act on.
"""

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.credit_note import CreditNote, CreditNoteLine
from ..services.credit_note_service import (
    apply_credit_note,
    post_credit_note,
    validate_credit_note_update,
    void_credit_note,
)
from ..services.credit_note_service import (
    delete_credit_note as delete_credit_note_service,
)
from ..services.document_pdf_service import credit_note_pdf, pdf_response
from ..utils.errors import describe_integrity_error
from ..utils.query import document_number_order, parse_status_filter
from ..utils.validation import parse_date, validate_document_is_editable
from .schemas import (
    credit_note_line_schema,
    credit_note_lines_schema,
    credit_note_schema,
    credit_notes_schema,
)

credit_notes_bp = Blueprint('credit_notes', __name__)


@credit_notes_bp.route('/credit_notes', methods=['POST'])
def create_credit_note():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_note = credit_note_schema.load(json_data)
        db.session.add(new_note)
        db.session.commit()
        return credit_note_schema.jsonify(new_note), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Credit note number already exists or integrity error",
            "details": describe_integrity_error(e),
        }), 400


@credit_notes_bp.route('/credit_notes', methods=['GET'])
def get_credit_notes():
    # Filtering
    customer_id = request.args.get('customer_id', type=int)
    invoice_id = request.args.get('invoice_id', type=int)
    credit_note_number = request.args.get('credit_note_number')
    status_filter = request.args.get('status')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')

    query = CreditNote.query
    if customer_id:
        query = query.filter(CreditNote.customer_id == customer_id)
    if invoice_id:
        query = query.filter(CreditNote.invoice_id == invoice_id)
    statuses = parse_status_filter(status_filter)
    if statuses:
        query = query.filter(CreditNote.status.in_(statuses))
    if credit_note_number:
        query = query.filter(CreditNote.credit_note_number.ilike(f'%{credit_note_number}%'))
    if start_date:
        query = query.filter(CreditNote.issue_date >= start_date)
    if end_date:
        query = query.filter(CreditNote.issue_date <= end_date)

    # Always list by document number: without an explicit order the database is
    # free to return rows in any order, so the list reshuffled on every update.
    query = query.order_by(*document_number_order(CreditNote.credit_note_number))

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        notes = query.all()
        return jsonify({
            "credit_notes": credit_notes_schema.dump(notes),
            "total": len(notes),
            "pages": 1,
            "current_page": 1,
            "per_page": len(notes)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    notes = pagination.items

    return jsonify({
        "credit_notes": credit_notes_schema.dump(notes),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200


@credit_notes_bp.route('/credit_notes/<int:id>/pdf', methods=['GET'])
def credit_note_pdf_endpoint(id):
    """The credit note as a PDF, the printed form of what was credited (M-07)."""
    note = db.get_or_404(CreditNote, id)
    return pdf_response(credit_note_pdf(note), f"{note.credit_note_number}.pdf")


@credit_notes_bp.route('/credit_notes/status', methods=['GET'])
def status():
    return jsonify({"status": "credit_notes blueprint active"}), 200


@credit_notes_bp.route('/credit_notes/<int:id>', methods=['GET'])
def get_credit_note(id):
    note = db.get_or_404(CreditNote, id)
    return credit_note_schema.jsonify(note), 200


@credit_notes_bp.route('/credit_notes/<int:id>', methods=['PUT'])
def update_credit_note(id):
    note = db.get_or_404(CreditNote, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        # The status and the number belong to the lifecycle endpoints and to the
        # numbering sequence, and a posted note is frozen (F-02, F-08).
        validate_credit_note_update(note, json_data)
        updated_note = credit_note_schema.load(json_data, instance=note, partial=True)
        db.session.commit()
        return credit_note_schema.jsonify(updated_note), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Credit note number already exists"}), 400


@credit_notes_bp.route('/credit_notes/<int:id>', methods=['DELETE'])
def delete_credit_note(id):
    """Delete a draft credit note. A posted one has to be voided instead."""
    note = db.get_or_404(CreditNote, id)
    try:
        delete_credit_note_service(note)
        db.session.commit()
        return jsonify({"message": "Credit note deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400


@credit_notes_bp.route('/credit_notes/<int:id>/post', methods=['POST'])
def post_credit_note_endpoint(id):
    """Post a draft credit note: debit the revenue and the tax, credit A/R."""
    try:
        note = post_credit_note(id)
        db.session.commit()
        return credit_note_schema.jsonify(note), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


@credit_notes_bp.route('/credit_notes/<int:id>/apply', methods=['POST'])
def apply_credit_note_endpoint(id):
    """Apply an open credit note to an invoice of the same customer."""
    payload = request.get_json(silent=True) or {}
    try:
        invoice_id = int(payload.get('invoice_id'))
    except (TypeError, ValueError):
        return jsonify({"message": "invoice_id is required and must be an invoice id"}), 400

    try:
        note = apply_credit_note(id, invoice_id)
        db.session.commit()
        return credit_note_schema.jsonify(note), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


@credit_notes_bp.route('/credit_notes/<int:id>/void', methods=['POST'])
def void_credit_note_endpoint(id):
    """Void a credit note, keeping it and reversing its ledger entry.

    An optional `{"date": "YYYY-MM-DD"}` in the body records when the void was
    decided; it defaults to today and must fall in an open accounting period.
    """
    payload = request.get_json(silent=True) or {}
    try:
        note = void_credit_note(id, parse_date(payload.get('date'), "Void date"))
        db.session.commit()
        return credit_note_schema.jsonify(note), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


# --- CreditNoteLine Routes ---

@credit_notes_bp.route('/credit_note_lines', methods=['POST'])
def create_credit_note_line():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        # A line of a posted note would change what that note already reported, so
        # lines are only added while it is a draft (F-08).
        validate_document_is_editable(
            db.session.get(CreditNote, json_data.get('credit_note_id')), "Credit note"
        )
        new_line = credit_note_line_schema.load(json_data)
        db.session.add(new_line)
        db.session.commit()
        return credit_note_line_schema.jsonify(new_line), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400


@credit_notes_bp.route('/credit_note_lines', methods=['GET'])
def get_credit_note_lines():
    # Filtering
    credit_note_id = request.args.get('credit_note_id', type=int)
    account_id = request.args.get('account_id', type=int)
    description = request.args.get('description')

    query = CreditNoteLine.query
    if credit_note_id:
        query = query.filter(CreditNoteLine.credit_note_id == credit_note_id)
    if account_id:
        query = query.filter(CreditNoteLine.account_id == account_id)
    if description:
        query = query.filter(CreditNoteLine.description.ilike(f'%{description}%'))

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        lines = query.all()
        return jsonify({
            "credit_note_lines": credit_note_lines_schema.dump(lines),
            "total": len(lines),
            "pages": 1,
            "current_page": 1,
            "per_page": len(lines)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    lines = pagination.items

    return jsonify({
        "credit_note_lines": credit_note_lines_schema.dump(lines),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200


@credit_notes_bp.route('/credit_note_lines/<int:id>', methods=['GET'])
def get_credit_note_line(id):
    line = db.get_or_404(CreditNoteLine, id)
    return credit_note_line_schema.jsonify(line), 200


@credit_notes_bp.route('/credit_note_lines/<int:id>', methods=['PUT'])
def update_credit_note_line(id):
    line = db.get_or_404(CreditNoteLine, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        validate_document_is_editable(line.credit_note, "Credit note")
        updated_line = credit_note_line_schema.load(json_data, instance=line, partial=True)
        db.session.commit()
        return credit_note_line_schema.jsonify(updated_line), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Integrity error"}), 400


@credit_notes_bp.route('/credit_note_lines/<int:id>', methods=['DELETE'])
def delete_credit_note_line(id):
    line = db.get_or_404(CreditNoteLine, id)
    try:
        validate_document_is_editable(line.credit_note, "Credit note")
        db.session.delete(line)
        db.session.commit()
        return jsonify({"message": "Credit note line deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
