"""Regression tests for the ledger controls in A.3.

F-03 — the balance invariant covers journal *lines*, a posted entry is corrected
by a reversal rather than a rewrite, and an entry the ledger derived from a
document belongs to that document.

F-21 — the CSV import validates the accounting period, treats each entry as its
own transaction, reports per row, offers a dry run, and never takes provenance
from the file.
"""

import io
from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry, JournalEntryLine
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
        db.session.add_all([
            Account(name="Cash", code="1000", type="Asset", subtype="Bank"),
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
        ])
        db.session.add(Customer(name="Statement Customer"))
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


def _account(code):
    return Account.query.filter_by(code=code).first()


def _manual_entry(day=None, amount=Decimal('100.00')):
    entry = JournalEntry(date=day or date.today(), memo="Manual entry", reference="JE-1")
    entry.lines = [
        JournalEntryLine(account_id=_account('1000').id, debit=amount),
        JournalEntryLine(account_id=_account('4000').id, credit=amount),
    ]
    db.session.add(entry)
    db.session.commit()
    return entry


def _posted_invoice():
    invoice = Invoice(
        customer_id=Customer.query.first().id,
        invoice_number="INV-0001",
        issue_date=date.today(),
        due_date=date.today(),
    )
    invoice.lines.append(InvoiceLine(
        account_id=_account('4000').id,
        description="Sale",
        quantity=Decimal('1.00'),
        unit_price=Decimal('100.00'),
    ))
    db.session.add(invoice)
    db.session.commit()
    post_invoice(invoice.id)
    db.session.commit()
    return invoice


# --- F-03: corrections are reversals, not rewrites ---

def test_a_manual_entry_can_be_reversed(client, auth_headers, app):
    with app.app_context():
        entry_id = _manual_entry().id

    response = client.post(f'/api/journal_entries/{entry_id}/reverse', headers=auth_headers)

    assert response.status_code == 201
    reversal = response.get_json()
    assert reversal['transaction_type'] == 'Reversal'
    assert reversal['reference'] == f'REV-{entry_id}'

    with app.app_context():
        original = db.session.get(JournalEntry, entry_id)
        # The original is untouched, so what was reported stays reported.
        assert original.is_balanced()
        assert original.lines[0].debit == Decimal('100.00')

        posted = db.session.get(JournalEntry, reversal['id'])
        assert sum(line.debit for line in posted.lines) == Decimal('100.00')
        assert sum(line.credit for line in posted.lines) == Decimal('100.00')

        # And the pair nets to nothing on every account it touched.
        assert sum(
            line.debit - line.credit
            for entry in (original, posted)
            for line in entry.lines
        ) == Decimal('0.00')


def test_an_entry_cannot_be_reversed_twice(client, auth_headers, app):
    with app.app_context():
        entry_id = _manual_entry().id

    first = client.post(f'/api/journal_entries/{entry_id}/reverse', headers=auth_headers)
    assert first.status_code == 201

    second = client.post(f'/api/journal_entries/{entry_id}/reverse', headers=auth_headers)
    assert second.status_code == 400
    assert "already been reversed" in second.get_json()['message']


def test_a_reversal_cannot_land_in_a_closed_period(client, auth_headers, app):
    with app.app_context():
        entry_id = _manual_entry().id
        db.session.add(AccountingPeriod(
            name="Closed year",
            start_date=date(date.today().year, 1, 1),
            end_date=date(date.today().year, 12, 31),
            is_closed=True,
        ))
        db.session.commit()

    response = client.post(f'/api/journal_entries/{entry_id}/reverse', headers=auth_headers)

    assert response.status_code == 400
    assert "closed accounting period" in response.get_json()['message']


def test_a_manual_entry_can_still_be_edited_and_deleted(client, auth_headers, app):
    with app.app_context():
        entry_id = _manual_entry().id

    assert client.put(
        f'/api/journal_entries/{entry_id}', json={"memo": "Corrected memo"}, headers=auth_headers
    ).status_code == 200

    assert client.delete(f'/api/journal_entries/{entry_id}', headers=auth_headers).status_code == 200


def test_editing_an_entry_replaces_its_lines_rather_than_appending_to_them(client, auth_headers, app):
    """The whole-entry edit is the supported correction path now.

    The SPA sends the entry back with its full list of lines. Those lines have to
    *replace* the ones the entry has: appending them would leave a stale line
    behind and unbalance the entry, which is what the line endpoints used to let a
    caller do one line at a time.
    """
    with app.app_context():
        entry = _manual_entry(amount=Decimal('100.00'))
        entry_id = entry.id
        line_ids = [line.id for line in entry.lines]

    response = client.put(f'/api/journal_entries/{entry_id}', json={
        "memo": "Corrected",
        "lines": [
            {"id": line_ids[0], "account_id": _account('1000').id, "debit": "25.00"},
            {"id": line_ids[1], "account_id": _account('4000').id, "credit": "25.00"},
        ],
    }, headers=auth_headers)

    assert response.status_code == 200

    with app.app_context():
        entry = db.session.get(JournalEntry, entry_id)
        assert entry.memo == "Corrected"
        assert len(entry.lines) == 2
        assert sum(line.debit for line in entry.lines) == Decimal('25.00')
        assert entry.is_balanced()


