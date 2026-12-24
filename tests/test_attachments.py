"""Supporting documents on invoices and bills (M-06).

The upload rules are the interesting part — an accepted kind, a size cap, and an
extension that has to match the bytes — so most of these tests are refusals. The
round-trip is checked on both document types, because an attachment belongs to
exactly one of them.
"""

import hashlib
from datetime import date, timedelta
from io import BytesIO

import pytest

from backend.app import create_app
from backend.attachments import MAX_ATTACHMENT_BYTES
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.attachment import DocumentAttachment
from backend.models.customer import Customer
from backend.models.settings import Settings
from backend.models.vendor import Vendor
from tests.auth_helpers import admin_headers, member_headers

#: A minimal file that starts with the PDF signature; the endpoint checks the
#: signature, not the contents.
PDF_BYTES = b'%PDF-1.4\n% a receipt\n%%EOF\n'

#: The keys a listing carries — no bytes, no money.
ATTACHMENT_KEYS = {
    'id', 'invoice_id', 'bill_id', 'filename', 'mimetype', 'size', 'checksum',
    'created_by', 'created_at', 'url',
}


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
        db.session.add(Account(name="Expenses", code="5000", type="Expense"))
        db.session.add(Account(
            name="Accounts Receivable", code="1200", type="Asset",
            subtype="Accounts Receivable",
        ))
        db.session.add(Customer(name="Test Customer", email="test@example.com"))
        db.session.add(Vendor(name="Test Vendor", email="vendor@example.com"))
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


def _invoice(client, auth_headers, app, number="INV-0001"):
    with app.app_context():
        customer_id = Customer.query.first().id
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


