from flask import Blueprint, jsonify, request
from marshmallow import ValidationError

from ..extensions import db
from ..models.accounting_period import AccountingPeriod
from ..services.period_service import close_period, delete_period, reopen_period, validate_period
from ..utils.identity import current_actor
from .schemas import accounting_period_list_schema, accounting_period_schema

accounting_periods_bp = Blueprint('accounting_periods', __name__)

@accounting_periods_bp.route('/accounting_periods', methods=['GET'])
def get_accounting_periods():
    """Every period, newest first, as a bare array.

    Deliberately not paginated (Q-01): the periods are the locks on date ranges,
    a business opens one a month, and the SPA reads the whole array to decide
    which dates are closed. The route takes no query parameters, so nothing here
    can be asked for more of than it already returns.
    """
    periods = AccountingPeriod.query.order_by(AccountingPeriod.start_date.desc()).all()
    return accounting_period_list_schema.jsonify(periods), 200

@accounting_periods_bp.route('/accounting_periods', methods=['POST'])
def create_accounting_period():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_period = accounting_period_schema.load(json_data)
        # A period is a lock on a range of dates, so the range has to be possible
        # and must not already be covered by another period (F-24).
        validate_period(new_period)
        db.session.add(new_period)
        db.session.commit()
        return accounting_period_schema.jsonify(new_period), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@accounting_periods_bp.route('/accounting_periods/<int:id>/close', methods=['POST'])
def close_accounting_period(id):
    """Lock a period, recording who closed it and when (F-24)."""
    period = db.get_or_404(AccountingPeriod, id)
    try:
        close_period(period, current_actor())
        db.session.commit()
        return accounting_period_schema.jsonify(period), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@accounting_periods_bp.route('/accounting_periods/<int:id>/reopen', methods=['POST'])
def reopen_accounting_period(id):
    """Unlock a period that was closed by mistake, recording who did it (F-24)."""
    period = db.get_or_404(AccountingPeriod, id)
    try:
        reopen_period(period, current_actor())
        db.session.commit()
        return accounting_period_schema.jsonify(period), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@accounting_periods_bp.route('/accounting_periods/<int:id>', methods=['DELETE'])
def delete_accounting_period(id):
    """Delete a period that has never been closed (F-24)."""
    period = db.get_or_404(AccountingPeriod, id)
    try:
        delete_period(period)
        db.session.commit()
        return jsonify({"message": "Accounting period deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
