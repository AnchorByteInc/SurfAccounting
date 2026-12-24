from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.vendor import Vendor
from ..utils.csv_import import IMPORT_FAILED_MESSAGE, CsvUploadRefused, import_uploaded_csv
from ..utils.query import paginated
from .schemas import vendor_schema, vendors_schema

vendors_bp = Blueprint('vendors', __name__)

@vendors_bp.route('/vendors', methods=['POST'])
def create_vendor():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_vendor = vendor_schema.load(json_data)
        db.session.add(new_vendor)
        db.session.commit()
        return vendor_schema.jsonify(new_vendor), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Email already exists"}), 400

@vendors_bp.route('/vendors', methods=['GET'])
def get_vendors():
    # Filtering
    name_filter = request.args.get('name')
    email_filter = request.args.get('email')
    
    query = Vendor.query
    if name_filter:
        query = query.filter(Vendor.name.ilike(f'%{name_filter}%'))
    if email_filter:
        query = query.filter(Vendor.email.ilike(f'%{email_filter}%'))

    return paginated(query, vendors_schema, 'vendors')

@vendors_bp.route('/vendors/<int:id>', methods=['GET'])
def get_vendor(id):
    vendor = db.get_or_404(Vendor, id)
    return vendor_schema.jsonify(vendor), 200

@vendors_bp.route('/vendors/<int:id>', methods=['PUT'])
def update_vendor(id):
    vendor = db.get_or_404(Vendor, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        updated_vendor = vendor_schema.load(json_data, instance=vendor, partial=True)
        db.session.commit()
        return vendor_schema.jsonify(updated_vendor), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Email already exists"}), 400

@vendors_bp.route('/vendors/<int:id>', methods=['DELETE'])
def delete_vendor(id):
    vendor = db.get_or_404(Vendor, id)
    db.session.delete(vendor)
    db.session.commit()
    return jsonify({"message": "Vendor deleted"}), 200

@vendors_bp.route('/vendors/status', methods=['GET'])
def status():
    return jsonify({"status": "vendors blueprint active"}), 200

@vendors_bp.route('/vendors/bulk-import', methods=['POST'])
def bulk_import_vendors():
    """Import vendors from a CSV, one row at a time (Q-02).

    The shape of the loop — the upload checks, the savepoint per row, the log for
    anything unexpected — is `utils.csv_import`; what a vendor's columns mean is
    `_vendor_from_row`.
    """
    try:
        count, errors = import_uploaded_csv(_vendor_from_row, 'vendor CSV import')
    except CsvUploadRefused as refusal:
        return jsonify({"message": str(refusal)}), refusal.status
    except Exception:
        return jsonify({"message": IMPORT_FAILED_MESSAGE}), 500

    return jsonify({
        "message": f"Successfully imported {count} vendors",
        "count": count,
        "errors": errors
    }), 201


def _vendor_from_row(row):
    """The vendor one CSV row describes, or a `ValueError` saying why not."""
    name = (row.get('name') or '').strip()
    if not name:
        raise ValueError("Missing required field (name)")

    return Vendor(
        name=name,
        primary_contact_name=row.get('primary_contact_name') or None,
        email=row.get('email') or None,
        phone=row.get('phone') or None,
        address=row.get('address') or None
    )
