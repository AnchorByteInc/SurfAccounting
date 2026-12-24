"""Credit notes: correcting a posted invoice without erasing it (M-03).

A posted invoice is frozen, so the only way to take money off one used to be
voiding it. These tests pin down the document that replaces that: it numbers
itself, it posts the mirror image of the invoice it answers (debit revenue, debit
the tax, credit A/R), it can name the invoice it corrects or stay an open credit,
and it can be voided without losing its number.

The assertions are deliberately about the ledger as well as the API: a credit that
is posted but not in the ledger, or in the ledger but not reflected in the
customer's balance, is exactly the failure this feature exists to prevent.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry
from backend.models.tax import Tax
from backend.services.invoice_service import post_invoice
from tests.auth_helpers import admin_headers, member_headers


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
            # The tax deliberately carries no liability account: the credit note has
            # to fall back to the "Sales Tax Payable" account by name.
            Account(name="Sales Tax Payable", code="2200", type="Liability",
                    subtype="Current Liability"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
        ])
        db.session.add(Tax(name="GST", rate=Decimal('0.10')))
        db.session.add_all([Customer(name="Alice"), Customer(name="Bob")])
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


def _tax():
    return Tax.query.filter_by(name="GST").one()


def _invoice(customer="Alice", number="INV-0001", unit_price="100.00", post=True):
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


def _create_note(client, headers, customer="Alice", unit_price="100.00", quantity=1,
                 invoice_id=None, tax=False, issue_date=None, lines=True, currency=None):
    """Create a draft credit note through the API and return the response payload."""
    payload = {
        "customer_id": _customer(customer).id,
        "issue_date": (issue_date or date.today()).isoformat(),
        "reason": "Goods returned",
        "lines": [{
            "description": "Consulting",
            "quantity": quantity,
            "unit_price": unit_price,
            "account_id": _account("4000").id,
            "tax_ids": [_tax().id] if tax else [],
        }] if lines else [],
    }
    if invoice_id is not None:
        payload["invoice_id"] = invoice_id
    if currency is not None:
        payload["currency"] = currency

    response = client.post('/api/credit_notes', json=payload, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _post(client, headers, note):
    response = client.post(f"/api/credit_notes/{note['id']}/post", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _entry(module, note_id):
    return JournalEntry.query.filter_by(source_module=module, source_id=note_id).one_or_none()


def _net(entry, account):
    """What `entry` does to `account`: debits minus credits."""
    return sum(
        (line.debit - line.credit for line in entry.lines if line.account_id == account.id),
        Decimal('0.00'),
    )


# --- Numbering ---------------------------------------------------------------

def test_credit_notes_are_numbered_from_the_cn_sequence(client, auth_headers):
    first = _create_note(client, auth_headers)
    second = _create_note(client, auth_headers)

    assert first['credit_note_number'] == "CN-0001"
    assert second['credit_note_number'] == "CN-0002"
    assert first['status'] == "draft"


# --- Posting -----------------------------------------------------------------

def test_posting_posts_a_balanced_entry_that_debits_revenue_and_tax(client, auth_headers):
    note = _create_note(client, auth_headers, unit_price="100.00", tax=True)

    posted = _post(client, auth_headers, note)

    assert posted['status'] == "approved"
    assert Decimal(posted['subtotal']) == Decimal("100.00")
    assert Decimal(posted['tax']) == Decimal("10.00")
    assert Decimal(posted['total']) == Decimal("110.00")
    # An open credit: nothing has used it yet, so the whole note is available.
    assert Decimal(posted['balance']) == Decimal("110.00")

    entry = _entry("CN", note['id'])
    assert entry is not None
    assert entry.is_balanced()
    assert entry.transaction_type == "Credit note"
    assert entry.reference == "CN-0001"
    assert entry.memo == "Credit note CN-0001"
    assert entry.customer_id == note['customer_id']

    # The mirror image of an invoice: revenue and tax are debited back, A/R is
    # credited for the total.
    assert _net(entry, _account("4000")) == Decimal("100.00")
    assert _net(entry, _account("2200")) == Decimal("10.00")
    assert _net(entry, _account("1200")) == Decimal("-110.00")


def test_a_note_naming_an_invoice_reduces_the_invoice_and_the_customer(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    assert invoice.balance == Decimal("100.00")

    note = _create_note(client, auth_headers, unit_price="40.00", invoice_id=invoice.id)
    posted = _post(client, auth_headers, note)

    # The credit was spent on the invoice as it was posted, so it is 'applied' and
    # holds no open balance of its own.
    assert posted['status'] == "applied"
    assert posted['invoice_id'] == invoice.id
    assert posted['invoice_number'] == "INV-0001"
    assert Decimal(posted['balance']) == Decimal("0.00")

    detail = client.get(f"/api/credit_notes/{note['id']}", headers=auth_headers).get_json()
    assert detail['invoice_number'] == "INV-0001"

    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")
    assert _customer("Alice").balance == Decimal("60.00")

    entry = _entry("CN", note['id'])
    assert entry.memo == "Credit note CN-0001 for invoice INV-0001"
    assert _net(entry, _account("1200")) == Decimal("-40.00")


def test_an_open_note_reduces_only_the_customer_balance(client, auth_headers):
    invoice = _invoice(unit_price="100.00")

    note = _create_note(client, auth_headers, unit_price="40.00")
    posted = _post(client, auth_headers, note)

    assert posted['status'] == "approved"
    assert posted['invoice_id'] is None
    assert Decimal(posted['balance']) == Decimal("40.00")

    # The invoice is untouched: the credit is the customer's, not this document's.
    assert db.session.get(Invoice, invoice.id).balance == Decimal("100.00")
    assert _customer("Alice").balance == Decimal("60.00")


# --- Applying an open credit -------------------------------------------------

def test_applying_an_open_note_reduces_the_invoice_balance(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    note = _create_note(client, auth_headers, unit_price="40.00")
    _post(client, auth_headers, note)

    response = client.post(f"/api/credit_notes/{note['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    applied = response.get_json()

    assert applied['status'] == "applied"
    assert applied['invoice_id'] == invoice.id
    assert Decimal(applied['balance']) == Decimal("0.00")
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")
    # The credit moved from the customer's open balance onto the invoice, so what
    # they owe in total is unchanged.
    assert _customer("Alice").balance == Decimal("60.00")


def test_applying_the_same_note_twice_is_refused(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    note = _create_note(client, auth_headers, unit_price="40.00")
    _post(client, auth_headers, note)
    client.post(f"/api/credit_notes/{note['id']}/apply",
                json={"invoice_id": invoice.id}, headers=auth_headers)

    response = client.post(f"/api/credit_notes/{note['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)
    assert response.status_code == 400
    assert "already applied" in response.get_json()['message']

    # The refusal left the invoice where it was.
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")


def test_applying_a_note_to_another_customers_invoice_is_refused(client, auth_headers):
    bob_invoice = _invoice(customer="Bob", number="INV-BOB", unit_price="100.00")
    note = _create_note(client, auth_headers, unit_price="40.00")
    _post(client, auth_headers, note)

    response = client.post(f"/api/credit_notes/{note['id']}/apply",
                           json={"invoice_id": bob_invoice.id}, headers=auth_headers)
    assert response.status_code == 400
    assert "belongs to customer" in response.get_json()['message']

    assert db.session.get(Invoice, bob_invoice.id).balance == Decimal("100.00")
    detail = client.get(f"/api/credit_notes/{note['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "approved"
    assert detail['invoice_id'] is None


def test_a_note_larger_than_the_invoice_outstanding_is_refused(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    note = _create_note(client, auth_headers, unit_price="150.00")
    _post(client, auth_headers, note)

    response = client.post(f"/api/credit_notes/{note['id']}/apply",
                           json={"invoice_id": invoice.id}, headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "still outstanding" in message
    # The message has to tell the user what to do instead of just refusing.
    assert "open credit" in message

    assert db.session.get(Invoice, invoice.id).balance == Decimal("100.00")
    assert _customer("Alice").balance == Decimal("-50.00")


# --- Voiding -----------------------------------------------------------------

def test_voiding_posts_a_reversal_and_restores_the_invoice(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    note = _create_note(client, auth_headers, unit_price="40.00", invoice_id=invoice.id)
    _post(client, auth_headers, note)
    assert db.session.get(Invoice, invoice.id).balance == Decimal("60.00")

    response = client.post(f"/api/credit_notes/{note['id']}/void", headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    voided = response.get_json()

    assert voided['status'] == "cancelled"
    assert voided['cancelled_date'] == date.today().isoformat()
    # The note keeps its number and stays on record.
    assert voided['credit_note_number'] == "CN-0001"
    assert Decimal(voided['balance']) == Decimal("0.00")

    # The entry it posted stays, and a reversal offsets it.
    original = _entry("CN", note['id'])
    assert original is not None
    reversal = _entry("CNR", note['id'])
    assert reversal is not None
    assert reversal.is_balanced()
    assert reversal.memo == "Void credit note CN-0001"
    assert reversal.reference == "VOID-CN-0001"
    assert _net(reversal, _account("1200")) == Decimal("40.00")
    assert _net(reversal, _account("4000")) == Decimal("-40.00")

    # A voided credit is no credit: the invoice owes its full amount again.
    assert db.session.get(Invoice, invoice.id).balance == Decimal("100.00")
    assert _customer("Alice").balance == Decimal("100.00")


def test_voiding_an_already_voided_note_changes_nothing(client, auth_headers):
    note = _create_note(client, auth_headers)
    _post(client, auth_headers, note)
    client.post(f"/api/credit_notes/{note['id']}/void", headers=auth_headers)

    response = client.post(f"/api/credit_notes/{note['id']}/void", headers=auth_headers)
    assert response.status_code == 200
    assert response.get_json()['status'] == "cancelled"
    assert JournalEntry.query.filter_by(source_module="CNR", source_id=note['id']).count() == 1


# --- Editing and deleting ----------------------------------------------------

def test_a_posted_note_cannot_be_edited_or_deleted(client, auth_headers):
    note = _create_note(client, auth_headers)
    _post(client, auth_headers, note)

    response = client.put(f"/api/credit_notes/{note['id']}",
                          json={"reason": "A different reason"}, headers=auth_headers)
    assert response.status_code == 400
    assert "cannot be edited" in response.get_json()['message']

    # The status is owned by the lifecycle endpoints, not by an update.
    response = client.put(f"/api/credit_notes/{note['id']}",
                          json={"status": "cancelled"}, headers=auth_headers)
    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()['message']

    response = client.delete(f"/api/credit_notes/{note['id']}", headers=auth_headers)
    assert response.status_code == 400
    assert "Void it instead" in response.get_json()['message']

    # None of the refusals changed anything.
    detail = client.get(f"/api/credit_notes/{note['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "approved"
    assert detail['reason'] == "Goods returned"


def test_a_draft_can_be_edited_and_deleted(client, auth_headers):
    note = _create_note(client, auth_headers)

    response = client.put(f"/api/credit_notes/{note['id']}",
                          json={"reason": "Price was wrong"}, headers=auth_headers)
    assert response.status_code == 200
    assert response.get_json()['reason'] == "Price was wrong"

    response = client.delete(f"/api/credit_notes/{note['id']}", headers=auth_headers)
    assert response.status_code == 200
    assert response.get_json()['message'] == "Credit note deleted"

    assert client.get(f"/api/credit_notes/{note['id']}",
                      headers=auth_headers).status_code == 404


def test_a_line_of_a_posted_note_cannot_be_changed(client, auth_headers):
    note = _create_note(client, auth_headers)
    line_id = note['lines'][0]['id']

    # A draft takes lines: the note is not in the ledger yet.
    response = client.post('/api/credit_note_lines', json={
        "credit_note_id": note['id'],
        "description": "Second line",
        "quantity": 1,
        "unit_price": 25,
        "account_id": _account("4000").id,
    }, headers=auth_headers)
    assert response.status_code == 201, response.get_json()
    assert Decimal(response.get_json()['line_total']) == Decimal("25.00")

    _post(client, auth_headers, note)

    response = client.put(f"/api/credit_note_lines/{line_id}",
                          json={"unit_price": 10}, headers=auth_headers)
    assert response.status_code == 400
    assert "cannot be edited" in response.get_json()['message']

    response = client.delete(f"/api/credit_note_lines/{line_id}", headers=auth_headers)
    assert response.status_code == 400

    response = client.post('/api/credit_note_lines', json={
        "credit_note_id": note['id'],
        "description": "Third line",
        "quantity": 1,
        "unit_price": 10,
        "account_id": _account("4000").id,
    }, headers=auth_headers)
    assert response.status_code == 400


# --- What cannot be posted ---------------------------------------------------

def test_a_closed_period_issue_date_is_refused(client, auth_headers):
    today = date.today()
    db.session.add(AccountingPeriod(
        name="Closed month",
        start_date=today - timedelta(days=10),
        end_date=today + timedelta(days=10),
        is_closed=True,
    ))
    db.session.commit()

    note = _create_note(client, auth_headers)
    response = client.post(f"/api/credit_notes/{note['id']}/post", headers=auth_headers)

    assert response.status_code == 400
    assert "closed accounting period" in response.get_json()['message']
    assert _entry("CN", note['id']) is None
    detail = client.get(f"/api/credit_notes/{note['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "draft"


def test_a_zero_total_note_is_refused(client, auth_headers):
    note = _create_note(client, auth_headers, unit_price="0.00")

    response = client.post(f"/api/credit_notes/{note['id']}/post", headers=auth_headers)
    assert response.status_code == 400
    assert "corrects nothing" in response.get_json()['message']
    assert _entry("CN", note['id']) is None

    # A note with no lines at all has nothing to credit either.
    empty = _create_note(client, auth_headers, lines=False)
    response = client.post(f"/api/credit_notes/{empty['id']}/post", headers=auth_headers)
    assert response.status_code == 400
    assert "no lines" in response.get_json()['message']


def test_a_foreign_note_needs_a_rate_and_then_posts_balanced(client, auth_headers):
    # The books are kept in the default currency, and Alice is billed in euros: the
    # note follows the customer's currency without being told to.
    _customer("Alice").currency = "EUR"
    db.session.commit()

    note = _create_note(client, auth_headers, unit_price="100.00", tax=True)
    assert note['currency'] == "EUR"
    assert note['exchange_rate'] is None

    # A currency the caller supplies wins over the customer's.
    explicit = _create_note(client, auth_headers, currency="GBP")
    assert explicit['currency'] == "GBP"

    response = client.post(f"/api/credit_notes/{note['id']}/post", headers=auth_headers)
    assert response.status_code == 400
    assert "exchange rate" in response.get_json()['message']
    assert _entry("CN", note['id']) is None

    response = client.put(f"/api/credit_notes/{note['id']}",
                          json={"exchange_rate": "1.25"}, headers=auth_headers)
    assert response.status_code == 200, response.get_json()

    posted = _post(client, auth_headers, note)
    # 110 EUR at 1.25 is 137.50 in the ledger's currency.
    assert Decimal(posted['currency_total']) == Decimal("110.00")
    assert Decimal(posted['total']) == Decimal("137.50")

    entry = _entry("CN", note['id'])
    assert entry.is_balanced()
    assert _net(entry, _account("4000")) == Decimal("125.00")
    assert _net(entry, _account("2200")) == Decimal("12.50")
    assert _net(entry, _account("1200")) == Decimal("-137.50")


# --- Who may do this ---------------------------------------------------------

def test_a_member_can_create_and_post_a_credit_note(client):
    headers = member_headers(client)

    note = _create_note(client, headers)
    posted = _post(client, headers, note)

    assert posted['status'] == "approved"
    assert _entry("CN", note['id']) is not None


# --- Listing -----------------------------------------------------------------

def test_the_list_filters_and_paginates(client, auth_headers):
    invoice = _invoice(unit_price="100.00")
    open_note = _create_note(client, auth_headers, unit_price="10.00")
    attached = _create_note(client, auth_headers, unit_price="20.00", invoice_id=invoice.id)
    _post(client, auth_headers, open_note)
    _post(client, auth_headers, attached)

    response = client.get('/api/credit_notes', headers=auth_headers)
    assert response.status_code == 200
    payload = response.get_json()
    assert set(payload) == {"credit_notes", "total", "pages", "current_page", "per_page"}
    numbers = [note['credit_note_number'] for note in payload['credit_notes']]
    assert numbers == ["CN-0001", "CN-0002"]

    response = client.get(f'/api/credit_notes?invoice_id={invoice.id}', headers=auth_headers)
    assert [note['credit_note_number'] for note in response.get_json()['credit_notes']] == ["CN-0002"]

    response = client.get('/api/credit_notes?status=approved,applied', headers=auth_headers)
    assert response.get_json()['total'] == 2

    response = client.get('/api/credit_notes?status=draft', headers=auth_headers)
    assert response.get_json()['total'] == 0

    response = client.get('/api/credit_notes?credit_note_number=0002', headers=auth_headers)
    assert [note['credit_note_number'] for note in response.get_json()['credit_notes']] == ["CN-0002"]

    response = client.get(f'/api/credit_notes?customer_id={_customer("Bob").id}',
                          headers=auth_headers)
    assert response.get_json()['total'] == 0

    response = client.get('/api/credit_notes?start_date=2000-01-01&end_date=2000-12-31',
                          headers=auth_headers)
    assert response.get_json()['total'] == 0

    # A page size that is not a positive integer is not a request for everything:
    # it is the default page (Q-01).
    response = client.get('/api/credit_notes?per_page=0', headers=auth_headers)
    assert response.get_json()['per_page'] == 10
    assert response.get_json()['total'] == 2
