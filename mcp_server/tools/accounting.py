from backend.accounts.schemas import accounts_schema
from backend.models import Account, Tax
from backend.taxes.schemas import taxes_schema
from mcp_server.instance import mcp
from mcp_server.utils.account_search import rank_accounts
from mcp_server.utils.db import get_db_session

# --- Section 3.2: Financial Configuration Lookups ---

@mcp.tool()
def get_taxes():
    """
    List all available tax rates and authorities.
    """
    try:
        with get_db_session() as session:
            taxes = session.query(Tax).all()
            return taxes_schema.dump(taxes)
    except Exception as e:
        return f"Error: {e!s}"

@mcp.tool()
def get_chart_of_accounts(type_filter: str | None = None):
    """
    List accounts from the chart of accounts, optionally filtered by type.
    Common types: Asset, Liability, Equity, Revenue, Expense.
    """
    try:
        with get_db_session() as session:
            query = session.query(Account)
            if type_filter:
                query = query.filter(Account.type == type_filter)
            accounts = query.order_by(Account.code).all()
            return accounts_schema.dump(accounts)
    except Exception as e:
        return f"Error: {e!s}"

@mcp.tool()
def search_accounts(query: str):
    """
    Find accounts by name, code, type or subtype for transaction coding.
    Exact code and name matches are returned first, followed by prefix and
    substring matches, so "1020" finds the account with that code and "bank"
    finds the bank accounts.
    """
    try:
        with get_db_session() as session:
            return accounts_schema.dump(rank_accounts(session, query))
    except Exception as e:
        return f"Error: {e!s}"
