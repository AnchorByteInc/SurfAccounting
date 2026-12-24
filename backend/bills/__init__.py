from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.bill import Bill, BillLine
from ..services.bill_service import (
    delete_bill as delete_bill_service,
)
from ..services.bill_service import (
    post_bill,
    validate_bill_update,
    void_bill,
)
from ..services.credit_service import CreditLimitExceeded
from ..services.document_pdf_service import bill_pdf, pdf_response
from ..utils.errors import credit_limit_refusal, describe_integrity_error
from ..utils.query import document_number_order, parse_flag, parse_status_filter
from ..utils.validation import parse_date, validate_document_is_editable
from .schemas import bill_line_schema, bill_lines_schema, bill_schema, bills_schema

bills_bp = Blueprint('bills', __name__)

@bills_bp.route('/bills', methods=['POST'])
def create_bill():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_bill = bill_schema.load(json_data)
        db.session.add(new_bill)
        db.session.commit()
        return bill_schema.jsonify(new_bill), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Bill number already exists or integrity error", "details": describe_integrity_error(e)}), 400

@bills_bp.route('/bills', methods=['GET'])
def get_bills():
    # Filtering
    vendor_id = request.args.get('vendor_id', type=int)
    status_filter = request.args.get('status')
    bill_number = request.args.get('bill_number')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = Bill.query
    if vendor_id:
        query = query.filter(Bill.vendor_id == vendor_id)
    statuses = parse_status_filter(status_filter)
    if statuses:
        query = query.filter(Bill.status.in_(statuses))
    if bill_number:
        query = query.filter(Bill.bill_number.ilike(f'%{bill_number}%'))
    if start_date:
        query = query.filter(Bill.issue_date >= start_date)
    if end_date:
        query = query.filter(Bill.issue_date <= end_date)

    # Always list by document number: without an explicit order the database is
    # free to return rows in any order, so the list reshuffled on every update.
    query = query.order_by(*document_number_order(Bill.bill_number))

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    
    if per_page <= 0:
        bills = query.all()
        return jsonify({
            "bills": bills_schema.dump(bills),
            "total": len(bills),
            "pages": 1,
            "current_page": 1,
            "per_page": len(bills)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    bills = pagination.items
    
    return jsonify({
        "bills": bills_schema.dump(bills),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@bills_bp.route('/bills/<int:id>', methods=['GET'])
def get_bill(id):
    bill = db.get_or_404(Bill, id)
    return bill_schema.jsonify(bill), 200

@bills_bp.route('/bills/<int:id>', methods=['PUT'])
def update_bill(id):
    bill = db.get_or_404(Bill, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        # The status belongs to the lifecycle endpoints, and a posted bill is
        # frozen because its lines are already in the ledger (F-02, F-08).
        validate_bill_update(bill, json_data)
        # load(instance=bill) will update the existing object
        updated_bill = bill_schema.load(json_data, instance=bill, partial=True)
        db.session.commit()
        return bill_schema.jsonify(updated_bill), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Bill number already exists"}), 400

@bills_bp.route('/bills/<int:id>', methods=['DELETE'])
def delete_bill(id):
    """Delete a draft bill. A posted one has to be voided instead (F-04)."""
    bill = db.get_or_404(Bill, id)
    try:
        delete_bill_service(bill)
        db.session.commit()
        return jsonify({"message": "Bill deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@bills_bp.route('/bills/<int:id>/void', methods=['POST'])
def void_bill_endpoint(id):
    """Void a bill, keeping it and reversing its ledger entry (F-04, F-05).

    An optional `{"date": "YYYY-MM-DD"}` in the body records when the void was
    decided; it defaults to today and must fall in an open accounting period.
    """
    payload = request.get_json(silent=True) or {}
    try:
        bill = void_bill(id, parse_date(payload.get('date'), "Void date"))
        db.session.commit()
        return bill_schema.jsonify(bill), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@bills_bp.route('/bills/<int:id>/post', methods=['POST'])
def post_bill_endpoint(id):
    try:
        # See the invoice equivalent: the flag asks, the role decides (M-16).
        bill = post_bill(
            id,
            override_credit_limit=parse_flag(request.args.get('override_credit_limit')),
        )
        db.session.commit()
        return bill_schema.jsonify(bill), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except CreditLimitExceeded as e:
        db.session.rollback()
        return credit_limit_refusal(e)
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@bills_bp.route('/bills/<int:id>/pdf', methods=['GET'])
def bill_pdf_endpoint(id):
    """The bill as a PDF, the printed form of what the vendor billed (M-07)."""
    bill = db.get_or_404(Bill, id)
    return pdf_response(bill_pdf(bill), f"{bill.bill_number}.pdf")

@bills_bp.route('/bills/status', methods=['GET'])
def status():
    return jsonify({"status": "bills blueprint active"}), 200

# --- BillLine Routes ---

@bills_bp.route('/bill_lines', methods=['POST'])
def create_bill_line():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        # A line of a posted bill would change what that bill already reported,
        # so lines are only added while it is a draft (F-08).
        validate_document_is_editable(
            db.session.get(Bill, json_data.get('bill_id')), "Bill"
        )
        new_line = bill_line_schema.load(json_data)
        db.session.add(new_line)
        db.session.commit()
        return bill_line_schema.jsonify(new_line), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@bills_bp.route('/bill_lines', methods=['GET'])
def get_bill_lines():
    # Filtering
    bill_id = request.args.get('bill_id', type=int)
    account_id = request.args.get('account_id', type=int)
    description = request.args.get('description')
    
    query = BillLine.query
    if bill_id:
        query = query.filter(BillLine.bill_id == bill_id)
    if account_id:
        query = query.filter(BillLine.account_id == account_id)
    if description:
        query = query.filter(BillLine.description.ilike(f'%{description}%'))
        
    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    
    if per_page <= 0:
        lines = query.all()
        return jsonify({
            "bill_lines": bill_lines_schema.dump(lines),
            "total": len(lines),
            "pages": 1,
            "current_page": 1,
            "per_page": len(lines)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    lines = pagination.items
    
    return jsonify({
        "bill_lines": bill_lines_schema.dump(lines),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@bills_bp.route('/bill_lines/<int:id>', methods=['GET'])
def get_bill_line(id):
    line = db.get_or_404(BillLine, id)
    return bill_line_schema.jsonify(line), 200

@bills_bp.route('/bill_lines/<int:id>', methods=['PUT'])
def update_bill_line(id):
    line = db.get_or_404(BillLine, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        validate_document_is_editable(line.bill, "Bill")
        updated_line = bill_line_schema.load(json_data, instance=line, partial=True)
        db.session.commit()
        return bill_line_schema.jsonify(updated_line), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Integrity error"}), 400

@bills_bp.route('/bill_lines/<int:id>', methods=['DELETE'])
def delete_bill_line(id):
    line = db.get_or_404(BillLine, id)
    try:
        validate_document_is_editable(line.bill, "Bill")
        db.session.delete(line)
        db.session.commit()
        return jsonify({"message": "Bill line deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
