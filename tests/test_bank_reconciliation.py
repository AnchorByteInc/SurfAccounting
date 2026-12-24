"""Bank reconciliation, through the API and the service (M-01).

Each test here pins down one half of the control: that a bank account is a view
of one *asset* ledger account, that the starting balance is captured from the
ledger rather than recomputed, that a statement is read the way a bank prints it
and matched to the lines that explain it, and that completion is refused until
the arithmetic and the statement both agree.

The assertions about refusals are deliberately about *nothing happening*: a
rejected import or completion leaves the reconciliation a draft and the ledger
untouched, because "it said no but wrote anyway" is the failure mode being
avoided.
"""

import io
from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.bank import BankAccount, BankReconciliation, BankStatementLine
from backend.models.journal import JournalEntry, JournalEntryLine
from backend.services.reconciliation_service import parse_statement_csv
from tests.auth_helpers import admin_headers, member_headers

#: The period every test reconciles, and the two statement layouts a bank sends.
PERIOD_START = date(2026, 3, 1)
PERIOD_END = date(2026, 3, 31)

MARCH_STATEMENT = """Date,Description,Reference,Amount
2026-03-05,Customer payment,INV-1,"1,000.00"
2026-03-17,Rent,CHQ-1,(250.00)
"""

DEBIT_CREDIT_STATEMENT = """Date,Details,Debit,Credit
2026-03-05,Customer payment,,"1,000.00"
2026-03-17,Rent,250.00,
"""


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
            Account(name="Savings", code="1010", type="Asset", subtype="Bank"),
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Bank Fees", code="5600", type="Expense",
                    subtype="Operating Expense"),
        ])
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


# --- Helpers ----------------------------------------------------------------

def _account(code):
    return Account.query.filter_by(code=code).one()


def _bank_account(name="Checking", code="1000"):
    """A bank account over one of the seeded asset accounts."""
    bank = BankAccount(name=name, account_number="123-456", account_id=_account(code).id)
    db.session.add(bank)
    db.session.commit()
    return bank


def _entry(entry_date, amount, memo="", reference=None, account_code="1000",
           counter_code="4000"):
    """Post one balanced entry that moves `amount` through the bank account.

    The bank's line is `entry.lines[0]`, so a test can name the line it expects a
    statement row to be matched with.
    """
    amount = Decimal(str(amount))
    inbound = amount > 0
    entry = JournalEntry(
        date=entry_date,
        memo=memo,
        reference=reference,
        transaction_type="Journal Entry",
        lines=[
            JournalEntryLine(
                account_id=_account(account_code).id,
                debit=amount if inbound else Decimal("0.00"),
                credit=Decimal("0.00") if inbound else -amount,
                description=memo,
            ),
            JournalEntryLine(
                account_id=_account(counter_code).id,
                debit=Decimal("0.00") if inbound else -amount,
                credit=amount if inbound else Decimal("0.00"),
                description=memo,
            ),
        ],
    )
    db.session.add(entry)
    db.session.commit()
    return entry


def _march_books():
    """A bank account with an opening float, a March receipt and a March payment."""
    bank = _bank_account()
    _entry(date(2026, 2, 27), "500.00", memo="Opening float")
    receipt = _entry(date(2026, 3, 4), "1000.00", memo="Customer payment", reference="INV-1")
    payment = _entry(date(2026, 3, 16), "-250.00", memo="Rent", reference="CHQ-1",
                     counter_code="5600")
    return bank, receipt, payment


def _open(client, headers, bank_account_id, ending_balance="1250.00",
          start=PERIOD_START, end=PERIOD_END):
    return client.post('/api/reconciliations', json={
        "bank_account_id": bank_account_id,
        "start_date": start.isoformat(),
        "end_date": end.isoformat(),
        "ending_balance": ending_balance,
    }, headers=headers)


def _import(client, headers, reconciliation_id, text):
    """POST a statement as the CSV a bank exported."""
    return client.post(
        f'/api/reconciliations/{reconciliation_id}/statement',
        data={'file': (io.BytesIO(text.encode('utf-8')), 'statement.csv')},
        content_type='multipart/form-data',
        headers=headers,
    )


def _clear(client, headers, reconciliation_id, line_ids):
    return client.put(
        f'/api/reconciliations/{reconciliation_id}/cleared-lines',
        json={"journal_entry_line_ids": line_ids},
        headers=headers,
    )


def _complete(client, headers, reconciliation_id, **payload):
    return client.post(
        f'/api/reconciliations/{reconciliation_id}/complete',
        json=payload,
        headers=headers,
    )


# --- The account a bank account may point at --------------------------------

