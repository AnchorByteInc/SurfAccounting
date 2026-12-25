"""Who may write what, and how much they may commit (M-11).

Two roles (member, administrator) were enforced as of S-02, and that was the whole
authorisation model: a member could do everything a bookkeeper does, in every
module, for any amount. Two things were missing, and both are about a *business*
rather than a person:

* **Per-module write rights** — the colleague who raises invoices should not be
  the one who edits the chart of accounts, and the person reconciling the bank
  should not be able to post a journal entry around the control.
* **An approval limit** — a junior may prepare and post documents up to the figure
  the business is willing to let them commit, and anything larger waits for an
  administrator.

Reads are deliberately not restricted: everyone signed in to an installation sees
the whole ledger, because that is what one company's bookkeeping means. What a
permission decides is who may *change* it.
"""

from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.invoice import Invoice
from backend.models.user import User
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
def books(app):
    """The accounts an invoice needs, and one customer to bill."""
    with app.app_context():
        sales = Account(name='Sales', code='4000', type='Revenue')
        receivable = Account(name='A/R', code='1200', type='Asset',
                             subtype='Accounts Receivable')
        cash = Account(name='Cash', code='1000', type='Asset')
        customer = Customer(name='Limited Co')
        db.session.add_all([sales, receivable, cash, customer])
        db.session.commit()
        return {
            'sales_id': sales.id,
            'receivable_id': receivable.id,
            'cash_id': cash.id,
            'customer_id': customer.id,
        }


@pytest.fixture
def member(client, app):
    """An ordinary member's headers, and the row behind them."""
    ensure_member(client, app)
    headers = token_headers(client, MEMBER_USERNAME, MEMBER_PASSWORD)
    user = User.query.filter_by(username=MEMBER_USERNAME).first()
    return {'headers': headers, 'user': user, 'id': user.id}


def draft_invoice(client, headers, books, total='150.00'):
    """A draft invoice with one line worth `total`."""
    response = client.post('/api/invoices', json={
        "customer_id": books['customer_id'],
        "issue_date": date.today().isoformat(),
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_price": total,
            "account_id": books['sales_id'],
        }],
    }, headers=headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def set_permissions(app, user_id, modules):
    """Grant `modules` to `user_id`, and make the next request see it."""
    db.session.get(User, user_id).set_permissions(modules)
    db.session.commit()
    # The test client's requests reuse the fixture's application context, so this
    # session is theirs: expiring is what makes the next request read the account
    # as it now stands rather than as it stood before the change.
    db.session.expire_all()


def set_approval_limit(app, user_id, limit):
    """Set (or clear) the approval limit, for the same reason as above."""
    db.session.get(User, user_id).approval_limit = (
        None if limit is None else Decimal(limit)
    )
    db.session.commit()
    db.session.expire_all()


