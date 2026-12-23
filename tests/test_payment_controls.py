"""The controls a payment has to pass before it reaches the ledger.

Each test here pins down one way the payment API used to lose or misstate money:
a refused payment that was persisted anyway and then saved a second time
(F-01), an overpayment that vanished into a clamped document balance (F-10), a
payment applied to another party's document (F-11), an edit or a delete that
left the ledger entry behind or restated it (F-12), and a negative-cash guard
that only half the paths applied (F-13).

The assertions are deliberately about *nothing happening*: a refusal has to
leave no payment row, no journal entry and an unchanged document behind, because
"the write failed but the money moved anyway" is the failure mode being fixed.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.models.bank import BankAccount
from backend.models.bill import Bill, BillLine
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry
from backend.models.payment import Payment, VendorPayment
from backend.models.vendor import Vendor
from backend.services.bill_service import post_bill
from backend.services.invoice_service import post_invoice
from backend.services.payment_service import apply_payment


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
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Rent", code="5300", type="Expense", subtype="Operating Expense"),
        ])
        db.session.add_all([
            Customer(name="Alice"),
            Customer(name="Bob"),
            Vendor(name="Acme"),
            Vendor(name="Other Vendor"),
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


# --- Fixtures for the documents a payment settles ----------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _customer(name="Alice"):
    return Customer.query.filter_by(name=name).one()


def _vendor(name="Acme"):
    return Vendor.query.filter_by(name=name).one()


def _invoice(customer="Alice", number="INV-CTRL-1", unit_price="100.00", post=True):
    """An invoice with one priced line, posted unless `post` is false."""
    invoice = Invoice(
        customer_id=_customer(customer).id,
        invoice_number=number,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
    )
    db.session.add(invoice)
    db.session.add(InvoiceLine(
        invoice=invoice,
        description="Consulting",
        quantity=Decimal("1.00"),
        unit_price=Decimal(unit_price),
        account_id=_account("4000").id,
    ))
    db.session.commit()

    if post:
        post_invoice(invoice.id)
        db.session.commit()
    return invoice


def _bill(vendor="Acme", number="BILL-CTRL-1", unit_cost="200.00", post=True):
    """A bill with one priced line, approved unless `post` is false."""
    bill = Bill(
        vendor_id=_vendor(vendor).id,
        bill_number=number,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
    )
    db.session.add(bill)
    db.session.add(BillLine(
        bill=bill,
        description="Rent",
        quantity=Decimal("1.00"),
        unit_cost=Decimal(unit_cost),
        account_id=_account("5300").id,
    ))
    db.session.commit()

    if post:
        post_bill(bill.id)
        db.session.commit()
    return bill


def _close_period_covering(today):
    """Lock the accounting period `today` falls in."""
    db.session.add(AccountingPeriod(
        name="Closed year",
        start_date=date(today.year, 1, 1),
        end_date=date(today.year, 12, 31),
        is_closed=True,
    ))
    db.session.commit()


def _pay(client, headers, **overrides):
    """POST a customer payment, with sensible defaults for the fields not given."""
    payload = {
        "date": date.today().isoformat(),
        "amount": "100.00",
        "customer_id": _customer().id,
        "method": "Bank Transfer",
    }
    payload.update(overrides)
    return client.post('/api/payments', json=payload, headers=headers)


def _pay_vendor(client, headers, **overrides):
    """POST a vendor payment, with sensible defaults for the fields not given."""
    payload = {
        "date": date.today().isoformat(),
        "amount": "200.00",
        "vendor_id": _vendor().id,
        "method": "Bank Transfer",
    }
    payload.update(overrides)
    return client.post('/api/vendor_payments', json=payload, headers=headers)


# --- F-01: a rejected payment is not written at all --------------------------

def test_a_payment_against_a_draft_invoice_is_refused_and_not_persisted(
    client, auth_headers, app
):
    """F-01: the service's refusal used to be caught and the payload saved again."""
    with app.app_context():
        invoice = _invoice(post=False)
        invoice_id, customer_id = invoice.id, invoice.customer_id

    response = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id)

    assert response.status_code == 400
    assert "must be approved" in response.get_json()["message"]

    with app.app_context():
        assert Payment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="PAY").count() == 0
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.status == "draft"
        assert invoice.balance == Decimal("100.00")


def test_a_payment_to_a_draft_bill_is_refused_and_not_persisted(
    client, auth_headers, app
):
    with app.app_context():
        bill = _bill(post=False)
        bill_id, vendor_id = bill.id, bill.vendor_id

    response = _pay_vendor(client, auth_headers, bill_id=bill_id, vendor_id=vendor_id)

    assert response.status_code == 400
    assert "must be approved" in response.get_json()["message"]

    with app.app_context():
        assert VendorPayment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="VPAY").count() == 0


def test_a_payment_in_a_closed_period_is_refused_and_not_persisted(
    client, auth_headers, app
):
    """F-01: the closed-period guard was one of the refusals the fallback swallowed."""
    with app.app_context():
        invoice = _invoice()
        invoice_id, customer_id = invoice.id, invoice.customer_id
        _close_period_covering(date.today())

    response = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id)

    assert response.status_code == 400
    assert "closed accounting period" in response.get_json()["message"]

    with app.app_context():
        assert Payment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="PAY").count() == 0


