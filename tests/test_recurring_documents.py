"""Recurring documents: a template that raises the same invoice or bill again (M-14).

A retainer, a rent bill, a subscription: the same document every month. These
tests pin down what a run does — it produces a *draft*, dated the period it was
owed rather than the day the run happened, with the template's lines copied and
its own next date moved on — and, just as importantly, what it refuses: a template
that is paused, finished, not due yet, or that could not produce a usable
document at all.

The two behaviours worth stating out loud, because both are choices:

* **one document per period.** A run with an `as_of` two months after the last
  document produces *two* documents, one for each month that was owed, not one
  standing in for both — a January retainer and a February retainer are two
  invoices.
* **a dry run writes nothing and burns nothing.** It reports the numbers the
  documents would carry, and the counter is rolled back with the transaction, so
  the real run that follows hands out the same numbers.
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
from backend.models.recurring import RecurringDocument
from backend.models.tax import Tax
from backend.models.vendor import Vendor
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
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Sales Tax Payable", code="2200", type="Liability",
                    subtype="Current Liability"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Expenses", code="5000", type="Expense", subtype="Expense"),
        ])
        db.session.add(Tax(name="GST", rate=Decimal('0.10')))
        db.session.add(Customer(name="Alice", email="alice@example.com"))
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


# --- Helpers -----------------------------------------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _customer(name="Alice"):
    return Customer.query.filter_by(name=name).one()


def _vendor(name="Acme Supplies"):
    return Vendor.query.filter_by(name=name).one()


def _line(account="4000", description="Retainer", quantity=1, unit_price="500.00",
          tax_ids=None):
    line = {
        "description": description,
        "quantity": quantity,
        "unit_price": unit_price,
        "account_id": _account(account).id,
    }
    if tax_ids is not None:
        line["tax_ids"] = tax_ids
    return line


def _create(client, headers, *, kind='invoice', frequency='monthly',
            start_date='2026-01-01', lines=None, **overrides):
    """Create a template through the API and return the response payload."""
    payload = {
        "name": "Office rent",
        "kind": kind,
        "frequency": frequency,
        "start_date": start_date,
        "lines": [_line()] if lines is None else lines,
    }
    if kind == 'invoice':
        payload["customer_id"] = _customer().id
    else:
        payload["vendor_id"] = _vendor().id
        payload["lines"] = [_line(account="5000")] if lines is None else lines
    payload.update(overrides)

    response = client.post('/api/recurring', json=payload, headers=headers)
    return response


def _created(client, headers, **kwargs):
    response = _create(client, headers, **kwargs)
    assert response.status_code == 201, response.get_json()
    return response.get_json()


def _run(client, headers, template_id, as_of='2026-01-01', dry_run=False):
    body = {"as_of": as_of}
    if dry_run:
        body["dry_run"] = True
    return client.post(f'/api/recurring/{template_id}/run', json=body, headers=headers)


def _run_all(client, headers, as_of='2026-01-01', dry_run=False):
    query = f'?as_of={as_of}' + ('&dry_run=1' if dry_run else '')
    return client.post(f'/api/recurring/run{query}', headers=headers)


def _template(client, headers, template_id):
    response = client.get(f'/api/recurring/{template_id}', headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


# --- Creating a template -----------------------------------------------------

class TestCreatingATemplate:
    def test_a_template_starts_on_its_start_date(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-15')

        assert template['name'] == "Office rent"
        assert template['kind'] == 'invoice'
        assert template['frequency'] == 'monthly'
        assert template['status'] == 'active'
        assert template['next_date'] == '2026-01-15'
        assert template['generated_count'] == 0
        assert template['last_generated_at'] is None
        assert template['counterparty_name'] == "Alice"
        # What one document would be worth, read from the lines.
        assert template['total'] == '500.00'

    def test_the_lines_and_their_taxes_are_kept(self, client, auth_headers):
        tax = Tax.query.filter_by(name="GST").one()
        template = _created(client, auth_headers, lines=[_line(tax_ids=[tax.id])])

        assert len(template['lines']) == 1
        line = template['lines'][0]
        assert line['description'] == "Retainer"
        assert line['account_id'] == _account("4000").id
        assert [rate['name'] for rate in line['taxes']] == ["GST"]

    def test_a_template_with_no_lines_is_refused(self, client, auth_headers):
        response = _create(client, auth_headers, lines=[])

        assert response.status_code == 400
        assert 'no lines' in response.get_json()['message']
        assert RecurringDocument.query.count() == 0

    def test_an_invoice_template_without_a_customer_is_refused(self, client, auth_headers):
        payload = {
            "name": "Office rent",
            "kind": "invoice",
            "frequency": "monthly",
            "start_date": "2026-01-01",
            "lines": [_line()],
        }
        response = client.post('/api/recurring', json=payload, headers=auth_headers)

        assert response.status_code == 400
        assert 'needs a customer' in response.get_json()['message']

    def test_a_bill_template_without_a_vendor_is_refused(self, client, auth_headers):
        payload = {
            "name": "Office rent",
            "kind": "bill",
            "frequency": "monthly",
            "start_date": "2026-01-01",
            "lines": [_line(account="5000")],
        }
        response = client.post('/api/recurring', json=payload, headers=auth_headers)

        assert response.status_code == 400
        assert 'needs a vendor' in response.get_json()['message']


# --- Generating --------------------------------------------------------------

class TestGenerating:
    def test_a_monthly_template_generates_a_draft_invoice(self, client, auth_headers):
        tax = Tax.query.filter_by(name="GST").one()
        template = _created(
            client, auth_headers, start_date='2026-01-01',
            lines=[_line(quantity=2, unit_price='500.00', tax_ids=[tax.id])],
        )

        response = _run(client, auth_headers, template['id'], as_of='2026-01-01')

        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert body['skipped'] is None
        generated = body['generated']
        assert generated['recurring_document_id'] == template['id']
        assert generated['document_type'] == 'invoice'
        assert generated['document_number'].startswith('INV-')

        invoice = db.session.get(Invoice, generated['document_id'])
        # A draft: nothing is in the ledger until a person posts it.
        assert invoice.status == 'draft'
        # Dated the period it was owed, not the day the run happened.
        assert invoice.issue_date == date(2026, 1, 1)
        # 30 days from the installation default: neither the customer nor the
        # template says otherwise.
        assert invoice.due_date == date(2026, 1, 31)
        assert invoice.customer_id == _customer().id
        assert invoice.notes == template['notes']

        assert len(invoice.lines) == 1
        line = invoice.lines[0]
        assert line.description == "Retainer"
        assert line.quantity == Decimal('2.00')
        assert line.unit_price == Decimal('500.00')
        assert line.account_id == _account("4000").id
        assert [rate.name for rate in line.taxes] == ["GST"]
        # 2 x 500 plus 10% tax.
        assert invoice.total == Decimal('1100.0000')

    def test_the_template_moves_on_by_one_period(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')

        _run(client, auth_headers, template['id'], as_of='2026-01-01')

        updated = _template(client, auth_headers, template['id'])
        assert updated['next_date'] == '2026-02-01'
        assert updated['generated_count'] == 1
        assert updated['last_generated_at'] is not None
        assert updated['status'] == 'active'

    def test_a_second_run_for_the_same_period_is_a_no_op(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')
        _run(client, auth_headers, template['id'], as_of='2026-01-01')

        second = _run(client, auth_headers, template['id'], as_of='2026-01-01')

        assert second.status_code == 400
        # The refusal names the date it becomes due.
        assert '2026-02-01' in second.get_json()['message']
        assert Invoice.query.count() == 1
        assert _template(client, auth_headers, template['id'])['generated_count'] == 1

    def test_a_catch_up_run_generates_one_document_per_period(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')
        # January is billed on time...
        _run(client, auth_headers, template['id'], as_of='2026-01-01')

        # ...and then nothing runs for two months, so the March run owes February
        # and March: two documents, one per period, each dated its own month.
        response = _run_all(client, auth_headers, as_of='2026-03-01')

        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert len(body['generated']) == 2
        assert [entry['document_type'] for entry in body['generated']] == ['invoice', 'invoice']

        dates = sorted(
            db.session.get(Invoice, entry['document_id']).issue_date
            for entry in body['generated']
        )
        assert dates == [date(2026, 2, 1), date(2026, 3, 1)]

        updated = _template(client, auth_headers, template['id'])
        assert updated['next_date'] == '2026-04-01'
        assert updated['generated_count'] == 3

        # Nothing left to do for the same day.
        again = _run_all(client, auth_headers, as_of='2026-03-01').get_json()
        assert again['generated'] == []
        assert again['skipped'][0]['recurring_document_id'] == template['id']
        assert '2026-04-01' in again['skipped'][0]['reason']

    def test_a_dry_run_writes_nothing_and_burns_no_number(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')

        response = _run_all(client, auth_headers, as_of='2026-01-01', dry_run=True)

        assert response.status_code == 200, response.get_json()
        body = response.get_json()
        assert body['dry_run'] is True
        assert len(body['generated']) == 1
        # The number it would carry, but no id: the row it would have is gone.
        assert body['generated'][0]['document_number'] == 'INV-0001'
        assert body['generated'][0]['document_id'] is None

        assert Invoice.query.count() == 0
        untouched = _template(client, auth_headers, template['id'])
        assert untouched['next_date'] == '2026-01-01'
        assert untouched['generated_count'] == 0

        # The counter moved inside the transaction and was rolled back with it.
        real = _run_all(client, auth_headers, as_of='2026-01-01').get_json()
        assert real['generated'][0]['document_number'] == 'INV-0001'

    def test_a_paused_template_generates_nothing(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')
        paused = client.post(f"/api/recurring/{template['id']}/pause", headers=auth_headers)
        assert paused.status_code == 200
        assert paused.get_json()['status'] == 'paused'

        refusal = _run(client, auth_headers, template['id'], as_of='2026-01-01')
        assert refusal.status_code == 400
        assert 'paused' in refusal.get_json()['message']

        bulk = _run_all(client, auth_headers, as_of='2026-01-01').get_json()
        assert bulk['generated'] == []
        assert 'paused' in bulk['skipped'][0]['reason']

        # Resuming picks the series up where it left off, so the missed period is
        # still owed rather than skipped.
        resumed = client.post(f"/api/recurring/{template['id']}/resume", headers=auth_headers)
        assert resumed.status_code == 200
        assert resumed.get_json()['next_date'] == '2026-01-01'
        assert _run(client, auth_headers, template['id'], as_of='2026-01-01').status_code == 200

    def test_an_end_date_in_the_past_finishes_the_template(self, client, auth_headers):
        template = _created(
            client, auth_headers, start_date='2026-01-01', end_date='2026-01-31'
        )

        response = _run(client, auth_headers, template['id'], as_of='2026-01-01')

        assert response.status_code == 200, response.get_json()
        updated = _template(client, auth_headers, template['id'])
        assert updated['status'] == 'finished'
        # The next date moved past the end, which is what finished it.
        assert updated['next_date'] == '2026-02-01'

        refusal = _run(client, auth_headers, template['id'], as_of='2026-06-01')
        assert refusal.status_code == 400
        assert 'finished' in refusal.get_json()['message']

    def test_a_bill_template_generates_a_numbered_draft_bill(self, client, auth_headers):
        template = _created(
            client, auth_headers, kind='bill', start_date='2026-01-01',
            lines=[_line(account="5000", description="Rent", unit_price="900.00")],
        )

        response = _run(client, auth_headers, template['id'], as_of='2026-01-01')

        assert response.status_code == 200, response.get_json()
        generated = response.get_json()['generated']
        assert generated['document_type'] == 'bill'
        assert generated['document_number'] == 'BILL-0001'

        bill = db.session.get(Bill, generated['document_id'])
        assert bill.status == 'draft'
        assert bill.bill_number == 'BILL-0001'
        assert bill.issue_date == date(2026, 1, 1)
        assert bill.vendor_id == _vendor().id
        assert len(bill.lines) == 1
        assert bill.lines[0].unit_cost == Decimal('900.00')
        assert bill.lines[0].account_id == _account("5000").id
        assert bill.total == Decimal('900.0000')

    def test_a_second_bill_template_continues_the_numbering(self, client, auth_headers):
        first = _created(client, auth_headers, kind='bill', start_date='2026-01-01',
                         lines=[_line(account="5000")])
        second = _created(client, auth_headers, kind='bill', start_date='2026-01-01',
                          name="Second retainer", lines=[_line(account="5000")])

        _run(client, auth_headers, first['id'], as_of='2026-01-01')
        response = _run(client, auth_headers, second['id'], as_of='2026-01-01')

        assert response.get_json()['generated']['document_number'] == 'BILL-0002'


# --- Editing, pausing and listing --------------------------------------------

class TestEditingAndListing:
    def test_the_lines_may_be_corrected_while_the_template_runs(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')

        response = client.put(
            f"/api/recurring/{template['id']}",
            json={"lines": [_line(unit_price="600.00")]},
            headers=auth_headers,
        )

        assert response.status_code == 200, response.get_json()
        assert response.get_json()['total'] == '600.00'

    def test_a_finished_template_cannot_be_edited(self, client, auth_headers):
        template = _created(
            client, auth_headers, start_date='2026-01-01', end_date='2026-01-31'
        )
        _run(client, auth_headers, template['id'], as_of='2026-01-01')

        response = client.put(
            f"/api/recurring/{template['id']}",
            json={"name": "Something else"},
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert 'finished' in response.get_json()['message']

    def test_the_status_is_not_writable_through_an_update(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')

        response = client.put(
            f"/api/recurring/{template['id']}",
            json={"status": "paused"},
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert 'status' in response.get_json()['message']
        assert _template(client, auth_headers, template['id'])['status'] == 'active'

    def test_a_template_cannot_be_resumed_once_its_end_date_has_passed(
        self, client, auth_headers
    ):
        today = date.today()
        template = _created(
            client, auth_headers,
            start_date=(today - timedelta(days=60)).isoformat(),
            end_date=(today - timedelta(days=30)).isoformat(),
        )
        client.post(f"/api/recurring/{template['id']}/pause", headers=auth_headers)

        response = client.post(f"/api/recurring/{template['id']}/resume", headers=auth_headers)

        assert response.status_code == 400
        assert 'has passed' in response.get_json()['message']

    def test_the_list_reports_what_is_due_and_what_is_owed(self, client, auth_headers):
        due = _created(client, auth_headers, start_date='2026-01-01')
        later = _created(
            client, auth_headers, name="Next year", start_date='2027-01-01'
        )

        listing = client.get('/api/recurring', headers=auth_headers).get_json()

        assert listing['total'] == 2
        rows = {row['name']: row for row in listing['recurring_documents']}
        assert rows["Office rent"]['is_due'] is True
        assert rows["Office rent"]['counterparty_name'] == "Alice"
        assert rows["Office rent"]['total'] == '500.00'
        assert rows["Next year"]['is_due'] is False

        only_due = client.get('/api/recurring?due=true', headers=auth_headers).get_json()
        assert [row['id'] for row in only_due['recurring_documents']] == [due['id']]
        assert later['id'] not in [row['id'] for row in only_due['recurring_documents']]

    def test_the_list_filters_by_kind_and_counterparty(self, client, auth_headers):
        invoice_template = _created(client, auth_headers, start_date='2026-01-01')
        bill_template = _created(client, auth_headers, kind='bill',
                                 start_date='2026-01-01', name="Rent",
                                 lines=[_line(account="5000")])

        bills = client.get('/api/recurring?kind=bill', headers=auth_headers).get_json()
        assert [row['id'] for row in bills['recurring_documents']] == [bill_template['id']]

        by_vendor = client.get(
            f"/api/recurring?vendor_id={_vendor().id}", headers=auth_headers
        ).get_json()
        assert [row['id'] for row in by_vendor['recurring_documents']] == [bill_template['id']]

        by_customer = client.get(
            f"/api/recurring?customer_id={_customer().id}", headers=auth_headers
        ).get_json()
        assert [row['id'] for row in by_customer['recurring_documents']] == [invoice_template['id']]

    def test_pagination_is_clamped(self, client, auth_headers):
        _created(client, auth_headers, start_date='2026-01-01')

        listing = client.get('/api/recurring?per_page=5000', headers=auth_headers).get_json()
        assert listing['per_page'] == 200

        # `per_page=0` is not "give me everything", it is the default page; a page
        # below 1 is page 1 (Q-01).
        listing = client.get('/api/recurring?page=0&per_page=0', headers=auth_headers).get_json()
        assert listing['current_page'] == 1
        assert listing['per_page'] == 10

    def test_a_bad_as_of_is_refused(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')

        response = client.post(
            f"/api/recurring/{template['id']}/run",
            json={"as_of": "next Tuesday"},
            headers=auth_headers,
        )

        assert response.status_code == 400
        assert 'ISO date' in response.get_json()['message']
        assert Invoice.query.count() == 0

    def test_a_template_can_be_deleted_and_its_documents_stay(self, client, auth_headers):
        template = _created(client, auth_headers, start_date='2026-01-01')
        generated = _run(client, auth_headers, template['id'], as_of='2026-01-01').get_json()

        response = client.delete(f"/api/recurring/{template['id']}", headers=auth_headers)

        assert response.status_code == 200
        assert RecurringDocument.query.count() == 0
        # The invoice it raised is an ordinary draft by now and is not deleted
        # with the template that produced it.
        assert db.session.get(Invoice, generated['generated']['document_id']) is not None
