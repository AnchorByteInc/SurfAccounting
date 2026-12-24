"""Observability (M-20): logs, request ids, metrics, health and error reporting.

The complaint these cover was that an installation could be broken with nothing
to show for it: a `/health` that said `healthy` without touching the database, no
request id on a line, no numbers to scrape, and a traceback with nowhere to go.

Two rules run through the whole module and are worth stating once:

* **The query string never reaches a log line** (S-15). A request is logged by
  path, so a test asserts the value of a query parameter is absent from the
  formatted record rather than trusting the hook to remember.
* **A readiness check is not a liveness check.** `/health/live` must keep
  answering when the database is gone; `/health/ready` must not.
"""

import json
import logging
import sys

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.utils import observability
from backend.utils.observability import (
    JsonFormatter,
    TextFormatter,
    report_error,
)

#: The logger the request hook writes to, so a test can pick its record out of
#: everything else caplog collected.
REQUEST_LOGGER = 'backend.utils.observability'


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


class ReportingConfig(TestConfig):
    """An installation that has chosen an error sink."""

    ERROR_REPORT_URL = 'https://errors.example.com/report'
    ERROR_REPORT_TIMEOUT = 1


@pytest.fixture(autouse=True)
def empty_metrics():
    """Start and end every test with no series, so a count can be asserted exactly."""
    observability.METRICS.reset()
    yield
    observability.METRICS.reset()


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


def _request_records(caplog):
    return [
        record
        for record in caplog.records
        if record.name == REQUEST_LOGGER and record.getMessage() == 'request completed'
    ]


def _one_request_record(caplog):
    records = _request_records(caplog)
    assert len(records) == 1, [record.getMessage() for record in caplog.records]
    return records[0]


def _refuse_database(monkeypatch):
    """Make the readiness probe fail the way an unreachable database does."""

    def explode():
        raise RuntimeError('the database is gone')

    monkeypatch.setattr(observability, 'probe_database', explode)


class TestLivenessDoesNotTouchTheDatabase:
    def test_live_answers_200_while_ready_answers_503(self, client, monkeypatch):
        _refuse_database(monkeypatch)

        live = client.get('/health/live')
        ready = client.get('/health/ready')
        health = client.get('/health')

        assert live.status_code == 200
        assert live.get_json()['status'] == 'alive'
        assert ready.status_code == 503
        assert health.status_code == 503

    def test_live_does_not_read_the_migration_stamp_either(self, client, monkeypatch):
        def explode():
            raise AssertionError('/health/live must not read the migration history')

        monkeypatch.setattr(observability, '_head_revision', explode)

        assert client.get('/health/live').status_code == 200


class TestReadiness:
    def test_a_healthy_database_is_ready(self, client):
        response = client.get('/health/ready')

        assert response.status_code == 200
        body = response.get_json()
        assert body['status'] == 'healthy'
        assert body['database'] == 'ok'
        assert body['service'] == 'surf-backend'
        assert body['version'] == Config.APP_VERSION

    def test_a_broken_database_is_503_and_says_so(self, client, monkeypatch):
        _refuse_database(monkeypatch)

        response = client.get('/health/ready')

        assert response.status_code == 503
        body = response.get_json()
        assert body['status'] == 'unhealthy'
        assert body['database'] == 'unreachable'
        assert 'database' in body['problems'][0]
        # The driver's own message names tables and columns, and /health is
        # public, so it goes to the log instead (S-14).
        assert 'the database is gone' not in response.get_data(as_text=True)

    def test_a_stamp_that_is_not_the_head_is_a_warning_not_a_503(self, client):
        """A database can legitimately be mid-upgrade; being unable to read it cannot.

        The test schema comes from `db.create_all()`, so it has no
        `alembic_version` row at all — the strongest form of "not at head".
        """
        response = client.get('/health/ready')

        assert response.status_code == 200
        body = response.get_json()
        assert body['migration'] == 'unstamped'
        assert 'flask db upgrade' in body['warnings'][0]


class TestTheContainerHealthContract:
    def test_health_keeps_its_keys_and_touches_the_database(self, client):
        """`docker/probes.py` builds this URL, so its shape is a contract."""
        response = client.get('/health')

        assert response.status_code == 200
        body = response.get_json()
        assert body['status'] == 'healthy'
        assert body['service'] == 'surf-backend'
        assert body['database'] == 'ok'

    def test_health_is_the_readiness_answer(self, client, monkeypatch):
        _refuse_database(monkeypatch)

        assert client.get('/health').status_code == 503