def test_a_posted_payment_writes_exactly_one_row_and_one_entry(
    client, auth_headers, app
):
    """F-01: the success path posts the money once, and to the ledger."""
    with app.app_context():
        invoice = _invoice()
        invoice_id, customer_id = invoice.id, invoice.customer_id

    response = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id)

    assert response.status_code == 201

    with app.app_context():
        assert Payment.query.count() == 1
        entries = JournalEntry.query.filter_by(source_module="PAY").all()
        assert len(entries) == 1
        assert entries[0].is_balanced()
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.balance == Decimal("0.00")
        assert invoice.status == "paid"


# --- F-10: an overpayment is refused, not swallowed --------------------------

def test_a_payment_larger_than_the_outstanding_balance_is_refused(
    client, auth_headers, app
):
    """F-10: the excess used to be posted to A/R while the balance clamped to 0."""
    with app.app_context():
        invoice = _invoice(unit_price="100.00")
        invoice_id, customer_id = invoice.id, invoice.customer_id

    response = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id,
                    amount="150.00")

    assert response.status_code == 400
    assert "exceeds" in response.get_json()["message"]

    with app.app_context():
        assert Payment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="PAY").count() == 0
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.balance == Decimal("100.00")


def test_payments_may_clear_a_document_exactly_but_never_beyond_it(
    client, auth_headers, app
):
    with app.app_context():
        invoice = _invoice(unit_price="100.00")
        invoice_id, customer_id = invoice.id, invoice.customer_id

    first = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id,
                 amount="60.00")
    assert first.status_code == 201

    over = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id,
                amount="50.00")
    assert over.status_code == 400
    assert "exceeds" in over.get_json()["message"]

    rest = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id,
                amount="40.00")
    assert rest.status_code == 201

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.balance == Decimal("0.00")
        assert invoice.status == "paid"
        assert Payment.query.count() == 2


def test_a_vendor_payment_larger_than_the_outstanding_balance_is_refused(
    client, auth_headers, app
):
    with app.app_context():
        bill = _bill(unit_cost="200.00")
        bill_id, vendor_id = bill.id, bill.vendor_id

    response = _pay_vendor(client, auth_headers, bill_id=bill_id, vendor_id=vendor_id,
                           amount="250.00")

    assert response.status_code == 400
    assert "exceeds" in response.get_json()["message"]

    with app.app_context():
        assert VendorPayment.query.count() == 0
        assert db.session.get(Bill, bill_id).balance == Decimal("200.00")


# --- F-11: a payment cannot settle another party's document ------------------

def test_a_payment_cannot_settle_another_customers_invoice(client, auth_headers, app):
    """F-11: the invoice reduced customer 1's document while crediting customer 2."""
    with app.app_context():
        invoice = _invoice(customer="Alice")
        invoice_id = invoice.id
        other_customer_id = _customer("Bob").id

    response = _pay(client, auth_headers, invoice_id=invoice_id,
                    customer_id=other_customer_id)

    assert response.status_code == 400
    assert "belongs to customer" in response.get_json()["message"]

    with app.app_context():
        assert Payment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="PAY").count() == 0
        assert db.session.get(Invoice, invoice_id).balance == Decimal("100.00")


def test_a_vendor_payment_cannot_settle_another_vendors_bill(client, auth_headers, app):
    with app.app_context():
        bill = _bill(vendor="Acme")
        bill_id = bill.id
        other_vendor_id = _vendor("Other Vendor").id

    response = _pay_vendor(client, auth_headers, bill_id=bill_id,
                           vendor_id=other_vendor_id)

    assert response.status_code == 400
    assert "belongs to vendor" in response.get_json()["message"]

    with app.app_context():
        assert VendorPayment.query.count() == 0
        assert db.session.get(Bill, bill_id).balance == Decimal("200.00")


# --- F-12: editing or deleting a payment keeps the ledger in step ------------

def test_deleting_a_payment_removes_its_journal_entry_and_reopens_the_invoice(
    client, auth_headers, app
):
    """F-12: the entry used to outlive the payment, overstating cash and A/R."""
    with app.app_context():
        invoice = _invoice()
        payment = apply_payment(
            amount=Decimal("100.00"),
            date_paid=date.today(),
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            method="Cash",
        )
        db.session.commit()
        payment_id, invoice_id = payment.id, invoice.id
        assert JournalEntry.query.filter_by(source_module="PAY", source_id=payment_id).count() == 1

    response = client.delete(f'/api/payments/{payment_id}', headers=auth_headers)

    assert response.status_code == 200

    with app.app_context():
        assert db.session.get(Payment, payment_id) is None
        assert JournalEntry.query.filter_by(
            source_module="PAY", source_id=payment_id
        ).count() == 0
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.balance == Decimal("100.00")
        assert invoice.status == "approved"
        assert _customer().balance == Decimal("100.00")


