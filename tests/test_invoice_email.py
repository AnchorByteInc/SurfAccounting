"""E-mailing an invoice with its PDF attached (M-07).

The mail provider is never called: `backend.invoices` imports `send_email`, so a
test patches that name and asserts what the route asked it to deliver. What the
route does around the call — refusing a draft, refusing an unconfigured
deployment, advancing the status only after the provider accepted the message,
recording the delivery — is the part that matters.
"""

from datetime import date, timedelta

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.audit import AuditLog
from backend.models.customer import Customer
from backend.models.settings import Settings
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
        db.session.add(Settings(business_name="Test Biz"))
        db.session.add(Account(name="Sales", code="4000", type="Revenue"))
        db.session.add(Account(
            name="Accounts Receivable", code="1200", type="Asset",
            subtype="Accounts Receivable",
        ))
        db.session.add(Customer(name="Test Customer", email="customer@example.com"))
        db.session.commit()
        yield app
        db.session.rollback()
        db.drop_all()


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
    app.config.update(
        MAILGUN_URL=None,
        MAILGUN_KEY=None,
        MAILGUN_SEND_FROM_ADDRESS=None,
    )
    return app.config


def _draft_invoice(client, auth_headers, app, number="INV-0001", customer_email=True):
    with app.app_context():
        customer = Customer.query.first()
        customer_id = customer.id
        if not customer_email:
            customer.email = None
            db.session.commit()
        account_id = Account.query.filter_by(code="4000").first().id

    response = client.post('/api/invoices', json={
        "customer_id": customer_id,
        "invoice_number": number,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_price": 100,
            "account_id": account_id,
        }],
    }, headers=auth_headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _posted_invoice(client, auth_headers, app, **kwargs):
    invoice = _draft_invoice(client, auth_headers, app, **kwargs)
    posted = client.post(f"/api/invoices/{invoice['id']}/post", headers=auth_headers)
    assert posted.status_code == 200, posted.get_json()
    return posted.get_json()


def _status(client, auth_headers, invoice_id):
    return client.get(f'/api/invoices/{invoice_id}', headers=auth_headers).get_json()[
        'status'
    ]


def _email_rows(app):
    with app.app_context():
        return AuditLog.query.filter_by(action='email').count()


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


class TestRefusals:
    def test_a_draft_is_refused(self, client, auth_headers, app, mailgun, monkeypatch):
        from backend import invoices as invoices_module

        mailer = RecordingMailer()
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _draft_invoice(client, auth_headers, app)

        response = client.post(f"/api/invoices/{invoice['id']}/email",
                               json={}, headers=auth_headers)

        assert response.status_code == 400
        assert 'Post it before' in response.get_json()['message']
        assert mailer.calls == []
        assert _status(client, auth_headers, invoice['id']) == 'draft'

    def test_an_unconfigured_deployment_says_so(
        self, client, auth_headers, app, no_mailgun, monkeypatch
    ):
        from backend import invoices as invoices_module

        mailer = RecordingMailer()
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _posted_invoice(client, auth_headers, app)
        assert _email_rows(app) == 0

        # No MAILGUN_* configuration: a 400 that says delivery is not set up, not
        # a 200 that records a delivery nobody made.
        response = client.post(f"/api/invoices/{invoice['id']}/email",
                               json={}, headers=auth_headers)

        assert response.status_code == 400
        assert 'not configured' in response.get_json()['message']
        assert mailer.calls == []
        assert _status(client, auth_headers, invoice['id']) == 'approved'
        assert _email_rows(app) == 0

    def test_an_invoice_with_no_address_anywhere_is_refused(
        self, client, auth_headers, app, mailgun, monkeypatch
    ):
        from backend import invoices as invoices_module

        mailer = RecordingMailer()
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _posted_invoice(client, auth_headers, app, customer_email=False)

        response = client.post(f"/api/invoices/{invoice['id']}/email",
                               json={}, headers=auth_headers)

        assert response.status_code == 400
        assert "no address" in response.get_json()['message']
        assert mailer.calls == []