class TestMetrics:
    def test_the_exposition_is_prometheus_text_that_counts_requests(self, client):
        client.get('/health/live')
        client.get('/health/live')

        response = client.get('/metrics')

        assert response.status_code == 200
        assert response.headers['Content-Type'].startswith('text/plain; version=0.0.4')
        body = response.get_data(as_text=True)
        assert '# HELP http_requests_total' in body
        assert '# TYPE http_requests_total counter' in body
        assert 'http_requests_total{method="GET",route="/health/live",status_class="2xx"} 2' in body
        assert 'http_request_duration_seconds_count{method="GET",route="/health/live"} 2' in body
        assert 'http_request_duration_seconds_sum{method="GET",route="/health/live"}' in body
        assert f'app_info{{version="{Config.APP_VERSION}"}} 1' in body

    def test_errors_are_counted_by_status_class(self, client):
        client.get('/api/customers')  # no credential: 401

        body = client.get('/metrics').get_data(as_text=True)

        assert 'http_errors_total{status_class="4xx"} 1' in body

    def test_an_unmatched_url_does_not_create_a_series_per_path(self, client):
        client.get('/nothing-here-1')
        client.get('/nothing-here-2')

        body = client.get('/metrics').get_data(as_text=True)

        assert 'route="unmatched"' in body
        assert 'nothing-here-1' not in body

    def test_it_can_be_switched_off(self):
        class NoMetricsConfig(TestConfig):
            METRICS_ENABLED = False

        app = create_app(NoMetricsConfig)
        with app.app_context():
            db.create_all()
            assert app.test_client().get('/metrics').status_code == 404
            db.drop_all()

    def test_another_address_is_refused_without_a_token(self, client):
        response = client.get('/metrics', environ_overrides={'REMOTE_ADDR': '203.0.113.9'})

        assert response.status_code == 403
        assert 'METRICS_TOKEN' in response.get_json()['msg']

    def test_a_configured_token_is_required_and_accepted(self):
        class TokenConfig(TestConfig):
            METRICS_TOKEN = 'a-metrics-token'

        app = create_app(TokenConfig)
        with app.app_context():
            db.create_all()
            client = app.test_client()
            elsewhere = {'REMOTE_ADDR': '203.0.113.9'}

            assert client.get('/metrics', environ_overrides=elsewhere).status_code == 401
            assert client.get(
                '/metrics', environ_overrides=elsewhere,
                headers={'Authorization': 'Bearer a-metrics-token'},
            ).status_code == 200
            assert client.get(
                '/metrics', environ_overrides=elsewhere,
                headers={'Authorization': 'Bearer a-metrics-toke'},
            ).status_code == 401
            db.drop_all()


class TestTheAccessLog:
    def test_one_line_per_request_carrying_the_request_id(self, client, caplog):
        caplog.set_level(logging.INFO, logger=REQUEST_LOGGER)

        client.get('/health/live')

        record = _one_request_record(caplog)
        assert record.request_id
        assert record.method == 'GET'
        assert record.path == '/health/live'
        assert record.route == '/health/live'
        assert record.status == 200
        assert record.duration_ms >= 0
        assert record.response_bytes > 0

    def test_the_query_string_never_appears(self, client, caplog):
        caplog.set_level(logging.INFO, logger=REQUEST_LOGGER)

        client.get('/api/customers?name=Acme')

        record = _one_request_record(caplog)
        assert record.path == '/api/customers'
        line = TextFormatter().format(record)
        assert 'Acme' not in line
        assert 'name=' not in line

    def test_a_public_request_and_an_unknown_path_are_both_traceable(self, client, caplog):
        caplog.set_level(logging.INFO, logger=REQUEST_LOGGER)

        for path in ('/health/live', '/metrics', '/api/nothing-here', '/nothing-here'):
            assert client.get(path).headers['X-Request-Id']

        assert len(_request_records(caplog)) == 4

    def test_the_actor_and_the_credential_are_on_the_line(self, client, caplog):
        from tests.auth_helpers import admin_headers

        headers = admin_headers(client)
        caplog.set_level(logging.INFO, logger=REQUEST_LOGGER)
        caplog.clear()

        client.get('/api/customers', headers=headers)

        record = _one_request_record(caplog)
        assert record.actor == 'admin'
        assert record.credential == 'jwt'


