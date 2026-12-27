"""Credit cards as statement accounts (M-24).

A card is the second institution that sends a statement every month, and the
application already let a card be paid from (`?type=payment` includes it) long
before it could be reconciled. These tests pin down the three things that had to
become true first — the account a bank account may point at, the sign a card
statement is printed in, and what "sufficient" means for an account that *owes*
money — and the one thing that had to stay exactly as it was: a bank account is
reconciled the way it always was.

The sign is the whole point of the feature. A bank statement and the ledger run
the same way; a card statement is printed the other way round, because a purchase
raises what is owed and is a *credit* to the liability in the ledger. Every
assertion about a card's amounts is therefore also an assertion that a bank's are
still untouched.
"""

import io
from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.bank import BankAccount, BankReconciliation
from backend.models.bill import Bill, BillLine
from backend.models.journal import JournalEntry, JournalEntryLine
from backend.models.payment import VendorPayment
from backend.models.vendor import Vendor
from backend.services.bill_service import post_bill
from backend.utils.ledger import get_account_balance
from tests.auth_helpers import admin_headers

#: The period every reconciliation here covers.
PERIOD_START = date(2026, 3, 1)
PERIOD_END = date(2026, 3, 31)

#: A card statement as the issuer prints it: a purchase is positive because it
#: raises what is owed, and paying the card is negative.
CARD_STATEMENT = """Date,Description,Amount
2026-03-05,Office supplies,250.00
2026-03-12,Payment received,-100.00
"""

#: The same two rows in the layout that splits the direction into two columns. The
#: issuer's "debit" is the purchase, so `credit - debit` is the ledger's sign and
#: the parser has to turn it round for a card.
CARD_DEBIT_CREDIT_STATEMENT = """Date,Details,Debit,Credit
2026-03-05,Office supplies,250.00,
2026-03-12,Payment received,,100.00
"""


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)

    with app.app_context():
        db.create_all()
        db.session.add_all([
            Account(name="Cash", code="1000", type="Asset", subtype="Bank"),
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Credit Card", code="2300", type="Liability",
                    subtype="Credit Card"),
            # A liability that is not a card: a statement does not arrive for it.
            Account(name="Long-term Loan", code="2500", type="Liability",
                    subtype="Long-term Liabilities"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Office", code="5300", type="Expense",
                    subtype="Operating Expense"),
            Vendor(name="Acme"),
        ])
        db.session.commit()

        yield app

        db.session.rollback()
        db.drop_all()
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers(client):
    return admin_headers(client)


# --- Helpers ----------------------------------------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _card(credit_limit=None, code="2300", name="Visa"):
    """A bank account over the credit-card liability, as the form creates one."""
    card = BankAccount(
        name=name,
        account_number="**** 4242",
        account_id=_account(code).id,
        credit_limit=None if credit_limit is None else Decimal(credit_limit),
    )
    db.session.add(card)
    db.session.commit()
    return card


def _charge(entry_date, amount, memo="", reference=None, counter_code="5300"):
    """A purchase on the card: an expense is debited and the liability credited.

    The card's line is `entry.lines[0]`, so a test can name the line it expects a
    statement row to be matched with.
    """
    amount = Decimal(str(amount))
    entry = JournalEntry(
        date=entry_date,
        memo=memo,
        reference=reference,
        transaction_type="Expense",
        lines=[
            JournalEntryLine(account_id=_account("2300").id, debit=Decimal("0.00"),
                             credit=amount, description=memo),
            JournalEntryLine(account_id=_account(counter_code).id, debit=amount,
                             credit=Decimal("0.00"), description=memo),
        ],
    )
    db.session.add(entry)
    db.session.commit()
    return entry


def _pay_the_card(entry_date, amount, memo="", reference=None):
    """Paying the card off from the bank: the liability is debited."""
    amount = Decimal(str(amount))
    entry = JournalEntry(
        date=entry_date,
        memo=memo,
        reference=reference,
        transaction_type="Credit Card Payment",
        lines=[
            JournalEntryLine(account_id=_account("2300").id, debit=amount,
                             credit=Decimal("0.00"), description=memo),
            JournalEntryLine(account_id=_account("1000").id, debit=Decimal("0.00"),
                             credit=amount, description=memo),
        ],
    )
    db.session.add(entry)
    db.session.commit()
    return entry


