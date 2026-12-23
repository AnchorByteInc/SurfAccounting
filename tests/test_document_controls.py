"""The controls an invoice or a bill has to pass before it reaches the ledger.

Each test here pins down one way the document API used to lose or misstate money:
a `status` that any caller could write, which posted into a closed period and
completed an invoice with no cash (F-02); a posted document that stayed editable
and silently rewrote its own ledger entry (F-08); a delete that took the entry
and the document number with it (F-04); a partly paid bill that could be voided,
stranding the payment's entry (F-05); drafts counted as receivables and payables
(F-07); a document number read off the last row instead of a sequence (F-19); and
a `paid` status derived from a balance rather than from money (F-22).

The assertions are about the ledger as much as about the response: a refusal has
to leave the trial balance and the subsidiary ledgers exactly as they were.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.models.bill import Bill, BillLine
from backend.models.customer import Customer
from backend.models.document_sequence import DocumentSequence
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.journal import JournalEntry, JournalEntryLine
from backend.models.payment import Payment
from backend.models.vendor import Vendor
from backend.services.bill_service import post_bill
from backend.services.invoice_service import post_invoice
from backend.services.payment_service import apply_payment, apply_vendor_payment, delete_payment
from backend.services.report_service import get_ar_aging, get_integrity_check
from backend.utils.ledger import get_account_balance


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
            Account(name="Rent", code="5300", type="Expense", subtype="Operating Expense"),
        ])
        db.session.add_all([Customer(name="Alice"), Vendor(name="Acme")])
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
    token = response.get_json()['access_token']
    return {"Authorization": f"Bearer {token}"}


# --- Fixtures for the documents under test -----------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _customer():
    return Customer.query.filter_by(name="Alice").one()


def _vendor():
    return Vendor.query.filter_by(name="Acme").one()


def _invoice(number="INV-CTRL-1", unit_price="100.00", post=True, issue_date=None):
    """An invoice with one priced line, posted unless `post` is false."""
    issue_date = issue_date or date.today()
    invoice = Invoice(
        customer_id=_customer().id,
        invoice_number=number,
        issue_date=issue_date,
        due_date=issue_date + timedelta(days=30),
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


def _bill(number="BILL-CTRL-1", unit_cost="200.00", post=True):
    """A bill with one priced line, approved unless `post` is false."""
    bill = Bill(
        vendor_id=_vendor().id,
        bill_number=number,
        issue_date=date.today(),
        due_date=date.today() + timedelta(days=30),
    )
    db.session.add(bill)
    db.session.add(BillLine(
        bill=bill,
        description="Rent",
        quantity=Decimal("1.00"),
        unit_cost=Decimal(unit_cost),
        account_id=_account("5300").id,
    ))
    db.session.commit()

    if post:
        post_bill(bill.id)
        db.session.commit()
    return bill


def _close_period(start, end):
    """Lock the accounting period `start`..`end`."""
    db.session.add(AccountingPeriod(
        name="Closed year", start_date=start, end_date=end, is_closed=True
    ))
    db.session.commit()


def _entry(module, source_id):
    return JournalEntry.query.filter_by(source_module=module, source_id=source_id).first()


def _trial_balance_sum():
    return sum(
        (line.debit - line.credit for entry in JournalEntry.query.all()
         for line in entry.lines),
        Decimal("0.00"),
    )


# --- F-02: the status belongs to the lifecycle, not to an update -------------

def test_approving_an_invoice_through_an_update_is_refused(client, auth_headers, app):
    """F-02: `PUT {"status": "approved"}` posted with no validation at all."""
    with app.app_context():
        # The invoice sits in a year that has already been closed.
        invoice = _invoice(post=False, issue_date=date(2024, 1, 15))
        invoice_id = invoice.id
        _close_period(date(2024, 1, 1), date(2024, 12, 31))

    response = client.put(f'/api/invoices/{invoice_id}', json={"status": "approved"},
                          headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()["message"]

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.status == "draft"
        assert _entry("INV", invoice_id) is None


def test_marking_an_invoice_paid_through_an_update_is_refused(client, auth_headers, app):
    """F-02: `PUT {"status": "paid"}` cleared the balance with no cash at all."""
    with app.app_context():
        invoice_id = _invoice().id

    response = client.put(f'/api/invoices/{invoice_id}', json={"status": "paid"},
                          headers=auth_headers)

    assert response.status_code == 400

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.status == "approved"
        assert invoice.balance == Decimal("100.00")
        assert Payment.query.count() == 0


def test_the_invoice_number_cannot_be_rewritten(client, auth_headers, app):
    """F-02 / F-19: a number is assigned once, and reassigning it frees the old one."""
    with app.app_context():
        invoice_id = _invoice().id

    response = client.put(f'/api/invoices/{invoice_id}',
                          json={"invoice_number": "INV-SOMETHING-ELSE"},
                          headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be changed" in response.get_json()["message"]

    with app.app_context():
        assert db.session.get(Invoice, invoice_id).invoice_number == "INV-CTRL-1"


def test_the_ledger_sync_refuses_a_posting_into_a_closed_period(app):
    """F-02: the sync helper validates the date itself, whatever the caller did."""
    with app.app_context():
        invoice = _invoice(post=False, issue_date=date(2024, 1, 15))
        _close_period(date(2024, 1, 1), date(2024, 12, 31))

        # The update path is bypassed entirely here, which is exactly the case the
        # second line of defence exists for.
        invoice.status = "approved"
        with pytest.raises(ValueError, match="closed accounting period"):
            db.session.commit()

        db.session.rollback()


# --- F-08: a posted document is frozen --------------------------------------

def test_a_posted_invoice_cannot_be_updated(client, auth_headers, app):
    """F-08: an edit silently rebuilt the entry of an invoice already reported on."""
    with app.app_context():
        invoice_id = _invoice().id

    response = client.put(f'/api/invoices/{invoice_id}',
                          json={"due_date": (date.today() + timedelta(days=60)).isoformat()},
                          headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be edited" in response.get_json()["message"]

    with app.app_context():
        entry = _entry("INV", invoice_id)
        assert entry is not None
        assert sum(line.debit for line in entry.lines) == Decimal("100.00")


def test_a_draft_invoice_can_still_be_updated(client, auth_headers, app):
    """The freeze is for posted documents only: data entry still works."""
    with app.app_context():
        invoice_id = _invoice(post=False).id

    new_due_date = (date.today() + timedelta(days=60)).isoformat()
    response = client.put(f'/api/invoices/{invoice_id}', json={"due_date": new_due_date},
                          headers=auth_headers)

    assert response.status_code == 200
    assert response.get_json()["due_date"] == new_due_date


def test_a_posted_bill_cannot_be_updated(client, auth_headers, app):
    with app.app_context():
        bill_id = _bill().id

    response = client.put(f'/api/bills/{bill_id}',
                          json={"due_date": (date.today() + timedelta(days=60)).isoformat()},
                          headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be edited" in response.get_json()["message"]


def test_a_line_of_a_posted_bill_cannot_be_edited(client, auth_headers, app):
    with app.app_context():
        bill = _bill()
        bill_id, line_id = bill.id, bill.lines[0].id

    response = client.put(f'/api/bill_lines/{line_id}', json={"unit_cost": 999},
                          headers=auth_headers)

    assert response.status_code == 400
    assert "cannot be edited" in response.get_json()["message"]

    with app.app_context():
        entry = _entry("BILL", bill_id)
        assert sum(line.credit for line in entry.lines) == Decimal("200.00")


# --- F-04: deleting is for drafts, voiding keeps the evidence ---------------

def test_a_posted_invoice_cannot_be_deleted(client, auth_headers, app):
    """F-04: deleting took the ledger entry and the document number with it."""
    with app.app_context():
        invoice_id = _invoice().id

    response = client.delete(f'/api/invoices/{invoice_id}', headers=auth_headers)

    assert response.status_code == 400
    assert "Void it instead" in response.get_json()["message"]

    with app.app_context():
        assert db.session.get(Invoice, invoice_id) is not None
        assert _entry("INV", invoice_id) is not None


def test_a_posted_bill_cannot_be_deleted(client, auth_headers, app):
    with app.app_context():
        bill_id = _bill().id

    response = client.delete(f'/api/bills/{bill_id}', headers=auth_headers)

    assert response.status_code == 400
    assert "Void it instead" in response.get_json()["message"]

    with app.app_context():
        assert db.session.get(Bill, bill_id) is not None


def test_deleting_a_draft_invoice_leaves_no_ledger_entry_behind(client, auth_headers, app):
    with app.app_context():
        invoice_id = _invoice(post=False).id

    response = client.delete(f'/api/invoices/{invoice_id}', headers=auth_headers)

    assert response.status_code == 200

    with app.app_context():
        assert db.session.get(Invoice, invoice_id) is None
        assert _entry("INV", invoice_id) is None
        assert _trial_balance_sum() == Decimal("0.00")


def test_voiding_an_invoice_keeps_it_and_reverses_its_entry(client, auth_headers, app):
    """F-04: the document, its number and its entry survive; a reversal offsets it."""
    with app.app_context():
        invoice_id = _invoice().id

    response = client.post(f'/api/invoices/{invoice_id}/void', headers=auth_headers)

    assert response.status_code == 200
    assert response.get_json()["status"] == "cancelled"

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.invoice_number == "INV-CTRL-1"
        assert invoice.balance == Decimal("0.00")
        assert invoice.cancelled_date == date.today()

        original = _entry("INV", invoice_id)
        assert original is not None
        assert sum(line.debit for line in original.lines) == Decimal("100.00")

        reversal = _entry("INVR", invoice_id)
        assert reversal is not None
        assert reversal.is_balanced()
        assert reversal.date == date.today()

        # The receivable is back to zero, the way a delete used to leave it.
        assert get_account_balance(_account("1200").id) == Decimal("0.00")
        assert _customer().balance == Decimal("0.00")
        assert _trial_balance_sum() == Decimal("0.00")


def test_voiding_a_bill_keeps_it_and_reverses_its_entry(client, auth_headers, app):
    with app.app_context():
        bill_id = _bill().id

    response = client.post(f'/api/bills/{bill_id}/void', headers=auth_headers)

    assert response.status_code == 200

    with app.app_context():
        assert db.session.get(Bill, bill_id).status == "cancelled"
        assert _entry("BILL", bill_id) is not None
        assert _entry("BILLR", bill_id).is_balanced()
        assert get_account_balance(_account("2000").id) == Decimal("0.00")
        assert _vendor().balance == Decimal("0.00")


def test_an_invoice_cannot_be_voided_into_a_closed_period(client, auth_headers, app):
    """The reversal is a posting, so it may not land in a signed-off month."""
    with app.app_context():
        invoice_id = _invoice().id
        _close_period(date.today().replace(month=1, day=1),
                      date.today().replace(month=12, day=31))

    response = client.post(f'/api/invoices/{invoice_id}/void',
                           json={"date": date.today().isoformat()}, headers=auth_headers)

    assert response.status_code == 400
    assert "closed accounting period" in response.get_json()["message"]

    with app.app_context():
        assert db.session.get(Invoice, invoice_id).status == "approved"
        assert _entry("INVR", invoice_id) is None


def test_cancelling_a_bill_through_the_model_still_reverses_its_entry(app):
    """The sync hook is the second line of defence for any path that cancels."""
    with app.app_context():
        bill = _bill()

        bill.status = "cancelled"
        db.session.commit()

        assert _entry("BILL", bill.id) is not None
        assert _entry("BILLR", bill.id).is_balanced()
        assert get_account_balance(_account("2000").id) == Decimal("0.00")


def test_an_invoice_with_payments_cannot_be_voided(client, auth_headers, app):
    """F-04/F-05: voiding a settled invoice would strand the payment's entry."""
    with app.app_context():
        invoice = _invoice()
        apply_payment(amount=Decimal("100.00"), date_paid=date.today(),
                      customer_id=invoice.customer_id, invoice_id=invoice.id)
        db.session.commit()
        invoice_id = invoice.id

    response = client.post(f'/api/invoices/{invoice_id}/void', headers=auth_headers)

    assert response.status_code == 400
    assert "Delete them before voiding" in response.get_json()["message"]

    with app.app_context():
        assert db.session.get(Invoice, invoice_id).status == "paid"
        assert _entry("INV", invoice_id) is not None
        assert _entry("INVR", invoice_id) is None


