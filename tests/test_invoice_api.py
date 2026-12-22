from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.invoice import Invoice
from backend.models.item import Item
from backend.models.settings import Settings
from backend.models.tax import Tax


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True

@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        # Seed settings for tax calculation
        db.session.add(Settings(business_name="Test Biz"))
        # Seed an account for invoice lines
        db.session.add(Account(name="Sales", code="4000", type="Revenue"))
        # Seed a tax
        db.session.add(Tax(name="Tax", rate=0.10))
        # Seed a customer
        db.session.add(Customer(name="Test Customer", email="test@example.com"))
        db.session.commit()
        yield app
        db.session.rollback()
        db.drop_all()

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

def test_create_invoice(client, auth_headers, app):
    with app.app_context():
        customer_id = Customer.query.first().id
        account_id = Account.query.first().id
        tax_id = Tax.query.first().id
    
    data = {
        "customer_id": customer_id,
        "invoice_number": "INV-001",
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [
            {
                "description": "Consulting",
                "quantity": 10,
                "unit_price": 100,
                "account_id": account_id,
                "tax_ids": [tax_id]
            }
        ]
    }
    response = client.post('/api/invoices', json=data, headers=auth_headers)
    if response.status_code != 201:
        print(response.get_json())
    assert response.status_code == 201
    json_data = response.get_json()
    assert json_data['invoice_number'] == "INV-001"
    # subtotal = 10 * 100 = 1000
    # tax = 1000 * 0.10 = 100
    # total = 1100
    assert float(json_data['subtotal']) == 1000.0
    assert float(json_data['tax']) == 100.0
    assert float(json_data['total']) == 1100.0
    assert len(json_data['lines']) == 1
    assert float(json_data['lines'][0]['line_total']) == 1000.0

def test_get_invoices_pagination_and_filtering(client, auth_headers, app):
    with app.app_context():
        customer = Customer.query.first()
        for i in range(15):
            inv = Invoice(
                customer_id=customer.id,
                invoice_number=f"INV-{i:03d}",
                issue_date=date.today(),
                due_date=date.today() + timedelta(days=30),
                status='draft' if i % 2 == 0 else 'sent'
            )
            db.session.add(inv)
        db.session.commit()
    
    # Page 1
    response = client.get('/api/invoices?page=1&per_page=10', headers=auth_headers)
    assert response.status_code == 200
    json_data = response.get_json()
    assert len(json_data['invoices']) == 10
    assert json_data['total'] == 15
    
    # Filter by status
    response = client.get('/api/invoices?status=sent', headers=auth_headers)
    assert response.status_code == 200
    json_data = response.get_json()
    assert all(inv['status'] == 'sent' for inv in json_data['invoices'])
    
    # Filter by invoice number
    response = client.get('/api/invoices?invoice_number=INV-005', headers=auth_headers)
    assert response.status_code == 200
    json_data = response.get_json()
    assert len(json_data['invoices']) == 1
    assert json_data['invoices'][0]['invoice_number'] == "INV-005"

def test_get_invoices_sorted_by_number_and_multiple_statuses(client, auth_headers, app):
    with app.app_context():
        customer = Customer.query.first()
        for number, status in [
            ("INV-0010", "paid"),
            ("INV-0002", "sent"),
            ("INV-0001", "draft"),
            ("INV-0003", "cancelled"),
            ("INV-0004", "overdue"),
        ]:
            db.session.add(Invoice(
                customer_id=customer.id,
                invoice_number=number,
                issue_date=date.today(),
                due_date=date.today() + timedelta(days=30),
                status=status
            ))
        db.session.commit()

    # The list is always ordered by invoice number, so it does not reshuffle
    # when an invoice changes status.
    response = client.get('/api/invoices', headers=auth_headers)
    assert response.status_code == 200
    numbers = [inv['invoice_number'] for inv in response.get_json()['invoices']]
    assert numbers == ["INV-0001", "INV-0002", "INV-0003", "INV-0004", "INV-0010"]

    # A comma separated list asks for a group of statuses in one request.
    response = client.get('/api/invoices?status=draft,sent,overdue', headers=auth_headers)
    assert response.status_code == 200
    statuses = [inv['status'] for inv in response.get_json()['invoices']]
    assert statuses == ["draft", "sent", "overdue"]

