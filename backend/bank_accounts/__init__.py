from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.bank import BankAccount, BankReconciliation
from ..utils.errors import describe_integrity_error
from ..utils.query import paginated
from .schemas import bank_account_schema, bank_accounts_schema

bank_accounts_bp = Blueprint('bank_accounts', __name__)

@bank_accounts_bp.route('/bank_accounts', methods=['POST'])
def create_bank_account():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_acc = bank_account_schema.load(json_data)
        db.session.add(new_acc)
        db.session.commit()
        return bank_account_schema.jsonify(new_acc), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@bank_accounts_bp.route('/bank_accounts', methods=['GET'])
def get_bank_accounts():
    # Filtering
    name_filter = request.args.get('name')
    account_id = request.args.get('account_id', type=int)
    account_number = request.args.get('account_number')

    query = BankAccount.query
    if name_filter:
        query = query.filter(BankAccount.name.ilike(f'%{name_filter}%'))
    if account_id:
        query = query.filter(BankAccount.account_id == account_id)
    if account_number:
        query = query.filter(BankAccount.account_number.ilike(f'%{account_number}%'))

    return paginated(query, bank_accounts_schema, 'bank_accounts')

@bank_accounts_bp.route('/bank_accounts/<int:id>', methods=['GET'])
def get_bank_account(id):
    item = db.get_or_404(BankAccount, id)
    return bank_account_schema.jsonify(item), 200

@bank_accounts_bp.route('/bank_accounts/<int:id>', methods=['PUT'])
def update_bank_account(id):
    item = db.get_or_404(BankAccount, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        updated = bank_account_schema.load(json_data, instance=item, partial=True)
        db.session.commit()
        return bank_account_schema.jsonify(updated), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@bank_accounts_bp.route('/bank_accounts/<int:id>', methods=['DELETE'])
def delete_bank_account(id):
    item = db.get_or_404(BankAccount, id)

    # A reconciliation is the record of a period agreed with the bank, and it
    # points at the journal lines it cleared. Deleting the account would leave
    # both behind with nothing to explain them, so the drafts have to go first and
    # a completed one keeps the account alive (M-01).
    reconciliations = BankReconciliation.query.filter_by(bank_account_id=item.id).count()
    if reconciliations:
        return jsonify({
            "message": (
                f"Bank account '{item.name}' has {reconciliations} reconciliation(s) and "
                "cannot be deleted. Delete the drafts first: a completed reconciliation "
                "is the record of a period that was agreed with the bank."
            )
        }), 400

    db.session.delete(item)
    db.session.commit()
    return jsonify({"message": "BankAccount deleted"}), 200

@bank_accounts_bp.route('/bank_accounts/status', methods=['GET'])
def status():
    return jsonify({"status": "bank_accounts blueprint active"}), 200