def _march_card():
    """A card owed 40 before the period, charged 250 in it and paid 100 of it."""
    card = _card(credit_limit="1000.00")
    _charge(date(2026, 2, 20), "40.00", memo="Opening balance")
    purchase = _charge(date(2026, 3, 5), "250.00", memo="Office supplies")
    payment = _pay_the_card(date(2026, 3, 12), "100.00", memo="Payment received")
    return card, purchase.lines[0].id, payment.lines[0].id


def _open(client, headers, bank_account_id, ending_balance="190.00",
          start=PERIOD_START, end=PERIOD_END):
    return client.post('/api/reconciliations', json={
        "bank_account_id": bank_account_id,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "ending_balance": ending_balance,
    }, headers=headers)


def _import(client, headers, reconciliation_id, text):
    return client.post(
        f'/api/reconciliations/{reconciliation_id}/statement',
        data={'file': (io.BytesIO(text.encode('utf-8')), 'statement.csv')},
        content_type='multipart/form-data',
        headers=headers,
    )


def _complete(client, headers, reconciliation_id, **payload):
    return client.post(
        f'/api/reconciliations/{reconciliation_id}/complete',
        json=payload,
        headers=headers,
    )


def _bill(number="BILL-CC-1", unit_cost="200.00"):
    """A posted bill for the vendor, which a card payment can settle."""
    bill = Bill(
        vendor_id=Vendor.query.filter_by(name="Acme").one().id,
        bill_number=number,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
    )
    db.session.add(bill)
    db.session.add(BillLine(
        bill=bill,
        description="Office",
        quantity=Decimal("1.00"),
        unit_cost=Decimal(unit_cost),
        account_id=_account("5300").id,
    ))
    db.session.commit()
    post_bill(bill.id)
    db.session.commit()
    return bill


def _pay_vendor(client, headers, bill_id, amount="200.00"):
    return client.post('/api/vendor_payments', json={
        "date": date.today().isoformat(),
        "amount": amount,
        "vendor_id": Vendor.query.filter_by(name="Acme").one().id,
        "bill_id": bill_id,
        "account_id": _account("2300").id,
        "method": "Credit Card",
    }, headers=headers)


# --- The account a bank account may point at --------------------------------

def test_a_credit_card_can_be_a_bank_account(client, auth_headers, app):
    """The card is the liability a statement arrives for, so it is reconciled too."""
    with app.app_context():
        card_id = _account("2300").id

    response = client.post('/api/bank_accounts', json={
        "name": "Visa",
        "account_number": "**** 4242",
        "account_id": card_id,
        "credit_limit": "5000.00",
    }, headers=auth_headers)

    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert body["kind"] == "credit_card"
    assert Decimal(body["credit_limit"]) == Decimal("5000.00")
    assert body["account_code"] == "2300"

    listed = client.get('/api/bank_accounts', headers=auth_headers).get_json()
    assert [row["kind"] for row in listed["bank_accounts"]] == ["credit_card"]


def test_a_bank_account_still_reports_itself_as_a_bank(client, auth_headers, app):
    with app.app_context():
        cash_id = _account("1000").id

    body = client.post('/api/bank_accounts', json={
        "name": "Checking",
        "account_id": cash_id,
    }, headers=auth_headers).get_json()

    assert body["kind"] == "bank"
    assert body["credit_limit"] is None


def test_a_liability_that_is_not_a_card_is_still_refused(client, auth_headers, app):
    """The rule narrowed from "an asset" to "an asset or a card", not to "anything"."""
    with app.app_context():
        loan_id = _account("2500").id

    response = client.post('/api/bank_accounts', json={
        "name": "Loan",
        "account_id": loan_id,
    }, headers=auth_headers)

    assert response.status_code == 400
    assert "not an asset or a credit card" in str(response.get_json())


