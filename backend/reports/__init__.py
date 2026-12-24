"""The reporting API.

Each statement lives in `services.report_service`; this module only parses the
dates and turns a `ValueError` into a `400`. The endpoints added for F-18 are the
ones that make the ledger inspectable — a trial balance, the activity behind an
account's balance, a tax return and the two statements — plus the year-end close,
which is the one write here because closing a year *is* a posting.

Every report here also answers `?format=csv` (M-22): the same figures, with the
same dates and filters, as a file a spreadsheet opens. The columns are declared
next to the report they belong to rather than derived from the payload, because a
report's rows are not one resource — a profit & loss is two lists that a CSV has
to distinguish with a `section` column, and an aging report's buckets are its
columns rather than a row each.
"""

from datetime import date

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..services import report_service
from ..services.year_end_service import close_fiscal_year
from ..utils.export import csv_response, enforce_row_cap, export_requested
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


def _answered(report, filename, columns, rows):
    """The report as JSON, or `rows` as a CSV attachment named `filename` (M-22).

    Both answers come from the same `report`, computed from the same query
    parameters, so a downloaded statement and the one on screen cannot disagree.
    """
    if not export_requested():
        return jsonify(report), 200

    try:
        enforce_row_cap(len(rows))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    return csv_response(filename, columns, rows)


def _sectioned(sections):
    """Rows from `[(label, rows), ...]`, each labelled with the section it came from.

    A CSV has no headings in the middle of it, so a report that is printed in
    sections carries the section as a column instead: the file sorts, filters and
    pivots, and a row is never ambiguous about which total it belongs under.
    """
    return [
        {**row, 'section': label}
        for label, section_rows in sections
        for row in section_rows
    ]


# --- Columns, per report -----------------------------------------------------
#
# (header, accessor) pairs. The accessor is a key into the row dict the report
# already produced, so the file carries exactly the figures the JSON does — the
# money as the strings `money_json` wrote, never as floats.

ACCOUNT_COLUMNS = (
    ('section', 'section'),
    ('account_code', 'account_code'),
    ('account_name', 'account_name'),
    ('account_type', 'account_type'),
    ('balance', 'balance'),
    ('level', 'level'),
    ('is_active', 'is_active'),
)

CASH_FLOW_COLUMNS = (
    ('section', 'section'),
    ('code', 'code'),
    ('name', 'name'),
    ('change', 'change'),
)

TRIAL_BALANCE_COLUMNS = (
    ('account_code', 'account_code'),
    ('account_name', 'account_name'),
    ('account_type', 'account_type'),
    ('opening_balance', 'opening_balance'),
    ('debit', 'debit'),
    ('credit', 'credit'),
    ('balance', 'balance'),
    ('is_active', 'is_active'),
)

GENERAL_LEDGER_COLUMNS = (
    ('date', 'date'),
    ('reference', 'reference'),
    ('memo', 'memo'),
    ('description', 'description'),
    ('source_module', 'source_module'),
    ('debit', 'debit'),
    ('credit', 'credit'),
    ('balance', 'balance'),
)

TAX_RETURN_COLUMNS = (
    ('name', 'name'),
    ('rate', 'rate'),
    ('effective_date', 'effective_date'),
    ('collected', 'collected'),
    ('paid', 'paid'),
    ('net_due', 'net_due'),
)

STATEMENT_COLUMNS = (
    ('counterparty', 'counterparty'),
    ('date', 'date'),
    ('description', 'description'),
    ('reference', 'reference'),
    ('debit', 'debit'),
    ('credit', 'credit'),
    ('balance', 'balance'),
)

INTEGRITY_COLUMNS = (
    ('check', 'check'),
    ('status', 'status'),
    ('detail', 'detail'),
)


def _aging_columns(name_header):
    """An aging report's columns: the party, then one per bucket, then the total.

    The buckets are the report's columns rather than a row each, because that is
    what makes the file usable — one line per counterparty, summed across.
    """
    return (
        (name_header, name_header),
        ('current', 'current'),
        ('1-30', '1-30'),
        ('31-60', '31-60'),
        ('61-90', '61-90'),
        ('90+', '90+'),
        ('total', 'total'),
    )


def _statement_rows(report):
    """A statement's lines, each naming the party the statement is about."""
    name = report['counterparty']['name']
    return [{**line, 'counterparty': name} for line in report['lines']]


