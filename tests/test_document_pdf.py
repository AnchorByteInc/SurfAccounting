"""The server-side PDF export (M-07).

Two things are checked here. The writer itself — that what it produces is a PDF a
reader will open, that it is reproducible, and that it measures text from the
font's own metrics — and the two endpoints that serve it, which are the part a
client sees.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.credit_note import CreditNote
from backend.models.customer import Customer
from backend.models.invoice import Invoice
from backend.models.settings import Settings
from backend.models.tax import Tax
from backend.models.vendor import Vendor
from backend.services.document_pdf_service import credit_note_pdf, invoice_pdf
from backend.utils.pdf import PdfDocument, string_width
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
        # A complete business block, so the header is exercised rather than the
        # "Surf Accounting" fallback.
        db.session.add(Settings(
            business_name="Test Biz",
            address="1 Beach Road",
            city="Cape Town",
            state="WC",
            zip="8001",
            email="billing@testbiz.example",
        ))
        db.session.add(Account(name="Sales", code="4000", type="Revenue"))
        db.session.add(Account(name="Expenses", code="5000", type="Expense"))
        db.session.add(Account(
            name="Accounts Receivable", code="1200", type="Asset",
            subtype="Accounts Receivable",
        ))
        db.session.add(Account(
            name="Accounts Payable", code="2000", type="Liability",
            subtype="Accounts Payable",
        ))
        db.session.add(Tax(name="VAT", rate=Decimal('0.15')))
        db.session.add(Customer(
            name="Test Customer",
            email="test@example.com",
            billing_address="9 Long Street\nCape Town",
        ))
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


def _ids(app):
    with app.app_context():
        return {
            'customer_id': Customer.query.first().id,
            'vendor_id': Vendor.query.first().id,
            'account_id': Account.query.filter_by(code="4000").first().id,
            'expense_account_id': Account.query.filter_by(code="5000").first().id,
            'tax_id': Tax.query.first().id,
        }


def _create_invoice(client, auth_headers, app, number="INV-0001", lines=None, **extra):
    ids = _ids(app)
    if lines is None:
        lines = [{
            "description": "Consulting",
            "quantity": 10,
            "unit_price": 100,
            "account_id": ids['account_id'],
            "tax_ids": [ids['tax_id']],
        }]
    payload = {
        "customer_id": ids['customer_id'],
        "invoice_number": number,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": lines,
        **extra,
    }
    response = client.post('/api/invoices', json=payload, headers=auth_headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _create_bill(client, auth_headers, app, number="BILL-0001"):
    ids = _ids(app)
    payload = {
        "vendor_id": ids['vendor_id'],
        "bill_number": number,
        "issue_date": date.today().isoformat(),
        "due_date": (date.today() + timedelta(days=30)).isoformat(),
        "lines": [{
            "description": "Office supplies",
            "quantity": 5,
            "unit_cost": 20,
            "account_id": ids['expense_account_id'],
        }],
    }
    response = client.post('/api/bills', json=payload, headers=auth_headers)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


class TestPdfWriter:
    def test_a_written_document_is_a_pdf_file(self):
        document = PdfDocument(title="Invoice INV-0001")
        document.text(50, 60, "INVOICE", size=18, bold=True)
        document.line(50, 80, 545, 80)

        pdf = document.to_bytes()

        assert pdf.startswith(b'%PDF-1.4')
        assert pdf.endswith(b'%%EOF')
        # A cross-reference table a reader can actually follow.
        assert b'\nxref\n' in pdf
        assert b'/Type /Catalog' in pdf
        assert b'/Type /Pages' in pdf
        assert b'/BaseFont /Helvetica' in pdf
        assert b'/BaseFont /Helvetica-Bold' in pdf

    def test_every_page_has_a_page_object(self):
        document = PdfDocument()
        document.text(50, 60, "Page one")
        document.add_page()
        document.text(50, 60, "Page two")

        pdf = document.to_bytes()

        assert document.page_count == 2
        assert b'/Count 2' in pdf
        assert pdf.count(b'/Type /Page ') == 2

    def test_the_same_document_produces_the_same_bytes(self):
        def build():
            document = PdfDocument(title="Invoice INV-0001")
            document.text(50, 60, "INVOICE", size=18, bold=True)
            document.text(545, 60, "INV-0001", align='right')
            document.line(50, 80, 545, 80)
            return document.to_bytes()

        # Nothing in the file records when it was written, so a document can be
        # compared byte for byte — which is what makes the rest of these tests
        # meaningful.
        assert build() == build()

    def test_the_ellipsis_of_a_truncated_cell_is_a_truncation(self):
        document = PdfDocument()
        document.text(50, 60, "a" * 200, width=60)

        assert b'...' in document.to_bytes()

    def test_a_character_winansi_cannot_encode_does_not_break_the_file(self):
        document = PdfDocument()
        document.text(50, 60, "Café — ✓ 😀 (pty)")

        pdf = document.to_bytes()

        # The encodable accented letter survives, the rest becomes "?", and the
        # parentheses are escaped instead of closing the string early.
        assert 'Café'.encode('cp1252') in pdf
        assert b'?' in pdf
        assert b'\\(' in pdf and b'\\)' in pdf


class TestStringWidth:
    def test_a_longer_string_is_wider(self):
        widths = [string_width("Description" * count) for count in range(1, 6)]

        assert widths == sorted(widths)
        assert widths[0] < widths[-1]

    def test_bold_is_wider_than_regular(self):
        assert string_width("Invoice", bold=True) > string_width("Invoice")

    def test_a_wider_size_is_wider(self):
        assert string_width("Invoice", size=20) > string_width("Invoice", size=10)

    def test_an_unmeasurable_character_still_has_a_width(self):
        # An emoji has no width in the table; it is measured as the "?" it will be
        # replaced with rather than as nothing.
        assert string_width("😀") > 0


class TestInvoicePdfEndpoint:
    def test_it_answers_with_a_pdf(self, client, auth_headers, app):
        invoice = _create_invoice(client, auth_headers, app)

        response = client.get(f"/api/invoices/{invoice['id']}/pdf", headers=auth_headers)

        assert response.status_code == 200
        assert response.mimetype == 'application/pdf'
        assert response.headers['Content-Disposition'] == (
            'inline; filename="INV-0001.pdf"'
        )
        assert response.data.startswith(b'%PDF')
        assert response.data.endswith(b'%%EOF')

    def test_it_needs_a_credential(self, client, auth_headers, app):
        invoice = _create_invoice(client, auth_headers, app)

        response = client.get(f"/api/invoices/{invoice['id']}/pdf")

        assert response.status_code == 401

    def test_a_missing_invoice_is_not_found(self, client, auth_headers):
        response = client.get('/api/invoices/9999/pdf', headers=auth_headers)

        assert response.status_code == 404

    def test_a_foreign_currency_invoice_prints_its_currency(
        self, client, auth_headers, app
    ):
        invoice = _create_invoice(
            client, auth_headers, app, number="INV-EUR",
            currency="EUR", exchange_rate="1.0850",
        )

        response = client.get(f"/api/invoices/{invoice['id']}/pdf", headers=auth_headers)

        assert response.status_code == 200
        # The currency and the rate it was posted at, so the page adds up in the
        # unit the customer was billed in.
        assert b'EUR' in response.data
        assert b'1.085' in response.data

    def test_an_invoice_with_no_lines_still_renders(self, client, auth_headers, app):
        invoice = _create_invoice(client, auth_headers, app, number="INV-ZERO", lines=[])

        response = client.get(f"/api/invoices/{invoice['id']}/pdf", headers=auth_headers)

        assert response.status_code == 200
        assert response.data.startswith(b'%PDF')

    def test_a_long_invoice_runs_onto_a_second_page(self, client, auth_headers, app):
        ids = _ids(app)
        lines = [
            {
                "description": f"Line {index}",
                "quantity": 1,
                "unit_price": 10,
                "account_id": ids['account_id'],
                "tax_ids": [],
            }
            for index in range(60)
        ]
        invoice = _create_invoice(
            client, auth_headers, app, number="INV-LONG", lines=lines
        )

        response = client.get(f"/api/invoices/{invoice['id']}/pdf", headers=auth_headers)

        assert response.status_code == 200
        assert b'/Count 2' in response.data

    def test_the_invoice_notes_are_printed(self, client, auth_headers, app):
        invoice = _create_invoice(
            client, auth_headers, app, number="INV-NOTES",
            notes="Payment within 30 days.",
        )

        response = client.get(f"/api/invoices/{invoice['id']}/pdf", headers=auth_headers)

        assert b'Payment within 30 days.' in response.data


class TestBillPdfEndpoint:
    def test_it_answers_with_a_pdf(self, client, auth_headers, app):
        bill = _create_bill(client, auth_headers, app)

        response = client.get(f"/api/bills/{bill['id']}/pdf", headers=auth_headers)

        assert response.status_code == 200
        assert response.mimetype == 'application/pdf'
        assert response.headers['Content-Disposition'] == (
            'inline; filename="BILL-0001.pdf"'
        )
        assert response.data.startswith(b'%PDF')
        assert response.data.endswith(b'%%EOF')

    def test_a_missing_bill_is_not_found(self, client, auth_headers):
        response = client.get('/api/bills/9999/pdf', headers=auth_headers)

        assert response.status_code == 404


class TestCreditNotePdf:
    def test_a_credit_note_renders_and_names_the_invoice_it_corrects(
        self, client, auth_headers, app
    ):
        invoice = _create_invoice(client, auth_headers, app, number="INV-0001")
        ids = _ids(app)

        with app.app_context():
            note = CreditNote(
                customer_id=ids['customer_id'],
                invoice_id=invoice['id'],
                credit_note_number="CN-0001",
                issue_date=date.today(),
                reason="Returned goods",
                currency="USD",
            )
            db.session.add(note)
            db.session.commit()
            pdf = credit_note_pdf(note)

        assert pdf.startswith(b'%PDF')
        assert b'Against invoice INV-0001' in pdf
        assert b'Returned goods' in pdf

    def test_a_credit_note_is_downloadable_from_its_own_endpoint(
        self, client, auth_headers, app
    ):
        invoice = _create_invoice(client, auth_headers, app, number="INV-0001")
        ids = _ids(app)

        with app.app_context():
            note = CreditNote(
                customer_id=ids['customer_id'],
                invoice_id=invoice['id'],
                credit_note_number="CN-0001",
                issue_date=date.today(),
                reason="Returned goods",
                currency="USD",
            )
            db.session.add(note)
            db.session.commit()
            note_id = note.id

        response = client.get(f'/api/credit_notes/{note_id}/pdf', headers=auth_headers)

        assert response.status_code == 200
        assert response.mimetype == 'application/pdf'
        assert response.data.startswith(b'%PDF')
        assert 'CN-0001.pdf' in response.headers['Content-Disposition']
        # A document is as private as the ledger it belongs to.
        assert client.get(f'/api/credit_notes/{note_id}/pdf').status_code == 401
        assert client.get('/api/credit_notes/9999/pdf', headers=auth_headers).status_code == 404

    def test_the_layout_is_shared_with_invoices(self, client, auth_headers, app):
        invoice = _create_invoice(client, auth_headers, app, number="INV-0001")

        with app.app_context():
            pdf = invoice_pdf(db.session.get(Invoice, invoice['id']))

        assert b'INVOICE' in pdf
        assert b'Test Biz' in pdf
        assert b'Balance due' in pdf

    def test_a_document_renders_before_the_business_is_configured(
        self, client, auth_headers, app
    ):
        invoice = _create_invoice(client, auth_headers, app, number="INV-0001")

        with app.app_context():
            Settings.query.delete()
            db.session.commit()
            pdf = invoice_pdf(db.session.get(Invoice, invoice['id']))

        # An installation that has not filled in its own details yet still prints
        # something a customer can read.
        assert b'Surf Accounting' in pdf