def test_a_revenue_account_is_still_refused(client, auth_headers, app):
    with app.app_context():
        sales_id = _account("4000").id

    response = client.post('/api/bank_accounts', json={
        "name": "Sales",
        "account_id": sales_id,
    }, headers=auth_headers)

    assert response.status_code == 400
    assert "not an asset or a credit card" in str(response.get_json())


def test_a_credit_limit_on_a_bank_account_is_refused(client, auth_headers, app):
    """A limit nothing reads is worse than no limit: it is refused, not stored."""
    with app.app_context():
        cash_id = _account("1000").id

    response = client.post('/api/bank_accounts', json={
        "name": "Checking",
        "account_id": cash_id,
        "credit_limit": "500.00",
    }, headers=auth_headers)

    assert response.status_code == 400
    assert "not a credit card" in str(response.get_json())


def test_repointing_a_card_at_a_bank_account_has_to_drop_the_limit(
    client, auth_headers, app
):
    """The limit belongs to the card, so it cannot survive the account it was for."""
    with app.app_context():
        card_id, cash_id = _card(credit_limit="1000.00").id, _account("1000").id

    refused = client.put(f'/api/bank_accounts/{card_id}', json={
        "account_id": cash_id,
    }, headers=auth_headers)
    assert refused.status_code == 400
    assert "not a credit card" in str(refused.get_json())

    moved = client.put(f'/api/bank_accounts/{card_id}', json={
        "account_id": cash_id,
        "credit_limit": None,
    }, headers=auth_headers)
    assert moved.status_code == 200, moved.get_json()
    assert moved.get_json()["kind"] == "bank"
    assert moved.get_json()["credit_limit"] is None


