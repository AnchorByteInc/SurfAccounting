"""The scheduled run: overdue statuses, recurring drafts and dunning letters (M-21, Q-10).

`status = 'overdue'` was a value nothing ever assigned — the aging reports, the
payment rules and the ledger all treated it as a posted document, and no code path
moved a document into it. The sweep in `services.ageing_service` is that path, and
the run in `services.scheduler_service` is the one job that does everything a day
owes: sweep, generate, chase.

What these tests pin down, in the order the choices matter:

* **which documents the sweep moves.** A posted invoice or bill past its due date
  with something left on it, and nothing else: not a draft, not a paid or cancelled
  document, not one that is settled, not one that is not due yet.
* **that it posts nothing.** The entry's id, its lines (ids included) and the trial
  balance are identical before and after — a relabelling, not a transaction.
* **that the audit trail records it.** The status change is described by the
  session hook in `utils/audit.py`, field-level, with no second write here.
* **that a run is repeatable**, and that a dry run writes nothing at all — no
  status change, no draft, no letter.

The mail provider is never called: `services.dunning_service` imports `send_email`,
so these tests patch that name and assert what the run asked it to deliver.
"""

import json
from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.audit import AuditLog
from backend.models.bill import Bill, BillLine
from backend.models.customer import Customer
from backend.models.document import LEDGER_STATUSES
from backend.models.dunning import DunningLetter
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry
from backend.models.payment import Payment
from backend.models.recurring import RecurringDocument
from backend.models.settings import Settings
from backend.models.vendor import Vendor
from backend.services import report_service
from backend.services.ageing_service import (
    BILL_DUE_STATUSES,
    INVOICE_DUE_STATUSES,
    mark_overdue,
)
from backend.services.bill_service import post_bill, void_bill
from backend.services.invoice_service import post_invoice, send_invoice, void_invoice
from backend.services.payment_service import apply_vendor_payment
from backend.services.scheduler_service import run_due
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
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Expenses", code="5000", type="Expense", subtype="Expense"),
        ])
        db.session.add(Settings(business_name="Scheduled Work Co", default_currency="USD"))
        db.session.add(Customer(name="Alice", email="alice@example.com"))
        db.session.add(Customer(name="Bob", email="bob@example.com"))
        db.session.add(Vendor(name="Acme Supplies", email="billing@acme.example"))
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
def mailer(monkeypatch):
    """Patch the mailer the dunning service sends through, and record the calls."""
    from backend.services import dunning_service

    calls = []

    def send_email(to, subject, text, html=None, attachments=None):
        calls.append({'to': to, 'subject': subject, 'text': text})
        return True

    monkeypatch.setattr(dunning_service, 'send_email', send_email)
    return calls


# --- Helpers -----------------------------------------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _customer(name="Alice"):
    return Customer.query.filter_by(name=name).one()


def _vendor(name="Acme Supplies"):
    return Vendor.query.filter_by(name=name).one()


def _invoice(number="INV-0001", days_overdue=30, unit_price="100.00", customer="Alice",
             post=True):
    """An invoice whose due date is `days_overdue` days ago, posted unless told not to."""
    issued = date.today() - timedelta(days=days_overdue + 30)
    invoice = Invoice(
        customer_id=_customer(customer).id,
        invoice_number=number,
        issue_date=issued,
        due_date=issued + timedelta(days=30),
    )
    invoice.lines.append(InvoiceLine(
        description="Consulting",
        quantity=Decimal("1.00"),
        unit_price=Decimal(unit_price),
        account_id=_account("4000").id,
    ))
    db.session.add(invoice)
    db.session.commit()

    if post:
        post_invoice(invoice.id)
        db.session.commit()
    return invoice


def _bill(number="BILL-0001", days_overdue=30, unit_cost="100.00", post=True):
    """A bill whose due date is `days_overdue` days ago, approved unless told not to."""
    issued = date.today() - timedelta(days=days_overdue + 30)
    bill = Bill(
        vendor_id=_vendor().id,
        bill_number=number,
        issue_date=issued,
        due_date=issued + timedelta(days=30),
    )
    bill.lines.append(BillLine(
        description="Office rent",
        quantity=Decimal("1.00"),
        unit_cost=Decimal(unit_cost),
        account_id=_account("5000").id,
    ))
    db.session.add(bill)
    db.session.commit()

    if post:
        post_bill(bill.id)
        db.session.commit()
    return bill