def test_status_cannot_be_set_through_an_update(client, auth_headers, app):
    """F-02: `status` is owned by the lifecycle endpoints, not by an update."""
    with app.app_context():
        customer = Customer.query.first()
        inv = Invoice(
            customer_id=customer.id,
            invoice_number="INV-UPDATE",
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=30)
        )
        db.session.add(inv)
        db.session.commit()
        invoice_id = inv.id

    response = client.put(f'/api/invoices/{invoice_id}', json={"status": "sent"},
                          headers=auth_headers)
    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()['message']

    # The refused update changed nothing.
    detail = client.get(f'/api/invoices/{invoice_id}', headers=auth_headers).get_json()
    assert detail['status'] == "draft"

def test_invoice_notes_round_trip(client, auth_headers, app):
    with app.app_context():
        customer_id = Customer.query.first().id
        account_id = Account.query.first().id

    notes = "Thanks for your business!\nPayment due within 30 days."

    data = {
        "customer_id": customer_id,
        "invoice_number": "INV-NOTES",
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "notes": notes,
        "lines": [
            {
                "description": "Consulting",
                "quantity": 1,
                "unit_price": 100,
                "account_id": account_id,
            }
        ],
    }
    response = client.post('/api/invoices', json=data, headers=auth_headers)
    assert response.status_code == 201
    json_data = response.get_json()
    assert json_data['notes'] == notes
    invoice_id = json_data['id']

    # Notes are persisted and returned by the detail endpoint
    response = client.get(f'/api/invoices/{invoice_id}', headers=auth_headers)
    assert response.status_code == 200
    assert response.get_json()['notes'] == notes

    # Notes can be edited afterwards
    response = client.put(
        f'/api/invoices/{invoice_id}',
        json={"notes": "Updated payment terms."},
        headers=auth_headers,
    )
    assert response.status_code == 200
    assert response.get_json()['notes'] == "Updated payment terms."

    # Notes are optional: an invoice created without them has no notes
    data.pop('notes')
    data['invoice_number'] = "INV-NO-NOTES"
    response = client.post('/api/invoices', json=data, headers=auth_headers)
    assert response.status_code == 201
    assert response.get_json()['notes'] is None


def test_delete_invoice(client, auth_headers, app):
    with app.app_context():
        customer = Customer.query.first()
        inv = Invoice(
            customer_id=customer.id,
            invoice_number="INV-DELETE",
            issue_date=date.today(),
            due_date=date.today() + timedelta(days=30)
        )
        db.session.add(inv)
        db.session.commit()
        invoice_id = inv.id
        
    response = client.delete(f'/api/invoices/{invoice_id}', headers=auth_headers)
    assert response.status_code == 200
    
    response = client.get(f'/api/invoices/{invoice_id}', headers=auth_headers)
    assert response.status_code == 404

def test_create_invoice_missing_data(client, auth_headers):
    data = {
        "invoice_number": "INV-MISSING"
    }
    response = client.post('/api/invoices', json=data, headers=auth_headers)
    assert response.status_code == 400
    json_data = response.get_json()
    # Marshmallow returns error for required fields
    assert 'customer_id' in json_data
    assert 'issue_date' in json_data
    assert 'due_date' in json_data


# --- Item tax pre-fill / override behaviour on invoice lines ---

def _create_taxed_item(app, name="Taxed Service"):
    """Create an item whose sales tax is inherited by invoice lines."""
    with app.app_context():
        account = Account.query.filter_by(code="4000").first()
        tax = Tax.query.first()
        item = Item(
            name=name,
            description="Consulting",
            price=Decimal('100.00'),
            income_account=account,
            sales_taxes=[tax],
        )
        db.session.add(item)
        db.session.commit()
        return {"item_id": item.id, "account_id": account.id,
                "tax_id": tax.id, "customer_id": Customer.query.first().id}


def _invoice_payload(ids, invoice_number, tax_ids, line_id=None):
    line = {
        "item_id": ids["item_id"],
        "description": "Consulting",
        "quantity": 1,
        "unit_price": 100,
        "account_id": ids["account_id"],
    }
    if tax_ids is not None:
        line["tax_ids"] = tax_ids
    if line_id is not None:
        line["id"] = line_id
    return {
        "customer_id": ids["customer_id"],
        "invoice_number": invoice_number,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [line],
    }