def test_an_account_with_a_reconciliation_cannot_be_moved_to_another_ledger(
    client, auth_headers, app
):
    """A card's figures are the mirror of a bank's, so the link is fixed once used."""
    with app.app_context():
        card_id = _march_card()[0].id
        cash_id = _account("1000").id

    assert _open(client, auth_headers, card_id).status_code == 201

    response = client.put(f'/api/bank_accounts/{card_id}', json={
        "account_id": cash_id,
        "credit_limit": None,
    }, headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be moved" in str(response.get_json())


# --- What a card's balance means --------------------------------------------

def test_a_card_balance_is_reported_as_what_is_owed(client, auth_headers, app):
    """The ledger holds the liability as a negative; the API reports it as owed."""
    with app.app_context():
        card = _card()
        card_id = card.id
        _charge(date(2026, 3, 5), "250.00", memo="Office supplies")

    body = client.get(f'/api/bank_accounts/{card_id}', headers=auth_headers).get_json()

    assert body["balance"] == "250.00"
    assert body["kind"] == "credit_card"


# --- Reading a card statement ------------------------------------------------

def test_a_card_statement_is_imported_and_matched(client, auth_headers, app):
    """A purchase printed positive is the credit to the liability the ledger holds."""
    with app.app_context():
        card, purchase_line_id, payment_line_id = _march_card()
        card_id = card.id

    created = _open(client, auth_headers, card_id)
    assert created.status_code == 201, created.get_json()

    response = _import(client, auth_headers, created.get_json()["id"], CARD_STATEMENT)

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    # What the statement printed, in the order it printed it.
    assert [row["amount"] for row in summary["statement_lines"]] == ["250.00", "-100.00"]
    assert [row["matched"] for row in summary["statement_lines"]] == [True, True]
    assert [row["journal_entry_line_id"] for row in summary["statement_lines"]] == [
        purchase_line_id, payment_line_id,
    ]
    assert summary["unmatched_statement_lines"] == 0
    assert summary["bank_account"]["kind"] == "credit_card"


def test_a_card_statement_in_the_debit_credit_layout_is_turned_round(
    client, auth_headers, app
):
    """The issuer's debit column is the purchase, so the parser flips it for a card."""
    with app.app_context():
        card, purchase_line_id, payment_line_id = _march_card()
        card_id = card.id

    created = _open(client, auth_headers, card_id)
    response = _import(
        client, auth_headers, created.get_json()["id"], CARD_DEBIT_CREDIT_STATEMENT
    )

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    assert [row["amount"] for row in summary["statement_lines"]] == ["250.00", "-100.00"]
    assert [row["journal_entry_line_id"] for row in summary["statement_lines"]] == [
        purchase_line_id, payment_line_id,
    ]


def test_a_card_reconciliation_reads_in_the_statement_s_own_terms(
    client, auth_headers, app
):
    """Every figure a person is shown is the one their statement shows."""
    with app.app_context():
        card_id = _march_card()[0].id

    created = _open(client, auth_headers, card_id)
    summary = created.get_json()

    # Owed 40 at the start, 150 more charged than paid, 190 owed at the end —
    # all positive, which is how the card prints them.
    assert summary["starting_balance"] == "40.00"
    assert summary["ending_balance"] == "190.00"
    assert summary["bank_account"]["balance"] == "190.00"

    imported = _import(client, auth_headers, summary["id"], CARD_STATEMENT).get_json()
    assert imported["cleared_total"] == "150.00"
    assert imported["cleared_balance"] == "190.00"
    assert imported["difference"] == "0.00"

    # And the ledger's own sign is still the ledger's: the liability is negative.
    with app.app_context():
        assert get_account_balance(_account("2300").id) == Decimal("-190.00")


def test_a_card_reconciliation_completes_when_the_statement_agrees(
    client, auth_headers, app
):
    with app.app_context():
        card_id = _march_card()[0].id

    created = _open(client, auth_headers, card_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, CARD_STATEMENT)

    response = _complete(client, auth_headers, reconciliation_id, date="2026-04-01")

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["status"] == "completed"
    with app.app_context():
        assert db.session.get(BankReconciliation, reconciliation_id).status == "completed"


def test_a_card_closing_balance_is_typed_the_way_the_statement_prints_it(
    client, auth_headers, app
):
    """A positive figure on the statement is stored negative, and reported positive."""
    with app.app_context():
        card_id = _march_card()[0].id

    created = _open(client, auth_headers, card_id)
    reconciliation_id = created.get_json()["id"]

    response = client.put(f'/api/reconciliations/{reconciliation_id}', json={
        "ending_balance": "500.00",
    }, headers=auth_headers)

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["ending_balance"] == "500.00"
    with app.app_context():
        stored = db.session.get(BankReconciliation, reconciliation_id)
        assert stored.ending_balance == Decimal("-500.0000")


# --- What "sufficient" means for a card -------------------------------------

def test_a_charge_beyond_the_credit_limit_is_refused(client, auth_headers, app):
    """A card's balance is negative, so the bank overdraft rule would refuse all of it."""
    with app.app_context():
        _card(credit_limit="300.00")
        _charge(date.today(), "250.00", memo="Already charged")
        bill_id = _bill().id

    response = _pay_vendor(client, auth_headers, bill_id)

    assert response.status_code == 400
    message = response.get_json()["message"]
    assert "credit limit of 300.00" in message
    assert "by 150.00" in message

    with app.app_context():
        assert VendorPayment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="VPAY").count() == 0


def test_a_charge_within_the_credit_limit_is_allowed(client, auth_headers, app):
    with app.app_context():
        _card(credit_limit="1000.00")
        _charge(date.today(), "250.00", memo="Already charged")
        bill_id = _bill().id

    response = _pay_vendor(client, auth_headers, bill_id)

    assert response.status_code == 201, response.get_json()
    with app.app_context():
        assert VendorPayment.query.count() == 1


def test_a_card_without_a_recorded_limit_is_not_blocked(client, auth_headers, app):
    """An unknown ceiling is not a ceiling of zero: the payment has to go through."""
    with app.app_context():
        _card()
        _charge(date.today(), "250.00", memo="Already charged")
        bill_id = _bill().id

    response = _pay_vendor(client, auth_headers, bill_id)

    assert response.status_code == 201, response.get_json()


def test_a_card_that_is_not_a_bank_account_is_unguarded(client, auth_headers, app):
    """The control still only applies where a statement is reconciled (F-13)."""
    with app.app_context():
        _charge(date.today(), "250.00", memo="Already charged")
        bill_id = _bill().id

    response = _pay_vendor(client, auth_headers, bill_id)

    assert response.status_code == 201, response.get_json()
