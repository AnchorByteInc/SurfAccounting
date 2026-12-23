"""The dashboard has to agree with the statements it summarises (F-14).

Its revenue tile used to be `SUM(invoices.total)` — drafts and sales tax included
— and its "net income" the difference of two such sums, so the P&L for the same
month said something else. Its six-month chart stepped back thirty days at a
time, which repeated a month and skipped another.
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
from backend.models.journal import JournalEntry, JournalEntryLine
from backend.models.vendor import Vendor
from backend.services import report_service
from backend.services.bill_service import post_bill
from backend.services.invoice_service import post_invoice


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True

@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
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


@pytest.fixture
def books(app):
    """A small set of books: opening cash, one posted sale, one posted bill, one draft."""
    with app.app_context():
        accounts = {
            'bank': Account(name="Bank", code="1000", type="Asset", subtype="Bank"),
            'ar': Account(name="Accounts Receivable", code="1200", type="Asset",
                          subtype="Accounts Receivable"),
            'ap': Account(name="Accounts Payable", code="2000", type="Liability",
                          subtype="Accounts Payable"),
            'equity': Account(name="Owner's Equity", code="3000", type="Equity"),
            'revenue': Account(name="Sales", code="4000", type="Revenue"),
            'expense': Account(name="Supplies", code="5000", type="Expense"),
        }
        db.session.add_all(accounts.values())
        db.session.flush()

        opening = JournalEntry(date=date.today(), memo="Initial balance")
        opening.lines = [
            JournalEntryLine(account_id=accounts['bank'].id, debit=Decimal('5000.00')),
            JournalEntryLine(account_id=accounts['equity'].id, credit=Decimal('5000.00')),
        ]
        db.session.add(opening)

        customer = Customer(name="Test Customer", email="test@example.com")
        vendor = Vendor(name="Test Vendor", email="vendor@example.com")
        db.session.add_all([customer, vendor])
        db.session.commit()

        invoice = Invoice(customer_id=customer.id, invoice_number="INV-001",
                          issue_date=date.today(), due_date=date.today())
        invoice.lines.append(InvoiceLine(description="Services", quantity=1,
                                         unit_price=Decimal('1000.00'),
                                         account_id=accounts['revenue'].id))

        bill = Bill(vendor_id=vendor.id, bill_number="BILL-001",
                    issue_date=date.today(), due_date=date.today())
        bill.lines.append(BillLine(description="Materials", quantity=1,
                                   unit_cost=Decimal('400.00'),
                                   account_id=accounts['expense'].id))

        # A draft is not money owed and not revenue: it must not move a tile.
        draft = Invoice(customer_id=customer.id, invoice_number="INV-002",
                        issue_date=date.today(), due_date=date.today())
        draft.lines.append(InvoiceLine(description="Not issued yet", quantity=1,
                                       unit_price=Decimal('999.00'),
                                       account_id=accounts['revenue'].id))

        db.session.add_all([invoice, bill, draft])
        db.session.commit()

        post_invoice(invoice.id)
        post_bill(bill.id)
        db.session.commit()

        return {'invoice_id': invoice.id, 'bill_id': bill.id, 'draft_id': draft.id}


def test_the_dashboard_metrics_come_from_the_ledger(client, auth_headers, books):
    response = client.get('/api/dashboard', headers=auth_headers)

    assert response.status_code == 200
    metrics = response.get_json()['metrics']

    assert metrics['revenue'] == '1000.00'
    assert metrics['expenses'] == '400.00'
    assert metrics['net_income'] == '600.00'
    assert metrics['outstanding_ar'] == '1000.00'
    assert metrics['outstanding_ap'] == '400.00'
    assert metrics['cash_balance'] == '5000.00'


def test_the_dashboard_agrees_with_the_income_statement(client, auth_headers, books, app):
    response = client.get('/api/dashboard', headers=auth_headers)
    metrics = response.get_json()['metrics']

    with app.app_context():
        month = report_service.get_income_statement(
            report_service.month_start(date.today()), report_service.month_end(date.today())
        )

    assert metrics['revenue'] == month['total_revenue']
    assert metrics['expenses'] == month['total_expenses']
    assert metrics['net_income'] == month['net_income']


def test_the_dashboard_agrees_with_the_aging_reports(client, auth_headers, books, app):
    response = client.get('/api/dashboard', headers=auth_headers)
    metrics = response.get_json()['metrics']

    with app.app_context():
        ar = report_service.get_ar_aging(date.today())
        ap = report_service.get_ap_aging(date.today())

    assert metrics['outstanding_ar'] == ar['summary']['total']
    assert metrics['outstanding_ap'] == ap['summary']['total']


def test_the_six_month_chart_walks_real_calendar_months(app):
    """The old fixed thirty-day step repeated December and skipped February."""
    with app.app_context():
        rows = report_service.get_monthly_activity(date(2026, 3, 15), months=6)

    assert [row['month'] for row in rows] == [
        'Oct 2025', 'Nov 2025', 'Dec 2025', 'Jan 2026', 'Feb 2026', 'Mar 2026',
    ]
    # Every month appears exactly once, and the window ends on the current one.
    assert len({row['month'] for row in rows}) == 6
    assert rows[-1]['end_date'] == '2026-03-31'


def test_the_dashboard_still_answers_on_empty_books(client, auth_headers, app):
    response = client.get('/api/dashboard', headers=auth_headers)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['metrics']['revenue'] == '0.00'
    assert len(payload['monthly_data']) == 6
