"""Currency-aware rounding (F-20) and foreign-currency invoices (F-25).

Two properties are pinned here. A document's amounts are rounded to *its own*
currency's minor unit — cents for a dollar, whole yen for a yen, thousandths for
a dinar — and the tax on a line is worked out from the rounded total the document
shows rather than from a sub-cent figure nothing displays. And a foreign invoice,
like a foreign bill, is posted at a recorded rate, realised on payment and
revalued at a period end.
"""

from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.bill import Bill, BillLine
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry
from backend.models.settings import Settings
from backend.models.tax import Tax
from backend.models.vendor import Vendor
from backend.services.bill_service import post_bill
from backend.services.fx_service import open_foreign_balances, revalue_foreign_balances
from backend.services.invoice_service import post_invoice
from backend.services.payment_service import apply_payment, apply_vendor_payment
from backend.utils.ledger import get_account_balance


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


def _make_app(currency='USD'):
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        db.session.add(Settings(business_name="Test", default_currency=currency))
        db.session.add_all([
            Account(name="Bank", code="1000", type="Asset", subtype="Bank"),
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Sales Tax Payable", code="2200", type="Liability",
                    subtype="Current Liability"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Rent", code="5300", type="Expense", subtype="Operating Expense"),
            Customer(name="Acme", email="acme@example.com"),
            Vendor(name="Supplier", email="supplier@example.com"),
        ])
        db.session.commit()
    return app


@pytest.fixture
def app():
    app = _make_app('USD')
    with app.app_context():
        yield app
        db.session.rollback()
        db.drop_all()
        db.session.remove()


@pytest.fixture
def yen_app():
    app = _make_app('JPY')
    with app.app_context():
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
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def _account(code):
    return Account.query.filter_by(code=code).first()


# --- F-20: rounding follows the currency ---

def test_the_tax_on_a_line_is_computed_from_its_rounded_total(app):
    """A three-decimal currency makes the difference visible.

    1.2345 at ten percent is 0.12345, which rounds to 0.123 — but the line total
    the document shows is 1.235, and ten percent of that is 0.124. The second is
    the figure that has to be posted, because it is the one the document states.
    """
    with app.app_context():
        tax = Tax(name="VAT", rate=Decimal('0.100000'),
                  liability_account_id=_account('2200').id)
        db.session.add(tax)
        db.session.commit()

        invoice = Invoice(customer_id=Customer.query.first().id,
                          invoice_number="INV-BHD", issue_date=date.today(),
                          due_date=date.today(), currency='BHD', exchange_rate=Decimal('1'))
        line = InvoiceLine(account_id=_account('4000').id, description="Sale",
                           quantity=Decimal('1.00'), unit_price=Decimal('1.2345'))
        line.taxes = [tax]
        invoice.lines.append(line)
        db.session.add(invoice)
        db.session.commit()

        assert line.calculate_line_total() == Decimal('1.235')
        assert line.tax_amounts()[0][1] == Decimal('0.124')


def test_a_zero_decimal_currency_keeps_whole_units(yen_app):
    with yen_app.app_context():
        invoice = Invoice(customer_id=Customer.query.first().id,
                          invoice_number="INV-JPY", issue_date=date.today(),
                          due_date=date.today())
        invoice.lines.append(InvoiceLine(
            account_id=_account('4000').id, description="Sale",
            quantity=Decimal('1.00'), unit_price=Decimal('1234.56'),
        ))
        db.session.add(invoice)
        db.session.commit()
        post_invoice(invoice.id)
        db.session.commit()

        assert invoice.total == Decimal('1235')
        assert invoice.currency_total == Decimal('1235')

        # The entry posts whole yen: nothing is left in a fraction of a unit.
        entry = JournalEntry.query.filter_by(source_module='INV', source_id=invoice.id).one()
        assert all(line.debit == line.debit.to_integral_value() for line in entry.lines)
        assert get_account_balance(_account('1200').id) == Decimal('1235')


# --- F-25: a foreign invoice behaves like a foreign bill ---