def _bill(client, auth_headers, app, number="BILL-0001"):
    with app.app_context():
        vendor_id = Vendor.query.first().id
        account_id = Account.query.filter_by(code="5000").first().id

    response = client.post('/api/bills', json={
        "vendor_id": vendor_id,
        "bill_number": number,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [{
            "description": "Office supplies",
            "quantity": 1,
            "unit_cost": 20,
            "account_id": account_id,
        }],
    }, headers=auth_headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _upload(client, headers, url, data=PDF_BYTES, filename='receipt.pdf'):
    return client.post(
        url,
        data={'file': (BytesIO(data), filename)},
        headers=headers,
        content_type='multipart/form-data',
    )


class TestInvoiceAttachments:
    def test_upload_list_download_delete(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)
        url = f"/api/invoices/{invoice['id']}/attachments"

        created = _upload(client, auth_headers, url)
        assert created.status_code == 201
        attachment = created.get_json()
        assert set(attachment) == ATTACHMENT_KEYS
        assert attachment['invoice_id'] == invoice['id']
        assert attachment['bill_id'] is None
        assert attachment['filename'] == 'receipt.pdf'
        assert attachment['mimetype'] == 'application/pdf'
        assert attachment['size'] == len(PDF_BYTES)
        assert attachment['checksum'] == hashlib.sha256(PDF_BYTES).hexdigest()
        assert attachment['created_by'] == 'admin'
        assert attachment['url'] == f"/api/attachments/{attachment['id']}"

        listing = client.get(url, headers=auth_headers)
        assert listing.status_code == 200
        body = listing.get_json()
        assert body['total'] == 1
        assert body['attachments'][0]['filename'] == 'receipt.pdf'
        # The bytes are never part of a listing.
        assert 'data' not in body['attachments'][0]

        download = client.get(attachment['url'], headers=auth_headers)
        assert download.status_code == 200
        assert download.data == PDF_BYTES
        assert download.mimetype == 'application/pdf'
        assert 'attachment' in download.headers['Content-Disposition']
        assert 'receipt.pdf' in download.headers['Content-Disposition']

        deleted = client.delete(attachment['url'], headers=auth_headers)
        assert deleted.status_code == 200
        assert deleted.get_json()['message'] == "Attachment deleted"

        assert client.get(url, headers=auth_headers).get_json()['total'] == 0
        assert client.get(attachment['url'], headers=auth_headers).status_code == 404

    def test_a_missing_document_is_not_found(self, client, auth_headers):
        assert client.get('/api/invoices/9999/attachments',
                          headers=auth_headers).status_code == 404

        response = _upload(client, auth_headers, '/api/invoices/9999/attachments')
        assert response.status_code == 404

    def test_attachments_are_isolated_per_document(self, client, auth_headers, app):
        first = _invoice(client, auth_headers, app, number="INV-0001")
        second = _invoice(client, auth_headers, app, number="INV-0002")

        _upload(client, auth_headers, f"/api/invoices/{first['id']}/attachments")

        assert client.get(
            f"/api/invoices/{first['id']}/attachments", headers=auth_headers
        ).get_json()['total'] == 1
        assert client.get(
            f"/api/invoices/{second['id']}/attachments", headers=auth_headers
        ).get_json()['total'] == 0

    def test_deleting_the_invoice_takes_its_attachments_with_it(
        self, client, auth_headers, app
    ):
        invoice = _invoice(client, auth_headers, app)
        _upload(client, auth_headers, f"/api/invoices/{invoice['id']}/attachments")

        with app.app_context():
            assert DocumentAttachment.query.count() == 1

        assert client.delete(
            f"/api/invoices/{invoice['id']}", headers=auth_headers
        ).status_code == 200

        with app.app_context():
            assert DocumentAttachment.query.count() == 0

    def test_a_member_may_attach_and_remove(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)
        headers = member_headers(client)

        created = _upload(client, headers, f"/api/invoices/{invoice['id']}/attachments")
        assert created.status_code == 201

        url = created.get_json()['url']
        assert client.delete(url, headers=headers).status_code == 200

    def test_a_posted_invoice_may_still_be_given_evidence(
        self, client, auth_headers, app
    ):
        invoice = _invoice(client, auth_headers, app)
        posted = client.post(f"/api/invoices/{invoice['id']}/post", headers=auth_headers)
        assert posted.status_code == 200, posted.get_json()

        created = _upload(client, auth_headers, f"/api/invoices/{invoice['id']}/attachments")

        # A receipt that arrives after approval is still the evidence for the
        # document, and filing it changes no figure.
        assert created.status_code == 201


class TestBillAttachments:
    def test_upload_list_download_delete(self, client, auth_headers, app):
        bill = _bill(client, auth_headers, app)
        url = f"/api/bills/{bill['id']}/attachments"

        created = _upload(client, auth_headers, url, filename='delivery-note.png',
                          data=b'\x89PNG\r\n\x1a\n' + b'\x00' * 16)
        assert created.status_code == 201
        attachment = created.get_json()
        assert set(attachment) == ATTACHMENT_KEYS
        assert attachment['bill_id'] == bill['id']
        assert attachment['invoice_id'] is None
        assert attachment['mimetype'] == 'image/png'

        assert client.get(url, headers=auth_headers).get_json()['total'] == 1

        download = client.get(attachment['url'], headers=auth_headers)
        assert download.data == b'\x89PNG\r\n\x1a\n' + b'\x00' * 16
        assert 'delivery-note.png' in download.headers['Content-Disposition']

        assert client.delete(attachment['url'], headers=auth_headers).status_code == 200
        assert client.get(url, headers=auth_headers).get_json()['total'] == 0

    def test_a_missing_bill_is_not_found(self, client, auth_headers):
        assert client.get('/api/bills/9999/attachments',
                          headers=auth_headers).status_code == 404

    def test_deleting_the_bill_takes_its_attachments_with_it(
        self, client, auth_headers, app
    ):
        bill = _bill(client, auth_headers, app)
        _upload(client, auth_headers, f"/api/bills/{bill['id']}/attachments")

        assert client.delete(
            f"/api/bills/{bill['id']}", headers=auth_headers
        ).status_code == 200

        with app.app_context():
            assert DocumentAttachment.query.count() == 0


class TestUploadRules:
    def test_an_unsupported_type_is_refused_by_name(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(client, auth_headers,
                           f"/api/invoices/{invoice['id']}/attachments",
                           data=b'MZ\x90\x00', filename='virus.exe')

        assert response.status_code == 400
        message = response.get_json()['message']
        assert 'PDF' in message and 'TXT' in message
        with app.app_context():
            assert DocumentAttachment.query.count() == 0

    def test_an_empty_file_is_refused(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(client, auth_headers,
                           f"/api/invoices/{invoice['id']}/attachments", data=b'')

        assert response.status_code == 400
        assert response.get_json()['message'] == "The uploaded file is empty"

    def test_a_file_above_the_limit_is_refused(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(
            client, auth_headers, f"/api/invoices/{invoice['id']}/attachments",
            data=b'%PDF' + b'\x00' * MAX_ATTACHMENT_BYTES,
        )

        assert response.status_code == 413
        with app.app_context():
            assert DocumentAttachment.query.count() == 0

    def test_a_file_whose_extension_lies_is_refused(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(
            client, auth_headers, f"/api/invoices/{invoice['id']}/attachments",
            data=b'<script>alert(1)</script>', filename='receipt.png',
        )

        assert response.status_code == 400
        assert 'not the kind its name says' in response.get_json()['message']
        with app.app_context():
            assert DocumentAttachment.query.count() == 0

    def test_a_renamed_binary_is_not_accepted_as_text(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(
            client, auth_headers, f"/api/invoices/{invoice['id']}/attachments",
            data=b'\x00\x01\x02\x03', filename='export.csv',
        )

        assert response.status_code == 400

    def test_the_accepted_kinds_are_stored_under_their_own_mimetype(
        self, client, auth_headers, app
    ):
        invoice = _invoice(client, auth_headers, app)
        url = f"/api/invoices/{invoice['id']}/attachments"

        cases = [
            ('notes.csv', b'date,amount\n2026-01-01,10\n', 'text/csv'),
            ('notes.txt', b'hello\n', 'text/plain'),
            ('bundle.zip', b'PK\x03\x04' + b'\x00' * 8, 'application/zip'),
            ('sheet.xlsx', b'PK\x03\x04' + b'\x00' * 8,
             'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet'),
            ('letter.docx', b'PK\x03\x04' + b'\x00' * 8,
             'application/vnd.openxmlformats-officedocument.wordprocessingml.document'),
        ]

        for filename, data, mimetype in cases:
            response = _upload(client, auth_headers, url, data=data, filename=filename)
            assert response.status_code == 201, filename
            # The client's Content-Type is never used: the stored type comes from
            # the extension, and the bytes had to match it.
            assert response.get_json()['mimetype'] == mimetype

    def test_the_filename_is_reduced_to_its_basename(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(
            client, auth_headers, f"/api/invoices/{invoice['id']}/attachments",
            filename='../../etc/receipt.pdf',
        )

        assert response.status_code == 201
        assert response.get_json()['filename'] == 'receipt.pdf'

    def test_an_upload_needs_a_credential(self, client, auth_headers, app):
        invoice = _invoice(client, auth_headers, app)

        response = _upload(client, {}, f"/api/invoices/{invoice['id']}/attachments")

        assert response.status_code == 401
