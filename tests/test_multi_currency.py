"""Bills in a foreign currency, and the exchange difference their payment creates.

A vendor that bills in euros prints amounts the ledger cannot post: the books are
kept in the functional currency. These tests pin down the two amounts every such
bill carries, that the ledger entry still balances to the cent, and that settling
the bill for a different amount than it was recorded at books the difference as a
realised exchange gain or loss instead of leaving a residue on accounts payable.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.bill import Bill, BillLine
from backend.models.journal import JournalEntry
from backend.models.tax import Tax
from backend.models.vendor import Vendor
from backend.services.bill_service import post_bill
from backend.services.fx_service import FX_GAIN_ACCOUNT, FX_LOSS_ACCOUNT
from backend.services.payment_service import apply_vendor_payment
from backend.utils.currency import get_base_currency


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
            Account(name="Credit Card", code="2300", type="Liability", subtype="Credit Card"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Rent", code="5300", type="Expense", subtype="Operating Expense"),
        ])
        db.session.add_all([
            Vendor(name="Domestic Vendor", currency="USD"),
            Vendor(name="European Vendor", currency="EUR"),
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
    response = client.post('/api/auth/login', json={
        "username": "admin",
        "password": "admin123"
    })
    token = response.get_json()['access_token']
    return {"Authorization": f"Bearer {token}"}


def _vendor(name):
    return Vendor.query.filter_by(name=name).one()


def _account(code):
    return Account.query.filter_by(code=code).one()


def _make_bill(vendor, number="BILL-100", unit_cost="1000.00", currency=None,
               exchange_rate=None, quantity="1.00", taxes=()):
    """A draft bill with one line, in the vendor's currency unless told otherwise."""
    bill = Bill(
        vendor_id=vendor.id,
        bill_number=number,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
        status='draft',
        exchange_rate=exchange_rate,
    )
    if currency is not None:
        bill.currency = currency
    db.session.add(bill)
    db.session.add(BillLine(
        bill=bill,
        description="Consulting",
        quantity=Decimal(quantity),
        unit_cost=Decimal(unit_cost),
        account_id=_account("5300").id,
        taxes=list(taxes),
    ))
    db.session.commit()
    return bill


def _entry(source_module, source_id):
    return JournalEntry.query.filter_by(
        source_module=source_module, source_id=source_id
    ).one()


# --- Recording the bill ------------------------------------------------------