def _pay_invoice(invoice, amount="100.00"):
    """Settle part or all of an invoice, which is what a recorded receipt does."""
    db.session.add(Payment(
        date=date.today(),
        amount=Decimal(amount),
        customer_id=invoice.customer_id,
        invoice_id=invoice.id,
        account_id=_account("1000").id,
    ))
    db.session.commit()
    return invoice


def _pay_bill(bill, amount="100.00"):
    apply_vendor_payment(
        Decimal(amount), date.today(), bill.vendor_id, bill_id=bill.id,
        account_id=_account("1000").id,
    )
    db.session.commit()
    return bill


def _entry_snapshot(source_module, source_id):
    """The entry a document posted, as it reads back from the database."""
    entry = JournalEntry.query.filter_by(
        source_module=source_module, source_id=source_id
    ).one()
    return {
        'id': entry.id,
        'date': entry.date,
        'memo': entry.memo,
        'reference': entry.reference,
        'lines': [
            (line.id, line.account_id, line.debit, line.credit, line.description)
            for line in entry.lines
        ],
    }


def _reload():
    """Read everything back from the database, so a rewrite cannot hide behind the session."""
    db.session.commit()
    db.session.expire_all()


# --- Which documents the sweep moves -----------------------------------------

class TestWhatTheSweepMoves:
    def test_an_invoice_past_its_due_date_becomes_overdue(self, app):
        invoice = _invoice(days_overdue=30)

        moved = mark_overdue(date.today())

        assert invoice.status == 'overdue'
        assert [row['document_number'] for row in moved] == ["INV-0001"]
        assert moved[0]['document_type'] == 'invoice'
        assert moved[0]['document_id'] == invoice.id
        assert moved[0]['days_overdue'] == 30
        assert moved[0]['balance'] == '100.00'
        assert moved[0]['currency'] == 'USD'

    def test_a_sent_invoice_becomes_overdue(self, app):
        invoice = _invoice(days_overdue=30)
        send_invoice(invoice.id)
        db.session.commit()

        mark_overdue(date.today())

        assert invoice.status == 'overdue'

    def test_an_invoice_that_is_not_due_yet_is_left_alone(self, app):
        invoice = _invoice(days_overdue=-10)

        moved = mark_overdue(date.today())

        assert invoice.status == 'approved'
        assert moved == []

    def test_an_invoice_due_today_is_not_overdue_yet(self, app):
        invoice = _invoice(days_overdue=0)

        mark_overdue(date.today())

        assert invoice.status == 'approved'

    def test_a_draft_invoice_is_left_alone(self, app):
        invoice = _invoice(days_overdue=30, post=False)

        moved = mark_overdue(date.today())

        # A draft is not a receivable, so it has no due date it could have missed.
        assert invoice.status == 'draft'
        assert moved == []

    def test_a_paid_invoice_is_left_alone(self, app):
        invoice = _invoice(days_overdue=30)
        _pay_invoice(invoice)

        moved = mark_overdue(date.today())

        assert invoice.status == 'paid'
        assert invoice.balance == Decimal('0.00')
        assert moved == []

    def test_a_cancelled_invoice_is_left_alone(self, app):
        invoice = _invoice(days_overdue=30)
        void_invoice(invoice.id)
        db.session.commit()

        moved = mark_overdue(date.today())

        assert invoice.status == 'cancelled'
        assert moved == []

    def test_a_partly_paid_invoice_is_overdue_for_what_is_left(self, app):
        invoice = _invoice(days_overdue=30)
        _pay_invoice(invoice, "40.00")

        moved = mark_overdue(date.today())

        assert invoice.status == 'overdue'
        assert moved[0]['balance'] == '60.00'

    def test_a_bill_past_its_due_date_becomes_overdue(self, app):
        bill = _bill(days_overdue=30)

        moved = mark_overdue(date.today())

        assert bill.status == 'overdue'
        assert [row['document_number'] for row in moved] == ["BILL-0001"]
        assert moved[0]['document_type'] == 'bill'

    def test_a_bill_that_is_not_due_yet_is_left_alone(self, app):
        bill = _bill(days_overdue=-10)

        moved = mark_overdue(date.today())

        assert bill.status == 'approved'
        assert moved == []

    def test_a_draft_paid_or_cancelled_bill_is_left_alone(self, app):
        draft = _bill(number="BILL-0001", post=False)
        paid = _bill(number="BILL-0002")
        _pay_bill(paid)
        cancelled = _bill(number="BILL-0003")
        void_bill(cancelled.id)
        db.session.commit()

        moved = mark_overdue(date.today())

        assert draft.status == 'draft'
        assert paid.status == 'paid'
        assert cancelled.status == 'cancelled'
        assert moved == []

    def test_the_sweep_only_moves_posted_documents(self):
        """The statuses it moves out of are the model's own posted vocabulary."""
        starting_points = set(INVOICE_DUE_STATUSES) | set(BILL_DUE_STATUSES)
        assert starting_points <= set(LEDGER_STATUSES)
        # `paid` owes nothing and `overdue` is where the sweep would put it.
        assert 'paid' not in starting_points
        assert 'overdue' not in starting_points
        # A bill is never sent, so only an invoice starts in `sent`.
        assert 'sent' in INVOICE_DUE_STATUSES
        assert 'sent' not in BILL_DUE_STATUSES

    def test_a_second_run_moves_nothing(self, app):
        _invoice(days_overdue=30)
        _bill(days_overdue=30)

        first = mark_overdue(date.today())
        second = mark_overdue(date.today())

        assert len(first) == 2
        assert second == []

    def test_the_report_is_in_the_order_the_sweep_worked(self, app):
        _invoice(number="INV-0002", days_overdue=10)
        _invoice(number="INV-0001", days_overdue=40)
        _bill(number="BILL-0001", days_overdue=20)

        moved = mark_overdue(date.today())

        # Most overdue first within each kind, invoices before bills.
        assert [row['document_number'] for row in moved] == [
            "INV-0001", "INV-0002", "BILL-0001",
        ]