# --- F-05: a partly paid bill cannot be voided out from under its payment ----

def test_a_partly_paid_bill_cannot_be_voided(client, auth_headers, app):
    """F-05: the bill's entry went away while the payment's entry stayed."""
    with app.app_context():
        bill = _bill(unit_cost="200.00")
        apply_vendor_payment(amount=Decimal("50.00"), date_paid=date.today(),
                             vendor_id=bill.vendor_id, bill_id=bill.id)
        db.session.commit()
        bill_id = bill.id
        assert db.session.get(Bill, bill_id).balance == Decimal("150.00")

    response = client.post(f'/api/bills/{bill_id}/void', headers=auth_headers)

    assert response.status_code == 400
    assert "Delete them before voiding" in response.get_json()["message"]

    with app.app_context():
        bill = db.session.get(Bill, bill_id)
        assert bill.status == "approved"
        assert bill.balance == Decimal("150.00")
        assert _entry("BILL", bill_id) is not None
        # A/P GL (credit - debit) still agrees with the vendor balance.
        assert -get_account_balance(_account("2000").id) == _vendor().balance


# --- F-07: a draft is not a receivable or a payable -------------------------

def test_a_draft_invoice_is_not_a_receivable(app):
    """F-07: the subsidiary ledger counted drafts the GL had never heard of."""
    with app.app_context():
        _invoice(post=False)

        assert _customer().balance == Decimal("0.00")
        assert get_account_balance(_account("1200").id) == Decimal("0.00")
        assert get_ar_aging(date.today())["summary"]["total"] == "0.00"

        integrity = get_integrity_check()
        assert integrity["ar_subsidiary"]["status"] == "pass"


