"""The day-to-day bookkeeping loop, end to end, across the C.1 features.

Each Part C.1 issue is covered by its own module — bank reconciliation, credit
notes, attachments, the payments register, PDF delivery — and a unit-level test of
each can pass while the loop they are supposed to form does not close. This module
walks one small business's month through all of them at once:

* an invoice is posted, corrected by a credit note and settled by a receipt that
  arrives *before* anyone knows which invoice it belongs to (M-03, M-05);
* the receipt is applied to the invoice afterwards, without the ledger entry
  being restated (M-05);
* the receipt's supporting document is filed against the invoice and read back
  (M-06);
* the invoice is rendered as a PDF (M-07);
* the bank statement that contains the receipt is imported and reconciled against
  the ledger, and the reconciliation is completed (M-01).

The assertions are about the ledger agreeing with itself at every step: the trial
balance nets to zero, the A/R control account equals what the customers owe, and
the integrity check the application offers reports nothing.
"""

from datetime import date
from decimal import Decimal
from io import BytesIO

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.settings import Settings
from backend.models.tax import Tax
from backend.services import report_service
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
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Sales Tax Payable", code="2200", type="Liability",
                    subtype="Current Liability"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
        ])
        db.session.add(Settings(business_name="C.1 Test Co", default_currency="USD"))
        db.session.add(Tax(name="VAT", rate=Decimal('0.100000')))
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


def _ids(app):
    with app.app_context():
        return {
            'cash': Account.query.filter_by(code='1000').one().id,
            'ar': Account.query.filter_by(code='1200').one().id,
            'sales': Account.query.filter_by(code='4000').one().id,
            'tax': Tax.query.filter_by(name='VAT').one().id,
        }


def _customer(client, headers, name="Loop Customer"):
    response = client.post(
        '/api/customers', json={"name": name, "email": "loop@example.com"},
        headers=headers,
    )
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _posted_invoice(client, headers, app, customer_id, amount="100.00", tax_ids=()):
    """An invoice with one line, posted, so it is a receivable in the ledger."""
    ids = _ids(app)
    created = client.post('/api/invoices', json={
        "customer_id": customer_id,
        "issue_date": date.today().isoformat(),
        "due_date": date.today().isoformat(),
        "lines": [{
            "description": "Consulting",
            "quantity": 1,
            "unit_price": amount,
            "account_id": ids['sales'],
            "tax_ids": list(tax_ids),
        }],
    }, headers=headers)
    assert created.status_code == 201, created.get_json()
    invoice = created.get_json()

    posted = client.post(f"/api/invoices/{invoice['id']}/post", headers=headers)
    assert posted.status_code == 200, posted.get_json()
    return posted.get_json()


def _ledger_agrees(app):
    """The trial balance nets to zero and the integrity check reports nothing."""
    with app.app_context():
        trial = report_service.get_trial_balance(date.today(), date.today())
        assert Decimal(trial['total_debit']) == Decimal(trial['total_credit'])
        assert trial['balanced'] is True

        integrity = report_service.get_integrity_check()
        for check in (
            'trial_balance', 'balance_sheet', 'ar_subsidiary', 'ap_subsidiary',
            'journal_entries', 'orphaned_entries',
        ):
            assert integrity[check]['status'] == 'pass', (check, integrity[check])