class TestDelivery:
    def test_the_invoice_is_emailed_with_its_pdf_attached(
        self, client, auth_headers, app, mailgun, monkeypatch
    ):
        from backend import invoices as invoices_module

        mailer = RecordingMailer()
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _posted_invoice(client, auth_headers, app)

        response = client.post(f"/api/invoices/{invoice['id']}/email",
                               json={}, headers=auth_headers)

        assert response.status_code == 200
        body = response.get_json()
        assert body['to'] == 'customer@example.com'
        assert body['status'] == 'sent'

        assert len(mailer.calls) == 1
        call = mailer.calls[0]
        # The recipient defaults to the customer's own address.
        assert call['to'] == 'customer@example.com'
        assert call['subject'] == "Invoice INV-0001 from Test Biz"
        assert 'INV-0001' in call['text']
        assert '100.00' in call['text']
        assert invoice['due_date'] in call['text']

        assert len(call['attachments']) == 1
        filename, mimetype, payload = call['attachments'][0]
        assert filename == 'INV-0001.pdf'
        assert mimetype == 'application/pdf'
        assert payload.startswith(b'%PDF')
        assert payload.endswith(b'%%EOF')

        # An approved invoice becomes sent, and the delivery is in the trail.
        assert _status(client, auth_headers, invoice['id']) == 'sent'
        assert _email_rows(app) == 1

    def test_the_caller_may_name_the_recipient_and_the_words(
        self, client, auth_headers, app, mailgun, monkeypatch
    ):
        from backend import invoices as invoices_module

        mailer = RecordingMailer()
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _posted_invoice(client, auth_headers, app)

        response = client.post(
            f"/api/invoices/{invoice['id']}/email",
            json={
                "to": "accounts@elsewhere.example",
                "subject": "Your invoice",
                "message": "As discussed.",
            },
            headers=auth_headers,
        )

        assert response.status_code == 200
        assert response.get_json()['to'] == 'accounts@elsewhere.example'
        assert mailer.calls[0]['to'] == 'accounts@elsewhere.example'
        assert mailer.calls[0]['subject'] == 'Your invoice'
        assert mailer.calls[0]['text'] == 'As discussed.'

    def test_an_already_sent_invoice_can_be_sent_again(
        self, client, auth_headers, app, mailgun, monkeypatch
    ):
        from backend import invoices as invoices_module

        mailer = RecordingMailer()
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _posted_invoice(client, auth_headers, app)

        first = client.post(f"/api/invoices/{invoice['id']}/email",
                            json={}, headers=auth_headers)
        second = client.post(f"/api/invoices/{invoice['id']}/email",
                             json={}, headers=auth_headers)

        assert first.status_code == 200
        assert second.status_code == 200
        # Sending twice does not push the status any further along.
        assert second.get_json()['status'] == 'sent'
        assert len(mailer.calls) == 2

    def test_a_provider_failure_is_a_502_and_changes_nothing(
        self, client, auth_headers, app, mailgun, monkeypatch
    ):
        from backend import invoices as invoices_module

        mailer = RecordingMailer(result=False)
        monkeypatch.setattr(invoices_module, 'send_email', mailer)

        invoice = _posted_invoice(client, auth_headers, app)

        response = client.post(f"/api/invoices/{invoice['id']}/email",
                               json={}, headers=auth_headers)

        assert response.status_code == 502
        assert 'could not be sent' in response.get_json()['message']
        # Nothing was recorded: the invoice is still approved and the trail has no
        # delivery in it.
        assert _status(client, auth_headers, invoice['id']) == 'approved'
        assert _email_rows(app) == 0


class FakeResponse:
    """The little of an `http.client` response `send_email` reads."""

    def __init__(self, status=200):
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False

    def getcode(self):
        return self.status


class TestMailerBody:
    """What the mailer actually puts on the wire.

    The provider is patched at `urlopen`, one level below `send_email`, so the
    body the route's call produces is checked rather than the call itself.
    """

    def _capture(self, monkeypatch, status=200):
        from backend.utils import mailer

        captured = {}

        def fake_urlopen(request, timeout=None):
            captured['body'] = request.data
            captured['content_type'] = request.headers.get('Content-type')
            captured['timeout'] = timeout
            return FakeResponse(status)

        monkeypatch.setattr(mailer.urllib.request, 'urlopen', fake_urlopen)
        return mailer, captured

    def test_an_attachment_makes_the_body_multipart(self, app, mailgun, monkeypatch):
        mailer, captured = self._capture(monkeypatch)

        with app.app_context():
            sent = mailer.send_email(
                'customer@example.com',
                'Invoice INV-0001 from Test Biz',
                'Please find it attached.',
                attachments=[('INV-0001.pdf', 'application/pdf', b'%PDF-1.4\n%%EOF')],
            )

        assert sent is True
        assert captured['content_type'].startswith('multipart/form-data; boundary=')
        body = captured['body']
        assert b'name="to"\r\n\r\ncustomer@example.com' in body
        assert b'name="subject"' in body
        assert b'name="text"' in body
        assert b'name="attachment"; filename="INV-0001.pdf"' in body
        assert b'Content-Type: application/pdf' in body
        assert b'%PDF-1.4\n%%EOF' in body
        assert body.rstrip().endswith(b'--')
        assert captured['timeout'] == mailer.current_app.config['MAILGUN_TIMEOUT']

    def test_without_attachments_the_form_stays_urlencoded(
        self, app, mailgun, monkeypatch
    ):
        mailer, captured = self._capture(monkeypatch)

        with app.app_context():
            assert mailer.send_email('customer@example.com', 'Subject', 'Body')

        # The password-reset call sends no attachment and must keep the shape it
        # always had.
        assert captured['content_type'] == 'application/x-www-form-urlencoded'
        assert b'to=customer%40example.com' in captured['body']

    def test_an_unconfigured_deployment_returns_false(self, app, no_mailgun):
        from backend.utils import mailer

        with app.app_context():
            assert mailer.is_configured() is False
            assert mailer.send_email('customer@example.com', 'Subject', 'Body') is False
