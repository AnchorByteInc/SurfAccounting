from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.invoice import Invoice, InvoiceLine
from ..services.invoice_service import (
    delete_invoice as delete_invoice_service,
)
from ..services.invoice_service import (
    mark_invoice_paid,
    post_invoice,
    send_invoice,
    validate_invoice_update,
    void_invoice,
)
from ..utils.errors import describe_integrity_error
from ..utils.query import document_number_order, parse_status_filter
from ..utils.validation import parse_date, validate_document_is_editable
from .schemas import invoice_line_schema, invoice_lines_schema, invoice_schema, invoices_schema

invoices_bp = Blueprint('invoices', __name__)

@invoices_bp.route('/invoices', methods=['POST'])
def create_invoice():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_invoice = invoice_schema.load(json_data)
        db.session.add(new_invoice)
        db.session.commit()
        return invoice_schema.jsonify(new_invoice), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Invoice number already exists or integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices', methods=['GET'])
def get_invoices():
    # Filtering
    customer_id = request.args.get('customer_id', type=int)
    status_filter = request.args.get('status')
    invoice_number = request.args.get('invoice_number')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = Invoice.query
    if customer_id:
        query = query.filter(Invoice.customer_id == customer_id)
    statuses = parse_status_filter(status_filter)
    if statuses:
        query = query.filter(Invoice.status.in_(statuses))
    if invoice_number:
        query = query.filter(Invoice.invoice_number.ilike(f'%{invoice_number}%'))
    if start_date:
        query = query.filter(Invoice.issue_date >= start_date)
    if end_date:
        query = query.filter(Invoice.issue_date <= end_date)

    # Always list by document number: without an explicit order the database is
    # free to return rows in any order, so the list reshuffled on every update.
    query = query.order_by(*document_number_order(Invoice.invoice_number))

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    
    if per_page <= 0:
        invoices = query.all()
        return jsonify({
            "invoices": invoices_schema.dump(invoices),
            "total": len(invoices),
            "pages": 1,
            "current_page": 1,
            "per_page": len(invoices)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    invoices = pagination.items
    
    return jsonify({
        "invoices": invoices_schema.dump(invoices),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@invoices_bp.route('/invoices/<int:id>', methods=['GET'])
def get_invoice(id):
    invoice = db.get_or_404(Invoice, id)
    return invoice_schema.jsonify(invoice), 200

@invoices_bp.route('/invoices/<int:id>', methods=['PUT'])
def update_invoice(id):
    invoice = db.get_or_404(Invoice, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        # The status and the number belong to the lifecycle endpoints and to the
        # numbering sequence, and a posted invoice is frozen (F-02, F-08).
        validate_invoice_update(invoice, json_data)
        # load(instance=invoice) will update the existing object
        updated_invoice = invoice_schema.load(json_data, instance=invoice, partial=True)
        db.session.commit()
        return invoice_schema.jsonify(updated_invoice), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Invoice number already exists"}), 400

@invoices_bp.route('/invoices/<int:id>', methods=['DELETE'])
def delete_invoice(id):
    """Delete a draft invoice. A posted one has to be voided instead (F-04)."""
    invoice = db.get_or_404(Invoice, id)
    try:
        delete_invoice_service(invoice)
        db.session.commit()
        return jsonify({"message": "Invoice deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@invoices_bp.route('/invoices/<int:id>/void', methods=['POST'])
def void_invoice_endpoint(id):
    """Void a posted invoice, keeping it and reversing its ledger entry (F-04).

    An optional `{"date": "YYYY-MM-DD"}` in the body records when the void was
    decided; it defaults to today and must fall in an open accounting period.
    """
    payload = request.get_json(silent=True) or {}
    try:
        invoice = void_invoice(id, parse_date(payload.get('date'), "Void date"))
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/<int:id>/post', methods=['POST'])
def post_invoice_endpoint(id):
    try:
        invoice = post_invoice(id)
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as e:
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/<int:id>/send', methods=['POST'])
def send_invoice_endpoint(id):
    """Mark an approved invoice as sent to the customer."""
    try:
        invoice = send_invoice(id)
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/<int:id>/mark-paid', methods=['POST'])
def mark_paid_endpoint(id):
    """Complete a posted invoice that has nothing left to collect."""
    try:
        invoice = mark_invoice_paid(id)
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/status', methods=['GET'])
def status():
    return jsonify({"status": "invoices blueprint active"}), 200

# --- InvoiceLine Routes ---

@invoices_bp.route('/invoice_lines', methods=['POST'])
def create_invoice_line():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        # A line of a posted invoice would change what that invoice already
        # reported, so lines are only added while it is a draft (F-08).
        validate_document_is_editable(
            db.session.get(Invoice, json_data.get('invoice_id')), "Invoice"
        )
        new_line = invoice_line_schema.load(json_data)
        db.session.add(new_line)
        db.session.commit()
        return invoice_line_schema.jsonify(new_line), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoice_lines', methods=['GET'])
def get_invoice_lines():
    # Filtering
    invoice_id = request.args.get('invoice_id', type=int)
    account_id = request.args.get('account_id', type=int)
    description = request.args.get('description')
    
    query = InvoiceLine.query
    if invoice_id:
        query = query.filter(InvoiceLine.invoice_id == invoice_id)
    if account_id:
        query = query.filter(InvoiceLine.account_id == account_id)
    if description:
        query = query.filter(InvoiceLine.description.ilike(f'%{description}%'))
        
    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    
    if per_page <= 0:
        lines = query.all()
        return jsonify({
            "invoice_lines": invoice_lines_schema.dump(lines),
            "total": len(lines),
            "pages": 1,
            "current_page": 1,
            "per_page": len(lines)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    lines = pagination.items
    
    return jsonify({
        "invoice_lines": invoice_lines_schema.dump(lines),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@invoices_bp.route('/invoice_lines/<int:id>', methods=['GET'])
def get_invoice_line(id):
    line = db.get_or_404(InvoiceLine, id)
    return invoice_line_schema.jsonify(line), 200

@invoices_bp.route('/invoice_lines/<int:id>', methods=['PUT'])
def update_invoice_line(id):
    line = db.get_or_404(InvoiceLine, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        validate_document_is_editable(line.invoice, "Invoice")
        updated_line = invoice_line_schema.load(json_data, instance=line, partial=True)
        db.session.commit()
        return invoice_line_schema.jsonify(updated_line), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Integrity error"}), 400

@invoices_bp.route('/invoice_lines/<int:id>', methods=['DELETE'])
def delete_invoice_line(id):
    line = db.get_or_404(InvoiceLine, id)
    try:
        validate_document_is_editable(line.invoice, "Invoice")
        db.session.delete(line)
        db.session.commit()
        return jsonify({"message": "Invoice line deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
