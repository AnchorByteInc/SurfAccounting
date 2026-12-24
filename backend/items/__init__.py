from flask import Blueprint, jsonify, request
from marshmallow import ValidationError

from ..extensions import db
from ..models.account import Account
from ..models.item import Item
from ..utils.csv_import import IMPORT_FAILED_MESSAGE, CsvUploadRefused, import_uploaded_csv
from ..utils.guards import ensure_item_is_unused
from ..utils.money import to_decimal
from ..utils.query import paginated
from .schemas import item_schema, items_schema

items_bp = Blueprint('items', __name__)

@items_bp.route('/items', methods=['POST'])
def create_item():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_item = item_schema.load(json_data)
        db.session.add(new_item)
        db.session.commit()
        return item_schema.jsonify(new_item), 201
    except ValidationError as err:
        return jsonify(err.messages), 400

@items_bp.route('/items', methods=['GET'])
def get_all_items():
    name_filter = request.args.get('name')
    sellable_filter = request.args.get('sellable')
    purchaseable_filter = request.args.get('purchaseable')
    
    query = Item.query
    if name_filter:
        query = query.filter(Item.name.ilike(f'%{name_filter}%'))
    if sellable_filter:
        query = query.filter(Item.sellable == (sellable_filter.lower() == 'true'))
    if purchaseable_filter:
        query = query.filter(Item.purchaseable == (purchaseable_filter.lower() == 'true'))

    return paginated(query, items_schema, 'items')

@items_bp.route('/items/<int:id>', methods=['GET'])
def get_item(id):
    item = db.get_or_404(Item, id)
    return item_schema.jsonify(item), 200

@items_bp.route('/items/<int:id>', methods=['PUT'])
def update_item(id):
    item = db.get_or_404(Item, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        updated_item = item_schema.load(json_data, instance=item, partial=True)
        db.session.commit()
        return item_schema.jsonify(updated_item), 200
    except ValidationError as err:
        return jsonify(err.messages), 400

@items_bp.route('/items/<int:id>', methods=['DELETE'])
def delete_item(id):
    item = db.get_or_404(Item, id)
    try:
        # An item a posted document bills cannot be erased: its lines are part of
        # the record (F-09).
        ensure_item_is_unused(item)
        db.session.delete(item)
        db.session.commit()
        return jsonify({"message": "Item deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@items_bp.route('/items/bulk-import', methods=['POST'])
def bulk_import_items():
    """Import products & services from a CSV, one row at a time (Q-02).

    The shape of the loop — the upload checks, the savepoint per row, the log for
    anything unexpected — is `utils.csv_import`; what an item's columns mean is
    `_item_from_row`.
    """
    try:
        count, errors = import_uploaded_csv(_item_from_row, 'product CSV import')
    except CsvUploadRefused as refusal:
        return jsonify({"message": str(refusal)}), refusal.status
    except Exception:
        return jsonify({"message": IMPORT_FAILED_MESSAGE}), 500

    return jsonify({
        "message": f"Successfully imported {count} products & services",
        "count": count,
        "errors": errors
    }), 201


def _item_from_row(row):
    """The item one CSV row describes, or a `ValueError` saying why not.

    The price is parsed here rather than by `float()`, which used to answer a
    mistyped amount with "could not convert string to float" — a message about
    the parser, not about the row. An amount that is not a number is a sentence
    about the row instead, and it is stored as a `Decimal` like every other
    amount in the ledger.
    """
    name = (row.get('name') or '').strip()
    if not name:
        raise ValueError("Missing required field (name)")

    try:
        price = to_decimal(row.get('price') or 0)
    except (ArithmeticError, ValueError) as error:
        raise ValueError("price must be a number, e.g. 12.50") from error

    return Item(
        name=name,
        description=row.get('description') or None,
        price=price,
        sellable=_flag(row.get('sellable'), default=True),
        income_account_id=_account_id(row.get('income_account_code')),
        purchaseable=_flag(row.get('purchaseable'), default=False),
        expense_account_id=_account_id(row.get('expense_account_code'))
    )


def _flag(raw_value, default):
    """A `true`/`false` column, with `default` when the cell is empty."""
    if raw_value is None or not raw_value.strip():
        return default
    return raw_value.strip().lower() == 'true'


def _account_id(code):
    """The id of the account with `code`, or `None` when the cell is empty."""
    code = (code or '').strip()
    if not code:
        return None
    account = Account.query.filter_by(code=code).first()
    return account.id if account else None