def test_line_taxes_inherited_from_item_when_omitted(client, auth_headers, app):
    ids = _create_taxed_item(app)

    response = client.post('/api/invoices',
                           json=_invoice_payload(ids, "INV-TAX-INHERIT", tax_ids=None),
                           headers=auth_headers)
    assert response.status_code == 201
    json_data = response.get_json()
    assert [t["id"] for t in json_data["lines"][0]["taxes"]] == [ids["tax_id"]]
    assert float(json_data["tax"]) == 10.0


def test_line_taxes_cleared_on_create_are_not_refilled_from_item(client, auth_headers, app):
    ids = _create_taxed_item(app)

    # The UI always sends tax_ids, and an empty list means "no taxes on this line".
    response = client.post('/api/invoices',
                           json=_invoice_payload(ids, "INV-TAX-CLEAR", tax_ids=[]),
                           headers=auth_headers)
    assert response.status_code == 201
    json_data = response.get_json()
    assert json_data["lines"][0]["taxes"] == []
    assert float(json_data["tax"]) == 0.0
    assert float(json_data["total"]) == 100.0


def test_line_taxes_cleared_on_update_are_not_refilled_from_item(client, auth_headers, app):
    ids = _create_taxed_item(app)

    response = client.post('/api/invoices',
                           json=_invoice_payload(ids, "INV-TAX-UPDATE", tax_ids=[ids["tax_id"]]),
                           headers=auth_headers)
    assert response.status_code == 201
    created = response.get_json()
    assert float(created["tax"]) == 10.0

    # Unticking the tax in the UI re-saves the loaded invoice with an empty tax_ids list.
    response = client.put(
        f'/api/invoices/{created["id"]}',
        json=_invoice_payload(ids, "INV-TAX-UPDATE", tax_ids=[], line_id=created["lines"][0]["id"]),
        headers=auth_headers,
    )
    assert response.status_code == 200
    updated = response.get_json()
    assert updated["lines"][0]["taxes"] == []
    assert float(updated["tax"]) == 0.0
    assert float(updated["total"]) == 100.0


def _create_draft_invoice_for_posting(app, client, auth_headers, invoice_number):
    """Create a draft invoice that can be approved, i.e. with an A/R account available."""
    with app.app_context():
        if not Account.query.filter_by(subtype="Accounts Receivable").first():
            db.session.add(Account(
                name="Accounts Receivable",
                code="1200",
                type="Asset",
                subtype="Accounts Receivable",
            ))
            db.session.commit()
        customer_id = Customer.query.first().id
        account_id = Account.query.filter_by(code="4000").first().id

    response = client.post('/api/invoices', json={
        "customer_id": customer_id,
        "invoice_number": invoice_number,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [
            {
                "description": "Consulting",
                "quantity": 1,
                "unit_price": 100,
                "account_id": account_id,
                "tax_ids": [],
            }
        ],
    }, headers=auth_headers)
    assert response.status_code == 201
    return response.get_json()


def test_send_endpoint_moves_an_approved_invoice_to_sent(client, auth_headers, app):
    created = _create_draft_invoice_for_posting(app, client, auth_headers, "INV-SEND-API")
    assert created['status'] == 'draft'

    approved = client.post(f"/api/invoices/{created['id']}/post", headers=auth_headers)
    assert approved.status_code == 200
    assert approved.get_json()['status'] == 'approved'

    response = client.post(f"/api/invoices/{created['id']}/send", headers=auth_headers)
    assert response.status_code == 200
    sent = response.get_json()
    assert sent['status'] == 'sent'
    assert float(sent['balance']) == 100.0


def test_send_endpoint_rejects_a_draft_invoice(client, auth_headers, app):
    created = _create_draft_invoice_for_posting(app, client, auth_headers, "INV-SEND-DRAFT")

    response = client.post(f"/api/invoices/{created['id']}/send", headers=auth_headers)
    assert response.status_code == 400
    assert "Only an approved invoice can be sent" in response.get_json()['message']

    # The rejected request left the invoice untouched.
    detail = client.get(f"/api/invoices/{created['id']}", headers=auth_headers).get_json()
    assert detail['status'] == 'draft'
