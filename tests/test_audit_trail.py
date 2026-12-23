"""The audit trail (S-17).

The application could not answer "who created this invoice, who changed it and
when" for any record. These tests are about the two answers that now exist: the
`created_by`/`updated_by` columns on the records a person edits, and the
append-only trail that records every change — with the actor, the credential, the
API key and the field-level before/after.
"""

from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.audit import AuditLog
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.user import User
from tests.auth_helpers import admin_headers, ensure_member, member_headers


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
def books(app):
    """The accounts an invoice needs to post."""
    with app.app_context():
        sales = Account(name='Sales', code='4000', type='Revenue')
        receivable = Account(name='A/R', code='1200', type='Asset',
                             subtype='Accounts Receivable')
        customer = Customer(name='Audited Co')
        db.session.add_all([sales, receivable, customer])
        db.session.commit()
        return {
            'sales_id': sales.id,
            'receivable_id': receivable.id,
            'customer_id': customer.id,
        }


def make_invoice(app, books, number='INV-A1'):
    with app.app_context():
        invoice = Invoice(
            customer_id=books['customer_id'],
            invoice_number=number,
            issue_date=date(2026, 3, 1),
            due_date=date(2026, 3, 31),
            status='draft',
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(InvoiceLine(
            invoice_id=invoice.id,
            description='Consulting',
            quantity=Decimal('1'),
            unit_price=Decimal('100.00'),
            account_id=books['sales_id'],
        ))
        db.session.commit()
        return invoice.id


def create_draft_invoice(client, headers, books, number='INV-A1'):
    """A draft invoice through the API, so the authorship columns are filled."""
    response = client.post('/api/invoices', headers=headers, json={
        'customer_id': books['customer_id'],
        'invoice_number': number,
        'issue_date': '2026-03-01',
        'due_date': '2026-03-31',
        'lines': [{
            'description': 'Consulting',
            'quantity': '1',
            'unit_price': '100.00',
            'account_id': books['sales_id'],
        }],
    })
    assert response.status_code == 201, response.get_json()
    return response.get_json()['id']


class TestAuthorship:
    def test_a_record_created_through_the_api_names_its_author(self, client, app, books):
        headers = admin_headers(client)

        invoice_id = create_draft_invoice(client, headers, books)

        with app.app_context():
            invoice = db.session.get(Invoice, invoice_id)
            assert invoice.created_by == 'admin'

    def test_an_edit_names_who_made_it(self, client, app, books):
        headers = admin_headers(client)
        ensure_member(client)
        invoice_id = create_draft_invoice(client, headers, books)

        member = member_headers(client)
        updated = client.put(f'/api/invoices/{invoice_id}', headers=member,
                             json={'notes': 'Renamed by the member'})
        assert updated.status_code == 200

        with app.app_context():
            invoice = db.session.get(Invoice, invoice_id)
            assert invoice.created_by == 'admin'
            assert invoice.updated_by == 'member'

    def test_an_api_key_write_names_the_key(self, client, app, books):
        headers = admin_headers(client)
        created = client.post('/api/api-keys', headers=headers,
                              json={'name': 'integration', 'scopes': ['read', 'write']})
        raw_key = created.get_json()['key']
        key_id = created.get_json()['id']

        invoice_id = create_draft_invoice(
            client, {'Authorization': f'Bearer {raw_key}'}, books, number='INV-KEY'
        )

        with app.app_context():
            invoice = db.session.get(Invoice, invoice_id)
            assert invoice.created_by.startswith('api-key:')

            entry = AuditLog.query.filter_by(entity='invoices', action='insert').first()
            assert entry.api_key_id == key_id
            assert entry.credential == 'api-key'


class TestTrail:
    def test_a_created_record_is_recorded(self, client, app):
        headers = admin_headers(client)
        client.post('/api/customers', headers=headers, json={'name': 'Traced Co'})

        with app.app_context():
            entry = AuditLog.query.filter_by(entity='customers', action='insert').first()
            assert entry is not None
            assert entry.actor == 'admin'
            assert entry.credential == 'jwt'
            assert entry.request_id
            assert entry.path == '/api/customers'
            assert entry.method == 'POST'

    def test_the_change_records_the_before_and_after(self, client, app):
        headers = admin_headers(client)
        created = client.post('/api/customers', headers=headers, json={'name': 'Before Co'})
        customer_id = created.get_json()['id']

        client.put(f'/api/customers/{customer_id}', headers=headers,
                   json={'name': 'After Co'})

        with app.app_context():
            entry = AuditLog.query.filter_by(
                entity='customers', action='update').order_by(AuditLog.id.desc()).first()
            changes = entry.to_dict()['changes']
            assert changes['name'] == ['Before Co', 'After Co']

    def test_a_delete_is_recorded_with_the_row_it_removed(self, client, app):
        headers = admin_headers(client)
        created = client.post('/api/customers', headers=headers, json={'name': 'Doomed Co'})
        customer_id = created.get_json()['id']

        client.delete(f'/api/customers/{customer_id}', headers=headers)

        with app.app_context():
            entry = AuditLog.query.filter_by(entity='customers', action='delete').first()
            assert entry is not None
            assert entry.entity_id == str(customer_id)
            assert entry.to_dict()['changes']['name'] == ['Doomed Co', None]

    def test_a_posted_document_is_traced_with_its_ledger_entry(self, client, app, books):
        """Approving an invoice writes the document and its entry, and both show."""
        headers = admin_headers(client)
        invoice_id = create_draft_invoice(client, headers, books)

        assert client.post(f'/api/invoices/{invoice_id}/post', headers=headers).status_code == 200

        with app.app_context():
            entities = {entry.entity for entry in AuditLog.query.all()}
            assert 'invoices' in entities
            assert 'journal_entries' in entities
            assert 'journal_entry_lines' in entities

    def test_a_secret_is_never_written_to_the_trail(self, client, app):
        headers = admin_headers(client)

        client.post('/api/auth/change-password', headers=headers, json={
            'current_password': 'Sup3r-Secret-Passphrase!',
            'new_password': 'Another-Long-Passphrase!',
        })

        with app.app_context():
            for entry in AuditLog.query.filter_by(entity='users').all():
                blob = entry.changes or ''
                assert 'scrypt' not in blob
                assert 'password_hash' not in blob or '[redacted]' in blob

    def test_the_trail_is_append_only(self, app):
        with app.app_context():
            entry = AuditLog(actor='admin', credential='jwt', action='insert',
                             entity='customers', entity_id='1')
            db.session.add(entry)
            db.session.commit()

            entry.action = 'update'
            with pytest.raises(ValueError, match='append-only'):
                db.session.commit()
            db.session.rollback()

            stored = AuditLog.query.first()
            db.session.delete(stored)
            with pytest.raises(ValueError, match='append-only'):
                db.session.commit()
            db.session.rollback()

            assert AuditLog.query.count() == 1

    def test_the_trail_is_not_carried_by_a_data_snapshot(self):
        """A file that can replace the trail can replace the evidence (S-17)."""
        from backend.transfer.bundle import SYSTEM_TABLES

        assert 'audit_log' in SYSTEM_TABLES

    def test_a_failed_sign_in_is_recorded(self, client, app):
        admin_headers(client)
        client.post('/api/auth/login', json={'username': 'admin', 'password': 'wrong'})

        with app.app_context():
            assert AuditLog.query.filter_by(entity='users').count() >= 1

    def test_the_audit_trail_cannot_be_reached_over_the_api(self, client):
        """It is evidence, so it is written and read by the operator, not the API."""
        headers = admin_headers(client)

        assert client.get('/api/audit_log', headers=headers).status_code == 404


class TestDisabling:
    def test_a_disabled_user_cannot_sign_in(self, client, app):
        ensure_member(client)
        with app.app_context():
            user = User.query.filter_by(username='member').one()
            user.is_active = False
            db.session.commit()

        response = client.post('/api/auth/login', json={
            'username': 'member', 'password': 'Ordinary-Member-Passphrase!',
        })

        assert response.status_code == 403
