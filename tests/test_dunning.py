"""Dunning: chasing an overdue invoice, and knowing how often it was chased (M-14).

`status = 'overdue'` was a value nothing ever set, so being overdue was a judgement
somebody made by reading an aging report. These tests pin down the replacement: the
list of who is late and by how much, the reminder that records itself as it is
sent, the interval and the ceiling that stop a customer being hounded, and the fact
that a reminder is a request — it never posts to the ledger.

The mail provider is never called: `services.dunning_service` imports `send_email`,
so a test patches that name and asserts what the service asked it to deliver. What
happens around the call — refusing too early, recording a letter that could not be
delivered, spending the level anyway — is the part that matters.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.customer import Customer
from backend.models.dunning import DunningLetter
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry
from backend.models.payment import Payment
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
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
        ])
        db.session.add(Customer(name="Alice", email="alice@example.com"))
        db.session.add(Customer(name="Bob", email="bob@example.com"))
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


@pytest.fixture
def mailgun(app):
    """A deployment that has a mail provider configured."""
    app.config.update(
        MAILGUN_URL='https://api.mailgun.test/v3/example.com/messages',
        MAILGUN_KEY='key-test',
        MAILGUN_SEND_FROM_ADDRESS='billing@testbiz.example',
    )
    return app.config


@pytest.fixture
def no_mailgun(app):
    """A deployment with no mail provider at all.

    Set explicitly rather than left to the environment: a developer's `.env` may
    well configure Mailgun, and a test that passes only because of it would not be
    testing the deployment it claims to.
    """
    app.config.update(MAILGUN_URL=None, MAILGUN_KEY=None, MAILGUN_SEND_FROM_ADDRESS=None)
    return app.config


class RecordingMailer:
    """A `send_email` stand-in that remembers what it was asked to deliver."""

    def __init__(self, result=True):
        self.result = result
        self.calls = []

    def __call__(self, to, subject, text, html=None, attachments=None):
        self.calls.append({
            'to': to,
            'subject': subject,
            'text': text,
            'html': html,
            'attachments': attachments,
        })
        return self.result


@pytest.fixture
def mailer(monkeypatch):
    """Patch the mailer the dunning service sends through, and record the calls."""
    from backend.services import dunning_service

    recorder = RecordingMailer()
    monkeypatch.setattr(dunning_service, 'send_email', recorder)
    return recorder


# --- Helpers -----------------------------------------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _customer(name="Alice"):
    return Customer.query.filter_by(name=name).one()


def _invoice(number="INV-0001", customer="Alice", unit_price="100.00",
             days_overdue=30, post=True):
    """An invoice that fell due `days_overdue` days ago, posted unless told not to."""
    issued = date.today() - timedelta(days=days_overdue + 30)
    invoice = Invoice(
        customer_id=_customer(customer).id,
        invoice_number=number,
        issue_date=issued,
        due_date=date.today() - timedelta(days=days_overdue),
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


def _pay(invoice, amount="100.00"):
    """Settle the invoice, which is what a recorded payment does to it."""
    db.session.add(Payment(
        date=date.today(),
        amount=Decimal(amount),
        customer_id=invoice.customer_id,
        invoice_id=invoice.id,
        account_id=_account("1000").id,
    ))
    db.session.commit()
    return invoice


def _remind(client, headers, invoice_id, **body):
    return client.post(f'/api/dunning/{invoice_id}/remind', json=body, headers=headers)


def _listing(client, headers, **params):
    query = '&'.join(f'{key}={value}' for key, value in params.items())
    url = f'/api/dunning?{query}' if query else '/api/dunning'
    response = client.get(url, headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


def _backdate(letter, days):
    """Move a recorded letter back in time, so the interval can be tested."""
    letter.sent_date = letter.sent_date - timedelta(days=days)
    db.session.commit()
    return letter


# --- Who is overdue ----------------------------------------------------------

class TestWhoIsOverdue:
    def test_an_overdue_invoice_is_listed_with_how_late_it_is(self, client, auth_headers):
        invoice = _invoice(days_overdue=30)

        listing = _listing(client, auth_headers)

        assert listing['total'] == 1
        row = listing['invoices'][0]
        assert row['invoice_id'] == invoice.id
        assert row['invoice_number'] == "INV-0001"
        assert row['customer_name'] == "Alice"
        assert row['days_overdue'] == 30
        assert row['balance'] == '100.00'
        assert row['level'] == 0
        assert row['next_level'] == 1
        assert row['can_send'] is True
        assert row['reason'] is None
        assert row['last_sent_date'] is None
        assert row['letters'] == []

    def test_a_draft_invoice_is_not_listed(self, client, auth_headers):
        _invoice(post=False)

        listing = _listing(client, auth_headers)

        assert listing['total'] == 0
        assert listing['invoices'] == []

    def test_a_paid_invoice_is_not_listed(self, client, auth_headers):
        invoice = _invoice()
        _pay(invoice)

        listing = _listing(client, auth_headers)

        assert listing['total'] == 0

    def test_an_invoice_that_is_not_due_yet_is_not_listed(self, client, auth_headers):
        _invoice(days_overdue=-10)

        listing = _listing(client, auth_headers)

        assert listing['total'] == 0

    def test_the_most_overdue_invoice_comes_first(self, client, auth_headers):
        _invoice(number="INV-0001", days_overdue=10)
        _invoice(number="INV-0002", customer="Bob", days_overdue=60)

        listing = _listing(client, auth_headers)

        assert [row['invoice_number'] for row in listing['invoices']] == [
            "INV-0002", "INV-0001",
        ]

    def test_one_invoice_can_be_looked_at_on_its_own(self, client, auth_headers):
        invoice = _invoice(days_overdue=30)
        _remind(client, auth_headers, invoice.id)

        response = client.get(f'/api/dunning/{invoice.id}', headers=auth_headers)

        assert response.status_code == 200
        row = response.get_json()
        assert row['level'] == 1
        assert [letter['level'] for letter in row['letters']] == [1]
        assert row['can_send'] is False
        assert 'becomes possible' in row['reason']

    def test_a_bad_as_of_is_refused(self, client, auth_headers):
        _invoice()

        response = client.get('/api/dunning?as_of=soon', headers=auth_headers)

        assert response.status_code == 400
        assert 'ISO date' in response.get_json()['message']

    def test_an_invoice_that_is_not_overdue_still_answers_why(
        self, client, auth_headers
    ):
        invoice = _invoice(post=False)

        response = client.get(f'/api/dunning/{invoice.id}', headers=auth_headers)

        assert response.status_code == 200
        row = response.get_json()
        assert row['can_send'] is False
        assert 'not a receivable yet' in row['reason']


# --- Sending a reminder ------------------------------------------------------

class TestSendingAReminder:
    def test_the_first_reminder_is_recorded_and_emailed(
        self, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice(days_overdue=30)

        response = _remind(client, auth_headers, invoice.id)

        assert response.status_code == 201, response.get_json()
        body = response.get_json()
        assert body['delivered'] is True
        assert body['letter']['level'] == 1
        assert body['letter']['sent_date'] == date.today().isoformat()
        assert body['letter']['days_overdue'] == 30
        assert body['letter']['amount'] == '100.00'
        assert body['letter']['recipient'] == "alice@example.com"

        assert len(mailer.calls) == 1
        call = mailer.calls[0]
        assert call['to'] == "alice@example.com"
        assert "INV-0001" in call['subject']
        assert "Reminder 1" in call['subject']
        assert "INV-0001" in call['text']
        assert "100.00" in call['text']

        # The invoice travels with the reminder, as a PDF.
        assert len(call['attachments']) == 1
        filename, mimetype, payload = call['attachments'][0]
        assert filename == 'INV-0001.pdf'
        assert mimetype == 'application/pdf'
        assert payload.startswith(b'%PDF')

        # Recorded, and the state follows from it.
        assert DunningLetter.query.count() == 1
        listing = _listing(client, auth_headers)
        assert listing['invoices'][0]['level'] == 1
        assert listing['invoices'][0]['last_sent_date'] == date.today().isoformat()

    def test_the_caller_may_write_the_words(self, client, auth_headers, mailgun, mailer):
        invoice = _invoice()

        response = _remind(client, auth_headers, invoice.id, message="Please pay.")

        assert response.status_code == 201
        assert response.get_json()['letter']['message'] == "Please pay."
        assert mailer.calls[0]['text'] == "Please pay."

    def test_a_second_reminder_on_the_same_day_is_refused(
        self, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice()
        _remind(client, auth_headers, invoice.id)

        refusal = _remind(client, auth_headers, invoice.id)

        assert refusal.status_code == 400
        message = refusal.get_json()['message']
        # It names the date the next one becomes possible.
        allowed_on = date.today() + timedelta(days=7)
        assert allowed_on.isoformat() in message
        assert DunningLetter.query.count() == 1
        assert len(mailer.calls) == 1

    def test_the_second_letter_goes_out_once_the_interval_has_passed(
        self, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice()
        first = _remind(client, auth_headers, invoice.id).get_json()['letter']
        letter = db.session.get(DunningLetter, first['id'])
        _backdate(letter, 7)

        second = _remind(client, auth_headers, invoice.id)

        assert second.status_code == 201, second.get_json()
        assert second.get_json()['letter']['level'] == 2
        assert len(mailer.calls) == 2

    def test_the_third_letter_is_the_last(self, client, auth_headers, mailgun, mailer):
        invoice = _invoice()
        for offset in (30, 20, 10):
            db.session.add(DunningLetter(
                invoice_id=invoice.id,
                level=len(invoice.dunning_letters) + 1,
                sent_date=date.today() - timedelta(days=offset),
                days_overdue=30,
                amount=Decimal('100.00'),
            ))
            db.session.commit()

        refusal = _remind(client, auth_headers, invoice.id)

        assert refusal.status_code == 400
        message = refusal.get_json()['message']
        assert "3 times" in message
        # The next step is a person's, and the refusal says so.
        assert "person's decision" in message
        assert DunningLetter.query.count() == 3
        assert mailer.calls == []

    def test_a_draft_invoice_cannot_be_reminded(self, client, auth_headers, mailgun, mailer):
        invoice = _invoice(post=False)

        refusal = _remind(client, auth_headers, invoice.id)

        assert refusal.status_code == 400
        assert 'not a receivable yet' in refusal.get_json()['message']
        assert DunningLetter.query.count() == 0
        assert mailer.calls == []

    def test_an_invoice_with_no_address_still_records_the_letter(
        self, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice()
        invoice.customer.email = None
        db.session.commit()

        response = _remind(client, auth_headers, invoice.id)

        # The letter is recorded and the level is spent; only the delivery failed.
        assert response.status_code == 201
        body = response.get_json()
        assert body['delivered'] is False
        assert "no e-mail address" in body['message']
        assert body['letter']['delivered'] is False
        assert DunningLetter.query.count() == 1
        assert mailer.calls == []

    def test_a_deployment_without_a_mailer_still_records_the_letter(
        self, client, auth_headers, no_mailgun, mailer
    ):
        invoice = _invoice()

        response = _remind(client, auth_headers, invoice.id)

        assert response.status_code == 201
        body = response.get_json()
        assert body['delivered'] is False
        assert "not configured" in body['message']
        assert DunningLetter.query.count() == 1
        assert mailer.calls == []

    def test_a_reminder_never_posts_to_the_ledger(
        self, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice()
        entries_before = JournalEntry.query.count()
        balance_before = invoice.balance

        _remind(client, auth_headers, invoice.id)

        # A reminder is a request, not a transaction: the receivable is unchanged.
        assert JournalEntry.query.count() == entries_before
        refreshed = db.session.get(Invoice, invoice.id)
        assert refreshed.balance == balance_before
        assert refreshed.status == 'approved'


# --- Running the dunning pass ------------------------------------------------

class TestTheRun:
    def test_a_dry_run_sends_nothing(self, client, auth_headers, mailgun, mailer):
        _invoice(number="INV-0001")
        _invoice(number="INV-0002", customer="Bob")

        response = client.post('/api/dunning/run?dry_run=1', headers=auth_headers)

        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert body['dry_run'] is True
        assert [entry['invoice_number'] for entry in body['sent']] == [
            "INV-0001", "INV-0002",
        ]
        assert body['sent'][0]['level'] == 1
        assert body['sent'][0]['letter_id'] is None
        assert body['skipped'] == []

        assert DunningLetter.query.count() == 0
        assert mailer.calls == []

    def test_a_run_reminds_every_invoice_that_can_be_reminded(
        self, client, auth_headers, mailgun, mailer
    ):
        first = _invoice(number="INV-0001", days_overdue=40)
        second = _invoice(number="INV-0002", customer="Bob", days_overdue=10)

        response = client.post('/api/dunning/run', headers=auth_headers)

        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert len(body['sent']) == 2
        assert body['skipped'] == []
        assert DunningLetter.query.count() == 2
        assert len(mailer.calls) == 2

        levels = {
            row['invoice_id']: row['level'] for row in _listing(client, auth_headers)['invoices']
        }
        assert levels == {first.id: 1, second.id: 1}

    def test_a_run_reports_the_ones_it_could_not_remind(
        self, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice()
        db.session.add(DunningLetter(
            invoice_id=invoice.id,
            level=1,
            sent_date=date.today(),
            days_overdue=30,
            amount=Decimal('100.00'),
        ))
        db.session.commit()

        body = client.post('/api/dunning/run', headers=auth_headers).get_json()

        assert body['sent'] == []
        assert len(body['skipped']) == 1
        assert body['skipped'][0]['invoice_id'] == invoice.id
        assert 'becomes possible' in body['skipped'][0]['reason']
        assert mailer.calls == []