def test_a_draft_bill_is_not_a_payable(app):
    with app.app_context():
        _bill(post=False)

        assert _vendor().balance == Decimal("0.00")
        assert get_account_balance(_account("2000").id) == Decimal("0.00")


def test_posting_a_draft_moves_it_into_the_balance(app):
    with app.app_context():
        invoice = _invoice(post=False)
        assert _customer().balance == Decimal("0.00")

        post_invoice(invoice.id)
        db.session.commit()

        assert _customer().balance == Decimal("100.00")
        assert get_account_balance(_account("1200").id) == Decimal("100.00")


# --- F-19: the number comes from a counter, not from the last row -----------

def test_a_deleted_invoice_number_is_not_handed_out_again(app):
    """F-19: `max(number) + 1` reused the number of a deleted invoice."""
    with app.app_context():
        first = Invoice(customer_id=_customer().id, issue_date=date.today(),
                        due_date=date.today())
        db.session.add(first)
        db.session.commit()
        assert first.invoice_number == "INV-0001"

        db.session.delete(first)
        db.session.commit()

        second = Invoice(customer_id=_customer().id, issue_date=date.today(),
                         due_date=date.today())
        db.session.add(second)
        db.session.commit()

        assert second.invoice_number == "INV-0002"


def test_an_explicitly_numbered_invoice_moves_the_counter_past_it(app):
    """A document numbered elsewhere must not collide with the next one created."""
    with app.app_context():
        imported = Invoice(customer_id=_customer().id, invoice_number="INV-0042",
                           issue_date=date.today(), due_date=date.today())
        db.session.add(imported)
        db.session.commit()

        following = Invoice(customer_id=_customer().id, issue_date=date.today(),
                            due_date=date.today())
        db.session.add(following)
        db.session.commit()

        assert following.invoice_number == "INV-0043"
        assert DocumentSequence.query.filter_by(document_type="INV").one().last_number == 43