def test_a_bank_account_must_point_at_an_asset_account(client, auth_headers, app):
    """A liability balance is not money in the bank, so it cannot be reconciled."""
    with app.app_context():
        payable_id = _account("2000").id

    response = client.post('/api/bank_accounts', json={
        "name": "Loan",
        "account_id": payable_id,
    }, headers=auth_headers)

    assert response.status_code == 400
    assert "asset" in str(response.get_json())


def test_one_ledger_account_holds_one_bank_account(client, auth_headers, app):
    with app.app_context():
        _bank_account(name="Checking", code="1000")
        checking_id = _account("1000").id
        savings_id = _bank_account(name="Savings", code="1010").id

    second = client.post('/api/bank_accounts', json={
        "name": "Second checking",
        "account_id": checking_id,
    }, headers=auth_headers)

    assert second.status_code == 400
    assert "already belongs to bank account" in str(second.get_json())

    # Moving an existing bank account onto a taken ledger account is refused too.
    moved = client.put(f'/api/bank_accounts/{savings_id}', json={
        "account_id": checking_id,
    }, headers=auth_headers)

    assert moved.status_code == 400
    assert "already belongs to bank account" in str(moved.get_json())


# --- Opening a reconciliation -----------------------------------------------

def test_the_starting_balance_is_the_ledger_balance_before_the_period(
    client, auth_headers, app
):
    with app.app_context():
        bank, receipt, payment = _march_books()
        bank_id = bank.id
        receipt_line_id, payment_line_id = receipt.lines[0].id, payment.lines[0].id

    response = _open(client, auth_headers, bank_id)

    assert response.status_code == 201, response.get_json()
    summary = response.get_json()
    assert summary["status"] == "draft"
    assert summary["starting_balance"] == "500.00"
    assert summary["ending_balance"] == "1250.00"
    assert summary["cleared_total"] == "0.00"
    assert summary["cleared_balance"] == "500.00"
    assert summary["difference"] == "750.00"
    assert summary["bank_account"]["account_code"] == "1000"
    assert summary["bank_account"]["account_name"] == "Cash"
    assert summary["bank_account"]["balance"] == "1250.00"

    assert [line["date"] for line in summary["lines"]] == [
        "2026-02-27", "2026-03-04", "2026-03-16",
    ]
    assert [line["journal_entry_line_id"] for line in summary["lines"]] == [
        summary["lines"][0]["journal_entry_line_id"], receipt_line_id, payment_line_id,
    ]
    assert [line["amount"] for line in summary["lines"]] == [
        "500.00", "1000.00", "-250.00",
    ]
    assert [line["cleared"] for line in summary["lines"]] == [False, False, False]

    fetched = client.get(f'/api/reconciliations/{summary["id"]}', headers=auth_headers)
    assert fetched.status_code == 200
    assert fetched.get_json()["starting_balance"] == "500.00"


def test_a_second_draft_on_the_same_account_is_refused(client, auth_headers, app):
    with app.app_context():
        bank_id = _bank_account().id

    first = _open(client, auth_headers, bank_id)
    assert first.status_code == 201

    second = _open(client, auth_headers, bank_id,
                   start=date(2026, 4, 1), end=date(2026, 4, 30))

    assert second.status_code == 400
    assert "Complete or delete it first" in second.get_json()["message"]

    with app.app_context():
        bank_row = client.get(f'/api/bank_accounts/{bank_id}', headers=auth_headers).get_json()
        assert bank_row["reconciliation_id"] == first.get_json()["id"]
        assert bank_row["balance"] == "0.00"


# --- Reading the statement ---------------------------------------------------

def test_a_statement_in_the_amount_layout_is_imported_and_matched(
    client, auth_headers, app
):
    with app.app_context():
        bank, receipt, payment = _march_books()
        bank_id = bank.id
        receipt_line_id, payment_line_id = receipt.lines[0].id, payment.lines[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]

    response = _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    assert [row["amount"] for row in summary["statement_lines"]] == ["1000.00", "-250.00"]
    assert [row["matched"] for row in summary["statement_lines"]] == [True, True]
    assert [row["journal_entry_line_id"] for row in summary["statement_lines"]] == [
        receipt_line_id, payment_line_id,
    ]
    assert summary["statement_total"] == "750.00"
    assert summary["unmatched_statement_lines"] == 0
    assert summary["cleared_total"] == "750.00"
    assert summary["cleared_balance"] == "1250.00"
    assert summary["difference"] == "0.00"

    with app.app_context():
        assert db.session.get(JournalEntryLine, receipt_line_id).reconciliation_id == (
            reconciliation_id
        )
        assert db.session.get(JournalEntryLine, payment_line_id).reconciliation_id == (
            reconciliation_id
        )
        assert BankStatementLine.query.filter_by(
            reconciliation_id=reconciliation_id
        ).count() == 2


