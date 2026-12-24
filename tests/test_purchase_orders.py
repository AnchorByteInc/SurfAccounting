"""Purchase orders: a commitment to buy that is not money yet (M-14).

The purchasing side had the same hole as the selling side: a bill could be recorded
once it arrived, but there was no way to commit to buying anything. These tests pin
down the document that replaces that: it numbers itself in its own series, it is
priced exactly as a bill is, it posts nothing, and a received order converts once
into the draft bill it becomes.

The one thing an order does that a quote does not is invent a bill number. A bill
normally carries the number the vendor printed on it; a bill this application raises
from an order has no such paper, so the tests also pin down that the generated number
cannot collide with the bills that were entered by hand.

The assertions are deliberately about the ledger as well as the API: an order that
quietly raised a payable, or a conversion that posted a bill nobody approved, would
be the failure this feature exists to avoid.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.bill import Bill
from backend.models.journal import JournalEntry
from backend.models.purchase_order import PurchaseOrder
from backend.models.tax import Tax
from backend.models.user import User
from backend.models.vendor import Vendor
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
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Expenses", code="5000", type="Expense", subtype="Expense"),
        ])
        db.session.add(Tax(name="GST", rate=Decimal('0.10')))
        db.session.add_all([Vendor(name="Paper Co"), Vendor(name="Ink Ltd")])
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


def _vendor(name="Paper Co"):
    return Vendor.query.filter_by(name=name).one()


def _tax():
    return Tax.query.filter_by(name="GST").one()


def _create_order(client, headers, vendor="Paper Co", unit_cost="100.00", quantity=1,
                  tax=True, lines=True, **extra):
    """Create a draft purchase order through the API and return its payload."""
    payload = {
        "vendor_id": _vendor(vendor).id,
        "notes": "Deliver to the back door",
        "terms": "Net 30",
        "lines": [{
            "description": "Paper",
            "quantity": quantity,
            "unit_cost": unit_cost,
            "account_id": _account("5000").id,
            "tax_ids": [_tax().id] if tax else [],
        }] if lines else [],
    }
    payload.update(extra)

    response = client.post('/api/purchase_orders', json=payload, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _step(client, headers, order, action):
    """Run one lifecycle step and return its payload, asserting it was allowed."""
    response = client.post(f"/api/purchase_orders/{order['id']}/{action}", headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _refused(client, headers, order, action):
    """Run one lifecycle step, asserting it was refused, and return the message."""
    response = client.post(f"/api/purchase_orders/{order['id']}/{action}", headers=headers)
    assert response.status_code == 400, response.get_json()
    return response.get_json()['message']


def _received_order(client, headers, **kwargs):
    """An order that has been sent and received, ready to be billed."""
    order = _create_order(client, headers, **kwargs)
    _step(client, headers, order, 'send')
    _step(client, headers, order, 'receive')
    return order


def _convert(client, headers, order):
    """Convert an order and return the whole response payload."""
    response = client.post(f"/api/purchase_orders/{order['id']}/convert", headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


# --- Numbering and pricing ---------------------------------------------------

def test_a_purchase_order_is_numbered_and_priced_from_its_lines(client, auth_headers):
    order = _create_order(client, auth_headers, unit_cost="100.00", quantity=2, tax=True)

    assert order['order_number'] == "PO-0001"
    assert order['status'] == "draft"
    assert Decimal(order['subtotal']) == Decimal("200.00")
    assert Decimal(order['tax']) == Decimal("20.00")
    assert Decimal(order['total']) == Decimal("220.00")
    assert order['currency'] == "USD"

    # The order dates itself, and an expected delivery date stays empty when nobody
    # knows one: "we do not know yet" is a real answer.
    assert order['order_date'] == date.today().isoformat()
    assert order['expected_date'] is None

    # An order is not money: nothing was posted and the vendor is owed nothing.
    assert JournalEntry.query.count() == 0
    assert _vendor("Paper Co").balance == Decimal("0.00")


def test_the_number_continues_on_the_second_order(client, auth_headers):
    first = _create_order(client, auth_headers)
    second = _create_order(client, auth_headers)

    assert first['order_number'] == "PO-0001"
    assert second['order_number'] == "PO-0002"

    # Ordering does not consume bill numbers.
    assert Bill.query.count() == 0


def test_a_draft_order_can_be_edited(client, auth_headers):
    order = _create_order(client, auth_headers)

    response = client.put(f"/api/purchase_orders/{order['id']}",
                          json={"notes": "Deliver to reception"}, headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['notes'] == "Deliver to reception"


def test_a_delivery_date_before_the_order_date_is_refused(client, auth_headers):
    yesterday = (date.today() - timedelta(days=1)).isoformat()
    response = client.post('/api/purchase_orders', json={
        "vendor_id": _vendor("Paper Co").id,
        "order_date": date.today().isoformat(),
        "expected_date": yesterday,
        "lines": [],
    }, headers=auth_headers)
    assert response.status_code == 400
    assert "Expected date cannot be before" in response.get_json()['expected_date'][0]

    # A partial update that moves only one date is checked against the stored other.
    order = _create_order(client, auth_headers)
    response = client.put(f"/api/purchase_orders/{order['id']}",
                          json={"expected_date": yesterday}, headers=auth_headers)
    assert response.status_code == 400
    assert "Expected date cannot be before" in response.get_json()['message']
    detail = client.get(f"/api/purchase_orders/{order['id']}",
                        headers=auth_headers).get_json()
    assert detail['expected_date'] is None


# --- The lifecycle -----------------------------------------------------------

def test_a_sent_order_cannot_be_edited(client, auth_headers):
    order = _create_order(client, auth_headers)
    assert _step(client, auth_headers, order, 'send')['status'] == "sent"

    response = client.put(f"/api/purchase_orders/{order['id']}",
                          json={"notes": "Something else"}, headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "is sent" in message
    # The refusal has to say why, not just no.
    assert "record of what was ordered" in message

    # The status is owned by the lifecycle endpoints, not by an update.
    response = client.put(f"/api/purchase_orders/{order['id']}",
                          json={"status": "received"}, headers=auth_headers)
    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()['message']

    # Neither refusal changed anything.
    detail = client.get(f"/api/purchase_orders/{order['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "sent"
    assert detail['notes'] == "Deliver to the back door"


def test_the_receive_transition_and_its_refusals(client, auth_headers):
    order = _create_order(client, auth_headers)
    # Goods can arrive before anybody recorded sending the order; both are allowed.
    assert _step(client, auth_headers, order, 'receive')['status'] == "received"

    # Receiving twice is not a transition.
    assert "is received" in _refused(client, auth_headers, order, 'receive')
    assert "is received" in _refused(client, auth_headers, order, 'send')

    cancelled = _create_order(client, auth_headers)
    _step(client, auth_headers, cancelled, 'cancel')
    assert "is cancelled" in _refused(client, auth_headers, cancelled, 'receive')

    # Nothing reached the books through any of it.
    assert Bill.query.count() == 0
    assert JournalEntry.query.count() == 0


def test_cancel_transitions_and_their_refusals(client, auth_headers):
    sent = _create_order(client, auth_headers)
    _step(client, auth_headers, sent, 'send')
    assert _step(client, auth_headers, sent, 'cancel')['status'] == "cancelled"

    assert "is cancelled" in _refused(client, auth_headers, sent, 'cancel')
    assert "is cancelled" in _refused(client, auth_headers, sent, 'send')

    # A received order is still open — the bill may not have arrived — so it can be
    # withdrawn as long as nothing was billed from it.
    received = _received_order(client, auth_headers)
    assert _step(client, auth_headers, received, 'cancel')['status'] == "cancelled"


# --- Converting --------------------------------------------------------------

def test_receiving_then_converting_produces_a_draft_bill(client, auth_headers):
    order = _received_order(client, auth_headers, unit_cost="150.00", quantity=2, tax=True)

    payload = _convert(client, auth_headers, order)
    converted, bill = payload['purchase_order'], payload['bill']

    assert converted['status'] == "converted"
    assert converted['bill_id'] == bill['id']
    assert converted['bill_number'] == bill['bill_number']
    assert converted['converted_at'] is not None

    # The bill is a draft: the same lines, at the same costs, with the same totals
    # the order was placed for.
    assert bill['status'] == "draft"
    assert bill['vendor_id'] == order['vendor_id']
    assert Decimal(bill['subtotal']) == Decimal(order['subtotal'])
    assert Decimal(bill['tax']) == Decimal(order['tax'])
    assert Decimal(bill['total']) == Decimal(order['total'])
    assert [line['description'] for line in bill['lines']] \
        == [line['description'] for line in order['lines']]
    assert Decimal(bill['lines'][0]['quantity']) == Decimal("2.00")
    assert Decimal(bill['lines'][0]['unit_cost']) == Decimal("150.00")
    assert [tax['name'] for tax in bill['lines'][0]['taxes']] == ["GST"]
    assert bill['lines'][0]['account_id'] == _account("5000").id

    # The link is kept on both sides, so "where did this bill come from?" has an
    # answer and so does "what did PO-0001 become?".
    assert db.session.get(Bill, bill['id']).purchase_orders[0].id == order['id']

    # Nothing was posted: a draft bill is not a payable yet, so the ledger and the
    # vendor are untouched until somebody posts it.
    assert JournalEntry.query.count() == 0
    assert _vendor("Paper Co").balance == Decimal("0.00")


def test_the_generated_bill_is_numbered_from_the_bill_series(client, auth_headers):
    first = _convert(client, auth_headers, _received_order(client, auth_headers))
    second = _convert(client, auth_headers, _received_order(client, auth_headers))

    # A bill this application raised itself has no vendor number to carry, so it
    # invents one from its own series.
    assert first['bill']['bill_number'] == "BILL-0001"
    assert second['bill']['bill_number'] == "BILL-0002"


def test_a_generated_bill_number_continues_past_a_bill_entered_by_hand(client, auth_headers):
    # A bill that arrived with a number which happens to look like ours must not be
    # handed out a second time: the counter is seeded from what already exists.
    db.session.add(Bill(
        vendor_id=_vendor("Ink Ltd").id,
        bill_number="BILL-0007",
        issue_date=date.today(),
        due_date=date.today(),
    ))
    db.session.commit()

    payload = _convert(client, auth_headers, _received_order(client, auth_headers))

    assert payload['bill']['bill_number'] == "BILL-0008"
    assert Bill.query.filter_by(bill_number="BILL-0007").count() == 1


def test_converting_the_same_order_twice_is_refused(client, auth_headers):
    order = _received_order(client, auth_headers)
    _convert(client, auth_headers, order)

    response = client.post(f"/api/purchase_orders/{order['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    assert "has been converted into bill" in response.get_json()['message']

    # One order, one bill.
    assert Bill.query.count() == 1


def test_converting_a_draft_order_is_refused(client, auth_headers):
    order = _create_order(client, auth_headers)

    response = client.post(f"/api/purchase_orders/{order['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "is draft" in message
    # The message has to tell the user what to do instead of just refusing.
    assert "Receive it first" in message

    assert Bill.query.count() == 0
    detail = client.get(f"/api/purchase_orders/{order['id']}", headers=auth_headers).get_json()
    assert detail['status'] == "draft"


def test_converting_a_sent_but_unreceived_order_is_refused(client, auth_headers):
    order = _create_order(client, auth_headers)
    _step(client, auth_headers, order, 'send')

    response = client.post(f"/api/purchase_orders/{order['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    assert "is sent" in response.get_json()['message']
    assert Bill.query.count() == 0


def test_an_order_with_no_lines_cannot_be_converted(client, auth_headers):
    order = _received_order(client, auth_headers, lines=False)

    response = client.post(f"/api/purchase_orders/{order['id']}/convert", headers=auth_headers)
    assert response.status_code == 400
    assert "no lines" in response.get_json()['message']
    assert Bill.query.count() == 0


def test_a_converted_order_is_frozen(client, auth_headers):
    order = _received_order(client, auth_headers)
    _convert(client, auth_headers, order)

    # The bill carries the same lines, so nothing about the order may change any
    # more: two documents describing one purchase differently is the failure here.
    for action in ('send', 'receive', 'cancel'):
        assert "has been converted into bill" in _refused(client, auth_headers, order, action)

    response = client.put(f"/api/purchase_orders/{order['id']}",
                          json={"notes": "Too late"}, headers=auth_headers)
    assert response.status_code == 400
    assert "is converted" in response.get_json()['message']

    response = client.delete(f"/api/purchase_orders/{order['id']}", headers=auth_headers)
    assert response.status_code == 400
    assert "is converted" in response.get_json()['message']


# --- Deleting ----------------------------------------------------------------

def test_only_a_draft_can_be_deleted(client, auth_headers):
    draft = _create_order(client, auth_headers)
    response = client.delete(f"/api/purchase_orders/{draft['id']}", headers=auth_headers)
    assert response.status_code == 200, response.get_json()
    assert response.get_json()['message'] == "Purchase order deleted"
    assert client.get(f"/api/purchase_orders/{draft['id']}",
                      headers=auth_headers).status_code == 404

    # A sent order is what the vendor is working to, so it is cancelled instead.
    sent = _create_order(client, auth_headers)
    _step(client, auth_headers, sent, 'send')
    response = client.delete(f"/api/purchase_orders/{sent['id']}", headers=auth_headers)
    assert response.status_code == 400
    message = response.get_json()['message']
    assert "is sent" in message
    assert "cancel it instead" in message
    assert client.get(f"/api/purchase_orders/{sent['id']}",
                      headers=auth_headers).status_code == 200


# --- Listing -----------------------------------------------------------------

def test_the_list_filters_by_status_vendor_and_search(client, auth_headers):
    _create_order(client, auth_headers, vendor="Paper Co", unit_cost="10.00")
    second = _create_order(client, auth_headers, vendor="Ink Ltd", unit_cost="20.00")
    _step(client, auth_headers, second, 'send')

    payload = client.get('/api/purchase_orders', headers=auth_headers).get_json()
    assert set(payload) == {
        "purchase_orders", "total", "pages", "current_page", "per_page",
    }
    # Newest first: the order just written is the one being worked on.
    assert [order['order_number'] for order in payload['purchase_orders']] == ["PO-0002", "PO-0001"]
    assert payload['per_page'] == 10

    response = client.get('/api/purchase_orders?status=sent', headers=auth_headers)
    assert [order['order_number'] for order in response.get_json()['purchase_orders']] == ["PO-0002"]

    response = client.get('/api/purchase_orders?status=draft,sent', headers=auth_headers)
    assert response.get_json()['total'] == 2

    response = client.get(f'/api/purchase_orders?vendor_id={_vendor("Ink Ltd").id}',
                          headers=auth_headers)
    assert [order['order_number'] for order in response.get_json()['purchase_orders']] == ["PO-0002"]

    # `q` matches the number off the document or the name of the vendor it is with.
    response = client.get('/api/purchase_orders?q=0001', headers=auth_headers)
    assert [order['order_number'] for order in response.get_json()['purchase_orders']] == ["PO-0001"]

    response = client.get('/api/purchase_orders?q=Ink', headers=auth_headers)
    assert [order['order_number'] for order in response.get_json()['purchase_orders']] == ["PO-0002"]

    response = client.get('/api/purchase_orders?q=Stationery', headers=auth_headers)
    assert response.get_json()['total'] == 0

    # The page size is clamped rather than obeyed blindly.
    assert client.get('/api/purchase_orders?per_page=1000',
                      headers=auth_headers).get_json()['per_page'] == 200
    paged = client.get('/api/purchase_orders?per_page=1', headers=auth_headers).get_json()
    assert paged['pages'] == 2
    assert len(paged['purchase_orders']) == 1


# --- The printed document ----------------------------------------------------

def test_a_purchase_order_can_be_downloaded_as_a_pdf(client, auth_headers):
    order = _create_order(client, auth_headers)

    response = client.get(f"/api/purchase_orders/{order['id']}/pdf", headers=auth_headers)

    assert response.status_code == 200
    assert response.headers['Content-Type'] == 'application/pdf'
    assert response.data.startswith(b'%PDF')
    assert 'PO-0001' in response.headers['Content-Disposition']


# --- Who may do this ---------------------------------------------------------

def test_a_member_without_the_purchase_orders_permission_can_read_but_not_write(
    client, auth_headers
):
    order = _create_order(client, auth_headers)

    headers = member_headers(client)
    member = User.query.filter_by(username='member').one()
    # Everything except purchase orders: reading the ledger is what every signed-in
    # person does, and the permission decides who may change it.
    member.set_permissions(['invoices', 'bills'])
    db.session.commit()

    assert client.get('/api/purchase_orders', headers=headers).status_code == 200
    assert client.get(f"/api/purchase_orders/{order['id']}", headers=headers).status_code == 200

    response = client.post('/api/purchase_orders', json={
        "vendor_id": _vendor("Paper Co").id,
        "lines": [{
            "description": "Paper",
            "quantity": 1,
            "unit_cost": "100.00",
            "account_id": _account("5000").id,
        }],
    }, headers=headers)
    assert response.status_code == 403
    assert response.get_json()['error'] == "module_forbidden"
    assert response.get_json()['module'] == "purchase_orders"

    response = client.post(f"/api/purchase_orders/{order['id']}/send", headers=headers)
    assert response.status_code == 403
    assert response.get_json()['error'] == "module_forbidden"

    # Neither refusal changed anything.
    detail = client.get(f"/api/purchase_orders/{order['id']}",
                        headers=auth_headers).get_json()
    assert detail['status'] == "draft"
    assert PurchaseOrder.query.count() == 1