class TestModuleWriteRights:
    def test_a_member_without_a_permission_list_may_write_everything(
        self, client, member, books
    ):
        """`NULL` is "every module", which is what every account had before."""
        assert member['user'].permissions is None
        created = draft_invoice(client, member['headers'], books)
        assert created['id']

    def test_a_module_the_account_may_not_write_is_refused(
        self, client, member, books, app
    ):
        set_permissions(app, member['id'], ['payments'])
        response = client.post('/api/customers', json={"name": "Nope"},
                               headers=member['headers'])
        assert response.status_code == 403
        assert response.get_json()['error'] == 'module_forbidden'
        assert response.get_json()['module'] == 'customers'

    def test_the_module_it_may_write_still_works(self, client, member, books, app):
        set_permissions(app, member['id'], ['customers'])
        response = client.post('/api/customers', json={"name": "Allowed Ltd"},
                               headers=member['headers'])
        assert response.status_code == 201

    def test_reading_is_never_restricted(self, client, member, books, app):
        """The whole ledger is readable: a permission decides who may change it."""
        set_permissions(app, member['id'], [])
        assert client.get('/api/customers', headers=member['headers']).status_code == 200
        assert client.get('/api/invoices', headers=member['headers']).status_code == 200
        assert client.get('/api/reports/trial-balance',
                          headers=member['headers']).status_code == 200

    def test_an_administrator_is_never_restricted(self, client, admin, books, app):
        set_permissions(app, 1, [])
        response = client.post('/api/customers', json={"name": "Admin Ltd"}, headers=admin)
        assert response.status_code == 201

    def test_a_report_that_posts_a_journal_entry_needs_the_journal_module(
        self, client, member, books, app
    ):
        """The year-end close is a posting, so it answers to `journals` (M-11).

        `reports` is otherwise a blueprint of reads, which is why it was left out
        of the module map — but closing a fiscal year posts an entry that debits
        every revenue account and credits retained earnings. Without the mapping,
        a member whose journal rights had been revoked was refused at
        `POST /api/journal_entries` and accepted here: the same act through a
        different door.
        """
        set_permissions(app, member['id'], ['customers'])

        response = client.post('/api/reports/year-end-close', json={'year': 2026},
                               headers=member['headers'])

        assert response.status_code == 403
        assert response.get_json()['error'] == 'module_forbidden'
        assert response.get_json()['module'] == 'journals'

    def test_a_revaluation_needs_the_journal_module(self, client, member, books, app):
        """A period-end revaluation posts an entry too, so it is `journals` as well."""
        set_permissions(app, member['id'], ['customers'])

        response = client.post('/api/fx/revaluation', headers=member['headers'],
                               json={'as_of_date': '2026-03-31', 'rates': {'EUR': '1.20'}})

        assert response.status_code == 403
        assert response.get_json()['module'] == 'journals'

    def test_the_journal_module_still_reaches_the_year_end_close(
        self, client, member, books, app
    ):
        """The grant is the module, not the endpoint: holding it is enough."""
        set_permissions(app, member['id'], ['journals'])

        response = client.post('/api/reports/year-end-close', json={'year': 2026},
                               headers=member['headers'])

        # Nothing to close in an empty year, which is a refusal about the books
        # rather than about the account — the point is that it is not a 403.
        assert response.status_code == 400
        assert 'no revenue or expense activity' in response.get_json()['message'].lower()

    def test_reading_the_reports_is_still_open(self, client, member, books, app):
        """Gating the one write must not close the blueprint's reads (M-11)."""
        set_permissions(app, member['id'], [])

        assert client.get('/api/reports/balance-sheet',
                          headers=member['headers']).status_code == 200
        assert client.get('/api/fx/open-balances',
                          headers=member['headers']).status_code == 200

    def test_an_api_key_acts_as_the_account_that_minted_it(self, client, admin, books):
        """A key is exactly as wide as its owner, and its owner mints it.

        The module rules are applied to the account behind the credential — for a
        key, the administrator who created it — so a key is never wider than that
        person, and if they are later demoted to a member the key narrows with
        them. What the `write` scope decides on top of that is the scope rule.
        """
        write_key = client.post('/api/api-keys', json={
            "name": "writer", "scopes": ["read", "write"],
        }, headers=admin).get_json()['key']
        allowed = client.post('/api/customers', json={"name": "Via key"},
                              headers={'Authorization': f'Bearer {write_key}'})
        assert allowed.status_code == 201

        read_only = client.post('/api/api-keys', json={"name": "reader"},
                                headers=admin).get_json()['key']
        refused = client.post('/api/customers', json={"name": "Nope"},
                              headers={'Authorization': f'Bearer {read_only}'})
        assert refused.status_code == 403
        assert refused.get_json()['error'] == 'scope_required'

    def test_the_catalogue_says_what_the_account_may_write(
        self, client, member, books, app
    ):
        set_permissions(app, member['id'], ['invoices'])
        payload = client.get('/api/permissions', headers=member['headers']).get_json()
        granted = {module['key'] for module in payload['modules'] if module['granted']}
        assert granted == {'invoices'}
        assert 'payments' in {module['key'] for module in payload['modules']}