def test_a_statement_in_the_debit_credit_layout_is_imported(client, auth_headers, app):
    """A debit is money out, so it arrives at the ledger with a negative sign."""
    with app.app_context():
        bank, receipt, payment = _march_books()
        bank_id = bank.id
        receipt_line_id, payment_line_id = receipt.lines[0].id, payment.lines[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]

    response = _import(client, auth_headers, reconciliation_id, DEBIT_CREDIT_STATEMENT)

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    assert [row["amount"] for row in summary["statement_lines"]] == ["1000.00", "-250.00"]
    assert [row["journal_entry_line_id"] for row in summary["statement_lines"]] == [
        receipt_line_id, payment_line_id,
    ]
    assert summary["difference"] == "0.00"


def test_a_statement_may_be_posted_as_json(client, auth_headers, app):
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]

    response = client.post(
        f'/api/reconciliations/{reconciliation_id}/statement',
        json={"lines": [
            {"date": "2026-03-05", "description": "Customer payment",
             "reference": "INV-1", "amount": "1000.00"},
            {"date": "2026-03-17", "description": "Rent",
             "reference": "CHQ-1", "amount": "-250.00"},
        ]},
        headers=auth_headers,
    )

    assert response.status_code == 200, response.get_json()
    assert response.get_json()["unmatched_statement_lines"] == 0
    assert response.get_json()["difference"] == "0.00"


def test_statement_amounts_are_read_the_way_banks_print_them(app):
    rows = parse_statement_csv(
        "date,amount,description\n"
        '2026-03-01,"$1,234.56",Currency symbol\n'
        "2026-03-02,(45.00),Parentheses\n"
        "2026-03-03,45.00-,Trailing minus\n"
        '2026-03-04,"1 234,56",European\n'
    )

    assert [row["amount"] for row in rows] == [
        Decimal("1234.56"),
        Decimal("-45.00"),
        Decimal("-45.00"),
        Decimal("1234.56"),
    ]
    assert [row["description"] for row in rows] == [
        "Currency symbol", "Parentheses", "Trailing minus", "European",
    ]


def test_a_statement_without_a_date_column_is_refused(app):
    with pytest.raises(ValueError) as refusal:
        parse_statement_csv("amount,description\n10.00,Opening\n")

    assert "no date column" in str(refusal.value)


def test_a_statement_without_an_amount_column_is_refused(app):
    with pytest.raises(ValueError) as refusal:
        parse_statement_csv("date,description\n2026-03-01,Opening\n")

    assert "no amount column" in str(refusal.value)


def test_a_statement_row_that_is_not_a_date_names_the_row(app):
    with pytest.raises(ValueError) as refusal:
        parse_statement_csv("date,amount\n2026-03-01,10.00\nnot-a-date,10.00\n")

    assert "Row 2" in str(refusal.value)


# --- The arithmetic of the summary ------------------------------------------

def test_a_line_cleared_from_an_earlier_period_is_outstanding_not_a_movement(
    client, auth_headers, app
):
    """A February cheque the bank cleared in March explains no March movement."""
    with app.app_context():
        bank = _bank_account()
        bank_id = bank.id
        february = _entry(date(2026, 2, 20), "-300.00", memo="February cheque",
                          counter_code="5600")
        march = _entry(date(2026, 3, 6), "900.00", memo="March receipt")
        february_line_id, march_line_id = february.lines[0].id, march.lines[0].id

    created = _open(client, auth_headers, bank_id, ending_balance="600.00")
    reconciliation_id = created.get_json()["id"]
    assert created.get_json()["starting_balance"] == "-300.00"

    response = _clear(client, auth_headers, reconciliation_id,
                      [february_line_id, march_line_id])

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    assert summary["cleared_total"] == "900.00"
    assert summary["cleared_balance"] == "600.00"
    assert summary["difference"] == "0.00"
    cleared = {line["journal_entry_line_id"]: line["cleared"] for line in summary["lines"]}
    assert cleared[february_line_id] is True