def test_a_foreign_invoice_is_posted_at_its_recorded_rate(app):
    with app.app_context():
        customer = Customer.query.first()
        customer.currency = 'EUR'
        db.session.commit()

        invoice = Invoice(customer_id=customer.id, invoice_number="INV-EUR",
                          issue_date=date.today(), due_date=date.today(),
                          exchange_rate=Decimal('1.1000000000'))
        invoice.lines.append(InvoiceLine(
            account_id=_account('4000').id, description="Consulting",
            quantity=Decimal('1.00'), unit_price=Decimal('100.00'),
        ))
        db.session.add(invoice)
        db.session.commit()
        post_invoice(invoice.id)
        db.session.commit()

        # The currency defaulted from the customer, and the totals were kept in
        # both currencies.
        assert invoice.currency == 'EUR'
        assert invoice.currency_total == Decimal('100.00')
        assert invoice.total == Decimal('110.00')
        assert get_account_balance(_account('1200').id) == Decimal('110.00')
        assert get_account_balance(_account('4000').id) == Decimal('-110.00')


def test_a_foreign_receipt_realises_the_exchange_difference(app):
    with app.app_context():
        customer = Customer.query.first()
        customer.currency = 'EUR'
        db.session.commit()

        invoice = Invoice(customer_id=customer.id, invoice_number="INV-EUR2",
                          issue_date=date.today(), due_date=date.today(),
                          exchange_rate=Decimal('1.1000000000'))
        invoice.lines.append(InvoiceLine(
            account_id=_account('4000').id, description="Consulting",
            quantity=Decimal('1.00'), unit_price=Decimal('100.00'),
        ))
        db.session.add(invoice)
        db.session.commit()
        post_invoice(invoice.id)
        db.session.commit()

        # 100 EUR was worth 110 when invoiced and 112 when the money arrived.
        payment = apply_payment(
            amount=Decimal('110.00'), date_paid=date.today(),
            customer_id=customer.id, invoice_id=invoice.id,
            settlement_amount=Decimal('112.00'),
        )
        db.session.commit()

        assert payment.fx_gain_loss == Decimal('2.00')
        # The receivable is cleared, the cash that arrived is booked, and the
        # difference is a gain rather than a residue on A/R.
        assert get_account_balance(_account('1200').id) == Decimal('0.00')
        assert get_account_balance(_account('1000').id) == Decimal('112.00')
        gain = Account.query.filter_by(code='4900').one()
        assert get_account_balance(gain.id) == Decimal('-2.00')


def test_open_foreign_balances_are_reported_before_anything_is_posted(app):
    with app.app_context():
        vendor = Vendor.query.first()
        vendor.currency = 'EUR'
        db.session.commit()

        bill = Bill(vendor_id=vendor.id, bill_number="BILL-EUR",
                    issue_date=date.today(), due_date=date.today(),
                    exchange_rate=Decimal('1.1000000000'))
        bill.lines.append(BillLine(
            account_id=_account('5300').id, description="Rent",
            quantity=Decimal('1.00'), unit_cost=Decimal('100.00'),
        ))
        db.session.add(bill)
        db.session.commit()
        post_bill(bill.id)
        db.session.commit()

        balances = open_foreign_balances(date.today())

    assert len(balances) == 1
    assert balances[0]['currency'] == 'EUR'
    assert balances[0]['payable'] == '110.00'
    assert balances[0]['bills'] == ['BILL-EUR']


def test_a_period_end_revaluation_posts_the_unrealised_difference(app):
    with app.app_context():
        vendor = Vendor.query.first()
        vendor.currency = 'EUR'
        db.session.commit()

        bill = Bill(vendor_id=vendor.id, bill_number="BILL-EUR2",
                    issue_date=date.today(), due_date=date.today(),
                    exchange_rate=Decimal('1.1000000000'))
        bill.lines.append(BillLine(
            account_id=_account('5300').id, description="Rent",
            quantity=Decimal('1.00'), unit_cost=Decimal('100.00'),
        ))
        db.session.add(bill)
        db.session.commit()
        post_bill(bill.id)
        db.session.commit()

        result = revalue_foreign_balances(date.today(), {'EUR': '1.20'})
        db.session.commit()

        assert len(result['rows']) == 1
        row = result['rows'][0]
        assert row['payable_booked'] == '110.00'
        assert row['payable_revalued'] == '120.00'
        assert row['net_difference'] == '-10.00'

        # The payable now stands at 120 and the loss is in the ledger.
        assert get_account_balance(_account('2000').id) == Decimal('-120.00')
        loss = Account.query.filter_by(code='5900').one()
        assert get_account_balance(loss.id) == Decimal('10.00')


