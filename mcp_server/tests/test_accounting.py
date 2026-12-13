from decimal import Decimal

from backend.extensions import db
from backend.models import Account, Tax
from mcp_server.tools.accounting import get_chart_of_accounts, get_taxes, search_accounts
from mcp_server.utils.account_search import rank_accounts
from mcp_server.utils.db import get_db_session


def test_get_taxes():
    tax = Tax(name="VAT", rate=Decimal("0.15"))
    db.session.add(tax)
    db.session.commit()
    
    result = get_taxes()
    assert isinstance(result, list)
    assert any(t['name'] == "VAT" for t in result)

def test_get_chart_of_accounts():
    acc1 = Account(name="Cash", code="1000", type="Asset")
    acc2 = Account(name="Sales", code="4000", type="Revenue")
    db.session.add_all([acc1, acc2])
    db.session.commit()
    
    result = get_chart_of_accounts()
    assert len(result) == 2
    
    result = get_chart_of_accounts(type_filter="Asset")
    assert len(result) == 1
    assert result[0]['name'] == "Cash"

def test_search_accounts():
    acc1 = Account(name="Bank Account", code="1010", type="Asset")
    acc2 = Account(name="Petty Cash", code="1020", type="Asset")
    db.session.add_all([acc1, acc2])
    db.session.commit()
    
    result = search_accounts("Bank")
    assert len(result) >= 1
    assert result[0]['name'] == "Bank Account"
    
    result = search_accounts("1020")
    assert len(result) >= 1
    assert result[0]['name'] == "Petty Cash"


def test_search_accounts_prefers_exact_code_over_substring():
    """An exact code hit must outrank an account that merely contains it."""
    db.session.add_all([
        Account(name="Savings", code="10000", type="Asset"),
        Account(name="Chequing", code="1000", type="Asset"),
    ])
    db.session.commit()

    result = search_accounts("1000")

    assert [acc['code'] for acc in result] == ["1000", "10000"]


def test_search_accounts_matches_type_and_subtype():
    db.session.add_all([
        Account(name="Visa", code="2100", type="Liability", subtype="Credit Card"),
        Account(name="Rent", code="5000", type="Expense"),
    ])
    db.session.commit()

    by_type = search_accounts("liability")
    assert [acc['code'] for acc in by_type] == ["2100"]

    by_subtype = search_accounts("credit")
    assert [acc['code'] for acc in by_subtype] == ["2100"]


def test_search_accounts_treats_wildcards_literally():
    """A query of '%' must not behave like "match everything"."""
    db.session.add(Account(name="Cash", code="1000", type="Asset"))
    db.session.commit()

    assert search_accounts("%") == []
    assert search_accounts("_") == []


def test_search_accounts_ignores_blank_query():
    db.session.add(Account(name="Cash", code="1000", type="Asset"))
    db.session.commit()

    assert search_accounts("") == []
    assert search_accounts("   ") == []


def test_rank_accounts_respects_limit():
    db.session.add_all([
        Account(name=f"Bank {index}", code=f"10{index:02d}", type="Asset") for index in range(5)
    ])
    db.session.commit()

    with get_db_session() as session:
        assert len(rank_accounts(session, "bank", limit=2)) == 2
