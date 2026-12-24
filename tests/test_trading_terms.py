"""The terms a customer or vendor trades on: how long they may take to pay, and
how much they may owe at once (M-16).

Two controls, and both are about a *business* rather than a person:

* **Payment terms** decide when a document falls due. They are set once per
  counterparty (or once for the installation), so a due date follows from who the
  document is with instead of from a constant nobody can see.
* **A credit limit** is a ceiling, not a note: the posting that would take the
  counterparty past it is refused, an administrator may say otherwise
  deliberately, and a draft — which is not a receivable (F-07) — is never refused
  for it.

What is asserted about the refusal is its shape as much as the refusal itself,
because the screen acts on it: `error: credit_limit_exceeded` plus the limit, what
is already owed and what the posting would make it. A sentence alone would leave
the SPA string-matching prose to decide whether to offer an administrator the
override.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.bill import Bill
from backend.models.customer import Customer
from backend.models.invoice import Invoice
from backend.models.vendor import Vendor
from tests.auth_helpers import (
    MEMBER_PASSWORD,
    MEMBER_USERNAME,
    admin_headers,
    ensure_member,
    token_headers,
)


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


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def admin(client):
    return admin_headers(client)


@pytest.fixture
def member(client, app):
    """An ordinary member: they may post, but they may not override a limit."""
    ensure_member(client, app)
    return token_headers(client, MEMBER_USERNAME, MEMBER_PASSWORD)


@pytest.fixture
def books(app):
    """The accounts both sides of the ledger need, and a counterparty each."""
    with app.app_context():
        sales = Account(name='Sales', code='4000', type='Revenue')
        receivable = Account(name='A/R', code='1200', type='Asset',
                             subtype='Accounts Receivable')
        payable = Account(name='A/P', code='2000', type='Liability',
                          subtype='Accounts Payable')
        expense = Account(name='Rent', code='5300', type='Expense')
        cash = Account(name='Cash', code='1000', type='Asset', subtype='Cash')
        customer = Customer(name='Limited Co', credit_limit=Decimal('1000.00'))
        vendor = Vendor(name='Supplier Ltd', credit_limit=Decimal('500.00'))
        db.session.add_all([sales, receivable, payable, expense, cash, customer, vendor])
        db.session.commit()
        return {
            'sales_id': sales.id,
            'receivable_id': receivable.id,
            'payable_id': payable.id,
            'expense_id': expense.id,
            'cash_id': cash.id,
            'customer_id': customer.id,
            'vendor_id': vendor.id,
        }


def draft_invoice(client, headers, books, total='150.00', customer_id=None,
                  issue_date=None):
    """A draft invoice with one line worth `total`, saved but not posted."""
    response = client.post('/api/invoices', json={
        "customer_id": customer_id or books['customer_id'],
        "issue_date": issue_date or date.today().isoformat(),
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_price": total,
            "account_id": books['sales_id'],
        }],
    }, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def draft_bill(client, headers, books, total='150.00', vendor_id=None):
    """A draft bill with one line worth `total`, saved but not posted."""
    response = client.post('/api/bills', json={
        "vendor_id": vendor_id or books['vendor_id'],
        "bill_number": f"BILL-{date.today().isoformat()}-{total}",
        "issue_date": date.today().isoformat(),
        "lines": [{
            "description": "Rent",
            "quantity": 1,
            "unit_cost": total,
            "account_id": books['expense_id'],
        }],
    }, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def post(client, path, headers, override=False):
    """`POST` a lifecycle step, with or without the administrator's override."""
    query = '?override_credit_limit=true' if override else ''
    return client.post(f"{path}{query}", headers=headers)


def set_credit_limit(app, model, row_id, limit):
    """Change a counterparty's ceiling, and make the next request see it."""
    db.session.get(model, row_id).credit_limit = (
        None if limit is None else Decimal(limit)
    )
    db.session.commit()
    # The test client reuses this session, so expiring is what makes the next
    # request read the counterparty as it now stands.
    db.session.expire_all()


def set_payment_terms(app, model, row_id, days):
    """Change how long a counterparty may take to pay, for the same reason."""
    db.session.get(model, row_id).payment_terms_days = days
    db.session.commit()
    db.session.expire_all()


