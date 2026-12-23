"""The dashboard, which is a view of the reports rather than a second opinion.

Every tile used to be computed here from document totals: "revenue" summed
`Invoice.total` — drafts included, sales tax included — and "net income" was that
figure minus the same sum over bills, which is not net income under any
definition. "Outstanding A/R" summed `Invoice.balance` directly, so it counted
drafts the aging report had just stopped counting, and "cash balance" matched a
different set of accounts than the cash flow statement.

The tiles now come from `report_service`, so the dashboard cannot disagree with
the statements it summarises (F-14). The chart's months come from
`utils.calendar`, which is what stops it repeating December and skipping
February.
"""

from datetime import date

from flask import Blueprint, jsonify

from ..services import report_service

dashboard_bp = Blueprint('dashboard', __name__)

@dashboard_bp.route('/dashboard', methods=['GET'])
def get_dashboard_data():
    """This month's figures and the last six months' revenue and expenses."""
    today = date.today()

    return jsonify({
        "metrics": report_service.get_period_summary(today),
        "monthly_data": report_service.get_monthly_activity(today),
    }), 200

@dashboard_bp.route('/dashboard/status', methods=['GET'])
def status():
    return jsonify({"status": "dashboard blueprint active"}), 200
