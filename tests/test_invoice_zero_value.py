"""Zero-value invoices, issued for documentation purposes.

A $0 invoice has no financial impact, but it still has to be usable end to end:
it must be postable (with zero-priced lines or with no lines at all), it follows
the normal status flow (draft -> approved -> sent -> paid) so the user completes
it explicitly, and it never creates a general ledger entry.
"""
from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry
from backend.models.settings import Settings
from backend.services.invoice_service import mark_invoice_paid, post_invoice, send_invoice


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        db.session.add(Settings(business_name="Test Business"))
        db.session.add_all([
            Account(name="Accounts Receivable", code="1200", type="Asset", subtype="Accounts Receivable"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
        ])
        db.session.add(Customer(name="Documentation Customer"))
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
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def _draft_invoice(notes=None):
    """A draft invoice for the seeded customer, with no lines yet."""
    invoice = Invoice(
        customer_id=Customer.query.first().id,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
        status='draft',
        notes=notes,
    )
    db.session.add(invoice)
    db.session.commit()
    return invoice


def _add_line(invoice, unit_price):
    line = InvoiceLine(
        invoice_id=invoice.id,
        description="Warranty replacement",
        quantity=Decimal('1.00'),
        unit_price=unit_price,
        account_id=Account.query.filter_by(code="4000").first().id,
    )
    db.session.add(line)
    db.session.commit()
    return line


def _journal_entry(invoice):
    return JournalEntry.query.filter_by(source_module="INV", source_id=invoice.id).first()


def test_zero_value_invoice_is_approved_without_a_journal_entry(app):
    with app.app_context():
        invoice = _draft_invoice()
        _add_line(invoice, Decimal('0.00'))
        assert invoice.total == Decimal('0.00')

        posted = post_invoice(invoice.id)
        db.session.commit()

        # Approval is the posting step; the invoice is not sent or completed for you.
        assert posted.status == 'approved'
        assert posted.balance == Decimal('0.00')
        # Nothing was owed, so the customer is not carrying a receivable.
        assert posted.customer.balance == Decimal('0.00')
        # A zero-value invoice has no financial impact: no ledger entry at all.
        assert _journal_entry(posted) is None


def test_zero_value_invoice_can_be_completed_after_posting(app):
    with app.app_context():
        invoice = _draft_invoice()
        _add_line(invoice, Decimal('0.00'))
        posted = post_invoice(invoice.id)
        db.session.commit()

        sent = send_invoice(posted.id)
        db.session.commit()
        assert sent.status == 'sent'

        paid = mark_invoice_paid(posted.id)
        db.session.commit()

        assert paid.status == 'paid'
        assert paid.balance == Decimal('0.00')
        assert _journal_entry(paid) is None


def test_zero_value_invoice_without_lines_can_be_posted_and_completed(app):
    with app.app_context():
        invoice = _draft_invoice(notes="Free of charge - documentation only")
        assert not invoice.lines

        posted = post_invoice(invoice.id)
        db.session.commit()
        assert posted.status == 'approved'
        assert posted.total == Decimal('0.00')
        assert _journal_entry(posted) is None

        send_invoice(posted.id)
        db.session.commit()

        paid = mark_invoice_paid(posted.id)
        db.session.commit()
        assert paid.status == 'paid'


def test_valued_invoice_cannot_be_completed_without_a_payment(app):
    with app.app_context():
        invoice = _draft_invoice()
        _add_line(invoice, Decimal('250.00'))
        posted = post_invoice(invoice.id)
        db.session.commit()
        assert posted.balance == Decimal('250.00')

        # F-22: `paid` follows from recorded money, never from a balance that
        # merely reads zero, so a valued invoice is completed by a payment only.
        with pytest.raises(ValueError, match="record a payment"):
            mark_invoice_paid(posted.id)


def test_draft_invoice_cannot_be_completed(app):
    with app.app_context():
        invoice = _draft_invoice()
        _add_line(invoice, Decimal('0.00'))

        with pytest.raises(ValueError, match="Only a posted invoice can be completed"):
            mark_invoice_paid(invoice.id)


def test_valued_invoice_still_posts_a_balanced_journal_entry(app):
    with app.app_context():
        invoice = _draft_invoice()
        _add_line(invoice, Decimal('250.00'))

        posted = post_invoice(invoice.id)
        db.session.commit()

        assert posted.status == 'approved'
        assert posted.balance == Decimal('250.00')

        entry = _journal_entry(posted)
        assert entry is not None
        assert entry.is_balanced()
        assert sum(line.debit for line in entry.lines) == Decimal('250.00')


def test_editing_a_posted_invoice_to_zero_clears_its_journal_entry(app):
    with app.app_context():
        invoice = _draft_invoice()
        line = _add_line(invoice, Decimal('100.00'))
        posted = post_invoice(invoice.id)
        db.session.commit()
        assert _journal_entry(posted) is not None

        line.unit_price = Decimal('0.00')
        db.session.commit()

        assert posted.total == Decimal('0.00')
        assert posted.balance == Decimal('0.00')
        assert _journal_entry(posted) is None


def test_post_and_mark_paid_endpoints_complete_a_zero_value_invoice(client, auth_headers, app):
    with app.app_context():
        customer_id = Customer.query.first().id
        account_id = Account.query.filter_by(code="4000").first().id

    response = client.post('/api/invoices', json={
        "customer_id": customer_id,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "notes": "Documentation only",
        "lines": [
            {
                "description": "Free of charge",
                "quantity": 1,
                "unit_price": 0,
                "account_id": account_id,
                "tax_ids": [],
            }
        ],
    }, headers=auth_headers)
    assert response.status_code == 201
    created = response.get_json()
    assert float(created['total']) == 0.0
    assert created['status'] == 'draft'

    response = client.post(f"/api/invoices/{created['id']}/post", headers=auth_headers)
    assert response.status_code == 200
    posted = response.get_json()
    assert posted['status'] == 'approved'
    assert float(posted['balance']) == 0.0

    response = client.post(f"/api/invoices/{created['id']}/send", headers=auth_headers)
    assert response.status_code == 200
    sent = response.get_json()
    assert sent['status'] == 'sent'

    response = client.post(f"/api/invoices/{created['id']}/mark-paid", headers=auth_headers)
    assert response.status_code == 200
    paid = response.get_json()
    assert paid['status'] == 'paid'
    assert float(paid['balance']) == 0.0

    with app.app_context():
        assert JournalEntry.query.filter_by(source_module="INV", source_id=created['id']).first() is None


def test_mark_paid_endpoint_rejects_an_outstanding_invoice(client, auth_headers, app):
    with app.app_context():
        customer_id = Customer.query.first().id
        account_id = Account.query.filter_by(code="4000").first().id

    created = client.post('/api/invoices', json={
        "customer_id": customer_id,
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
    }, headers=auth_headers).get_json()
    client.post(f"/api/invoices/{created['id']}/post", headers=auth_headers)

    response = client.post(f"/api/invoices/{created['id']}/mark-paid", headers=auth_headers)
    assert response.status_code == 400
    assert "record a payment" in response.get_json()['message']

    # The invoice is untouched by the rejected request.
    detail = client.get(f"/api/invoices/{created['id']}", headers=auth_headers).get_json()
    assert detail['status'] == 'approved'
    assert float(detail['balance']) == 100.0