def test_clearing_a_line_is_stored_on_the_journal_line(client, auth_headers, app):
    with app.app_context():
        bank, receipt, _payment = _march_books()
        bank_id, line_id = bank.id, receipt.lines[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]

    cleared = _clear(client, auth_headers, reconciliation_id, [line_id])

    assert cleared.status_code == 200, cleared.get_json()
    assert cleared.get_json()["cleared_total"] == "1000.00"
    with app.app_context():
        assert db.session.get(JournalEntryLine, line_id).reconciliation_id == reconciliation_id

    # The ids replace the set, so sending none un-clears the line again.
    un_cleared = _clear(client, auth_headers, reconciliation_id, [])

    assert un_cleared.status_code == 200, un_cleared.get_json()
    assert un_cleared.get_json()["cleared_total"] == "0.00"
    with app.app_context():
        assert db.session.get(JournalEntryLine, line_id).reconciliation_id is None


def test_un_clearing_a_line_releases_the_statement_row_matched_to_it(
    client, auth_headers, app
):
    with app.app_context():
        bank, receipt, payment = _march_books()
        bank_id = bank.id
        receipt_line_id, payment_line_id = receipt.lines[0].id, payment.lines[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)

    released = _clear(client, auth_headers, reconciliation_id, [payment_line_id])

    assert released.status_code == 200, released.get_json()
    rows = {row["reference"]: row for row in released.get_json()["statement_lines"]}
    assert rows["INV-1"]["matched"] is False
    assert rows["INV-1"]["journal_entry_line_id"] is None
    assert rows["CHQ-1"]["matched"] is True
    assert released.get_json()["unmatched_statement_lines"] == 1

    # Clearing the line again claims the statement row it explains.
    reclaimed = _clear(client, auth_headers, reconciliation_id,
                       [receipt_line_id, payment_line_id])

    assert reclaimed.status_code == 200, reclaimed.get_json()
    rows = {row["reference"]: row for row in reclaimed.get_json()["statement_lines"]}
    assert rows["INV-1"]["matched"] is True
    assert rows["INV-1"]["journal_entry_line_id"] == receipt_line_id
    assert reclaimed.get_json()["unmatched_statement_lines"] == 0


# --- Completing --------------------------------------------------------------

def test_the_statement_balance_and_note_can_be_corrected_on_a_draft(
    client, auth_headers, app
):
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]

    response = client.put(f'/api/reconciliations/{reconciliation_id}', json={
        "ending_balance": "1200.00",
        "notes": "Statement arrived by post",
    }, headers=auth_headers)

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    assert summary["ending_balance"] == "1200.00"
    assert summary["notes"] == "Statement arrived by post"
    assert summary["difference"] == "700.00"

    # A note can be emptied; a closing balance cannot.
    emptied = client.put(f'/api/reconciliations/{reconciliation_id}',
                         json={"notes": None}, headers=auth_headers)
    assert emptied.status_code == 200
    assert emptied.get_json()["notes"] is None

    refused = client.put(f'/api/reconciliations/{reconciliation_id}',
                         json={"ending_balance": None}, headers=auth_headers)
    assert refused.status_code == 400
    assert "cannot be cleared" in refused.get_json()["message"]


def test_completion_is_refused_while_the_difference_is_not_zero(
    client, auth_headers, app
):
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id, ending_balance="1300.00")
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)

    response = _complete(client, auth_headers, reconciliation_id)

    assert response.status_code == 400
    message = response.get_json()["message"]
    assert "out by 50.00" in message
    assert "bank fee" in message
    with app.app_context():
        assert db.session.get(BankReconciliation, reconciliation_id).status == "draft"


def test_completion_is_refused_while_a_statement_row_is_unexplained(
    client, auth_headers, app
):
    """The fee was posted in April, so this period's ledger cannot explain it."""
    with app.app_context():
        bank, _receipt, _payment = _march_books()
        bank_id = bank.id
        _entry(date(2026, 4, 2), "-35.00", memo="March bank fee", counter_code="5600")

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id,
            MARCH_STATEMENT + "2026-03-31,Bank fee,FEE-9,(35.00)\n")

    response = _complete(client, auth_headers, reconciliation_id)

    assert response.status_code == 400
    message = response.get_json()["message"]
    assert "1 statement line has not been matched" in message
    assert "out by" not in message
    with app.app_context():
        assert db.session.get(BankReconciliation, reconciliation_id).status == "draft"


def test_a_reconciliation_completes_when_the_arithmetic_and_the_statement_agree(
    client, auth_headers, app
):
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)

    response = _complete(client, auth_headers, reconciliation_id, date="2026-04-01")

    assert response.status_code == 200, response.get_json()
    summary = response.get_json()
    assert summary["status"] == "completed"
    assert summary["completed_date"] == "2026-04-01"
    assert summary["difference"] == "0.00"
    with app.app_context():
        reconciliation = db.session.get(BankReconciliation, reconciliation_id)
        assert reconciliation.status == "completed"
        assert reconciliation.completed_date == date(2026, 4, 1)