def test_currency_defaults_from_the_vendor(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")

        assert bill.currency == "EUR"
        # A domestic vendor keeps the bill in the ledger's own currency.
        domestic = _make_bill(_vendor("Domestic Vendor"), number="BILL-101")
        assert domestic.currency == get_base_currency()


def test_foreign_bill_keeps_both_currencies(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")

        # As the vendor printed it.
        assert bill.currency_total == Decimal("1000.00")
        # As it will be posted.
        assert bill.total == Decimal("1070.00")
        assert bill.balance == Decimal("1070.00")


def test_bill_in_the_base_currency_is_always_converted_at_one(app):
    with app.app_context():
        bill = _make_bill(
            _vendor("Domestic Vendor"), currency="USD", exchange_rate="1.5000"
        )

        assert bill.exchange_rate == Decimal("1.0000000000")
        assert bill.total == Decimal("1000.00")
        assert bill.currency_total == Decimal("1000.00")


def test_tax_is_converted_too(app):
    with app.app_context():
        vat = Tax(name="VAT", rate=Decimal("0.2000"))
        db.session.add(vat)
        db.session.commit()

        bill = _make_bill(
            _vendor("European Vendor"), unit_cost="1000.00", exchange_rate="1.0700",
            taxes=[vat],
        )

        assert bill.currency_subtotal == Decimal("1000.00")
        assert bill.currency_tax == Decimal("200.00")
        assert bill.currency_total == Decimal("1200.00")
        assert bill.total == Decimal("1284.00")


# --- Posting the bill --------------------------------------------------------

def test_approval_posts_the_converted_amounts(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")
        post_bill(bill.id)
        db.session.commit()

        entry = _entry("BILL", bill.id)
        assert entry.is_balanced()

        ap_line = next(line for line in entry.lines if line.account_id == _account("2000").id)
        assert ap_line.credit == Decimal("1070.00")

        expense_line = next(line for line in entry.lines if line.account_id == _account("5300").id)
        assert expense_line.debit == Decimal("1070.00")


def test_approval_converts_each_line_so_the_entry_stays_balanced(app):
    """Three lines at an awkward rate: converting the total would not add up."""
    with app.app_context():
        bill = Bill(
            vendor_id=_vendor("European Vendor").id,
            bill_number="BILL-ODD",
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=30),
            status='draft',
            exchange_rate=Decimal("1.0733"),
        )
        db.session.add(bill)
        for index in range(3):
            db.session.add(BillLine(
                bill=bill,
                description=f"Line {index}",
                quantity=Decimal("1.00"),
                unit_cost=Decimal("33.33"),
                account_id=_account("5300").id,
            ))
        db.session.commit()

        post_bill(bill.id)
        db.session.commit()

        entry = _entry("BILL", bill.id)
        debits = sum(line.debit for line in entry.lines)
        credits = sum(line.credit for line in entry.lines)
        assert debits == credits == bill.total


def test_foreign_bill_cannot_be_approved_without_a_rate(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate=None)

        assert bill.exchange_rate is None
        with pytest.raises(ValueError, match=r"Enter the exchange rate to USD"):
            post_bill(bill.id)


# --- Settling the bill -------------------------------------------------------

def test_statement_amount_above_the_liability_books_an_exchange_loss(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")
        post_bill(bill.id)
        db.session.commit()

        # The card statement shows what actually left the account: $1,085 for a
        # bill that was recorded at $1,070.
        payment = apply_vendor_payment(
            amount=Decimal("1070.00"),
            settlement_amount=Decimal("1085.00"),
            date_paid=date.today(),
            vendor_id=bill.vendor_id,
            bill_id=bill.id,
            account_id=_account("2300").id,
            reference="CARD-8821",
        )
        db.session.commit()

        entry = _entry("VPAY", payment.id)
        assert entry.is_balanced()

        ap_line = next(line for line in entry.lines if line.account_id == _account("2000").id)
        assert ap_line.debit == Decimal("1070.00")

        card_line = next(line for line in entry.lines if line.account_id == _account("2300").id)
        assert card_line.credit == Decimal("1085.00")

        loss_account = _account(FX_LOSS_ACCOUNT["code"])
        loss_line = next(line for line in entry.lines if line.account_id == loss_account.id)
        assert loss_line.debit == Decimal("15.00")
        assert loss_line.credit == Decimal("0.00")

        # The bill is cleared exactly: no residue is left on accounts payable.
        assert payment.fx_gain_loss == Decimal("15.00")
        assert payment.reference == "CARD-8821"
        assert bill.balance == Decimal("0.00")
        assert bill.status == "paid"
        assert _vendor("European Vendor").balance == Decimal("0.00")


def test_statement_amount_below_the_liability_books_an_exchange_gain(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")
        post_bill(bill.id)
        db.session.commit()

        payment = apply_vendor_payment(
            amount=Decimal("1070.00"),
            settlement_amount=Decimal("1060.00"),
            date_paid=date.today(),
            vendor_id=bill.vendor_id,
            bill_id=bill.id,
            account_id=_account("2300").id,
        )
        db.session.commit()

        entry = _entry("VPAY", payment.id)
        assert entry.is_balanced()

        gain_account = _account(FX_GAIN_ACCOUNT["code"])
        gain_line = next(line for line in entry.lines if line.account_id == gain_account.id)
        assert gain_line.credit == Decimal("10.00")
        assert gain_line.debit == Decimal("0.00")

        assert payment.fx_gain_loss == Decimal("-10.00")
        assert bill.balance == Decimal("0.00")


def test_payment_without_a_statement_amount_has_no_exchange_line(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")
        post_bill(bill.id)
        db.session.commit()

        payment = apply_vendor_payment(
            amount=Decimal("1070.00"),
            date_paid=date.today(),
            vendor_id=bill.vendor_id,
            bill_id=bill.id,
            account_id=_account("1000").id,
        )
        db.session.commit()

        entry = _entry("VPAY", payment.id)
        assert len(entry.lines) == 2
        assert payment.settlement_amount == Decimal("1070.00")
        assert payment.fx_gain_loss == Decimal("0.00")


def test_partial_payment_leaves_the_rest_outstanding(app):
    with app.app_context():
        bill = _make_bill(_vendor("European Vendor"), exchange_rate="1.0700")
        post_bill(bill.id)
        db.session.commit()

        apply_vendor_payment(
            amount=Decimal("535.00"),
            settlement_amount=Decimal("540.00"),
            date_paid=date.today(),
            vendor_id=bill.vendor_id,
            bill_id=bill.id,
            account_id=_account("2300").id,
        )
        db.session.commit()

        # The bill still owes what the statement did not settle; the exchange
        # difference never touches the liability.
        assert bill.balance == Decimal("535.00")
        assert _vendor("European Vendor").balance == Decimal("535.00")


def test_the_exchange_accounts_are_created_once(app):
    """The accounts are created on first use, so repeated payments must reuse them."""
    with app.app_context():
        for index, settlement in enumerate((Decimal("1085.00"), Decimal("1060.00"))):
            bill = _make_bill(
                _vendor("European Vendor"),
                number=f"BILL-FX-{index}",
                exchange_rate="1.0700",
            )
            post_bill(bill.id)
            db.session.commit()

            apply_vendor_payment(
                amount=Decimal("1070.00"),
                settlement_amount=settlement,
                date_paid=date.today(),
                vendor_id=bill.vendor_id,
                bill_id=bill.id,
                account_id=_account("2300").id,
            )
            db.session.commit()

        for spec in (FX_GAIN_ACCOUNT, FX_LOSS_ACCOUNT):
            accounts = Account.query.filter_by(code=spec["code"]).all()
            assert len(accounts) == 1
            assert accounts[0].name == spec["name"]
            assert accounts[0].is_system is True


# --- Through the API ---------------------------------------------------------

def test_api_round_trips_the_vendor_currency(client, auth_headers, app):
    response = client.post('/api/vendors', json={
        "name": "Nordic Vendor",
        "currency": "sek",
    }, headers=auth_headers)

    assert response.status_code == 201
    assert response.get_json()["currency"] == "SEK"


def test_api_creates_a_foreign_bill_and_pays_it_from_the_statement(
    client, auth_headers, app
):
    with app.app_context():
        vendor_id = _vendor("European Vendor").id
        card_id = _account("2300").id
        expense_id = _account("5300").id

    created = client.post('/api/bills', json={
        "vendor_id": vendor_id,
        "bill_number": "BILL-API-1",
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "exchange_rate": "1.0700",
        "rate_source": "statement",
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_cost": "1000.00",
            "account_id": expense_id,
        }],
    }, headers=auth_headers)

    assert created.status_code == 201
    body = created.get_json()
    assert body["currency"] == "EUR"
    assert Decimal(body["currency_total"]) == Decimal("1000.00")
    assert Decimal(body["total"]) == Decimal("1070.00")
    bill_id = body["id"]

    approved = client.post(f'/api/bills/{bill_id}/post', headers=auth_headers)
    assert approved.status_code == 200

    paid = client.post('/api/vendor_payments', json={
        "date": date.today().isoformat(),
        "amount": "1070.00",
        "settlement_amount": "1085.00",
        "vendor_id": vendor_id,
        "bill_id": bill_id,
        "account_id": card_id,
        "method": "Credit Card",
        "reference": "CARD-8821",
    }, headers=auth_headers)

    assert paid.status_code == 201
    payment = paid.get_json()
    assert Decimal(payment["fx_gain_loss"]) == Decimal("15.00")
    assert payment["reference"] == "CARD-8821"

    refreshed = client.get(f'/api/bills/{bill_id}', headers=auth_headers).get_json()
    assert Decimal(refreshed["balance"]) == Decimal("0.00")
    assert refreshed["status"] == "paid"