def test_a_revaluation_rewrites_its_own_entry_rather_than_adding_one(app):
    with app.app_context():
        vendor = Vendor.query.first()
        vendor.currency = 'EUR'
        db.session.commit()

        bill = Bill(vendor_id=vendor.id, bill_number="BILL-EUR3",
                    issue_date=date.today(), due_date=date.today(),
                    exchange_rate=Decimal('1.1000000000'))
        bill.lines.append(BillLine(
            account_id=_account('5300').id, description="Rent",
            quantity=Decimal('1.00'), unit_cost=Decimal('100.00'),
        ))
        db.session.add(bill)
        db.session.commit()
        post_bill(bill.id)
        db.session.commit()

        first = revalue_foreign_balances(date.today(), {'EUR': '1.20'})
        db.session.commit()
        second = revalue_foreign_balances(date.today(), {'EUR': '1.15'})
        db.session.commit()

        assert first['rows'][0]['entry_id'] == second['rows'][0]['entry_id']
        assert JournalEntry.query.filter_by(source_module='FXRV').count() == 1
        # 100 EUR at 1.15 is 115, so the payable stands at 115 and the loss at 5.
        assert get_account_balance(_account('2000').id) == Decimal('-115.00')


def test_a_revaluation_needs_a_foreign_currency(app):
    with app.app_context(), pytest.raises(ValueError, match="foreign currency"):
        revalue_foreign_balances(date.today(), {'USD': '1.00'})


def test_a_revaluation_cannot_land_in_a_closed_period(app):
    from backend.models.accounting_period import AccountingPeriod

    with app.app_context():
        db.session.add(AccountingPeriod(
            name="Closed year",
            start_date=date(date.today().year, 1, 1),
            end_date=date(date.today().year, 12, 31),
            is_closed=True,
        ))
        db.session.commit()

        with pytest.raises(ValueError, match="closed accounting period"):
            revalue_foreign_balances(date.today(), {'EUR': '1.20'})


def test_the_revaluation_endpoints_are_reachable(client, auth_headers, app):
    with app.app_context():
        vendor = Vendor.query.first()
        vendor.currency = 'EUR'
        db.session.commit()

        bill = Bill(vendor_id=vendor.id, bill_number="BILL-API",
                    issue_date=date.today(), due_date=date.today(),
                    exchange_rate=Decimal('1.1000000000'))
        bill.lines.append(BillLine(
            account_id=_account('5300').id, description="Rent",
            quantity=Decimal('1.00'), unit_cost=Decimal('100.00'),
        ))
        db.session.add(bill)
        db.session.commit()
        post_bill(bill.id)
        db.session.commit()

    response = client.get('/api/fx/open-balances', headers=auth_headers)
    assert response.status_code == 200
    assert response.get_json()['balances'][0]['currency'] == 'EUR'

    response = client.post(
        '/api/fx/revaluation',
        json={"as_of_date": date.today().isoformat(), "rates": {"EUR": "1.20"}},
        headers=auth_headers,
    )
    assert response.status_code == 201
    assert response.get_json()['rows'][0]['net_difference'] == '-10.00'