def test_deleting_a_vendor_payment_removes_its_journal_entry(
    client, auth_headers, app
):
    with app.app_context():
        bill = _bill()
        response = _pay_vendor(
            client, auth_headers, bill_id=bill.id, vendor_id=bill.vendor_id
        )
        assert response.status_code == 201
        payment_id, bill_id = response.get_json()["id"], bill.id

    deleted = client.delete(f'/api/vendor_payments/{payment_id}', headers=auth_headers)

    assert deleted.status_code == 200

    with app.app_context():
        assert db.session.get(VendorPayment, payment_id) is None
        assert JournalEntry.query.filter_by(
            source_module="VPAY", source_id=payment_id
        ).count() == 0
        assert db.session.get(Bill, bill_id).balance == Decimal("200.00")


def test_the_amount_of_a_posted_payment_cannot_be_edited(client, auth_headers, app):
    """F-12: the entry was never re-derived, so the ledger kept the old amount."""
    with app.app_context():
        invoice = _invoice()
        payment = apply_payment(
            amount=Decimal("100.00"),
            date_paid=date.today(),
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            method="Cash",
        )
        db.session.commit()
        payment_id = payment.id

    response = client.put(f'/api/payments/{payment_id}', json={"amount": "50.00"},
                          headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()["message"]

    with app.app_context():
        payment = db.session.get(Payment, payment_id)
        assert payment.amount == Decimal("100.00")
        entry = JournalEntry.query.filter_by(
            source_module="PAY", source_id=payment_id
        ).one()
        # The entry is unchanged: 100.00 still left the receivable.
        assert sum(line.debit for line in entry.lines) == Decimal("100.00")
        assert sum(line.credit for line in entry.lines) == Decimal("100.00")


def test_a_descriptive_edit_keeps_the_entry_in_step(client, auth_headers, app):
    with app.app_context():
        invoice = _invoice()
        payment = apply_payment(
            amount=Decimal("100.00"),
            date_paid=date.today(),
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            method="Cash",
        )
        db.session.commit()
        payment_id = payment.id

    response = client.put(f'/api/payments/{payment_id}', json={"method": "Check"},
                          headers=auth_headers)

    assert response.status_code == 200
    assert response.get_json()["method"] == "Check"

    with app.app_context():
        entry = JournalEntry.query.filter_by(
            source_module="PAY", source_id=payment_id
        ).one()
        assert entry.is_balanced()
        assert any("Check" in (line.description or "") for line in entry.lines)


def test_a_payment_in_a_closed_period_cannot_be_deleted(client, auth_headers, app):
    """F-12: removing an entry from a reported month would restate it."""
    with app.app_context():
        invoice = _invoice()
        payment = apply_payment(
            amount=Decimal("100.00"),
            date_paid=date.today(),
            customer_id=invoice.customer_id,
            invoice_id=invoice.id,
            method="Cash",
        )
        db.session.commit()
        payment_id = payment.id
        _close_period_covering(date.today())

    response = client.delete(f'/api/payments/{payment_id}', headers=auth_headers)

    assert response.status_code == 400
    assert "closed accounting period" in response.get_json()["message"]

    with app.app_context():
        assert db.session.get(Payment, payment_id) is not None
        assert JournalEntry.query.filter_by(
            source_module="PAY", source_id=payment_id
        ).count() == 1


# --- F-13: one negative-cash guard for every path that pays money out --------

def test_a_vendor_payment_cannot_overdraw_the_linked_bank_account(
    client, auth_headers, app
):
    """F-13: the guard existed only on the vendor path; it now applies to all."""
    with app.app_context():
        db.session.add(BankAccount(name="Checking", account_id=_account("1000").id))
        bill = _bill()
        bill_id, vendor_id = bill.id, bill.vendor_id

    response = _pay_vendor(client, auth_headers, bill_id=bill_id, vendor_id=vendor_id,
                           account_id=_account("1000").id)

    assert response.status_code == 400
    assert "Insufficient balance" in response.get_json()["message"]

    with app.app_context():
        assert VendorPayment.query.count() == 0
        assert JournalEntry.query.filter_by(source_module="VPAY").count() == 0


def test_cash_received_is_not_blocked_by_the_outflow_guard(
    client, auth_headers, app
):
    """A customer payment increases cash, so the outflow guard must not apply."""
    with app.app_context():
        db.session.add(BankAccount(name="Checking", account_id=_account("1000").id))
        invoice = _invoice(unit_price="500.00")
        bill = _bill()
        invoice_id, customer_id = invoice.id, invoice.customer_id
        bill_id, vendor_id = bill.id, bill.vendor_id

    received = _pay(client, auth_headers, invoice_id=invoice_id, customer_id=customer_id,
                    account_id=_account("1000").id, amount="500.00")
    assert received.status_code == 201

    paid = _pay_vendor(client, auth_headers, bill_id=bill_id, vendor_id=vendor_id,
                       account_id=_account("1000").id)
    assert paid.status_code == 201

    with app.app_context():
        assert VendorPayment.query.count() == 1
        assert db.session.get(Bill, bill_id).balance == Decimal("0.00")
