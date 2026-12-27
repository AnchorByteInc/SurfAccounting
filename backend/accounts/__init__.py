from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.account import CREDIT_CARD_SUBTYPE, Account
from ..utils.csv_import import IMPORT_FAILED_MESSAGE, CsvUploadRefused, import_uploaded_csv
from ..utils.guards import ensure_account_is_unused
from ..utils.query import paginated
from .schemas import account_schema, accounts_schema

accounts_bp = Blueprint('accounts', __name__)

@accounts_bp.route('/accounts', methods=['POST'])
def create_account():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_account = account_schema.load(json_data)
        db.session.add(new_account)
        db.session.commit()
        return account_schema.jsonify(new_account), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Account code already exists"}), 400

@accounts_bp.route('/accounts', methods=['GET'])
def get_accounts():
    # Filtering
    name_filter = request.args.get('name')
    code_filter = request.args.get('code')
    type_filter = request.args.get('type')
    subtype_filter = request.args.get('subtype')
    is_active_param = request.args.get('is_active')
    parent_id = request.args.get('parent_id', type=int)

    query = Account.query
    if name_filter:
        query = query.filter(Account.name.ilike(f'%{name_filter}%'))
    if code_filter:
        query = query.filter(Account.code.ilike(f'%{code_filter}%'))
    if type_filter:
        if type_filter.lower() == 'revenue':
            query = query.filter(Account.type.ilike('Revenue') | Account.type.ilike('Income'))
        elif type_filter.lower() == 'expense':
            query = query.filter(Account.type.ilike('Expense') | Account.type.ilike('Expenses') | Account.type.ilike('Cost of Goods Sold'))
        elif type_filter.lower() == 'payment':
            query = query.filter(
                (Account.type.ilike('Asset') & (
                    Account.subtype.ilike('Bank') | 
                    Account.subtype.ilike('Cash%') | 
                    Account.subtype.ilike('Savings') | 
                    Account.subtype.ilike('Chequing') |
                    Account.subtype.ilike('Undeposited Funds')
                )) |
                (Account.type.ilike('Liability') & Account.subtype.ilike(CREDIT_CARD_SUBTYPE))
            )
        else:
            query = query.filter(Account.type.ilike(type_filter))
    if subtype_filter:
        query = query.filter(Account.subtype.ilike(f'%{subtype_filter}%'))
    if is_active_param is not None:
        if is_active_param.lower() in ['true', '1', 'yes']:
            query = query.filter(Account.is_active.is_(True))
        elif is_active_param.lower() in ['false', '0', 'no']:
            query = query.filter(Account.is_active.is_(False))
    if parent_id is not None:
        query = query.filter(Account.parent_id == parent_id)

    return paginated(query, accounts_schema, 'accounts')

@accounts_bp.route('/accounts/<int:id>', methods=['GET'])
def get_account(id):
    account = db.get_or_404(Account, id)
    return account_schema.jsonify(account), 200

@accounts_bp.route('/accounts/<int:id>', methods=['PUT'])
def update_account(id):
    account = db.get_or_404(Account, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        updated_account = account_schema.load(json_data, instance=account, partial=True)
        db.session.commit()
        return account_schema.jsonify(updated_account), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Account code already exists"}), 400

@accounts_bp.route('/accounts/<int:id>', methods=['DELETE'])
def delete_account(id):
    account = db.get_or_404(Account, id)
    if account.is_system:
        return jsonify({"message": "Cannot delete system account"}), 400
    try:
        # An account the ledger still posts to cannot be erased: the journal lines
        # that name it are the history of those postings (F-09).
        ensure_account_is_unused(account)
        db.session.delete(account)
        db.session.commit()
        return jsonify({"message": "Account deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@accounts_bp.route('/accounts/status', methods=['GET'])
def status():
    return jsonify({"status": "accounts blueprint active"}), 200

@accounts_bp.route('/accounts/bulk-import', methods=['POST'])
def bulk_import_accounts():
    """Import a chart of accounts from a CSV (F-17).

    Every row goes through `account_schema`, the same validator the API uses, so
    a row cannot introduce a type the reports do not know about — the importer
    used to build `Account(...)` by hand and accept any string, which silently
    dropped the account out of every report filter. The upload handling, the
    savepoint per row and the log for an unexpected failure are
    `utils.csv_import`; what an account's columns mean is `_account_from_row`.
    """
    try:
        count, errors = import_uploaded_csv(_account_from_row, 'account CSV import')
    except CsvUploadRefused as refusal:
        return jsonify({"message": str(refusal)}), refusal.status
    except Exception:
        return jsonify({"message": IMPORT_FAILED_MESSAGE}), 500

    return jsonify({
        "message": f"Successfully imported {count} accounts",
        "count": count,
        "failed": len(errors),
        "errors": errors
    }), 201


#: The account types a spreadsheet's own wording maps onto the model's.
ACCOUNT_TYPE_MAPPING = {
    'Bank': 'Asset',
    'Accounts Receivable': 'Asset',
    'Current Assets': 'Asset',
    'Property, Plant & Equipment': 'Asset',
    'Accounts Payable': 'Liability',
    'Credit Card': 'Liability',
    'Other Current Liabilities': 'Liability',
    'Long-term Liabilities': 'Liability',
    'Equity': 'Equity',
    'Income': 'Revenue',
    'Cost of Goods Sold': 'Expense',
    'Expenses': 'Expense'
}


def _account_from_row(row):
    """The account one CSV row describes, or a refusal saying why not."""
    name = (row.get('name') or '').strip()
    code = (row.get('code') or '').strip()
    account_type = (row.get('type') or '').strip()

    if not name or not code or not account_type:
        raise ValueError("missing required fields (name, code, type)")

    # Normalize account type
    subtype = (row.get('subtype') or '').strip() or None
    if account_type in ACCOUNT_TYPE_MAPPING:
        subtype = subtype or account_type
        account_type = ACCOUNT_TYPE_MAPPING[account_type]

    payload = {
        'name': name,
        'code': code,
        'type': account_type,
        'subtype': subtype,
        'is_active': (row.get('is_active') or 'true').strip().lower() == 'true',
    }

    parent_code = (row.get('parent_code') or '').strip()
    if parent_code:
        parent = Account.query.filter_by(code=parent_code).first()
        if parent is None:
            raise ValueError(f"parent code {parent_code} not found")
        payload['parent_id'] = parent.id

    return account_schema.load(payload)