# --- It posts nothing --------------------------------------------------------

class TestTheSweepPostsNothing:
    def test_no_entry_is_created_or_rewritten(self, app):
        overdue = _invoice(number="INV-0001", days_overdue=30)
        current = _invoice(number="INV-0002", days_overdue=-10)
        bill = _bill(days_overdue=30)

        _reload()
        before = {
            'entries': [
                (entry.id, entry.source_module, entry.source_id)
                for entry in JournalEntry.query.order_by(JournalEntry.id).all()
            ],
            'invoices': {
                document.id: _entry_snapshot('INV', document.id)
                for document in (overdue, current)
            },
            'bill': _entry_snapshot('BILL', bill.id),
            'trial_balance': report_service.get_trial_balance(),
        }

        mark_overdue(date.today())

        _reload()

        # No new entry, and the entries that existed still carry the same lines —
        # the same line ids, because a rewrite would delete and re-insert them.
        assert [
            (entry.id, entry.source_module, entry.source_id)
            for entry in JournalEntry.query.order_by(JournalEntry.id).all()
        ] == before['entries']
        for document_id, snapshot in before['invoices'].items():
            assert _entry_snapshot('INV', document_id) == snapshot
        assert _entry_snapshot('BILL', bill.id) == before['bill']

        # And the ledger still adds up, to the same figures.
        assert report_service.get_trial_balance() == before['trial_balance']

    def test_the_integrity_check_still_passes(self, app):
        _invoice(number="INV-0001", days_overdue=30)
        _bill(number="BILL-0001", days_overdue=30)

        mark_overdue(date.today())
        _reload()

        integrity = report_service.get_integrity_check()
        for check in (
            'trial_balance', 'balance_sheet', 'ar_subsidiary', 'ap_subsidiary',
            'journal_entries', 'orphaned_entries',
        ):
            assert integrity[check]['status'] == 'pass', (check, integrity[check])

    def test_the_audit_trail_records_the_status_change(self, app):
        invoice = _invoice(days_overdue=30)

        mark_overdue(date.today())
        _reload()

        row = (
            AuditLog.query
            .filter_by(entity='invoices', entity_id=str(invoice.id), action='update')
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert row is not None
        # Field-level, from the session hook — the sweep writes no audit row itself.
        assert json.loads(row.changes) == {'status': ['approved', 'overdue']}
        assert row.actor == 'system'
        assert row.credential == 'system'

    def test_the_audit_trail_records_a_bills_status_change(self, app):
        bill = _bill(days_overdue=30)

        mark_overdue(date.today())
        _reload()

        row = (
            AuditLog.query
            .filter_by(entity='bills', entity_id=str(bill.id), action='update')
            .order_by(AuditLog.id.desc())
            .first()
        )
        assert row is not None
        assert json.loads(row.changes) == {'status': ['approved', 'overdue']}


# --- The whole run -----------------------------------------------------------

def _template(client, headers, start_date=None):
    """A monthly retainer template, created through the API like a person would."""
    response = client.post('/api/recurring', json={
        "name": "Office rent",
        "kind": "invoice",
        "frequency": "monthly",
        "start_date": (start_date or date.today()).isoformat(),
        "customer_id": _customer().id,
        "lines": [{
            "description": "Retainer",
            "quantity": 1,
            "unit_price": "500.00",
            "account_id": _account("4000").id,
        }],
    }, headers=headers)
    assert response.status_code == 201, response.get_json()
    return RecurringDocument.query.filter_by(name="Office rent").one()


class TestTheWholeRun:
    def test_one_run_generates_the_draft_and_chases_the_invoice(
        self, app, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice(days_overdue=30)
        template = _template(client, auth_headers)

        report = run_due(date.today())

        # The sweep moved the invoice, and the run says so.
        assert report['as_of'] == date.today().isoformat()
        assert report['dry_run'] is False
        assert [row['document_number'] for row in report['overdue']] == [
            invoice.invoice_number
        ]

        # The template produced one draft, dated the period it was owed.
        generated = report['recurring']['generated']
        assert len(generated) == 1
        assert generated[0]['name'] == "Office rent"
        assert generated[0]['document_type'] == 'invoice'
        assert generated[0]['document_id'] is not None

        draft = db.session.get(Invoice, generated[0]['document_id'])
        assert draft.status == 'draft'
        assert draft.issue_date == date.today()
        assert draft.total == Decimal('500.0000')
        assert template.generated_count == 1
        assert template.next_date > date.today()

        # The invoice was chased, once, and the letter went out.
        sent = report['dunning']['sent']
        assert [row['invoice_number'] for row in sent] == [invoice.invoice_number]
        assert sent[0]['level'] == 1
        assert sent[0]['delivered'] is True
        assert len(mailer) == 1
        assert mailer[0]['to'] == "alice@example.com"
        assert DunningLetter.query.count() == 1

        # And the status the screens show is the one the run just set.
        assert invoice.status == 'overdue'

    def test_a_dry_run_writes_nothing_at_all(
        self, app, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice(days_overdue=30)
        template = _template(client, auth_headers)
        next_date = template.next_date
        invoices_before = Invoice.query.count()

        report = run_due(date.today(), dry_run=True)

        # It reports what a real run would do...
        assert report['dry_run'] is True
        assert [row['document_number'] for row in report['overdue']] == [
            invoice.invoice_number
        ]
        assert len(report['recurring']['generated']) == 1
        assert report['recurring']['generated'][0]['document_id'] is None
        assert [row['invoice_number'] for row in report['dunning']['sent']] == [
            invoice.invoice_number
        ]

        # ...and writes none of it.
        _reload()
        assert db.session.get(Invoice, invoice.id).status == 'approved'
        assert Invoice.query.count() == invoices_before
        assert DunningLetter.query.count() == 0
        assert mailer == []
        assert db.session.get(RecurringDocument, template.id).generated_count == 0
        assert db.session.get(RecurringDocument, template.id).next_date == next_date

    def test_a_second_run_in_the_same_day_does_nothing(
        self, app, client, auth_headers, mailgun, mailer
    ):
        _invoice(days_overdue=30)
        _template(client, auth_headers)

        run_due(date.today())
        second = run_due(date.today())

        assert second['overdue'] == []
        assert second['recurring']['generated'] == []
        assert second['dunning']['sent'] == []
        assert DunningLetter.query.count() == 1
        assert len(mailer) == 1

    def test_a_day_with_nothing_due_reports_three_empty_answers(
        self, app, client, auth_headers, mailgun, mailer
    ):
        report = run_due(date.today())

        assert report['overdue'] == []
        assert report['recurring']['generated'] == []
        assert report['dunning']['sent'] == []
        assert mailer == []


# --- The SPA's button keeps the statuses fresh -------------------------------

class TestTheDunningEndpointSweepsFirst:
    def test_running_dunning_marks_the_invoice_overdue(
        self, app, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice(days_overdue=30)

        response = client.post('/api/dunning/run', headers=auth_headers)

        assert response.status_code == 200, response.get_json()
        assert response.get_json()['sent'][0]['invoice_number'] == invoice.invoice_number
        _reload()
        assert db.session.get(Invoice, invoice.id).status == 'overdue'

    def test_a_dry_run_leaves_the_status_alone(
        self, app, client, auth_headers, mailgun, mailer
    ):
        invoice = _invoice(days_overdue=30)

        response = client.post('/api/dunning/run?dry_run=1', headers=auth_headers)

        assert response.status_code == 200, response.get_json()
        _reload()
        assert db.session.get(Invoice, invoice.id).status == 'approved'
        assert DunningLetter.query.count() == 0