def test_an_unbalanced_whole_entry_edit_is_refused_and_changes_nothing(client, auth_headers, app):
    with app.app_context():
        entry_id = _manual_entry(amount=Decimal('100.00')).id

    response = client.put(f'/api/journal_entries/{entry_id}', json={
        "lines": [
            {"account_id": _account('1000').id, "debit": "99.00"},
            {"account_id": _account('4000').id, "credit": "1.00"},
        ],
    }, headers=auth_headers)

    assert response.status_code == 400
    assert "not balanced" in response.get_json()['message']

    with app.app_context():
        entry = db.session.get(JournalEntry, entry_id)
        assert len(entry.lines) == 2
        assert sum(line.debit for line in entry.lines) == Decimal('100.00')


def test_an_entry_the_ledger_posted_cannot_be_edited_through_the_api(client, auth_headers, app):
    with app.app_context():
        invoice_id = _posted_invoice().id
        entry = JournalEntry.query.filter_by(source_module='INV', source_id=invoice_id).one()
        entry_id = entry.id

    response = client.put(
        f'/api/journal_entries/{entry_id}', json={"memo": "Rewritten"}, headers=auth_headers
    )

    assert response.status_code == 400
    assert "posted by the ledger" in response.get_json()['message']

    response = client.delete(f'/api/journal_entries/{entry_id}', headers=auth_headers)
    assert response.status_code == 400

    with app.app_context():
        entry = db.session.get(JournalEntry, entry_id)
        assert entry is not None
        assert entry.memo == "Invoice INV-0001"


def test_an_entry_the_ledger_posted_cannot_be_reversed_by_hand(client, auth_headers, app):
    with app.app_context():
        invoice_id = _posted_invoice().id
        entry_id = JournalEntry.query.filter_by(
            source_module='INV', source_id=invoice_id
        ).one().id

    response = client.post(f'/api/journal_entries/{entry_id}/reverse', headers=auth_headers)

    assert response.status_code == 400
    assert "Void the record" in response.get_json()['message']


# --- F-21: the CSV import ---

HEADER = "date,reference,memo,account_code,debit,credit,description\n"


def _import(client, auth_headers, body, query=""):
    return client.post(
        f'/api/journal_entries/bulk-import{query}',
        data={'file': (io.BytesIO(body.encode()), 'journals.csv')},
        content_type='multipart/form-data',
        headers=auth_headers,
    )


def test_the_import_keeps_the_good_entries_and_reports_the_rest(client, auth_headers, app):
    body = HEADER + (
        "2026-03-01,JE-1,First,1000,100.00,,\n"
        ",,,4000,,100.00,\n"
        # Unbalanced on purpose: this entry must be refused, and only it.
        "2026-03-02,JE-2,Second,1000,50.00,,\n"
        ",,,4000,,10.00,\n"
    )

    response = _import(client, auth_headers, body)

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['count'] == 1
    assert payload['failed'] == 1
    assert [result['status'] for result in payload['results']] == ['imported', 'error']
    assert "not balanced" in payload['results'][1]['message']

    with app.app_context():
        entries = JournalEntry.query.all()
        assert len(entries) == 1
        assert entries[0].reference == 'JE-1'
        assert entries[0].is_balanced()


def test_a_bad_cell_only_costs_its_own_entry(client, auth_headers, app):
    body = HEADER + (
        "2026-03-01,JE-1,First,1000,100.00,,\n"
        ",,,4000,,100.00,\n"
        "2026-03-02,JE-2,Second,1000,not-a-number,,\n"
        ",,,4000,,10.00,\n"
    )

    response = _import(client, auth_headers, body)

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['count'] == 1
    assert payload['failed'] == 1
    assert "must be an amount" in payload['results'][1]['message']


def test_the_import_refuses_a_closed_accounting_period(client, auth_headers, app):
    with app.app_context():
        db.session.add(AccountingPeriod(
            name="Closed year",
            start_date=date(2026, 1, 1),
            end_date=date(2026, 12, 31),
            is_closed=True,
        ))
        db.session.commit()

    body = HEADER + (
        "2026-03-01,JE-1,First,1000,100.00,,\n"
        ",,,4000,,100.00,\n"
    )

    response = _import(client, auth_headers, body)

    payload = response.get_json()
    assert payload['count'] == 0
    assert payload['failed'] == 1
    assert "closed accounting period" in payload['results'][0]['message']

    with app.app_context():
        assert JournalEntry.query.count() == 0


def test_the_import_cannot_claim_to_be_another_records_entry(client, auth_headers, app):
    """`source_module`/`source_id` in the file are ignored, not trusted (F-21)."""
    body = (
        "date,reference,memo,account_code,debit,credit,source_module,source_id\n"
        "2026-03-01,JE-1,First,1000,100.00,,INV,42\n"
        ",,,4000,,100.00,INV,42\n"
    )

    response = _import(client, auth_headers, body)
    assert response.status_code == 201

    with app.app_context():
        entry = JournalEntry.query.one()
        assert entry.source_module is None
        assert entry.source_id is None


def test_a_dry_run_reports_without_writing_anything(client, auth_headers, app):
    body = HEADER + (
        "2026-03-01,JE-1,First,1000,100.00,,\n"
        ",,,4000,,100.00,\n"
    )

    response = _import(client, auth_headers, body, query="?dry_run=1")

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['dry_run'] is True
    assert payload['count'] == 1
    assert payload['results'][0]['status'] == 'valid'

    with app.app_context():
        assert JournalEntry.query.count() == 0


def test_an_unknown_account_is_reported_against_its_own_entry(client, auth_headers, app):
    body = HEADER + (
        "2026-03-01,JE-1,First,9999,100.00,,\n"
        ",,,4000,,100.00,\n"
    )

    response = _import(client, auth_headers, body)

    payload = response.get_json()
    assert payload['failed'] == 1
    assert "account code 9999 not found" in payload['results'][0]['message']
