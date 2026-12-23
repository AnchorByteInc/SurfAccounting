"""Period-end foreign exchange revaluation.

Kept apart from `reports` because it writes: a revaluation is a journal entry, and
mixing a posting into the blueprint whose routes are all `GET` would make it too
easy to assume it is a report (F-25).
"""

from datetime import date

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..services.fx_service import open_foreign_balances, revalue_foreign_balances
from ..utils.validation import parse_date

fx_bp = Blueprint('fx', __name__)


@fx_bp.route('/fx/open-balances', methods=['GET'])
def get_open_balances():
    """The foreign balances still open, per currency, before anything is posted."""
    try:
        as_of_date = parse_date(request.args.get('as_of_date'), "as_of_date") or date.today()
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    return jsonify({
        "as_of_date": as_of_date.isoformat(),
        "balances": open_foreign_balances(as_of_date),
    }), 200


@fx_bp.route('/fx/revaluation', methods=['POST'])
def post_revaluation():
    """Restate open foreign balances at the closing rate and post the difference.

    Body: `{"as_of_date": "YYYY-MM-DD", "rates": {"EUR": "1.10"}}`. The date
    defaults to today and must fall in an open accounting period.
    """
    payload = request.get_json(silent=True) or {}
    try:
        as_of_date = parse_date(payload.get('as_of_date'), "as_of_date") or date.today()
        result = revalue_foreign_balances(as_of_date, payload.get('rates') or {})
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        return jsonify({"message": str(error)}), 400

    return jsonify(result), 201