# --- Deleting ----------------------------------------------------------------

def test_a_completed_reconciliation_is_frozen(client, auth_headers, app):
    """Once agreed it is a record: not edited, completed again, cleared or added to."""
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)
    assert _complete(client, auth_headers, reconciliation_id).status_code == 200

    edited = client.put(f'/api/reconciliations/{reconciliation_id}',
                        json={"notes": "Too late"}, headers=auth_headers)
    assert edited.status_code == 400
    assert "completed" in edited.get_json()["message"]

    completed_again = _complete(client, auth_headers, reconciliation_id)
    assert completed_again.status_code == 400

    cleared = _clear(client, auth_headers, reconciliation_id, [])
    assert cleared.status_code == 400

    imported = _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)
    assert imported.status_code == 400


def test_deleting_a_draft_releases_its_lines_and_removes_its_statement(
    client, auth_headers, app
):
    with app.app_context():
        bank, receipt, _payment = _march_books()
        bank_id, receipt_line_id = bank.id, receipt.lines[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)

    response = client.delete(f'/api/reconciliations/{reconciliation_id}',
                             headers=auth_headers)

    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(BankReconciliation, reconciliation_id) is None
        assert db.session.get(JournalEntryLine, receipt_line_id).reconciliation_id is None
        assert BankStatementLine.query.filter_by(
            reconciliation_id=reconciliation_id
        ).count() == 0
        # Only the reconciliation went: the ledger is untouched.
        assert JournalEntryLine.query.filter_by(
            account_id=_account("1000").id
        ).count() == 3


def test_a_completed_reconciliation_cannot_be_deleted(client, auth_headers, app):
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    _import(client, auth_headers, reconciliation_id, MARCH_STATEMENT)
    assert _complete(client, auth_headers, reconciliation_id).status_code == 200

    response = client.delete(f'/api/reconciliations/{reconciliation_id}',
                             headers=auth_headers)

    assert response.status_code == 400
    assert "completed" in response.get_json()["message"]
    with app.app_context():
        assert db.session.get(BankReconciliation, reconciliation_id) is not None


# --- The period boundary -----------------------------------------------------

def test_a_line_after_the_end_date_is_neither_offered_nor_clearable(
    client, auth_headers, app
):
    with app.app_context():
        bank = _bank_account()
        bank_id = bank.id
        _entry(date(2026, 3, 10), "100.00", memo="Inside the period")
        april = _entry(date(2026, 4, 2), "-35.00", memo="After the period",
                       counter_code="5600")
        april_line_id = april.lines[0].id

    created = _open(client, auth_headers, bank_id)
    reconciliation_id = created.get_json()["id"]
    assert [line["date"] for line in created.get_json()["lines"]] == ["2026-03-10"]

    response = _clear(client, auth_headers, reconciliation_id, [april_line_id])

    assert response.status_code == 400
    assert "dated after" in response.get_json()["message"]
    with app.app_context():
        assert db.session.get(JournalEntryLine, april_line_id).reconciliation_id is None


# --- Who may reconcile -------------------------------------------------------

def test_a_member_may_reconcile(client, auth_headers, app):
    """Reconciling is bookkeeping, not administration (S-02)."""
    with app.app_context():
        bank_id = _march_books()[0].id

    member = member_headers(client)

    created = _open(client, member, bank_id)
    assert created.status_code == 201, created.get_json()

    reconciliation_id = created.get_json()["id"]
    imported = _import(client, member, reconciliation_id, MARCH_STATEMENT)
    assert imported.status_code == 200, imported.get_json()

    completed = _complete(client, member, reconciliation_id)
    assert completed.status_code == 200, completed.get_json()
    assert completed.get_json()["status"] == "completed"


# --- The list ----------------------------------------------------------------

def test_the_list_reports_the_figures_without_the_lines(client, auth_headers, app):
    with app.app_context():
        bank_id = _march_books()[0].id

    created = _open(client, auth_headers, bank_id)
    _import(client, auth_headers, created.get_json()["id"], MARCH_STATEMENT)

    response = client.get('/api/reconciliations?per_page=0', headers=auth_headers)

    assert response.status_code == 200
    payload = response.get_json()
    assert payload["total"] == 1
    # A page size of zero is the default page, not "everything" (Q-01).
    assert payload["per_page"] == 10
    row = payload["reconciliations"][0]
    assert row["difference"] == "0.00"
    assert row["unmatched_statement_lines"] == 0
    assert "lines" not in row
    assert "statement_lines" not in row
