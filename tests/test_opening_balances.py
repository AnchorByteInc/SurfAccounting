"""Opening balances: entering what a new set of books starts from (M-13).

A business that starts keeping books here already has a balance sheet, and until
now the only way to enter it was a CSV journal import — which asks the person
opening the books to know the internal shape of a journal entry. These tests pin
down the guided version: a table of the balance-sheet accounts with the amount
each is opened at, refused unless it balances, posted as one dated journal entry.

The assertions are about the ledger as well as the API. An opening figure that is
accepted but not posted, or posted twice, or left behind after a reversal, is
exactly the failure this feature exists to prevent, so the trial balance and the
per-account balances are checked, not only the status code.
"""

from datetime import date, timedelta

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.journals import is_ledger_owned
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.models.journal import JournalEntry
from backend.services.opening_balance_service import OPENING_BALANCE_MODULE
from backend.services.report_service import get_integrity_check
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
            Account(name="Equipment", code="1500", type="Asset", subtype="Equipment"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Bank Loan", code="2500", type="Liability", subtype="Bank Loan"),
            Account(name="Opening Balance Equity", code="3000", type="Equity",
                    subtype="Opening Balance Equity"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Rent", code="5000", type="Expense", subtype="Expense"),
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


# --- Helpers -----------------------------------------------------------------

def _account_id(code):
    return Account.query.filter_by(code=code).one().id


def _opening_set(entry_date=None, memo=None):
    """A balanced opening balance sheet: cash and equipment against a loan and equity."""
    return {
        'date': (entry_date or date.today()).isoformat(),
        'memo': memo,
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '5000.00'},
            {'account_id': _account_id('1500'), 'debit': '2000.00'},
            {'account_id': _account_id('2500'), 'credit': '3000.00'},
            {'account_id': _account_id('3000'), 'credit': '4000.00'},
        ],
    }


def _post(client, auth_headers, payload=None):
    return client.post('/api/opening_balances',
                       json=_opening_set() if payload is None else payload,
                       headers=auth_headers)


def _opening_entries():
    return JournalEntry.query.filter_by(source_module=OPENING_BALANCE_MODULE).all()


def _rows(body):
    return {row['code']: row for row in body['accounts']}


def _close_period_around(day):
    """Lock the month `day` falls in, the way closing a period does."""
    db.session.add(AccountingPeriod(
        name=f"Closed {day:%Y-%m}",
        start_date=day - timedelta(days=30),
        end_date=day + timedelta(days=30),
        is_closed=True,
    ))
    db.session.commit()


# --- Posting a balanced set ---------------------------------------------------

def test_a_balanced_set_posts_one_entry_and_moves_the_balances(client, auth_headers):
    response = _post(client, auth_headers)

    assert response.status_code == 201, response.get_json()
    body = response.get_json()

    entry = body['entry']
    assert entry['reference'] == f"OPEN-{date.today().year}"
    assert entry['transaction_type'] == 'Opening Balance'
    assert entry['source_module'] == OPENING_BALANCE_MODULE
    assert entry['date'] == date.today().isoformat()
    assert len(entry['lines']) == 4

    # One entry for the whole set, not one entry per line.
    assert len(_opening_entries()) == 1

    assert body['balanced'] is True
    assert body['difference'] == '0.00'

    rows = _rows(body)
    assert rows['1000']['debit'] == '5000.00'
    assert rows['1000']['current_balance'] == '5000.00'
    assert rows['2500']['credit'] == '3000.00'
    # Debit-positive, as the ledger keeps it: the loan is a credit balance.
    assert rows['2500']['current_balance'] == '-3000.00'


def test_the_memo_is_the_callers_and_defaults_to_the_opening_date(client, auth_headers):
    posted = _post(client, auth_headers, _opening_set(memo="Books opened at 1 January"))
    assert posted.status_code == 201, posted.get_json()
    assert posted.get_json()['entry']['memo'] == "Books opened at 1 January"

    # A second set is refused, so the default memo is checked after a reversal,
    # which is the supported way back to an open set of books.
    assert client.post('/api/opening_balances/reverse', json={},
                       headers=auth_headers).status_code == 201

    defaulted = _post(client, auth_headers)
    assert defaulted.status_code == 201, defaulted.get_json()
    assert defaulted.get_json()['entry']['memo'] == (
        f"Opening balances at {date.today().isoformat()}"
    )


# --- The rules ---------------------------------------------------------------

def test_an_unbalanced_set_is_refused_with_the_difference(client, auth_headers):
    payload = {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '5000.00'},
            {'account_id': _account_id('2500'), 'credit': '4000.00'},
        ],
    }
    response = _post(client, auth_headers, payload)

    assert response.status_code == 400
    message = response.get_json()['message']
    assert 'do not balance' in message
    assert 'difference' in message
    assert '1000.00' in message
    assert _opening_entries() == []