def test_a_counterparty_can_be_left_in_the_ledger_currency(client, auth_headers):
    """Unset means "the ledger's own currency", which the API stores as null."""
    customer = client.post('/api/customers', json={
        "name": "Ledger Currency Customer", "email": "ledger@example.com", "currency": None,
    }, headers=auth_headers)
    assert customer.status_code == 201
    assert customer.get_json()['currency'] is None

    vendor = client.post('/api/vendors', json={
        "name": "Ledger Currency Vendor", "email": "ledger-v@example.com", "currency": None,
    }, headers=auth_headers)
    assert vendor.status_code == 201
    assert vendor.get_json()['currency'] is None


def test_an_invoice_defaults_to_the_ledger_currency_when_the_customer_has_none(yen_app):
    """A yen ledger must not produce dollar invoices just because nothing was set."""
    with yen_app.app_context():
        customer = Customer.query.first()
        assert customer.currency is None

        invoice = Invoice(customer_id=customer.id, invoice_number="INV-DEFAULT",
                          issue_date=date.today(), due_date=date.today())
        invoice.lines.append(InvoiceLine(
            account_id=_account('4000').id, description="Sale",
            quantity=Decimal('1.00'), unit_price=Decimal('500.00'),
        ))
        db.session.add(invoice)
        db.session.commit()

        assert invoice.currency == 'JPY'
        assert invoice.currency_total == Decimal('500')
        assert invoice.total == Decimal('500')


def test_the_api_accepts_a_foreign_invoice_and_its_rate(client, auth_headers, app):
    """The currency and rate have to be *loadable*, not just reported.

    A foreign invoice is entered through the API, so `currency` and
    `exchange_rate` must be writable fields: marking them `dump_only` would
    silently drop the rate and post the invoice at a factor of one.
    """
    with app.app_context():
        customer_id = Customer.query.first().id
        sales_id = _account('4000').id

    client.put(f'/api/customers/{customer_id}', json={"currency": "EUR"}, headers=auth_headers)

    response = client.post('/api/invoices', json={
        "customer_id": customer_id,
        "issue_date": date.today().isoformat(),
        "due_date": date.today().isoformat(),
        "exchange_rate": "1.10",
        "lines": [{
            "description": "Consulting", "quantity": 1, "unit_price": 100,
            "account_id": sales_id,
        }],
    }, headers=auth_headers)

    assert response.status_code == 201
    invoice = response.get_json()
    assert invoice['currency'] == 'EUR'
    assert Decimal(invoice['exchange_rate']) == Decimal('1.10')
    assert Decimal(invoice['currency_total']) == Decimal('100.00')
    # 100 EUR at 1.10 is 110 in the ledger's currency, not 100.
    assert Decimal(invoice['total']) == Decimal('110.00')
    assert invoice['base_currency'] == 'USD'


def test_a_vendor_payment_still_realises_its_exchange_difference(app):
    """The vendor side keeps working the way it did before the invoice side existed."""
    with app.app_context():
        vendor = Vendor.query.first()
        vendor.currency = 'EUR'
        db.session.commit()

        bill = Bill(vendor_id=vendor.id, bill_number="BILL-VPAY",
                    issue_date=date.today(), due_date=date.today(),
                    exchange_rate=Decimal('1.1000000000'))
        bill.lines.append(BillLine(
            account_id=_account('5300').id, description="Rent",
            quantity=Decimal('1.00'), unit_cost=Decimal('100.00'),
        ))
        db.session.add(bill)
        db.session.commit()
        post_bill(bill.id)
        db.session.commit()

        # Cash had to be there for the money to leave.
        opening = JournalEntry(date=date.today(), memo="Float")
        from backend.models.journal import JournalEntryLine

        opening.lines = [
            JournalEntryLine(account_id=_account('1000').id, debit=Decimal('500.00')),
            JournalEntryLine(account_id=_account('4000').id, credit=Decimal('500.00')),
        ]
        db.session.add(opening)
        db.session.commit()

        payment = apply_vendor_payment(
            amount=Decimal('110.00'), date_paid=date.today(),
            vendor_id=vendor.id, bill_id=bill.id,
            settlement_amount=Decimal('108.00'),
        )
        db.session.commit()

        assert payment.fx_gain_loss == Decimal('-2.00')
        assert get_account_balance(_account('2000').id) == Decimal('0.00')