def test_a_month_of_bookkeeping_closes_across_every_c1_feature(
    app, client, auth_headers
):
    ids = _ids(app)
    customer = _customer(client, auth_headers)

    # --- An invoice, and a credit note that corrects part of it (M-03) -------
    invoice = _posted_invoice(
        client, auth_headers, app, customer['id'], tax_ids=[ids['tax']]
    )
    assert Decimal(invoice['total']) == Decimal('110.00')

    note = client.post('/api/credit_notes', json={
        "customer_id": customer['id'],
        "invoice_id": invoice['id'],
        "issue_date": date.today().isoformat(),
        "reason": "Two hours were not worked",
        "lines": [{
            "description": "Consulting — correction",
            "quantity": 1,
            "unit_price": "10.00",
            "account_id": ids['sales'],
            "tax_ids": [ids['tax']],
        }],
    }, headers=auth_headers)
    assert note.status_code == 201, note.get_json()
    note_id = note.get_json()['id']
    assert client.post(f'/api/credit_notes/{note_id}/post', headers=auth_headers).status_code == 200

    corrected = client.get(f"/api/invoices/{invoice['id']}", headers=auth_headers).get_json()
    assert Decimal(corrected['balance']) == Decimal('99.00')
    _ledger_agrees(app)

    # --- A receipt that arrives before anyone knows what it settles (M-05) ---
    receipt = client.post('/api/payments', json={
        "date": date.today().isoformat(),
        "amount": "99.00",
        "customer_id": customer['id'],
        "invoice_id": None,
        "account_id": ids['cash'],
        "method": "Bank Transfer",
    }, headers=auth_headers)
    assert receipt.status_code == 201, receipt.get_json()
    receipt_id = receipt.get_json()['id']
    assert receipt.get_json()['is_unapplied'] is True

    # The money is in the ledger and the invoice still shows what it owes.
    still_owed = client.get(f"/api/invoices/{invoice['id']}", headers=auth_headers).get_json()
    assert Decimal(still_owed['balance']) == Decimal('99.00')

    unapplied = client.get('/api/payments?unapplied=true', headers=auth_headers).get_json()
    assert [row['id'] for row in unapplied['payments']] == [receipt_id]

    applied = client.post(
        f'/api/payments/{receipt_id}/apply', json={"invoice_id": invoice['id']},
        headers=auth_headers,
    )
    assert applied.status_code == 200, applied.get_json()

    settled = client.get(f"/api/invoices/{invoice['id']}", headers=auth_headers).get_json()
    assert settled['status'] == 'paid'
    assert Decimal(settled['balance']) == Decimal('0.00')
    assert Decimal(client.get(
        f"/api/customers/{customer['id']}", headers=auth_headers
    ).get_json()['balance']) == Decimal('0.00')
    _ledger_agrees(app)

    # --- The receipt's paperwork, filed against the invoice (M-06) -----------
    proof = b'%PDF-1.4\n% bank transfer confirmation\n'
    uploaded = client.post(
        f"/api/invoices/{invoice['id']}/attachments",
        data={'file': (BytesIO(proof), 'transfer.pdf')},
        content_type='multipart/form-data',
        headers=auth_headers,
    )
    assert uploaded.status_code == 201, uploaded.get_json()
    attachment = uploaded.get_json()
    assert attachment['filename'] == 'transfer.pdf'
    assert attachment['size'] == len(proof)

    listed = client.get(
        f"/api/invoices/{invoice['id']}/attachments", headers=auth_headers
    ).get_json()
    assert [row['id'] for row in listed['attachments']] == [attachment['id']]

    downloaded = client.get(attachment['url'], headers=auth_headers)
    assert downloaded.status_code == 200
    assert downloaded.data == proof
    assert 'transfer.pdf' in downloaded.headers['Content-Disposition']

    # --- The invoice as the customer receives it (M-07) ----------------------
    pdf = client.get(f"/api/invoices/{invoice['id']}/pdf", headers=auth_headers)
    assert pdf.status_code == 200
    assert pdf.mimetype == 'application/pdf'
    assert pdf.data.startswith(b'%PDF')
    assert b'INV-' in pdf.data

    # --- The statement that contains the receipt, reconciled (M-01) ----------
    bank_account = client.post('/api/bank_accounts', json={
        "name": "Business Checking",
        "account_number": "000-111-222",
        "account_id": ids['cash'],
    }, headers=auth_headers)
    assert bank_account.status_code == 201, bank_account.get_json()
    bank_account_id = bank_account.get_json()['id']

    opened = client.post('/api/reconciliations', json={
        "bank_account_id": bank_account_id,
        "start_date": date.today().isoformat(),
        "end_date": date.today().isoformat(),
        "ending_balance": "99.00",
    }, headers=auth_headers)
    assert opened.status_code == 201, opened.get_json()
    reconciliation_id = opened.get_json()['id']

    statement = client.post(
        f'/api/reconciliations/{reconciliation_id}/statement',
        data={'file': (BytesIO(
            b'date,description,amount\n'
            + date.today().isoformat().encode() + b',Loop Customer transfer,99.00\n'
        ), 'statement.csv')},
        content_type='multipart/form-data',
        headers=auth_headers,
    )
    assert statement.status_code == 200, statement.get_json()
    summary = statement.get_json()
    # The receipt is the only line on the account, and the import matched it.
    assert summary['statement_lines'][0]['matched'] is True
    assert summary['unmatched_statement_lines'] == 0

    cleared = client.put(
        f'/api/reconciliations/{reconciliation_id}/cleared-lines',
        json={"journal_entry_line_ids": [
            line['journal_entry_line_id'] for line in summary['lines']
        ]},
        headers=auth_headers,
    )
    assert cleared.status_code == 200, cleared.get_json()
    assert Decimal(cleared.get_json()['difference']) == Decimal('0.00')

    completed = client.post(
        f'/api/reconciliations/{reconciliation_id}/complete', headers=auth_headers
    )
    assert completed.status_code == 200, completed.get_json()
    assert completed.get_json()['status'] == 'completed'

    # The books still agree once everything has moved.
    _ledger_agrees(app)
