"""The journal-line endpoints are read-only, and the ledger stays balanced.

F-03 was the gap between the entry-level balance check and the line-level
writes: creating, editing or deleting a single line went straight through, so a
balanced entry could be un-balanced with one `PUT` and the trial balance stayed
non-zero for good. A line of a balanced entry cannot be changed on its own
without breaking the entry, so the endpoints refuse and point at the whole entry.
"""

from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.journal import JournalEntry, JournalEntryLine


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        # Seed accounts
        a1 = Account(name="Cash", code="1000", type="Asset")
        a2 = Account(name="Revenue", code="4000", type="Revenue")
        db.session.add_all([a1, a2])
        db.session.commit()
        # Create a balanced entry to attach lines to
        entry = JournalEntry(date=date.today())
        entry.lines = [
            JournalEntryLine(account_id=a1.id, debit=Decimal('10.00')),
            JournalEntryLine(account_id=a2.id, credit=Decimal('10.00'))
        ]
        db.session.add(entry)
        db.session.commit()
        yield app
        db.session.rollback()
        db.drop_all()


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


@pytest.fixture
def setup_data(app):
    with app.app_context():
        entry = JournalEntry.query.first()
        a1 = Account.query.filter_by(code="1000").first()
        a2 = Account.query.filter_by(code="4000").first()
        return {
            "entry_id": entry.id,
            "line_id": entry.lines[0].id,
            "debit_account_id": a1.id,
            "credit_account_id": a2.id,
        }


def test_a_line_cannot_be_added_to_a_posted_entry(client, auth_headers, setup_data):
    response = client.post('/api/journal_entry_lines', json={
        "journal_entry_id": setup_data["entry_id"],
        "account_id": setup_data["debit_account_id"],
        "debit": "5.00"
    }, headers=auth_headers)

    assert response.status_code == 405
    assert "complete, balanced set of lines" in response.get_json()["message"]

    with client.application.app_context():
        entry = db.session.get(JournalEntry, setup_data["entry_id"])
        assert len(entry.lines) == 2
        assert entry.is_balanced()


def test_a_line_cannot_be_edited_on_its_own(client, auth_headers, setup_data):
    response = client.put(
        f'/api/journal_entry_lines/{setup_data["line_id"]}',
        json={"debit": "500.00"},
        headers=auth_headers,
    )

    assert response.status_code == 405

    with client.application.app_context():
        line = db.session.get(JournalEntryLine, setup_data["line_id"])
        assert line.debit == Decimal('10.00')


def test_a_line_cannot_be_deleted_on_its_own(client, auth_headers, setup_data):
    response = client.delete(
        f'/api/journal_entry_lines/{setup_data["line_id"]}', headers=auth_headers
    )

    assert response.status_code == 405

    with client.application.app_context():
        assert db.session.get(JournalEntryLine, setup_data["line_id"]) is not None


def test_an_unknown_line_is_still_a_404(client, auth_headers):
    response = client.delete('/api/journal_entry_lines/999999', headers=auth_headers)
    assert response.status_code == 404


def test_lines_can_still_be_read(client, auth_headers, setup_data):
    response = client.get(
        f'/api/journal_entry_lines?journal_entry_id={setup_data["entry_id"]}',
        headers=auth_headers,
    )

    assert response.status_code == 200
    assert len(response.get_json()['journal_entry_lines']) == 2

    response = client.get('/api/journal_entry_lines?type=debit', headers=auth_headers)
    assert response.status_code == 200


def test_editing_one_line_of_a_posted_entry_is_refused_by_the_ledger(app, setup_data):
    """The observed F-03 repro: one line edited, the trial balance never recovers."""
    with app.app_context():
        entry = db.session.get(JournalEntry, setup_data["entry_id"])
        entry.lines[0].debit = Decimal('500.00')

        with pytest.raises(ValueError, match="Journal entry is not balanced"):
            db.session.commit()

        db.session.rollback()

        entry = db.session.get(JournalEntry, setup_data["entry_id"])
        assert entry.is_balanced()
        assert sum(line.debit - line.credit for line in entry.lines) == Decimal('0.00')


def test_deleting_one_line_of_a_posted_entry_is_refused_by_the_ledger(app, setup_data):
    with app.app_context():
        entry = db.session.get(JournalEntry, setup_data["entry_id"])
        db.session.delete(entry.lines[1])

        with pytest.raises(ValueError, match="Journal entry is not balanced"):
            db.session.commit()

        db.session.rollback()
        assert len(db.session.get(JournalEntry, setup_data["entry_id"]).lines) == 2


def test_a_line_added_on_its_own_does_not_slip_past_the_ledger(app, setup_data):
    """A line created with only `journal_entry_id` never joins the collection.

    That is precisely how a single line used to bypass the entry-level check, so
    it is worth pinning down that the ledger now sees it.
    """
    with app.app_context():
        db.session.add(JournalEntryLine(
            journal_entry_id=setup_data["entry_id"],
            account_id=setup_data["debit_account_id"],
            debit=Decimal('5.00'),
        ))

        with pytest.raises(ValueError, match="Journal entry is not balanced"):
            db.session.commit()

        db.session.rollback()