class TestInvoiceCreditLimit:
    def test_an_invoice_within_the_limit_is_posted(self, client, member, books):
        invoice = draft_invoice(client, member, books, total='400.00')
        response = post(client, f"/api/invoices/{invoice['id']}/post", member)
        assert response.status_code == 200, response.get_json()
        assert response.get_json()['status'] == 'approved'

    def test_a_posting_past_the_limit_is_refused(self, client, member, books):
        invoice = draft_invoice(client, member, books, total='1500.00')
        response = post(client, f"/api/invoices/{invoice['id']}/post", member)

        assert response.status_code == 400
        payload = response.get_json()
        assert payload['error'] == 'credit_limit_exceeded'
        assert Decimal(payload['credit_limit']['limit']) == Decimal('1000.00')
        assert Decimal(payload['credit_limit']['projected']) == Decimal('1500.00')
        assert 'credit limit' in payload['message']

    def test_a_refused_posting_leaves_the_invoice_a_draft(self, client, member, books, app):
        invoice = draft_invoice(client, member, books, total='1500.00')
        post(client, f"/api/invoices/{invoice['id']}/post", member)

        with app.app_context():
            assert db.session.get(Invoice, invoice['id']).status == 'draft'
        assert client.get('/api/reports/trial-balance',
                          headers=member).status_code == 200

    def test_a_draft_may_be_prepared_over_the_limit(self, client, member, books):
        """A draft is not a receivable (F-07), so it cannot breach a ceiling.

        Refusing it would only stop somebody preparing the document they are
        about to ask an administrator about.
        """
        invoice = draft_invoice(client, member, books, total='5000.00')
        assert invoice['status'] == 'draft'

    def test_the_limit_counts_what_is_already_owed(self, client, member, books):
        """The ceiling is on the balance, not on one document.

        An invoice of 600 fits under a limit of 1000 on its own; the second one
        does not, because the first is already owed.
        """
        first = draft_invoice(client, member, books, total='600.00')
        assert post(client, f"/api/invoices/{first['id']}/post", member).status_code == 200

        second = draft_invoice(client, member, books, total='600.00')
        response = post(client, f"/api/invoices/{second['id']}/post", member)
        assert response.status_code == 400
        assert response.get_json()['error'] == 'credit_limit_exceeded'

    def test_no_limit_means_no_refusal(self, client, member, books, app):
        set_credit_limit(app, Customer, books['customer_id'], None)
        invoice = draft_invoice(client, member, books, total='99999.00')
        response = post(client, f"/api/invoices/{invoice['id']}/post", member)
        assert response.status_code == 200, response.get_json()

    def test_an_administrator_may_post_it_anyway(self, client, admin, books, app):
        invoice = draft_invoice(client, admin, books, total='1500.00')
        response = post(client, f"/api/invoices/{invoice['id']}/post", admin,
                        override=True)
        assert response.status_code == 200, response.get_json()
        assert response.get_json()['status'] == 'approved'

        with app.app_context():
            assert db.session.get(Invoice, invoice['id']).status == 'approved'

    def test_a_member_asking_to_override_is_refused(self, client, member, books, app):
        """The flag asks; the role decides. A member cannot grant themselves one."""
        invoice = draft_invoice(client, member, books, total='1500.00')
        response = post(client, f"/api/invoices/{invoice['id']}/post", member,
                        override=True)

        assert response.status_code == 403
        assert response.get_json()['error'] == 'forbidden'
        with app.app_context():
            assert db.session.get(Invoice, invoice['id']).status == 'draft'

    def test_the_override_does_not_bypass_the_rest_of_the_posting_rules(
        self, client, admin, books
    ):
        """It is one permission, not a master key: a closed period still refuses."""
        period = client.post('/api/accounting_periods', json={
            "name": "Closed month",
            "start_date": "2020-01-01",
            "end_date": "2020-01-31",
        }, headers=admin)
        assert period.status_code == 201, period.get_json()
        closed = client.post(
            f"/api/accounting_periods/{period.get_json()['id']}/close", headers=admin
        )
        assert closed.status_code == 200, closed.get_json()

        invoice = draft_invoice(client, admin, books, total='1500.00',
                                issue_date='2020-01-15')
        response = post(client, f"/api/invoices/{invoice['id']}/post", admin,
                        override=True)

        assert response.status_code == 400
        assert response.get_json().get('error') != 'credit_limit_exceeded'
        assert 'closed accounting period' in response.get_json()['message']