def _integrity_rows(report):
    """One row per check, with the figures it compared in the detail column."""
    trial = report['trial_balance']
    sheet = report['balance_sheet']
    receivable = report['ar_subsidiary']
    payable = report['ap_subsidiary']
    entries = report['journal_entries']
    orphans = report['orphaned_entries']

    return [
        {
            'check': 'Trial balance',
            'status': trial['status'],
            'detail': f"debits less credits {trial['sum']}",
        },
        {
            'check': 'Balance sheet',
            'status': sheet['status'],
            'detail': (
                f"assets {sheet['assets']}, liabilities {sheet['liabilities']}, "
                f"equity {sheet['equity']}, difference {sheet['difference']}"
            ),
        },
        {
            'check': 'A/R subsidiary ledger',
            'status': receivable['status'],
            'detail': (
                f"customer total {receivable['customer_total']}, "
                f"control account {receivable['gl_balance']}"
            ),
        },
        {
            'check': 'A/P subsidiary ledger',
            'status': payable['status'],
            'detail': (
                f"vendor total {payable['vendor_total']}, "
                f"control account {payable['gl_balance']}"
            ),
        },
        {
            'check': 'Unbalanced journal entries',
            'status': entries['status'],
            'detail': f"{entries['unbalanced_count']} unbalanced",
        },
        {
            'check': 'Orphaned journal entries',
            'status': orphans['status'],
            'detail': f"{orphans['count']} orphaned",
        },
    ]


@reports_bp.route('/reports/income-statement', methods=['GET'])
def income_statement():
    try:
        report = report_service.get_income_statement(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(
        report,
        'income-statement.csv',
        ACCOUNT_COLUMNS,
        _sectioned([('Revenue', report['revenue']), ('Expenses', report['expenses'])]),
    )

@reports_bp.route('/reports/profit-loss', methods=['GET'])
def profit_loss():
    try:
        report = report_service.get_profit_loss(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(
        report,
        'profit-loss.csv',
        ACCOUNT_COLUMNS,
        _sectioned([('Revenue', report['revenue']), ('Expenses', report['expenses'])]),
    )

@reports_bp.route('/reports/balance-sheet', methods=['GET'])
def balance_sheet():
    try:
        report = report_service.get_balance_sheet(_optional_date('as_of_date', date.today()))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(
        report,
        'balance-sheet.csv',
        ACCOUNT_COLUMNS,
        _sectioned([
            ('Assets', report['assets']),
            ('Liabilities', report['liabilities']),
            ('Equity', report['equity']),
        ]),
    )

@reports_bp.route('/reports/cash-flow', methods=['GET'])
def cash_flow():
    try:
        report = report_service.get_cash_flow(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(
        report,
        'cash-flow.csv',
        CASH_FLOW_COLUMNS,
        _sectioned([
            ('Operating', report['operating_breakdown']),
            ('Investing', report['investing_breakdown']),
            ('Financing', report['financing_breakdown']),
        ]),
    )

@reports_bp.route('/reports/ar-aging', methods=['GET'])
def ar_aging():
    try:
        report = report_service.get_ar_aging(_optional_date('as_of_date', date.today()))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(
        report,
        'ar-aging.csv',
        _aging_columns('customer_name'),
        report['by_counterparty'],
    )

@reports_bp.route('/reports/ap-aging', methods=['GET'])
def ap_aging():
    try:
        report = report_service.get_ap_aging(_optional_date('as_of_date', date.today()))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(
        report,
        'ap-aging.csv',
        _aging_columns('vendor_name'),
        report['by_counterparty'],
    )

@reports_bp.route('/reports/trial-balance', methods=['GET'])
def trial_balance():
    """Every account's debits, credits and closing balance for a period (F-18)."""
    try:
        report = report_service.get_trial_balance(
            _optional_date('start_date'), _optional_date('end_date', date.today())
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(report, 'trial-balance.csv', TRIAL_BALANCE_COLUMNS, report['rows'])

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
    return _answered(report, 'general-ledger.csv', GENERAL_LEDGER_COLUMNS, report['lines'])

@reports_bp.route('/reports/tax-return', methods=['GET'])
def tax_return():
    """Tax collected on sales and paid on purchases for a period (F-18)."""
    try:
        report = report_service.get_tax_return(
            _required_date('start_date'), _required_date('end_date')
        )
    except ValueError as error:
        return jsonify({"message": str(error)}), 400
    return _answered(report, 'tax-return.csv', TAX_RETURN_COLUMNS, report['rows'])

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
    return _answered(
        report, 'customer-statement.csv', STATEMENT_COLUMNS, _statement_rows(report)
    )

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
    return _answered(
        report, 'vendor-statement.csv', STATEMENT_COLUMNS, _statement_rows(report)
    )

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
    return _answered(
        report, 'integrity-check.csv', INTEGRITY_COLUMNS, _integrity_rows(report)
    )
