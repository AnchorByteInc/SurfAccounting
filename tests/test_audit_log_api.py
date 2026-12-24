"""Reading the audit trail over the API (M-12).

`audit_log` was written on every change since S-17 and never read: it was a table
an operator queried with `sqlite3`. These tests are about the read side — the
list an administrator's screen pages through, the filters that narrow it to one
record, and the facets that populate the filter dropdowns.

Three things are pinned down here beyond "the endpoint returns rows":

* the filters have to *narrow*. A trail that ignores a filter answers with more
  than was asked for and looks like a correct result, so each filter is checked
  against a trail that contains rows it must exclude;
* `end_date` is inclusive of the whole day. `created_at` is a datetime, so the
  naive comparison would stop at midnight and drop the day a person asked about;
* `per_page` cannot be made unbounded (Q-01). A page size that is not a positive
  integer is not a request for everything — it is a request for the default page
  — and a page size above the ceiling is the ceiling.
"""

from datetime import date, timedelta

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.audit import AuditLog
from tests.auth_helpers import admin_headers, ensure_member, member_headers


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        yield app
        db.session.rollback()
        db.drop_all()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def admin(client):
    return admin_headers(client)


def create_customer(client, headers, name='Traced Co'):
    response = client.post('/api/customers', headers=headers, json={'name': name})
    assert response.status_code == 201, response.get_json()
    return response.get_json()['id']


def list_entries(client, headers, query=''):
    response = client.get(f'/api/audit-log{query}', headers=headers)
    assert response.status_code == 200, response.get_json()
    return response.get_json()


class TestTheList:
    def test_a_change_made_through_the_api_shows_up_in_the_trail(self, client, admin):
        customer_id = create_customer(client, admin, 'Visible Co')

        body = list_entries(client, admin, '?entity=customers&action=insert')

        assert body['total'] == 1
        entry = body['entries'][0]
        assert entry['actor'] == 'admin'
        assert entry['entity'] == 'customers'
        assert entry['entity_id'] == str(customer_id)
        assert entry['action'] == 'insert'
        # The before/after is the reason the screen exists: which field, from what
        # to what. An insert has no "from".
        assert entry['changes']['name'] == [None, 'Visible Co']
        assert entry['credential'] == 'jwt'
        assert entry['path'] == '/api/customers'
        assert entry['method'] == 'POST'

    def test_the_newest_entry_comes_first_and_paging_is_stable(self, client, admin):
        for index in range(3):
            create_customer(client, admin, f'Ordered Co {index}')

        body = list_entries(client, admin, '?per_page=10')

        ids = [entry['id'] for entry in body['entries']]
        assert ids == sorted(ids, reverse=True)

    def test_the_actor_filter_narrows_to_one_person(self, client, admin):
        ensure_member(client)
        member = member_headers(client)
        create_customer(client, admin, 'By Admin')
        create_customer(client, member, 'By Member')

        body = list_entries(client, admin, '?actor=member')

        assert body['total'] >= 1
        assert {entry['actor'] for entry in body['entries']} == {'member'}
        assert any(
            entry['changes']['name'] == [None, 'By Member'] for entry in body['entries']
        )

    def test_the_entity_and_action_filters_narrow_to_one_record(self, client, admin):
        customer_id = create_customer(client, admin, 'Filtered Co')
        client.put(f'/api/customers/{customer_id}', headers=admin,
                   json={'name': 'Filtered Co Ltd'})

        by_entity = list_entries(client, admin, '?entity=customers')
        assert {entry['entity'] for entry in by_entity['entries']} == {'customers'}

        by_action = list_entries(client, admin, '?entity=customers&action=update')
        assert by_action['total'] == 1
        assert by_action['entries'][0]['changes']['name'] == ['Filtered Co', 'Filtered Co Ltd']

        # `entity` matches exactly, so asking for one table does not also return a
        # table whose name merely starts the same way.
        assert list_entries(client, admin, '?entity=customer')['total'] == 0

        by_record = list_entries(
            client, admin, f'?entity=customers&entity_id={customer_id}'
        )
        assert by_record['total'] == 2

    def test_a_date_range_includes_the_whole_of_its_last_day(self, client, app, admin):
        create_customer(client, admin, 'Dated Co')

        # Taken from the row rather than from `date.today()`: the column is stored
        # in UTC, and a test that assumed the two agree would fail in the small
        # hours for a reason that has nothing to do with the filter.
        with app.app_context():
            recorded_on = AuditLog.query.order_by(AuditLog.id.desc()).first().created_at.date()

        on_the_day = list_entries(
            client, admin, f'?start_date={recorded_on}&end_date={recorded_on}'
        )
        assert on_the_day['total'] >= 1

        assert list_entries(
            client, admin, f'?start_date={recorded_on + timedelta(days=1)}'
        )['total'] == 0
        assert list_entries(
            client, admin, f'?end_date={recorded_on - timedelta(days=1)}'
        )['total'] == 0

    def test_a_date_that_is_not_a_date_is_refused(self, client, admin):
        response = client.get('/api/audit-log?start_date=last-tuesday', headers=admin)

        assert response.status_code == 400
        assert 'start_date' in response.get_json()['message']

    def test_q_finds_a_value_that_only_appears_inside_the_change(self, client, admin):
        create_customer(client, admin, 'Xylophone Traders')

        body = list_entries(client, admin, '?q=Xylophone')

        assert body['total'] == 1
        assert body['entries'][0]['entity'] == 'customers'
        assert list_entries(client, admin, '?q=NobodyCalledThis')['total'] == 0

    def test_q_searches_the_path_as_well(self, client, admin):
        create_customer(client, admin, 'Path Co')

        body = list_entries(client, admin, '?q=/api/customers')

        assert body['total'] >= 1
        assert {entry['path'] for entry in body['entries']} == {'/api/customers'}

    def test_the_request_id_filter_reads_one_request_together(self, client, admin):
        create_customer(client, admin, 'Correlated Co')

        newest = list_entries(client, admin, '?per_page=1')['entries'][0]
        body = list_entries(client, admin, f"?request_id={newest['request_id']}")

        assert body['total'] >= 1
        assert {entry['request_id'] for entry in body['entries']} == {newest['request_id']}