class TestBillCreditLimit:
    def test_a_bill_within_the_limit_is_posted(self, client, member, books):
        bill = draft_bill(client, member, books, total='200.00')
        response = post(client, f"/api/bills/{bill['id']}/post", member)
        assert response.status_code == 200, response.get_json()
        assert response.get_json()['status'] == 'approved'

    def test_a_bill_past_the_limit_is_refused_with_the_figures(
        self, client, member, books
    ):
        bill = draft_bill(client, member, books, total='800.00')
        response = post(client, f"/api/bills/{bill['id']}/post", member)

        assert response.status_code == 400
        payload = response.get_json()
        assert payload['error'] == 'credit_limit_exceeded'
        assert Decimal(payload['credit_limit']['limit']) == Decimal('500.00')
        assert Decimal(payload['credit_limit']['projected']) == Decimal('800.00')

    def test_an_administrator_may_post_the_bill_anyway(self, client, admin, books, app):
        bill = draft_bill(client, admin, books, total='800.00')
        response = post(client, f"/api/bills/{bill['id']}/post", admin, override=True)
        assert response.status_code == 200, response.get_json()

        with app.app_context():
            assert db.session.get(Bill, bill['id']).status == 'approved'

    def test_a_member_asking_to_override_a_bill_is_refused(self, client, member, books, app):
        bill = draft_bill(client, member, books, total='800.00')
        response = post(client, f"/api/bills/{bill['id']}/post", member, override=True)

        assert response.status_code == 403
        with app.app_context():
            assert db.session.get(Bill, bill['id']).status == 'draft'


class TestPaymentTerms:
    """When a document falls due, which is a property of the counterparty."""

    def test_a_document_without_a_due_date_uses_the_customer_s_terms(
        self, client, member, books, app
    ):
        set_payment_terms(app, Customer, books['customer_id'], 45)
        invoice = draft_invoice(client, member, books, issue_date='2026-03-01')

        assert invoice['due_date'] == '2026-04-15'

    def test_a_customer_without_terms_uses_the_installation_default(
        self, client, member, books
    ):
        invoice = draft_invoice(client, member, books, issue_date='2026-03-01')

        assert invoice['due_date'] == '2026-03-31'

    def test_the_installation_default_is_configurable(
        self, client, admin, member, books
    ):
        created = client.post('/api/settings', json={"business_name": "Limited Co"},
                              headers=admin)
        assert created.status_code == 201, created.get_json()
        settings_id = created.get_json()['id']

        updated = client.put(f'/api/settings/{settings_id}',
                             json={"payment_terms_days": 10}, headers=admin)
        assert updated.status_code == 200, updated.get_json()

        invoice = draft_invoice(client, member, books, issue_date='2026-03-01')
        assert invoice['due_date'] == '2026-03-11'

    def test_a_due_date_that_was_given_is_left_alone(
        self, client, member, books, app
    ):
        set_payment_terms(app, Customer, books['customer_id'], 45)
        response = client.post('/api/invoices', json={
            "customer_id": books['customer_id'],
            "issue_date": "2026-03-01",
            "due_date": "2026-03-05",
            "lines": [{
                "description": "Consulting",
                "quantity": 1,
                "unit_price": "100.00",
                "account_id": books['sales_id'],
            }],
        }, headers=member)
        assert response.status_code == 201, response.get_json()
        assert response.get_json()['due_date'] == '2026-03-05'

    def test_a_bill_uses_the_vendor_s_terms(self, client, member, books, app):
        set_payment_terms(app, Vendor, books['vendor_id'], 15)
        bill = draft_bill(client, member, books)

        assert bill['due_date'] == (date.today() + timedelta(days=15)).isoformat()

    def test_zero_terms_means_due_on_receipt(self, client, member, books, app):
        # 0 is a real answer, not "unset": the document is due the day it is dated.
        set_payment_terms(app, Customer, books['customer_id'], 0)
        invoice = draft_invoice(client, member, books, issue_date='2026-03-01')

        assert invoice['due_date'] == '2026-03-01'
