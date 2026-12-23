"""Regression tests for the accounting-period controls (F-24).

A period used to be a flag: two closed periods could cover the same date, a
period could end before it started, a close recorded nothing, and the only way to
undo a mistaken close was to delete the period — which left the dates it covered
unprotected. It is a control now.
"""

from datetime import date

import pytest
from sqlalchemy import text

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.utils.validation import validate_date_is_open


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
            Account(name="Cash", code="1000", type="Asset"),
            Account(name="Sales", code="4000", type="Revenue"),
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
    response = client.post('/api/auth/login', json={
        "username": "admin",
        "password": "admin123"
    })
    return {"Authorization": f"Bearer {response.get_json()['access_token']}"}


def _create_period(client, auth_headers, start, end, name="Period"):
    return client.post('/api/accounting_periods', json={
        "name": name,
        "start_date": start,
        "end_date": end,
    }, headers=auth_headers)


def test_a_period_cannot_end_before_it_starts(client, auth_headers):
    response = _create_period(client, auth_headers, "2026-12-31", "2026-01-01")

    assert response.status_code == 400
    assert "cannot be after the end date" in response.get_json()['message']


def test_two_periods_cannot_cover_the_same_date(client, auth_headers, app):
    assert _create_period(client, auth_headers, "2026-01-01", "2026-06-30").status_code == 201

    response = _create_period(client, auth_headers, "2026-06-01", "2026-12-31")

    assert response.status_code == 400
    assert "overlaps the existing period" in response.get_json()['message']

    with app.app_context():
        assert AccountingPeriod.query.count() == 1


def test_closing_a_period_records_who_and_when(client, auth_headers, app):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']

    response = client.post(
        f'/api/accounting_periods/{period_id}/close',
        json={"closed_by": "somebody else"},
        headers=auth_headers,
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['is_closed'] is True
    # The client's claim is ignored: the record is the authenticated identity.
    assert payload['closed_by'] == 'admin'
    assert payload['closed_at'] is not None

    with app.app_context():
        assert AccountingPeriod.is_date_locked(date(2026, 5, 1))


def test_a_closed_period_locks_its_dates(client, auth_headers, app):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']
    client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers)

    with app.app_context(), pytest.raises(ValueError, match="closed accounting period"):
        validate_date_is_open(date(2026, 5, 1))

    # A date outside the period is still open.
    with app.app_context():
        validate_date_is_open(date(2027, 1, 1))


def test_a_closed_period_can_be_reopened_and_the_reopen_is_recorded(client, auth_headers, app):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']
    client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers)

    response = client.post(
        f'/api/accounting_periods/{period_id}/reopen', headers=auth_headers
    )

    assert response.status_code == 200
    payload = response.get_json()
    assert payload['is_closed'] is False
    assert payload['reopened_by'] == 'admin'
    assert payload['reopened_at'] is not None
    # The record that it was once closed survives the reopen.
    assert payload['closed_by'] == 'admin'

    with app.app_context():
        assert not AccountingPeriod.is_date_locked(date(2026, 5, 1))


def test_a_closed_period_cannot_be_deleted(client, auth_headers, app):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']
    client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers)

    response = client.delete(f'/api/accounting_periods/{period_id}', headers=auth_headers)

    assert response.status_code == 400
    assert "Reopen it first" in response.get_json()['message']

    with app.app_context():
        assert db.session.get(AccountingPeriod, period_id) is not None


def test_a_period_that_was_closed_once_stays_in_the_audit_trail(client, auth_headers, app):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']
    client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers)
    client.post(f'/api/accounting_periods/{period_id}/reopen', headers=auth_headers)

    response = client.delete(f'/api/accounting_periods/{period_id}', headers=auth_headers)

    assert response.status_code == 400
    assert "has been closed before" in response.get_json()['message']


def test_a_period_that_was_never_closed_can_be_deleted(client, auth_headers, app):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']

    response = client.delete(f'/api/accounting_periods/{period_id}', headers=auth_headers)

    assert response.status_code == 200
    with app.app_context():
        assert db.session.get(AccountingPeriod, period_id) is None


def test_an_out_of_balance_entry_blocks_the_close(client, auth_headers, app):
    """The model refuses such an entry, so this is defence in depth.

    The rows are written behind the ORM's back to prove the check is not just a
    restatement of the invariant the model already enforces.
    """
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']

    with app.app_context():
        db.session.execute(text(
            "insert into journal_entries (id, date, memo) values (1, '2026-05-01', 'Broken')"
        ))
        db.session.execute(text(
            "insert into journal_entry_lines (journal_entry_id, account_id, debit, credit)"
            " values (1, 1, 100, 0)"
        ))
        db.session.commit()

    response = client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers)

    assert response.status_code == 400
    assert "out of balance" in response.get_json()['message']

    with app.app_context():
        assert db.session.get(AccountingPeriod, period_id).is_closed is False


def test_closing_twice_is_harmless(client, auth_headers):
    period_id = _create_period(client, auth_headers, "2026-01-01", "2026-12-31").get_json()['id']

    assert client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers).status_code == 200
    assert client.post(f'/api/accounting_periods/{period_id}/close', headers=auth_headers).status_code == 200


def test_a_period_must_have_dates(client, auth_headers):
    response = client.post('/api/accounting_periods', json={"name": "No dates"}, headers=auth_headers)
    assert response.status_code == 400