class TestPagination:
    def test_per_page_cannot_be_made_unbounded(self, client, admin):
        create_customer(client, admin, 'Bounded Co')

        body = list_entries(client, admin, '?per_page=100000')

        assert body['per_page'] == 200
        assert body['pages'] == 1
        assert len(body['entries']) <= 200

    def test_a_page_size_of_zero_is_the_default_page(self, client, admin):
        create_customer(client, admin, 'Zero Co')

        body = list_entries(client, admin, '?per_page=0')

        # Zero is not a request for everything: it is a request for the page size
        # this endpoint uses when nobody asks, which is 25.
        assert body['per_page'] == 25
        assert len(body['entries']) <= 25

    def test_page_two_does_not_repeat_page_one(self, client, admin):
        for index in range(4):
            create_customer(client, admin, f'Paged Co {index}')

        first = list_entries(client, admin, '?per_page=2&page=1')
        second = list_entries(client, admin, '?per_page=2&page=2')

        assert len(first['entries']) == 2
        assert len(second['entries']) == 2
        assert set(first['entries'][0]) >= {'id', 'actor', 'entity', 'changes'}
        assert {entry['id'] for entry in first['entries']}.isdisjoint(
            {entry['id'] for entry in second['entries']}
        )
        assert first['total'] == second['total']
        assert first['pages'] == second['pages']


class TestOneEntry:
    def test_an_entry_can_be_read_on_its_own(self, client, admin):
        create_customer(client, admin, 'Single Co')
        entry_id = list_entries(client, admin, '?per_page=1')['entries'][0]['id']

        response = client.get(f'/api/audit-log/{entry_id}', headers=admin)

        assert response.status_code == 200
        assert response.get_json()['id'] == entry_id

    def test_a_missing_entry_is_a_404(self, client, admin):
        response = client.get('/api/audit-log/999999', headers=admin)

        assert response.status_code == 404
        assert response.get_json()['error'] == 'not_found'


class TestFacets:
    def test_facets_list_what_the_trail_actually_contains(self, client, admin):
        create_customer(client, admin, 'Faceted Co')

        response = client.get('/api/audit-log/facets', headers=admin)

        assert response.status_code == 200
        facets = response.get_json()
        assert 'admin' in facets['actors']
        assert 'customers' in facets['entities']
        assert 'insert' in facets['actions']
        assert 'api' in facets['sources']
        for values in facets.values():
            assert values == sorted(values)
            assert len(values) <= 200


class TestWhoMayRead:
    def test_a_member_may_not_read_the_trail(self, client, admin):
        ensure_member(client)
        member = member_headers(client)

        response = client.get('/api/audit-log', headers=member)

        assert response.status_code == 403
        assert response.get_json()['error'] == 'admin_required'

    def test_an_api_key_may_not_read_the_trail(self, client, admin):
        created = client.post('/api/api-keys', headers=admin, json={'name': 'reader'})
        raw_key = created.get_json()['key']

        response = client.get('/api/audit-log', headers={'Authorization': f'Bearer {raw_key}'})

        assert response.status_code == 403
        assert response.get_json()['error'] == 'admin_session_required'

    def test_a_member_may_not_read_the_facets_either(self, client, admin):
        ensure_member(client)
        member = member_headers(client)

        assert client.get('/api/audit-log/facets', headers=member).status_code == 403


def test_the_trail_stays_append_only_from_the_read_side(client, admin):
    """Nothing under `/audit-log` offers a way to change or remove a row."""
    create_customer(client, admin, 'Untouchable Co')
    entry_id = list_entries(client, admin, '?per_page=1')['entries'][0]['id']

    assert client.delete(f'/api/audit-log/{entry_id}', headers=admin).status_code == 405
    assert client.put(f'/api/audit-log/{entry_id}', headers=admin).status_code == 405
    assert client.post('/api/audit-log', headers=admin, json={}).status_code == 405

    # The row is still there: nothing above could reach it.
    assert AuditLog.query.count() >= 1


def test_the_trail_does_not_answer_on_the_old_underscore_path(client, admin):
    """`/api/audit_log` stays a 404: the new surface is `/api/audit-log`."""
    assert client.get('/api/audit_log', headers=admin).status_code == 404


def test_a_date_range_spanning_both_ends_of_today(client, admin):
    """A range that ends today includes a row written a moment ago."""
    create_customer(client, admin, 'Today Co')
    today = date.today()

    body = list_entries(client, admin, f'?start_date={today - timedelta(days=1)}'
                                      f'&end_date={today + timedelta(days=1)}')

    assert body['total'] >= 1
