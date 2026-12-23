"""The reporting API.

Each statement lives in `services.report_service`; this module only parses the
dates and turns a `ValueError` into a `400`. The endpoints added for F-18 are the
ones that make the ledger inspectable — a trial balance, the activity behind an
account's balance, a tax return and the two statements — plus the year-end close,
which is the one write here because closing a year *is* a posting.
"""

from datetime import date

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..services import report_service
from ..services.year_end_service import close_fiscal_year
from ..utils.identity import current_actor

reports_bp = Blueprint('reports', __name__)


def _required_date(name):
    """A required ISO date query parameter."""
    raw = request.args.get(name)
    if not raw:
        raise ValueError(f"{name} is required")
    try:
        return date.fromisoformat(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an ISO date (YYYY-MM-DD).") from error


def _optional_date(name, default=None):
    raw = request.args.get(name)
    if not raw:
        return default
    try:
        return date.fromisoformat(raw)
    except ValueError as error:
        raise ValueError(f"{name} must be an ISO date (YYYY-MM-DD).") from error


def _required_int(name):
    raw = request.args.get(name, type=int)
    if raw is None:
        raise ValueError(f"{name} is required")
    return raw


@reports_bp.route('/reports/income-statement', methods=['GET'])
def income_statement():
    try:
        report = report_service.get_income_statement(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/profit-loss', methods=['GET'])
def profit_loss():
    try:
        report = report_service.get_profit_loss(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/balance-sheet', methods=['GET'])
def balance_sheet():
    try:
        report = report_service.get_balance_sheet(_optional_date('as_of_date', date.today()))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/cash-flow', methods=['GET'])
def cash_flow():
    try:
        report = report_service.get_cash_flow(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/ar-aging', methods=['GET'])
def ar_aging():
    try:
        report = report_service.get_ar_aging(_optional_date('as_of_date', date.today()))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/ap-aging', methods=['GET'])
def ap_aging():
    try:
        report = report_service.get_ap_aging(_optional_date('as_of_date', date.today()))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/trial-balance', methods=['GET'])
def trial_balance():
    """Every account's debits, credits and closing balance for a period (F-18)."""
    try:
        report = report_service.get_trial_balance(
            _optional_date('start_date'), _optional_date('end_date', date.today())
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/general-ledger', methods=['GET'])
def general_ledger():
    """The postings behind one account's balance (F-18)."""
    try:
        report = report_service.get_general_ledger(
            _required_int('account_id'),
            _optional_date('start_date'),
            _optional_date('end_date', date.today()),
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/tax-return', methods=['GET'])
def tax_return():
    """Tax collected on sales and paid on purchases for a period (F-18)."""
    try:
        report = report_service.get_tax_return(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/customer-statement', methods=['GET'])
def customer_statement():
    """What one customer was charged and paid, with a running balance (F-18)."""
    try:
        report = report_service.get_customer_statement(
            _required_int('customer_id'),
            _optional_date('start_date', date.min),
            _optional_date('end_date', date.today()),
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/vendor-statement', methods=['GET'])
def vendor_statement():
    """What one vendor billed and was paid, with a running balance (F-18)."""
    try:
        report = report_service.get_vendor_statement(
            _required_int('vendor_id'),
            _optional_date('start_date', date.min),
            _optional_date('end_date', date.today()),
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return jsonify(report), 200

@reports_bp.route('/reports/year-end-close', methods=['POST'])
def year_end_close():
    """Roll a fiscal year's result into retained earnings (F-18, M-13).

    The only write on this blueprint: closing a year is a journal entry, and the
    entry it posts is what the response describes.
    """
    payload = request.get_json(silent=True) or {}
    year = payload.get('year')
    if not isinstance(year, int):
        return jsonify({"message": "year is required and must be a whole number"}), 400

    try:
        entry = close_fiscal_year(year, current_actor())
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        return jsonify({"message": str(error)}), 400

    return jsonify({
        "message": f"Fiscal year {year} closed into retained earnings.",
        "entry_id": entry.id,
        "date": entry.date.isoformat(),
        "reference": entry.reference,
        "lines": [
            {
                "account_id": line.account_id,
                "debit": str(line.debit),
                "credit": str(line.credit),
                "description": line.description,
            }
            for line in entry.lines
        ],
    }), 201

@reports_bp.route('/reports/integrity-check', methods=['GET'])
def integrity_check():
    """12.3.1 Create balance verification dashboard (integrity checks)"""
    report = report_service.get_integrity_check()
    return jsonify(report), 200
