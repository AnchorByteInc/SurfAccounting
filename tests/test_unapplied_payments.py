"""Unapplied receipts: deposits and prepayments that settle a document later (M-05).

A payment does not have to name an invoice or a bill. Money can arrive before
there is a document for it — a deposit, a retainer, a prepayment to a vendor —
and the ledger has to record it against A/R (or A/P) with nothing settled. These
tests pin down that such a receipt is a first-class thing: it posts one entry and
moves no document, applying it later settles the document without restating the
entry, and the payment limits respect what a credit note has already taken off.

The assertions are about the ledger as well as the API: a receipt that is applied
but not in the ledger, or in the ledger but not reflected in the document's
balance, is the failure this feature exists to prevent.
"""

from datetime import date, timedelta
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
from backend.models.payment import Payment
from backend.models.vendor import Vendor
from backend.services.bill_service import post_bill
from backend.services.invoice_service import post_invoice
from tests.auth_helpers import admin_headers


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
    return admin_headers(client)


# --- Helpers -----------------------------------------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _customer(name="Alice"):
    return Customer.query.filter_by(name=name).one()


def _vendor(name="Acme"):
    return Vendor.query.filter_by(name=name).one()


def _invoice(customer="Alice", number="INV-UN-1", unit_price="100.00", post=True):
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


def _bill(vendor="Acme", number="BILL-UN-1", unit_cost="200.00", post=True):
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


def _receive(client, headers, **overrides):
    """POST a customer receipt; with no `invoice_id` it is a deposit."""
    payload = {
        "date": date.today().isoformat(),
        "amount": "40.00",
        "customer_id": _customer().id,
        "method": "Bank Transfer",
    }
    payload.update(overrides)
    return client.post('/api/payments', json=payload, headers=headers)


def _pay_out(client, headers, **overrides):
    """POST a vendor payment; with no `bill_id` it is a prepayment."""
    payload = {
        "date": date.today().isoformat(),
        "amount": "80.00",
        "vendor_id": _vendor().id,
        "method": "Bank Transfer",
    }
    payload.update(overrides)
    return client.post('/api/vendor_payments', json=payload, headers=headers)


def _credit_invoice(client, headers, invoice_id, unit_price="40.00"):
    """Post a credit note naming `invoice_id`, taking `unit_price` off what it owes."""
    created = client.post('/api/credit_notes', json={
        "customer_id": _customer().id,
        "invoice_id": invoice_id,
        "issue_date": date.today().isoformat(),
        "reason": "Goods returned",
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_price": unit_price,
            "account_id": _account("4000").id,
        }],
    }, headers=headers)
    assert created.status_code == 201, created.get_json()

    posted = client.post(f"/api/credit_notes/{created.get_json()['id']}/post",
                         headers=headers)
    assert posted.status_code == 200, posted.get_json()
    return posted.get_json()


def _entry(module, source_id):
    return JournalEntry.query.filter_by(source_module=module, source_id=source_id).one_or_none()


def _net(entry, account):
    """What `entry` does to `account`: debits minus credits."""
    return sum(
        (line.debit - line.credit for line in entry.lines if line.account_id == account.id),
        Decimal('0.00'),
    )


# --- A receipt that settles nothing ------------------------------------------

def test_an_unapplied_receipt_posts_cash_against_ar_and_moves_no_document(
    client, auth_headers
):
    invoice = _invoice(unit_price="100.00")

    response = _receive(client, auth_headers, amount="40.00")

    assert response.status_code == 201, response.get_json()
    receipt = response.get_json()
    assert receipt['invoice_id'] is None
    assert receipt['is_unapplied'] is True

    # One entry, and it is the deposit: cash in, the receivable cleared, and no
    # invoice named because none was settled.
    entry = _entry("PAY", receipt['id'])
    assert entry is not None
    assert entry.is_balanced()
    assert "for invoice" not in entry.memo
    assert _net(entry, _account("1000")) == Decimal("40.00")
    assert _net(entry, _account("1200")) == Decimal("-40.00")

    # Nothing was settled, so neither the invoice nor what the customer owes moves.
    assert db.session.get(Invoice, invoice.id).balance == Decimal("100.00")
    assert _customer().balance == Decimal("100.00")