class TestLogFormats:
    def test_a_json_line_parses_and_carries_the_request_id(self, caplog):
        class JsonConfig(TestConfig):
            LOG_FORMAT = 'json'

        caplog.set_level(logging.INFO, logger=REQUEST_LOGGER)
        app = create_app(JsonConfig)
        with app.app_context():
            db.create_all()
            app.test_client().get('/health/live')
            db.drop_all()

        formatter = next(
            (
                handler.formatter
                for handler in logging.getLogger().handlers
                if isinstance(handler.formatter, JsonFormatter)
            ),
            None,
        )
        assert formatter is not None, 'LOG_FORMAT=json did not install the JSON formatter'

        payload = json.loads(formatter.format(_one_request_record(caplog)))
        assert payload['request_id']
        assert payload['level'] == 'INFO'
        assert payload['logger'] == REQUEST_LOGGER
        assert payload['message'] == 'request completed'
        assert payload['method'] == 'GET'
        assert payload['path'] == '/health/live'
        assert payload['time'].endswith('Z')

    def test_the_default_format_is_human_readable_key_value(self, caplog):
        caplog.set_level(logging.INFO, logger=REQUEST_LOGGER)
        app = create_app(TestConfig)
        with app.app_context():
            db.create_all()
            app.test_client().get('/health/live')
            db.drop_all()

        line = TextFormatter().format(_one_request_record(caplog))

        assert 'INFO' in line
        assert 'request completed' in line
        assert 'request_id=' in line
        assert 'path=/health/live' in line

    def test_building_the_app_twice_does_not_double_every_line(self):
        create_app(TestConfig)
        create_app(TestConfig)

        installed = [
            handler
            for handler in logging.getLogger().handlers
            if isinstance(handler.formatter, (TextFormatter, JsonFormatter))
        ]
        assert len(installed) == 1
        # Flask's own stderr handler would print the same line a second time.
        assert logging.getLogger('backend.app').handlers == []
        # Werkzeug is given the same handler and stops propagating, rather than
        # adding a `StreamHandler` of its own the first time it logs.
        werkzeug = logging.getLogger('werkzeug')
        assert werkzeug.handlers == installed
        assert werkzeug.propagate is False


class _FakeResponse:
    def __init__(self, body=b''):
        self._body = body

    def read(self):
        return self._body

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        return False


class TestErrorReporting:
    def test_a_configured_sink_receives_a_small_payload(self, monkeypatch):
        sent = {}

        def fake_urlopen(report, timeout=None):
            sent['url'] = report.full_url
            sent['method'] = report.get_method()
            sent['payload'] = json.loads(report.data)
            sent['timeout'] = timeout
            return _FakeResponse()

        monkeypatch.setattr('urllib.request.urlopen', fake_urlopen)
        app = create_app(ReportingConfig)

        with app.app_context():
            try:
                raise ValueError('a bookkeeping problem')
            except ValueError:
                report_error(sys.exc_info(), 'abc123', 'POST', '/api/invoices')

        assert sent['url'] == 'https://errors.example.com/report'
        assert sent['method'] == 'POST'
        assert sent['timeout'] == 1
        payload = sent['payload']
        assert payload['service'] == 'surf-backend'
        assert payload['request_id'] == 'abc123'
        assert payload['method'] == 'POST'
        assert payload['path'] == '/api/invoices'
        assert payload['version'] == Config.APP_VERSION
        assert payload['exception'] == 'ValueError: a bookkeeping problem'
        assert 'Traceback' in payload['traceback']

    def test_a_failing_sink_is_a_warning_and_nothing_else(self, monkeypatch, caplog):
        def explode(report, timeout=None):
            raise OSError('no route to host')

        monkeypatch.setattr('urllib.request.urlopen', explode)
        app = create_app(ReportingConfig)

        with app.app_context():
            report_error((ValueError, ValueError('x'), None), 'abc', 'GET', '/api/x')

        assert any('Could not report an error' in record.getMessage() for record in caplog.records)

    def test_an_unconfigured_sink_sends_nothing(self, monkeypatch):
        called = []
        monkeypatch.setattr('urllib.request.urlopen', lambda *args, **kwargs: called.append(args))
        app = create_app(TestConfig)

        with app.app_context():
            report_error((ValueError, ValueError('x'), None), 'abc', 'GET', '/api/x')

        assert called == []

    def test_the_500_handler_reports_the_error_it_answered(self, monkeypatch):
        """The hook is only worth having if the 500 handler calls it."""
        from tests.auth_helpers import admin_headers

        sent = []

        def fake_urlopen(report, timeout=None):
            sent.append(json.loads(report.data))
            return _FakeResponse()

        monkeypatch.setattr('urllib.request.urlopen', fake_urlopen)

        def explode(*_args, **_kwargs):
            raise RuntimeError('a database password lives in this message')

        app = create_app(ReportingConfig)
        with app.app_context():
            db.create_all()
            client = app.test_client()
            headers = admin_headers(client)
            monkeypatch.setattr('backend.customers.paginated', explode)

            response = client.get('/api/customers', headers=headers)

            db.drop_all()

        assert response.status_code == 500
        assert len(sent) == 1
        assert sent[0]['request_id'] == response.get_json()['request_id']
        assert sent[0]['path'] == '/api/customers'
        assert 'RuntimeError' in sent[0]['exception']