def test_a_revenue_account_is_refused(client, auth_headers):
    payload = {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '100.00'},
            {'account_id': _account_id('4000'), 'credit': '100.00'},
        ],
    }
    response = _post(client, auth_headers, payload)

    assert response.status_code == 400
    message = response.get_json()['message']
    assert 'Sales' in message
    assert 'Revenue' in message
    assert _opening_entries() == []


def test_an_expense_account_is_refused(client, auth_headers):
    payload = {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('5000'), 'debit': '100.00'},
            {'account_id': _account_id('1000'), 'credit': '100.00'},
        ],
    }
    response = _post(client, auth_headers, payload)

    assert response.status_code == 400
    assert 'Expense' in response.get_json()['message']
    assert _opening_entries() == []


def test_an_empty_set_is_refused(client, auth_headers):
    empty = _post(client, auth_headers, {'date': date.today().isoformat(), 'lines': []})
    assert empty.status_code == 400
    assert 'at least one account' in empty.get_json()['message']

    # No `lines` at all is the same mistake, not a crash.
    missing = _post(client, auth_headers, {'date': date.today().isoformat()})
    assert missing.status_code == 400
    assert 'at least one account' in missing.get_json()['message']
    assert _opening_entries() == []


def test_a_line_must_carry_exactly_one_amount(client, auth_headers):
    both_sides = _post(client, auth_headers, {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '100.00', 'credit': '100.00'},
            {'account_id': _account_id('3000'), 'credit': '100.00'},
        ],
    })
    assert both_sides.status_code == 400
    assert 'both a debit and a credit' in both_sides.get_json()['message']

    no_amount = _post(client, auth_headers, {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '0.00'},
            {'account_id': _account_id('3000'), 'credit': '100.00'},
        ],
    })
    assert no_amount.status_code == 400
    assert 'has no amount' in no_amount.get_json()['message']

    negative = _post(client, auth_headers, {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '-100.00'},
            {'account_id': _account_id('3000'), 'credit': '100.00'},
        ],
    })
    assert negative.status_code == 400
    assert 'cannot be negative' in negative.get_json()['message']

    assert _opening_entries() == []


def test_an_account_cannot_appear_twice(client, auth_headers):
    response = _post(client, auth_headers, {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '100.00'},
            {'account_id': _account_id('1000'), 'debit': '50.00'},
            {'account_id': _account_id('3000'), 'credit': '150.00'},
        ],
    })

    assert response.status_code == 400
    assert 'appears more than once' in response.get_json()['message']
    assert _opening_entries() == []


def test_an_account_that_does_not_exist_is_refused(client, auth_headers):
    response = _post(client, auth_headers, {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': 9999, 'debit': '100.00'},
            {'account_id': _account_id('3000'), 'credit': '100.00'},
        ],
    })

    assert response.status_code == 400
    assert 'account 9999 does not exist' in response.get_json()['message']
    assert _opening_entries() == []


def test_a_closed_period_is_refused(client, auth_headers):
    _close_period_around(date.today())

    response = _post(client, auth_headers)

    assert response.status_code == 400
    assert 'closed accounting period' in response.get_json()['message']
    assert _opening_entries() == []


def test_posting_a_second_set_is_refused_and_names_the_reversal(client, auth_headers):
    first = _post(client, auth_headers)
    assert first.status_code == 201
    entry_id = first.get_json()['entry']['id']

    second = _post(client, auth_headers)

    assert second.status_code == 400
    message = second.get_json()['message']
    assert 'opened once' in message
    assert f'POST /api/journal_entries/{entry_id}/reverse' in message
    assert len(_opening_entries()) == 1


# --- Reading the guided table -------------------------------------------------

def test_get_shows_the_entry_and_the_amount_per_account(client, auth_headers):
    before = client.get('/api/opening_balances', headers=auth_headers)
    assert before.status_code == 200
    empty = before.get_json()

    assert empty['entry'] is None
    assert empty['balanced'] is True
    assert empty['difference'] == '0.00'
    # Every balance-sheet account, in chart order, and no profit-and-loss account.
    assert [row['code'] for row in empty['accounts']] == [
        '1000', '1200', '1500', '2000', '2500', '3000',
    ]
    assert all(row['debit'] == '0.00' and row['credit'] == '0.00'
               for row in empty['accounts'])

    assert _post(client, auth_headers).status_code == 201

    after = client.get('/api/opening_balances', headers=auth_headers).get_json()
    assert after['entry']['reference'] == f"OPEN-{date.today().year}"
    assert after['balanced'] is True

    rows = _rows(after)
    assert rows['1500']['debit'] == '2000.00'
    assert rows['3000']['credit'] == '4000.00'
    # An account the set does not mention is still listed, at nil.
    assert rows['1200']['debit'] == '0.00'
    assert rows['1200']['credit'] == '0.00'
    assert rows['1200']['current_balance'] == '0.00'
    assert rows['1200']['type'] == 'Asset'


