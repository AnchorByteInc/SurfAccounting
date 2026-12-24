from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.payment import Payment, VendorPayment
from ..services import payment_service
from ..utils.errors import describe_integrity_error
from .schemas import (
    payment_schema,
    payments_schema,
    vendor_payment_schema,
    vendor_payments_schema,
)

payments_bp = Blueprint('payments', __name__)


def _validation_error(error):
    """A refusal from the payment service, in the shape the API uses for one."""
    return jsonify({"message": str(error)}), 400


def _integrity_error(error):
    return jsonify({"message": "Integrity error", "details": describe_integrity_error(error)}), 400


def _required_id(payload, field, label):
    """The integer id a lifecycle route needs, or the `ValueError` it answers 400 to.

    A body that leaves the field out, or sends something that is not an id, is a
    refusal the caller can act on rather than a lookup that fails further down.
    """
    value = payload.get(field)
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise ValueError(f"{field} is required and must be {label}")
    try:
        return int(value)
    except ValueError:
        raise ValueError(f"{field} is required and must be {label}") from None


# ---- Customer Payments ----

@payments_bp.route('/payments', methods=['POST'])
def create_payment():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        # The schema validates the payload; the service owns the write, so a
        # rejected payment leaves no row and no journal entry behind.
        data = payment_schema.load(json_data)
    except ValidationError as err:
        return jsonify(err.messages), 400

    try:
        created = payment_service.apply_payment(
            amount=data.amount,
            date_paid=data.date,
            customer_id=data.customer_id,
            invoice_id=data.invoice_id,
            method=data.method or 'Cash',
            account_id=data.account_id,
            settlement_amount=data.settlement_amount,
        )
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return payment_schema.jsonify(created), 201

