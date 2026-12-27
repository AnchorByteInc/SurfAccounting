"""The financial statements, and the ledger detail behind them.

Every figure comes from `backend.services.report_service`, which is the same
function `GET /api/reports/...` answers with, so an assistant quoting a balance
sheet quotes the one the application prints (Q-03). Without these tools the only
way to answer "how did the quarter go?" was to fetch raw invoices and add them
up, which is both a different number from the ledger's and a number nobody
reviewed.

The tools answer with the report as the service builds it: a dict whose amounts
are strings in the ledger's currency and whose dates are ISO, exactly the payload
the REST API documents. Re-rendering a statement as prose would put every total
through a formatter on its way to the reader, and a misread total is worse than
no total.
"""

from datetime import date

from backend.services import report_service
from mcp_server.instance import mcp
from mcp_server.utils.dates import iso_date

# --- Section 5.1: Financial Statements ---

@mcp.tool()
def get_balance_sheet(as_of_date: str | None = None) -> dict:
    """
    Assets, liabilities and equity as of a date (today when omitted).

    The three sections are trees of accounts with their balances, plus the totals
    and the check that assets equal liabilities plus equity. This is the statement
    to answer "what is the business worth" or "what do we owe" with.
    """
    try:
        return report_service.get_balance_sheet(
            iso_date(as_of_date, 'as_of_date', date.today())
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_income_statement(start_date: str, end_date: str) -> dict:
    """
    Revenue and expenses for a period, with the net income they produce.

    Both dates are ISO (YYYY-MM-DD) and both are required: a statement of profit
    for "recently" is not a statement. Use get_profit_loss for the same figures
    grouped by account subtype rather than by account.
    """
    try:
        return report_service.get_income_statement(
            iso_date(start_date, 'start_date'), iso_date(end_date, 'end_date')
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_profit_loss(start_date: str, end_date: str) -> dict:
    """
    Revenue and expenses for a period, grouped by account subtype.

    The income statement shows every account; this rolls them into the groups the
    chart of accounts already has, which is the shape a profit & loss is read in.
    """
    try:
        return report_service.get_profit_loss(
            iso_date(start_date, 'start_date'), iso_date(end_date, 'end_date')
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_cash_flow(start_date: str, end_date: str) -> dict:
    """
    Where cash came from and went to in a period, split operating, investing and
    financing, and reconciled against the movement in the cash accounts.

    Every line is derived from journal lines, so the statement adds up to the
    change in the bank and cash balances rather than to a second opinion about it.
    """
    try:
        return report_service.get_cash_flow(
            iso_date(start_date, 'start_date'), iso_date(end_date, 'end_date')
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_trial_balance(start_date: str | None = None, end_date: str | None = None) -> dict:
    """
    Every account's opening balance, period debits and credits, and closing
    balance, with the check that total debits equal total credits.

    The period runs from the beginning of the books to today unless dates are
    given. This is the report to prove the ledger balances before anything else is
    trusted.
    """
    try:
        return report_service.get_trial_balance(
            iso_date(start_date, 'start_date'),
            iso_date(end_date, 'end_date', date.today()),
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_general_ledger(account_id: int, start_date: str | None = None, end_date: str | None = None) -> dict:
    """
    The postings behind one account's balance, with a running balance per line.

    Use this to answer "what is in this number": each line names its journal entry,
    the module that posted it and its date. Account ids come from
    get_chart_of_accounts or search_accounts.
    """
    try:
        return report_service.get_general_ledger(
            account_id,
            iso_date(start_date, 'start_date'),
            iso_date(end_date, 'end_date', date.today()),
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_tax_return(start_date: str, end_date: str) -> dict:
    """
    Tax collected on sales and tax paid on purchases for a period, per rate.

    The figures are the ones filed on a return: sales tax and purchase tax
    separately, because a period's liability is the difference and not either
    side alone.
    """
    try:
        return report_service.get_tax_return(
            iso_date(start_date, 'start_date'), iso_date(end_date, 'end_date')
        )
    except ValueError as error:
        return {"error": str(error)}

# --- Section 5.2: Receivables and Payables Detail ---

@mcp.tool()
def get_ar_aging(as_of_date: str | None = None) -> dict:
    """
    What customers owe as of a date, per customer and bucketed by how late it is.

    Only posted and sent invoices with a balance appear — a draft is a document
    nobody was asked to pay. The buckets are the aging the customer statement and
    the dunning letters are driven from.
    """
    try:
        return report_service.get_ar_aging(
            iso_date(as_of_date, 'as_of_date', date.today())
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_ap_aging(as_of_date: str | None = None) -> dict:
    """
    What the business owes vendors as of a date, per vendor and bucketed by age.

    The mirror of get_ar_aging: posted bills with a balance, and how long each has
    been outstanding.
    """
    try:
        return report_service.get_ap_aging(
            iso_date(as_of_date, 'as_of_date', date.today())
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_customer_statement(customer_id: int, start_date: str | None = None, end_date: str | None = None) -> dict:
    """
    What one customer was charged and paid, with a running balance.

    This is the document a customer is sent when they query their account: every
    invoice, every receipt, and the balance after each. The period runs from the
    beginning of the books to today unless dates are given.
    """
    try:
        return report_service.get_customer_statement(
            customer_id,
            iso_date(start_date, 'start_date', date.min),
            iso_date(end_date, 'end_date', date.today()),
        )
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_vendor_statement(vendor_id: int, start_date: str | None = None, end_date: str | None = None) -> dict:
    """
    What one vendor billed and was paid, with a running balance.

    The mirror of get_customer_statement, for the purchase side.
    """
    try:
        return report_service.get_vendor_statement(
            vendor_id,
            iso_date(start_date, 'start_date', date.min),
            iso_date(end_date, 'end_date', date.today()),
        )
    except ValueError as error:
        return {"error": str(error)}

# --- Section 5.3: Health of the Books and the Dashboard ---

@mcp.tool()
def get_integrity_check() -> dict:
    """
    Whether the books agree with themselves: every journal entry balances, no line
    points at a missing entry, and the control accounts match the documents.

    Run this before quoting a figure that matters, and when a balance looks wrong.
    """
    try:
        return report_service.get_integrity_check()
    except ValueError as error:
        return {"error": str(error)}

@mcp.tool()
def get_dashboard() -> dict:
    """
    This month's revenue, expenses, net income, outstanding A/R and A/P, the cash
    balance, and the last six months of revenue and expenses.

    The tiles come from the same statements the reports produce, so the dashboard
    cannot disagree with them.
    """
    try:
        today = date.today()
        return {
            "metrics": report_service.get_period_summary(today),
            "monthly_data": report_service.get_monthly_activity(today),
        }
    except ValueError as error:
        return {"error": str(error)}