# --- F-06: nothing may be left orphaned in the ledger ----------------------

def test_the_integrity_check_reports_an_entry_whose_source_is_gone(app):
    """F-06: the check that would catch an orphaned entry did not exist."""
    with app.app_context():
        _invoice()

        integrity = get_integrity_check()
        assert integrity["orphaned_entries"]["status"] == "pass"

        # An entry claiming to be invoice 9999's posting, which does not exist.
        db.session.add(JournalEntry(
            source_module="INV",
            source_id=9999,
            transaction_type="Invoice",
            date=date.today(),
            memo="Ghost invoice",
            lines=[
                JournalEntryLine(account_id=_account("1200").id,
                                 debit=Decimal("10.00"), credit=Decimal("0.00")),
                JournalEntryLine(account_id=_account("4000").id,
                                 debit=Decimal("0.00"), credit=Decimal("10.00")),
            ],
        ))
        db.session.commit()

        integrity = get_integrity_check()
        assert integrity["orphaned_entries"]["status"] == "fail"
        assert integrity["orphaned_entries"]["count"] == 1
        assert integrity["orphaned_entries"]["details"][0]["source_id"] == 9999


def test_deleting_a_payment_leaves_no_orphaned_entry(app):
    """F-06: the payment half was fixed with F-12; the check now proves it."""
    with app.app_context():
        invoice = _invoice()
        payment = apply_payment(amount=Decimal("100.00"), date_paid=date.today(),
                               customer_id=invoice.customer_id,
                               invoice_id=invoice.id)
        db.session.commit()

        delete_payment(payment)
        db.session.commit()

        assert get_integrity_check()["orphaned_entries"]["status"] == "pass"
        assert _trial_balance_sum() == Decimal("0.00")