# --- Applying it later -------------------------------------------------------

def test_a_null_document_id_records_an_unapplied_payment(client, auth_headers):
    """Sending `invoice_id: null` is the same as leaving it out (M-05, part 4)."""
    invoice = _invoice(unit_price="100.00")
    bill = _bill(unit_cost="200.00")

    receipt = _receive(client, auth_headers, invoice_id=None)
    assert receipt.status_code == 201, receipt.get_json()
    assert receipt.get_json()['invoice_id'] is None
    assert receipt.get_json()['is_unapplied'] is True

    payment = _pay_out(client, auth_headers, bill_id=None)
    assert payment.status_code == 201, payment.get_json()
    assert payment.get_json()['bill_id'] is None
    assert payment.get_json()['is_unapplied'] is True

    # A payload that does name the document still records an applied payment.
    applied = _receive(client, auth_headers, amount="10.00", invoice_id=invoice.id)
    assert applied.status_code == 201, applied.get_json()
    assert applied.get_json()['invoice_id'] == invoice.id
    assert applied.get_json()['is_unapplied'] is False
    assert db.session.get(Invoice, invoice.id).balance == Decimal("90.00")
    assert db.session.get(Bill, bill.id).balance == Decimal("200.00")


def test_applying_a_receipt_settles_the_invoice_without_restating_the_entry(
    client, auth_headers
):
    invoice = _invoice(unit_price="100.00")
    receipt = _receive(client, auth_headers, amount="40.00").get_json()

    response = client.post(f"/api/payments/{receipt['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)

    assert response.status_code == 200, response.get_json()
    applied = response.get_json()
    assert applied['invoice_id'] == invoice.id
    assert applied['is_unapplied'] is False

    # The receivable now follows the document: the invoice owes the rest, and the
    # customer balance is exactly the sum of the invoices that are still open.
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")
    assert _customer().balance == Decimal("60.00")

    # Applying names the document; it does not move money, so the entry keeps the
    # amounts it was posted with and stays balanced.
    entry = _entry("PAY", receipt['id'])
    assert entry.is_balanced()
    assert _net(entry, _account("1000")) == Decimal("40.00")
    assert _net(entry, _account("1200")) == Decimal("-40.00")
    assert f"for invoice {invoice.id}" in entry.memo
    assert entry.reference == f"PAY-{receipt['id']}"


def test_applying_the_same_receipt_twice_is_refused(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    receipt = _receive(client, auth_headers, amount="40.00").get_json()
    client.post(f"/api/payments/{receipt['id']}/apply",
                json={"invoice_id": invoice.id}, headers=auth_headers)

    response = client.post(f"/api/payments/{receipt['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)

    assert response.status_code == 400
    message = response.get_json()['message']
    assert "already applied" in message
    assert "INV-UN-1" in message
    # The message has to say how to move the money, not just refuse.
    assert "Delete it and re-record" in message

    # The refusal changed nothing: the invoice still shows the one receipt.
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")
    assert _customer().balance == Decimal("60.00")


def test_applying_a_receipt_to_another_customers_invoice_is_refused(
    client, auth_headers
):
    bob_invoice = _invoice(customer="Bob", number="INV-BOB", unit_price="100.00")
    receipt = _receive(client, auth_headers, amount="40.00").get_json()

    response = client.post(f"/api/payments/{receipt['id']}/apply",
                           json={"invoice_id": bob_invoice.id}, headers=auth_headers)

    assert response.status_code == 400
    assert "belongs to customer" in response.get_json()['message']

    assert db.session.get(Invoice, bob_invoice.id).balance == Decimal("100.00")
    detail = client.get(f"/api/payments/{receipt['id']}", headers=auth_headers).get_json()
    assert detail['invoice_id'] is None
    assert detail['is_unapplied'] is True


def test_applying_a_receipt_to_a_draft_invoice_is_refused(client, auth_headers):
    draft = _invoice(number="INV-DRAFT", unit_price="100.00", post=False)
    receipt = _receive(client, auth_headers, amount="40.00").get_json()

    response = client.post(f"/api/payments/{receipt['id']}/apply",
                           json={"invoice_id": draft.id}, headers=auth_headers)

    assert response.status_code == 400
    assert "must be approved" in response.get_json()['message']

    assert db.session.get(Invoice, draft.id).balance == Decimal("100.00")
    assert db.session.get(Payment, receipt['id']).invoice_id is None


def test_a_receipt_larger_than_the_invoice_still_owes_is_refused_and_writes_nothing(
    client, auth_headers
):
    invoice = _invoice(unit_price="100.00")
    receipt = _receive(client, auth_headers, amount="150.00").get_json()

    response = client.post(f"/api/payments/{receipt['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)

    assert response.status_code == 400
    message = response.get_json()['message']
    assert "exceeds" in message
    assert "still outstanding" in message

    # Nothing was written: the receipt is still a deposit, its entry still names
    # no invoice, and the document it was offered to owes what it owed before.
    assert db.session.get(Payment, receipt['id']).invoice_id is None
    entry = _entry("PAY", receipt['id'])
    assert "for invoice" not in entry.memo
    assert _net(entry, _account("1200")) == Decimal("-150.00")
    assert db.session.get(Invoice, invoice.id).balance == Decimal("100.00")
    assert _customer().balance == Decimal("100.00")


# --- The limit respects a credit note ----------------------------------------

def test_a_receipt_may_settle_what_a_credit_note_left_outstanding(
    client, auth_headers
):
    invoice = _invoice(unit_price="100.00")
    _credit_invoice(client, auth_headers, invoice.id, unit_price="40.00")
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")

    # 61 is more than the 60 the credit note left: without the credit-aware
    # limit the whole 100 would still have looked outstanding.
    too_much = _receive(client, auth_headers, amount="61.00").get_json()
    response = client.post(f"/api/payments/{too_much['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)
    assert response.status_code == 400
    assert "still outstanding" in response.get_json()['message']
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")

    # Exactly what is left is accepted, and it clears the invoice.
    rest = _receive(client, auth_headers, amount="60.00").get_json()
    response = client.post(f"/api/payments/{rest['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)
    assert response.status_code == 200, response.get_json()

    invoice = db.session.get(Invoice, invoice.id)
    assert invoice.balance == Decimal("0.00")
    assert invoice.status == "paid"
    assert _customer().balance == Decimal("0.00")


# --- The vendor mirror -------------------------------------------------------

def test_an_unapplied_vendor_payment_settles_the_bill_when_it_is_applied(
    client, auth_headers
):
    bill = _bill(unit_cost="200.00")

    created = _pay_out(client, auth_headers, amount="80.00")
    assert created.status_code == 201, created.get_json()
    payment = created.get_json()
    assert payment['bill_id'] is None
    assert payment['is_unapplied'] is True

    entry = _entry("VPAY", payment['id'])
    assert entry.is_balanced()
    assert "for bill" not in entry.memo
    assert _net(entry, _account("2000")) == Decimal("80.00")
    assert _net(entry, _account("1000")) == Decimal("-80.00")
    assert db.session.get(Bill, bill.id).balance == Decimal("200.00")
    assert _vendor().balance == Decimal("200.00")

    response = client.post(f"/api/vendor_payments/{payment['id']}/apply",
                           json={"bill_id": bill.id}, headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    applied = response.get_json()
    assert applied['bill_id'] == bill.id
    assert applied['is_unapplied'] is False

    assert db.session.get(Bill, bill.id).balance == Decimal("120.00")
    assert _vendor().balance == Decimal("120.00")

    # The money left the account when the prepayment was recorded; applying only
    # names the bill it was for.
    entry = _entry("VPAY", payment['id'])
    assert entry.is_balanced()
    assert _net(entry, _account("2000")) == Decimal("80.00")
    assert _net(entry, _account("1000")) == Decimal("-80.00")
    assert f"for bill {bill.id}" in entry.memo
    assert entry.reference == f"VPAY-{payment['id']}"


def test_a_vendor_payment_larger_than_the_bill_still_owes_is_refused(
    client, auth_headers
):
    bill = _bill(unit_cost="200.00")
    payment = _pay_out(client, auth_headers, amount="250.00").get_json()

    response = client.post(f"/api/vendor_payments/{payment['id']}/apply",
                           json={"bill_id": bill.id}, headers=auth_headers)

    assert response.status_code == 400
    assert "exceeds" in response.get_json()['message']
    assert db.session.get(Bill, bill.id).balance == Decimal("200.00")
    assert db.session.get(Bill, bill.id).status == "approved"


# --- The request shape -------------------------------------------------------

def test_applying_without_a_document_id_is_refused(client, auth_headers):
    receipt = _receive(client, auth_headers).get_json()
    payment = _pay_out(client, auth_headers).get_json()

    for body in ({}, {"invoice_id": None}, {"invoice_id": "not an id"}, {"invoice_id": True}):
        response = client.post(f"/api/payments/{receipt['id']}/apply",
                               json=body, headers=auth_headers)
        assert response.status_code == 400, body
        assert response.get_json()['message'] == (
            "invoice_id is required and must be an invoice id"
        )

    for body in ({}, {"bill_id": None}, {"bill_id": "not an id"}, {"bill_id": True}):
        response = client.post(f"/api/vendor_payments/{payment['id']}/apply",
                               json=body, headers=auth_headers)
        assert response.status_code == 400, body
        assert response.get_json()['message'] == "bill_id is required and must be a bill id"

    # None of the refusals applied anything.
    assert db.session.get(Payment, receipt['id']).invoice_id is None
    assert Payment.query.count() == 1


# --- Listing the ones that settle nothing ------------------------------------

def test_the_payment_lists_can_be_narrowed_to_the_unapplied_ones(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    bill = _bill(unit_cost="200.00")

    settled_invoice = _receive(
        client, auth_headers, amount="10.00", invoice_id=invoice.id
    ).get_json()
    deposit = _receive(client, auth_headers, amount="20.00").get_json()
    settled_bill = _pay_out(
        client, auth_headers, amount="30.00", bill_id=bill.id
    ).get_json()
    prepayment = _pay_out(client, auth_headers, amount="40.00").get_json()

    assert settled_invoice['is_unapplied'] is False
    assert deposit['is_unapplied'] is True

    response = client.get('/api/payments?unapplied=true&per_page=200', headers=auth_headers)
    assert response.status_code == 200
    payments = response.get_json()['payments']
    assert [payment['id'] for payment in payments] == [deposit['id']]
    assert payments[0]['is_unapplied'] is True
    assert payments[0]['invoice_id'] is None

    # Any other value leaves the filter off rather than emptying the list.
    unfiltered = client.get('/api/payments?unapplied=no&per_page=200', headers=auth_headers)
    listed = {payment['id'] for payment in unfiltered.get_json()['payments']}
    assert {settled_invoice['id'], deposit['id']} <= listed

    # And it composes with the filters that were already there.
    narrowed = client.get('/api/payments?unapplied=true&method=Bank&per_page=200',
                          headers=auth_headers)
    assert [payment['id'] for payment in narrowed.get_json()['payments']] == [deposit['id']]

    response = client.get('/api/vendor_payments?unapplied=true&per_page=200',
                          headers=auth_headers)
    assert response.status_code == 200
    vendor_payments = response.get_json()['vendor_payments']
    assert [payment['id'] for payment in vendor_payments] == [prepayment['id']]
    assert vendor_payments[0]['is_unapplied'] is True
    assert vendor_payments[0]['bill_id'] is None
    assert settled_bill['is_unapplied'] is False
