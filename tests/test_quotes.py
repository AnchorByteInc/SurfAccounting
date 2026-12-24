"""Quotes: an offer to a customer that is not money yet (M-14).

The application could issue an invoice but not offer one, so every price a customer
was quoted had to be kept outside it and retyped when they agreed. These tests pin
down the document that replaces that: it numbers itself in its own series, it is
priced exactly as an invoice is, it posts nothing, and an accepted quote converts
once into the draft invoice it becomes.

The assertions are deliberately about the ledger as well as the API. A quote that
quietly raised a receivable, or a conversion that posted an invoice nobody approved,
would be the failure this feature exists to avoid.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.invoice import Invoice
from backend.models.journal import JournalEntry
from backend.models.quote import Quote
from backend.models.tax import Tax
from backend.models.user import User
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
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Sales Tax Payable", code="2200", type="Liability",
                    subtype="Current Liability"),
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


def _create_quote(client, headers, customer="Alice", unit_price="100.00", quantity=1,
                  tax=True, lines=True, **extra):
    """Create a draft quote through the API and return the response payload."""
    payload = {
        "customer_id": _customer(customer).id,
        "notes": "Thanks for asking",
        "terms": "Valid for 30 days",
        "lines": [{
            "description": "Consulting",
            "quantity": quantity,
            "unit_price": unit_price,
            "account_id": _account("4000").id,
            "tax_ids": [_tax().id] if tax else [],
        }] if lines else [],
    }
    payload.update(extra)

    response = client.post('/api/quotes', json=payload, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _step(client, headers, quote, action, expected_status=200):
    """Run one lifecycle step and return its payload, asserting it was allowed."""
    response = client.post(f"/api/quotes/{quote['id']}/{action}", headers=headers)
    assert response.status_code == expected_status, response.get_json()
    return response.get_json()


def _refused(client, headers, quote, action):
    """Run one lifecycle step, asserting it was refused, and return the message."""
    response = client.post(f"/api/quotes/{quote['id']}/{action}", headers=headers)
    assert response.status_code == 400, response.get_json()
    return response.get_json()['message']


def _convert(client, headers, quote):
    """Convert a quote and return the whole response payload."""
    response = client.post(f"/api/quotes/{quote['id']}/convert", headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


# --- Numbering and pricing ---------------------------------------------------

def test_a_quote_is_numbered_and_priced_from_its_lines(client, auth_headers):
    quote = _create_quote(client, auth_headers, unit_price="100.00", quantity=2, tax=True)

    assert quote['quote_number'] == "QUO-0001"
    assert quote['status'] == "draft"
    assert Decimal(quote['subtotal']) == Decimal("200.00")
    assert Decimal(quote['tax']) == Decimal("20.00")
    assert Decimal(quote['total']) == Decimal("220.00")
    assert quote['currency'] == "USD"

    # The offer dates itself, so a caller that only prices a quote does not have to
    # know what "valid for a month" means in this installation.
    assert quote['issue_date'] == date.today().isoformat()
    assert quote['expiry_date'] == (date.today() + timedelta(days=30)).isoformat()

    # A quote is not money: nothing was posted and the customer owes nothing.
    assert JournalEntry.query.count() == 0
    assert _customer("Alice").balance == Decimal("0.00")


def test_the_number_continues_on_the_second_quote(client, auth_headers):
    first = _create_quote(client, auth_headers)
    second = _create_quote(client, auth_headers)

    assert first['quote_number'] == "QUO-0001"
    assert second['quote_number'] == "QUO-0002"

    # Offering a customer three options does not consume three invoice numbers.
    assert Invoice.query.count() == 0


def test_a_draft_quote_can_be_edited(client, auth_headers):
    quote = _create_quote(client, auth_headers)

    response = client.put(f"/api/quotes/{quote['id']}",
                          json={"notes": "Price was wrong"}, headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['notes'] == "Price was wrong"


def test_an_offer_that_expires_before_it_was_made_is_refused(client, auth_headers):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    response = client.post('/api/quotes', json={
        "customer_id": _customer("Alice").id,
        "issue_date": date.today().isoformat(),
        "expiry_date": yesterday,
        "lines": [],
    }, headers=auth_headers)
    assert response.status_code == 400
    assert "Expiry date cannot be before" in response.get_json()['expiry_date'][0]

    # A partial update that moves only one date is checked against the stored other.
    quote = _create_quote(client, auth_headers)
    response = client.put(f"/api/quotes/{quote['id']}",
                          json={"expiry_date": yesterday}, headers=auth_headers)
    assert response.status_code == 400
    assert "Expiry date cannot be before" in response.get_json()['message']
    detail = client.get(f"/api/quotes/{quote['id']}", headers=auth_headers).get_json()
    assert detail['expiry_date'] == (date.today() + timedelta(days=30)).isoformat()


# --- The lifecycle -----------------------------------------------------------

def test_a_sent_quote_cannot_be_edited(client, auth_headers):
    quote = _create_quote(client, auth_headers)
    assert _step(client, auth_headers, quote, 'send')['status'] == "sent"

    response = client.put(f"/api/quotes/{quote['id']}",
                          json={"notes": "Something else"}, headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "is sent" in message
    # The refusal has to say why, not just no.
    assert "record of what was offered" in message

    # The status is owned by the lifecycle endpoints, not by an update.
    response = client.put(f"/api/quotes/{quote['id']}",
                          json={"status": "accepted"}, headers=auth_headers)
    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()['message']

    # Neither refusal changed anything.
    detail = client.get(f"/api/quotes/{quote['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "sent"
    assert detail['notes'] == "Thanks for asking"


def test_decline_and_cancel_transitions_and_their_refusals(client, auth_headers):
    declined = _create_quote(client, auth_headers)
    _step(client, auth_headers, declined, 'send')
    assert _step(client, auth_headers, declined, 'decline')['status'] == "declined"

    # A declined offer is closed: it cannot be accepted or converted afterwards.
    assert "is declined" in _refused(client, auth_headers, declined, 'accept')
    assert "is declined" in _refused(client, auth_headers, declined, 'convert')
    assert "is declined" in _refused(client, auth_headers, declined, 'send')

    # An accepted offer can still be withdrawn, because the customer may change
    # their mind before anybody invoices them.
    accepted = _create_quote(client, auth_headers)
    _step(client, auth_headers, accepted, 'send')
    _step(client, auth_headers, accepted, 'accept')
    assert _step(client, auth_headers, accepted, 'cancel')['status'] == "cancelled"

    assert "is cancelled" in _refused(client, auth_headers, accepted, 'cancel')
    assert "is cancelled" in _refused(client, auth_headers, accepted, 'accept')

    # Nothing reached the books through any of it.
    assert Invoice.query.count() == 0
    assert JournalEntry.query.count() == 0


# --- Converting --------------------------------------------------------------

def test_accepting_then_converting_produces_a_draft_invoice(client, auth_headers):
    quote = _create_quote(client, auth_headers, unit_price="150.00", quantity=2, tax=True)
    _step(client, auth_headers, quote, 'send')
    _step(client, auth_headers, quote, 'accept')

    payload = _convert(client, auth_headers, quote)
    converted, invoice = payload['quote'], payload['invoice']

    assert converted['status'] == "converted"
    assert converted['invoice_id'] == invoice['id']
    assert converted['invoice_number'] == invoice['invoice_number']
    assert converted['converted_at'] is not None

    # The invoice is a draft: the same lines, at the same prices, with the same
    # totals the customer was quoted.
    assert invoice['status'] == "draft"
    assert invoice['customer_id'] == quote['customer_id']
    assert Decimal(invoice['subtotal']) == Decimal(quote['subtotal'])
    assert Decimal(invoice['tax']) == Decimal(quote['tax'])
    assert Decimal(invoice['total']) == Decimal(quote['total'])
    assert [line['description'] for line in invoice['lines']] \
        == [line['description'] for line in quote['lines']]
    assert Decimal(invoice['lines'][0]['quantity']) == Decimal("2.00")
    assert Decimal(invoice['lines'][0]['unit_price']) == Decimal("150.00")
    assert [tax['name'] for tax in invoice['lines'][0]['taxes']] == ["GST"]
    assert invoice['lines'][0]['account_id'] == _account("4000").id
    # The notes carry over, so the invoice says what the quote said.
    assert invoice['notes'] == "Thanks for asking"

    # The link is kept on both sides, so "where did INV-0001 come from?" has an
    # answer and so does "what did QUO-0001 become?".
    assert db.session.get(Invoice, invoice['id']).quotes[0].id == quote['id']

    # Nothing was posted: a draft invoice is not a receivable yet, so the ledger and
    # the customer are untouched until somebody posts it.
    assert JournalEntry.query.count() == 0
    assert _customer("Alice").balance == Decimal("0.00")


def test_converting_the_same_quote_twice_is_refused(client, auth_headers):
    quote = _create_quote(client, auth_headers)
    _step(client, auth_headers, quote, 'send')
    _step(client, auth_headers, quote, 'accept')
    client.post(f"/api/quotes/{quote['id']}/convert", headers=auth_headers)

    response = client.post(f"/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    assert "has been converted into invoice" in response.get_json()['message']

    # One offer, one invoice.
    assert Invoice.query.count() == 1


def test_converting_a_draft_quote_is_refused(client, auth_headers):
    quote = _create_quote(client, auth_headers)

    response = client.post(f"/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "is draft" in message
    # The message has to tell the user what to do instead of just refusing.
    assert "Accept it first" in message

    assert Invoice.query.count() == 0
    detail = client.get(f"/api/quotes/{quote['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "draft"


def test_a_quote_with_no_lines_cannot_be_converted(client, auth_headers):
    quote = _create_quote(client, auth_headers, lines=False)
    _step(client, auth_headers, quote, 'send')
    _step(client, auth_headers, quote, 'accept')

    response = client.post(f"/api/quotes/{quote['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    assert "no lines" in response.get_json()['message']
    assert Invoice.query.count() == 0


def test_a_converted_quote_is_frozen(client, auth_headers):
    quote = _create_quote(client, auth_headers)
    _step(client, auth_headers, quote, 'send')
    _step(client, auth_headers, quote, 'accept')
    client.post(f"/api/quotes/{quote['id']}/convert", headers=auth_headers)

    # The invoice carries the same lines, so nothing about the quote may change any
    # more: two documents describing one sale differently is the failure here.
    for action in ('send', 'accept', 'decline', 'cancel'):
        assert "has been converted into invoice" in _refused(client, auth_headers, quote, action)

    response = client.put(f"/api/quotes/{quote['id']}",
                          json={"notes": "Too late"}, headers=auth_headers)
    assert response.status_code == 400
    assert "is converted" in response.get_json()['message']

    response = client.delete(f"/api/quotes/{quote['id']}", headers=auth_headers)
    assert response.status_code == 400
    assert "is converted" in response.get_json()['message']


def test_a_converted_quote_is_billed_in_the_currency_it_was_offered_in(client, auth_headers):
    # Alice is billed in euros, so the offer follows her currency without being told
    # to, and the rate it was struck at is entered by hand.
    _customer("Alice").currency = "EUR"
    db.session.commit()

    quote = _create_quote(client, auth_headers, unit_price="100.00", tax=True,
                          exchange_rate="1.25")
    assert quote['currency'] == "EUR"
    assert Decimal(quote['currency_total']) == Decimal("110.00")
    assert Decimal(quote['total']) == Decimal("137.50")

    _step(client, auth_headers, quote, 'send')
    _step(client, auth_headers, quote, 'accept')
    invoice = _convert(client, auth_headers, quote)['invoice']

    # The customer is billed what they were quoted, in the currency they were quoted
    # it in, at the rate the quote was struck at.
    assert invoice['currency'] == "EUR"
    assert Decimal(invoice['exchange_rate']) == Decimal("1.25")
    assert Decimal(invoice['currency_total']) == Decimal("110.00")
    assert Decimal(invoice['total']) == Decimal("137.50")


# --- Deleting ----------------------------------------------------------------

def test_only_a_draft_can_be_deleted(client, auth_headers):
    draft = _create_quote(client, auth_headers)
    response = client.delete(f"/api/quotes/{draft['id']}", headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['message'] == "Quote deleted"
    assert client.get(f"/api/quotes/{draft['id']}", headers=auth_headers).status_code == 404

    # A sent quote is what the customer is holding, so it is cancelled instead.
    sent = _create_quote(client, auth_headers)
    _step(client, auth_headers, sent, 'send')
    response = client.delete(f"/api/quotes/{sent['id']}", headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "is sent" in message
    assert "cancel it instead" in message
    assert client.get(f"/api/quotes/{sent['id']}", headers=auth_headers).status_code == 200


# --- Listing -----------------------------------------------------------------

def test_the_list_filters_by_status_customer_and_search(client, auth_headers):
    first = _create_quote(client, auth_headers, customer="Alice", unit_price="10.00")
    second = _create_quote(client, auth_headers, customer="Bob", unit_price="20.00")
    _step(client, auth_headers, second, 'send')

    payload = client.get('/api/quotes', headers=auth_headers).get_json()
    assert set(payload) == {"quotes", "total", "pages", "current_page", "per_page"}
    # Newest first: the offer just written is the one being worked on.
    assert [quote['quote_number'] for quote in payload['quotes']] == ["QUO-0002", "QUO-0001"]
    assert payload['per_page'] == 10

    response = client.get('/api/quotes?status=sent', headers=auth_headers)
    assert [quote['quote_number'] for quote in response.get_json()['quotes']] == ["QUO-0002"]

    response = client.get('/api/quotes?status=draft,sent', headers=auth_headers)
    assert response.get_json()['total'] == 2

    response = client.get(f'/api/quotes?customer_id={_customer("Bob").id}',
                          headers=auth_headers)
    assert [quote['quote_number'] for quote in response.get_json()['quotes']] == ["QUO-0002"]

    # `q` matches the number off the document or the name of the customer it is for.
    response = client.get('/api/quotes?q=0001', headers=auth_headers)
    assert [quote['quote_number'] for quote in response.get_json()['quotes']] == ["QUO-0001"]

    response = client.get('/api/quotes?q=Bob', headers=auth_headers)
    assert [quote['quote_number'] for quote in response.get_json()['quotes']] == ["QUO-0002"]

    response = client.get('/api/quotes?q=Chandler', headers=auth_headers)
    assert response.get_json()['total'] == 0

    # The page size is clamped rather than obeyed blindly.
    assert client.get('/api/quotes?per_page=1000',
                      headers=auth_headers).get_json()['per_page'] == 200
    paged = client.get('/api/quotes?per_page=1', headers=auth_headers).get_json()
    assert paged['pages'] == 2
    assert len(paged['quotes']) == 1
    assert first['id'] != second['id']


# --- The printed document ----------------------------------------------------

def test_a_quote_can_be_downloaded_as_a_pdf(client, auth_headers):
    quote = _create_quote(client, auth_headers)

    response = client.get(f"/api/quotes/{quote['id']}/pdf", headers=auth_headers)

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'application/pdf'
    assert response.data.startswith(b'%PDF')
    assert 'QUO-0001' in response.headers['Content-Disposition']


# --- Who may do this ---------------------------------------------------------

def test_a_member_without_the_quotes_permission_can_read_but_not_write(client, auth_headers):
    quote = _create_quote(client, auth_headers)

    headers = member_headers(client)
    member = User.query.filter_by(username='member').one()
    # Everything except quotes: reading the ledger is what every signed-in person
    # does, and the permission decides who may change it.
    member.set_permissions(['invoices', 'customers'])
    db.session.commit()

    assert client.get('/api/quotes', headers=headers).status_code == 200
    assert client.get(f"/api/quotes/{quote['id']}", headers=headers).status_code == 200

    response = client.post('/api/quotes', json={
        "customer_id": _customer("Alice").id,
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_price": "100.00",
            "account_id": _account("4000").id,
        }],
    }, headers=headers)
    assert response.status_code == 403
    assert response.get_json()['error'] == "module_forbidden"
    assert response.get_json()['module'] == "quotes"

    response = client.post(f"/api/quotes/{quote['id']}/send", headers=headers)
    assert response.status_code == 403
    assert response.get_json()['error'] == "module_forbidden"

    # Neither refusal changed anything.
    detail = client.get(f"/api/quotes/{quote['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "draft"
    assert Quote.query.count() == 1