# --- F-22: `paid` follows from money, not from a balance --------------------

def test_a_valued_invoice_cannot_be_marked_paid(client, auth_headers, app):
    """F-22: `paid` was derived from a zero balance, however it got there."""
    with app.app_context():
        invoice_id = _invoice(unit_price="100.00").id

    response = client.post(f'/api/invoices/{invoice_id}/mark-paid', headers=auth_headers)

    assert response.status_code == 400
    assert "record a payment" in response.get_json()["message"]

    with app.app_context():
        invoice = db.session.get(Invoice, invoice_id)
        assert invoice.status == "approved"
        assert invoice.balance == Decimal("100.00")


def test_a_zero_value_invoice_can_still_be_completed(client, auth_headers, app):
    """The one case `mark-paid` is for: a document issued with no value at all."""
    with app.app_context():
        invoice = _invoice(post=False, unit_price="0.00")
        invoice_id = invoice.id
        post_invoice(invoice_id)
        db.session.commit()

    client.post(f'/api/invoices/{invoice_id}/send', headers=auth_headers)
    response = client.post(f'/api/invoices/{invoice_id}/mark-paid', headers=auth_headers)

    assert response.status_code == 200
    assert response.get_json()["status"] == "paid"


def test_a_document_is_only_paid_by_payments_that_cover_it(app):
    """F-22: a partial payment leaves the document open; the rest completes it."""
    with app.app_context():
        invoice = _invoice(unit_price="100.00")

        apply_payment(amount=Decimal("40.00"), date_paid=date.today(),
                      customer_id=invoice.customer_id, invoice_id=invoice.id)
        db.session.commit()
        assert invoice.status == "approved"
        assert invoice.balance == Decimal("60.00")

        apply_payment(amount=Decimal("60.00"), date_paid=date.today(),
                      customer_id=invoice.customer_id, invoice_id=invoice.id)
        db.session.commit()
        assert invoice.status == "paid"
        assert invoice.balance == Decimal("0.00")
