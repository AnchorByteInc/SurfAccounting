from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.customer import Customer
from ..utils.csv_import import IMPORT_FAILED_MESSAGE, CsvUploadRefused, import_uploaded_csv
from ..utils.query import paginated
from .schemas import customer_schema, customers_schema

customers_bp = Blueprint('customers', __name__)

@customers_bp.route('/customers', methods=['POST'])
def create_customer():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_customer = customer_schema.load(json_data)
        db.session.add(new_customer)
        db.session.commit()
        return customer_schema.jsonify(new_customer), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Email already exists"}), 400

@customers_bp.route('/customers', methods=['GET'])
def get_customers():
    # Filtering
    name_filter = request.args.get('name')
    email_filter = request.args.get('email')
    
    query = Customer.query
    if name_filter:
        query = query.filter(Customer.name.ilike(f'%{name_filter}%'))
    if email_filter:
        query = query.filter(Customer.email.ilike(f'%{email_filter}%'))

    return paginated(query, customers_schema, 'customers')

@customers_bp.route('/customers/<int:id>', methods=['GET'])
def get_customer(id):
    customer = db.get_or_404(Customer, id)
    return customer_schema.jsonify(customer), 200

@customers_bp.route('/customers/<int:id>', methods=['PUT'])
def update_customer(id):
    customer = db.get_or_404(Customer, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        updated_customer = customer_schema.load(json_data, instance=customer, partial=True)
        db.session.commit()
        return customer_schema.jsonify(updated_customer), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Email already exists"}), 400

@customers_bp.route('/customers/<int:id>', methods=['DELETE'])
def delete_customer(id):
    customer = db.get_or_404(Customer, id)
    db.session.delete(customer)
    db.session.commit()
    return jsonify({"message": "Customer deleted"}), 200

@customers_bp.route('/customers/status', methods=['GET'])
def status():
    return jsonify({"status": "customers blueprint active"}), 200

@customers_bp.route('/customers/bulk-import', methods=['POST'])
def bulk_import_customers():
    """Import customers from a CSV, one row at a time (Q-02).

    The shape of the loop — the upload checks, the savepoint per row, the log for
    anything unexpected — is `utils.csv_import`; what a customer's columns mean
    is `_customer_from_row`.
    """
    try:
        count, errors = import_uploaded_csv(_customer_from_row, 'customer CSV import')
    except CsvUploadRefused as refusal:
        return jsonify({"message": str(refusal)}), refusal.status
    except Exception:
        return jsonify({"message": IMPORT_FAILED_MESSAGE}), 500

    return jsonify({
        "message": f"Successfully imported {count} customers",
        "count": count,
        "errors": errors
    }), 201


def _customer_from_row(row):
    """The customer one CSV row describes, or a `ValueError` saying why not."""
    name = (row.get('name') or '').strip()
    if not name:
        raise ValueError("Missing required field (name)")

    return Customer(
        name=name,
        primary_contact_name=row.get('primary_contact_name') or None,
        email=row.get('email') or None,
        phone=row.get('phone') or None,
        website=row.get('website') or None,
        billing_address=(row.get('billing_address') or row.get('address')) or None,
        shipping_address=row.get('shipping_address') or None
    )