@payments_bp.route('/payments', methods=['GET'])
def get_payments():
    # Filtering
    customer_id = request.args.get('customer_id', type=int)
    invoice_id = request.args.get('invoice_id', type=int)
    method = request.args.get('method')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    unapplied = request.args.get('unapplied')

    query = Payment.query
    if customer_id:
        query = query.filter(Payment.customer_id == customer_id)
    if invoice_id:
        query = query.filter(Payment.invoice_id == invoice_id)
    if unapplied and unapplied.lower() == 'true':
        # The deposits and prepayments: money received that settles no document
        # yet. Any other value of the parameter leaves the filter off, so an
        # unrecognised one widens the list rather than emptying it.
        query = query.filter(Payment.invoice_id.is_(None))
    if method:
        query = query.filter(Payment.method.ilike(f'%{method}%'))
    if start_date:
        query = query.filter(Payment.date >= start_date)
    if end_date:
        query = query.filter(Payment.date <= end_date)

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        items = query.all()
        return jsonify({
            "payments": payments_schema.dump(items),
            "total": len(items),
            "pages": 1,
            "current_page": 1,
            "per_page": len(items)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    items = pagination.items

    return jsonify({
        "payments": payments_schema.dump(items),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@payments_bp.route('/payments/<int:id>', methods=['GET'])
def get_payment(id):
    payment = db.get_or_404(Payment, id)
    return payment_schema.jsonify(payment), 200

@payments_bp.route('/payments/<int:id>', methods=['PUT'])
def update_payment(id):
    payment = db.get_or_404(Payment, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        # Validate the payload as supplied; the service refuses the fields that
        # would restate a posted ledger entry and keeps the entry in step with
        # the ones that only describe the payment.
        payment_schema.load(json_data, partial=True)
        updated = payment_service.update_payment(payment, json_data)
        db.session.commit()
        return payment_schema.jsonify(updated), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

@payments_bp.route('/payments/<int:id>', methods=['DELETE'])
def delete_payment(id):
    payment = db.get_or_404(Payment, id)

    try:
        payment_service.delete_payment(payment)
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify({"message": "Payment deleted"}), 200

@payments_bp.route('/payments/<int:id>/apply', methods=['POST'])
def apply_payment(id):
    """Apply an unapplied receipt to the invoice it settles (M-05).

    A payment recorded without an `invoice_id` is a deposit: the money is in the
    account and A/R is credited, but no document has been settled. Naming the
    invoice here settles it, without restating the entry the receipt posted.
    """
    payment = db.get_or_404(Payment, id)
    payload = request.get_json(silent=True) or {}

    try:
        applied = payment_service.apply_unapplied_payment(
            payment, _required_id(payload, 'invoice_id', 'an invoice id')
        )
        db.session.commit()
        return payment_schema.jsonify(applied), 200
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

# ---- Vendor Payments ----

@payments_bp.route('/vendor_payments', methods=['POST'])
def create_vendor_payment():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        data = vendor_payment_schema.load(json_data)
    except ValidationError as err:
        return jsonify(err.messages), 400

    try:
        created = payment_service.apply_vendor_payment(
            amount=data.amount,
            date_paid=data.date,
            vendor_id=data.vendor_id,
            bill_id=data.bill_id,
            method=data.method or 'Cash',
            account_id=data.account_id,
            settlement_amount=data.settlement_amount,
            reference=data.reference,
        )
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return vendor_payment_schema.jsonify(created), 201

@payments_bp.route('/vendor_payments', methods=['GET'])
def get_vendor_payments():
    # Filtering
    vendor_id = request.args.get('vendor_id', type=int)
    bill_id = request.args.get('bill_id', type=int)
    method = request.args.get('method')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    unapplied = request.args.get('unapplied')

    query = VendorPayment.query
    if vendor_id:
        query = query.filter(VendorPayment.vendor_id == vendor_id)
    if bill_id:
        query = query.filter(VendorPayment.bill_id == bill_id)
    if unapplied and unapplied.lower() == 'true':
        # The prepayments: money paid out that settles no document yet.
        query = query.filter(VendorPayment.bill_id.is_(None))
    if method:
        query = query.filter(VendorPayment.method.ilike(f'%{method}%'))
    if start_date:
        query = query.filter(VendorPayment.date >= start_date)
    if end_date:
        query = query.filter(VendorPayment.date <= end_date)

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        items = query.all()
        return jsonify({
            "vendor_payments": vendor_payments_schema.dump(items),
            "total": len(items),
            "pages": 1,
            "current_page": 1,
            "per_page": len(items)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    items = pagination.items

    return jsonify({
        "vendor_payments": vendor_payments_schema.dump(items),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@payments_bp.route('/vendor_payments/<int:id>', methods=['GET'])
def get_vendor_payment(id):
    payment = db.get_or_404(VendorPayment, id)
    return vendor_payment_schema.jsonify(payment), 200

@payments_bp.route('/vendor_payments/<int:id>', methods=['PUT'])
def update_vendor_payment(id):
    payment = db.get_or_404(VendorPayment, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        vendor_payment_schema.load(json_data, partial=True)
        updated = payment_service.update_vendor_payment(payment, json_data)
        db.session.commit()
        return vendor_payment_schema.jsonify(updated), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

@payments_bp.route('/vendor_payments/<int:id>', methods=['DELETE'])
def delete_vendor_payment(id):
    payment = db.get_or_404(VendorPayment, id)

    try:
        payment_service.delete_vendor_payment(payment)
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify({"message": "Vendor payment deleted"}), 200

@payments_bp.route('/vendor_payments/<int:id>/apply', methods=['POST'])
def apply_vendor_payment(id):
    """Apply an unapplied vendor payment to the bill it settles (M-05).

    The mirror of `/payments/<id>/apply`: a payment recorded without a `bill_id`
    is a prepayment to a vendor, and naming the bill here settles it.
    """
    payment = db.get_or_404(VendorPayment, id)
    payload = request.get_json(silent=True) or {}

    try:
        applied = payment_service.apply_unapplied_vendor_payment(
            payment, _required_id(payload, 'bill_id', 'a bill id')
        )
        db.session.commit()
        return vendor_payment_schema.jsonify(applied), 200
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

@payments_bp.route('/payments/status', methods=['GET'])
def status():
    return jsonify({"status": "payments blueprint active"}), 200