# --- Reversing ----------------------------------------------------------------

def test_reverse_posts_the_mirror_and_leaves_the_original(client, auth_headers):
    posted = _post(client, auth_headers).get_json()['entry']

    response = client.post('/api/opening_balances/reverse',
                           json={'date': date.today().isoformat()}, headers=auth_headers)

    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    reversal = body['reversal']

    assert reversal['transaction_type'] == 'Reversal'
    assert reversal['reference'] == f"REV-{posted['id']}"
    assert reversal['date'] == date.today().isoformat()

    original = {line['account_id']: line for line in posted['lines']}
    for line in reversal['lines']:
        mirrored = original[line['account_id']]
        assert line['debit'] == mirrored['credit']
        assert line['credit'] == mirrored['debit']

    # The original is history that still stands, and the table is empty again.
    assert db.session.get(JournalEntry, posted['id']) is not None
    assert body['entry'] is None
    assert _rows(body)['1000']['current_balance'] == '0.00'
    assert _rows(body)['2500']['current_balance'] == '0.00'


def test_a_corrected_set_can_be_posted_after_the_reversal(client, auth_headers):
    first = _post(client, auth_headers)
    assert first.status_code == 201
    client.post('/api/opening_balances/reverse', json={}, headers=auth_headers)

    corrected = {
        'date': date.today().isoformat(),
        'lines': [
            {'account_id': _account_id('1000'), 'debit': '4000.00'},
            {'account_id': _account_id('3000'), 'credit': '4000.00'},
        ],
    }
    response = _post(client, auth_headers, corrected)

    assert response.status_code == 201, response.get_json()
    body = response.get_json()
    assert _rows(body)['1000']['current_balance'] == '4000.00'
    assert _rows(body)['1500']['debit'] == '0.00'
    # The reversal is kept, so the books show what was posted and what replaced it.
    assert len(_opening_entries()) == 2


def test_reverse_without_an_opening_entry_is_refused(client, auth_headers):
    response = client.post('/api/opening_balances/reverse', json={}, headers=auth_headers)

    assert response.status_code == 400
    assert 'no opening entry' in response.get_json()['message']


def test_reverse_into_a_closed_period_is_refused(client, auth_headers):
    assert _post(client, auth_headers).status_code == 201
    _close_period_around(date.today())

    response = client.post('/api/opening_balances/reverse',
                           json={'date': date.today().isoformat()}, headers=auth_headers)

    assert response.status_code == 400
    assert 'closed accounting period' in response.get_json()['message']
    # Nothing was posted, so the opening entry still stands.
    assert client.get('/api/opening_balances',
                      headers=auth_headers).get_json()['entry'] is not None


def test_the_entry_is_not_ledger_owned_and_reverses_through_the_journal_api(client,
                                                                           auth_headers):
    posted = _post(client, auth_headers).get_json()['entry']
    entry = db.session.get(JournalEntry, posted['id'])

    # No document posted it, so the journal API does not treat it as read-only.
    assert is_ledger_owned(entry) is False

    response = client.post(f"/api/journal_entries/{posted['id']}/reverse",
                           json={'date': date.today().isoformat()}, headers=auth_headers)

    assert response.status_code == 201, response.get_json()
    assert response.get_json()['transaction_type'] == 'Reversal'
    # Reversed elsewhere, so the books are open again.
    assert client.get('/api/opening_balances',
                      headers=auth_headers).get_json()['entry'] is None


# --- The ledger ---------------------------------------------------------------

def test_the_trial_balance_still_nets_to_zero_after_a_reversal(client, auth_headers):
    assert _post(client, auth_headers).status_code == 201
    posted_check = get_integrity_check()
    assert posted_check['trial_balance']['status'] == 'pass'
    assert posted_check['orphaned_entries']['status'] == 'pass'

    response = client.post('/api/opening_balances/reverse', json={}, headers=auth_headers)
    assert response.status_code == 201

    check = get_integrity_check()
    assert check['trial_balance']['status'] == 'pass'
    assert check['trial_balance']['sum'] == '0.00'
    # The opening entry has no source record, so it is never reported as an orphan.
    assert check['orphaned_entries']['status'] == 'pass'
    assert check['orphaned_entries']['count'] == 0
    assert check['balance_sheet']['status'] == 'pass'