class TestApprovalLimit:
    def test_a_document_within_the_limit_is_posted(self, client, member, books, app):
        set_approval_limit(app, member['id'], '200.00')
        invoice = draft_invoice(client, member['headers'], books, total='150.00')
        response = client.post(f"/api/invoices/{invoice['id']}/post",
                               headers=member['headers'])
        assert response.status_code == 200, response.get_json()
        assert response.get_json()['status'] == 'approved'

    def test_a_document_above_the_limit_needs_an_administrator(
        self, client, member, books, app
    ):
        set_approval_limit(app, member['id'], '100.00')
        invoice = draft_invoice(client, member['headers'], books, total='150.00')
        response = client.post(f"/api/invoices/{invoice['id']}/post",
                               headers=member['headers'])
        assert response.status_code == 403
        assert 'approval limit' in response.get_json()['msg']
        # Nothing was posted and the invoice is still a draft.
        with app.app_context():
            assert db.session.get(Invoice, invoice['id']).status == 'draft'

    def test_an_administrator_posts_it(self, client, admin, member, books, app):
        set_approval_limit(app, member['id'], '100.00')
        invoice = draft_invoice(client, member['headers'], books, total='150.00')
        response = client.post(f"/api/invoices/{invoice['id']}/post", headers=admin)
        assert response.status_code == 200

    def test_a_payment_above_the_limit_is_refused(self, client, member, books, app):
        set_approval_limit(app, member['id'], '50.00')
        response = client.post('/api/payments', json={
            "date": date.today().isoformat(),
            "amount": "80.00",
            "customer_id": books['customer_id'],
            "account_id": books['cash_id'],
        }, headers=member['headers'])
        assert response.status_code == 403
        assert 'approval limit' in response.get_json()['msg']

    def test_a_journal_entry_above_the_limit_is_refused(self, client, member, books, app):
        set_approval_limit(app, member['id'], '50.00')
        response = client.post('/api/journal_entries', json={
            "date": date.today().isoformat(),
            "memo": "Big one",
            "lines": [
                {"account_id": books['cash_id'], "debit": "80.00"},
                {"account_id": books['sales_id'], "credit": "80.00"},
            ],
        }, headers=member['headers'])
        assert response.status_code == 403
        assert 'approval limit' in response.get_json()['msg']

    def test_no_limit_means_no_refusal(self, client, member, books, app):
        set_approval_limit(app, member['id'], None)
        invoice = draft_invoice(client, member['headers'], books, total='99999.00')
        response = client.post(f"/api/invoices/{invoice['id']}/post",
                               headers=member['headers'])
        assert response.status_code == 200


class TestGrantingPermissions:
    def test_an_administrator_grants_modules_and_a_limit(self, client, admin, member, app):
        response = client.put(f"/api/users/{member['id']}", json={
            "permissions": ["invoices", "payments"],
            "approval_limit": "250.00",
        }, headers=admin)
        assert response.status_code == 200, response.get_json()
        payload = response.get_json()
        assert payload['permissions'] == ['invoices', 'payments']
        assert Decimal(payload['approval_limit']) == Decimal('250.00')

        with app.app_context():
            user = db.session.get(User, member['id'])
            assert user.can_write('invoices') is True
            assert user.can_write('journals') is False
            assert user.may_commit(Decimal('250.00')) is True
            assert user.may_commit(Decimal('250.01')) is False

    def test_the_permission_list_can_be_cleared_back_to_every_module(
        self, client, admin, member, app
    ):
        client.put(f"/api/users/{member['id']}", json={"permissions": ["invoices"]},
                   headers=admin)
        response = client.put(f"/api/users/{member['id']}", json={"permissions": None},
                              headers=admin)
        assert response.status_code == 200
        with app.app_context():
            assert db.session.get(User, member['id']).permissions is None

    def test_an_unknown_module_is_refused(self, client, admin, member):
        response = client.put(f"/api/users/{member['id']}",
                              json={"permissions": ["everything"]}, headers=admin)
        assert response.status_code == 400
        assert 'permissions' in response.get_json()

    def test_a_member_may_not_grant_themselves_anything(self, client, member, app):
        response = client.put(f"/api/users/{member['id']}", json={"is_admin": True},
                              headers=member['headers'])
        assert response.status_code == 403
        assert response.get_json()['error'] == 'admin_required'
        with app.app_context():
            assert db.session.get(User, member['id']).is_admin is False

    def test_the_last_administrator_cannot_stop_being_one(self, client, admin):
        response = client.put('/api/users/1', json={"is_admin": False}, headers=admin)
        assert response.status_code == 400
        assert 'only administrator' in response.get_json()['message']

    def test_a_new_password_set_here_goes_through_the_policy(
        self, client, admin, member, app
    ):
        refused = client.put(f"/api/users/{member['id']}", json={"password": "short"},
                             headers=admin)
        assert refused.status_code == 400
        accepted = client.put(f"/api/users/{member['id']}",
                              json={"password": "A-Chosen-Passphrase!"}, headers=admin)
        assert accepted.status_code == 200
        signed_in = client.post('/api/auth/login', json={
            "username": MEMBER_USERNAME, "password": "A-Chosen-Passphrase!",
        })
        assert signed_in.status_code == 200

    def test_a_disabled_account_can_be_switched_off_and_on(self, client, admin, member):
        off = client.put(f"/api/users/{member['id']}", json={"is_active": False},
                         headers=admin)
        assert off.status_code == 200
        assert client.get('/api/customers', headers=member['headers']).status_code == 401
        on = client.put(f"/api/users/{member['id']}", json={"is_active": True},
                        headers=admin)
        assert on.status_code == 200
