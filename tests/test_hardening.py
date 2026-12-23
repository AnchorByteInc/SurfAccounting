"""Application-level hardening (S-03, S-09, S-10, S-10b, S-12, S-15, S-18).

These are the findings that are not about a rule but about the plumbing: which
origins may call the API, what a wrong method answers, which headers every
response carries, whether the development server publishes a debugger, and
whether a missing environment variable quietly enables a published signing key.
"""

import os
import subprocess
import sys
from pathlib import Path
from typing import ClassVar

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from tests.auth_helpers import admin_headers

ROOT = Path(__file__).resolve().parents[1]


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


class TestHttpErrorsKeepTheirStatus:
    def test_a_wrong_method_is_405_not_500(self, client):
        headers = admin_headers(client)

        response = client.delete('/api/invoices', headers=headers)

        assert response.status_code == 405

    def test_an_unknown_api_path_is_404_with_a_json_body(self, client):
        headers = admin_headers(client)

        response = client.get('/api/nothing-here', headers=headers)

        assert response.status_code == 404
        assert response.get_json()['error'] == 'not_found'

    def test_a_validation_error_is_400(self, client):
        headers = admin_headers(client)

        response = client.post('/api/payments', headers=headers, json={
            'date': '2025-01-01', 'amount': '10.00', 'customer_id': 999999,
        })

        assert response.status_code == 400

    def test_an_unexpected_error_answers_500_without_leaking_detail(
        self, client, monkeypatch
    ):
        headers = admin_headers(client)

        def explode(*_args, **_kwargs):
            raise RuntimeError("a database password lives in this message")

        monkeypatch.setattr('backend.customers.Customer.query', explode)

        response = client.get('/api/customers', headers=headers)

        assert response.status_code == 500
        body = response.get_json()
        assert 'database password' not in str(body)
        assert body['error'] == 'server_error'
        assert body['request_id']


class TestSecurityHeaders:
    def test_every_response_carries_the_headers(self, client):
        response = client.get('/health')

        assert response.headers['X-Content-Type-Options'] == 'nosniff'
        assert response.headers['X-Frame-Options'] == 'SAMEORIGIN'
        assert response.headers['Referrer-Policy'] == 'strict-origin-when-cross-origin'
        assert 'camera=()' in response.headers['Permissions-Policy']

    def test_a_request_is_traceable(self, client):
        response = client.get('/health')

        assert response.headers['X-Request-Id']

    def test_the_referrer_policy_does_not_leak_a_same_scheme_cross_origin_url(self, client):
        """`no-referrer-when-downgrade` did exactly that (S-12)."""
        policy = client.get('/health').headers['Referrer-Policy']

        assert policy != 'no-referrer-when-downgrade'
        assert policy.startswith('strict-origin')

    def test_the_container_sets_the_same_referrer_policy(self):
        nginx = (ROOT / 'docker' / 'nginx.conf.template').read_text(encoding='utf-8')

        assert 'add_header Referrer-Policy "strict-origin-when-cross-origin" always;' in nginx
        assert 'add_header Referrer-Policy "no-referrer-when-downgrade"' not in nginx


class TestCorsIsAnAllowList:
    def test_no_origin_is_allowed_when_none_is_configured(self, app):
        assert app.config['CORS_ORIGINS'] == [] or app.config['DEVELOPMENT']

    def test_an_unlisted_origin_gets_no_cors_header(self, client):
        response = client.get('/api/customers', headers={
            'Origin': 'https://evil.example',
        })

        assert 'Access-Control-Allow-Origin' not in response.headers

    def test_a_configured_origin_is_allowed(self, monkeypatch):
        class CorsConfig(Config):
            SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
            SQLALCHEMY_TRACK_MODIFICATIONS = False
            TESTING = True
            CORS_ORIGINS: ClassVar[list[str]] = ['https://app.example.com']

        app = create_app(CorsConfig)
        with app.app_context():
            db.create_all()
            client = app.test_client()

            allowed = client.get('/api/customers', headers={
                'Origin': 'https://app.example.com',
            })
            assert allowed.headers['Access-Control-Allow-Origin'] == 'https://app.example.com'

            refused = client.get('/api/customers', headers={
                'Origin': 'https://evil.example',
            })
            assert 'Access-Control-Allow-Origin' not in refused.headers

            db.drop_all()


class TestDevelopmentServerDefaults:
    def test_the_debugger_is_off_and_the_bind_is_loopback(self):
        """`debug=True` on `0.0.0.0` published Werkzeug's console (S-10b)."""
        source = (ROOT / 'backend' / 'app.py').read_text(encoding='utf-8')
        main_body = source.split('def main():')[1]

        assert "host='0.0.0.0'" not in main_body
        assert 'FLASK_DEBUG' in main_body
        assert "os.environ.get('FLASK_RUN_HOST', '127.0.0.1')" in main_body

    def test_the_documented_run_command_is_the_loopback_one(self):
        readme = (ROOT / 'README.md').read_text(encoding='utf-8')

        assert 'http://localhost:5001' in readme


class TestSecretsAreRequiredOutsideDevelopment:
    def test_a_missing_secret_key_refuses_to_start(self):
        env = dict(os.environ)
        # An empty value is what an operator who configured nothing ends up with
        # after `cp .env.example .env` and a skipped line; `load_dotenv` does not
        # override a variable that is already present, so the developer's own
        # `.env` cannot mask the case being tested.
        env['SECRET_KEY'] = ''
        env['JWT_SECRET_KEY'] = ''
        env['FLASK_ENV'] = 'production'
        env['PYTHONPATH'] = str(ROOT)

        result = subprocess.run(
            [sys.executable, '-c',
             'import backend.config as c; print(c.Config.SECRET_KEY)'],
            cwd=str(ROOT), env=env, capture_output=True, text=True,
        )

        assert result.returncode != 0
        assert 'SECRET_KEY environment variable is required' in result.stderr

    def test_the_default_environment_is_production(self):
        assert Config.ENV in ('development', 'production')
        source = (ROOT / 'backend' / 'config.py').read_text(encoding='utf-8')
        assert "os.environ.get('FLASK_ENV', 'production')" in source


class TestAccessLogsDoNotRecordQueryStrings:
    def test_gunicorn_logs_the_path_without_the_query(self):
        config = (ROOT / 'docker' / 'gunicorn.conf.py').read_text(encoding='utf-8')

        assert '%(r)s' not in config.split('access_log_format')[1].split(')')[0]
        assert '%(U)s' in config

    def test_nginx_logs_the_path_without_the_query(self):
        nginx = (ROOT / 'docker' / 'nginx.conf.template').read_text(encoding='utf-8')

        log_format = nginx.split('log_format main')[1].split(';')[0]
        assert '$request"' not in log_format
        assert '$uri' in log_format

    def test_the_sign_in_routes_are_rate_limited_in_nginx(self):
        nginx = (ROOT / 'docker' / 'nginx.conf.template').read_text(encoding='utf-8')

        assert 'limit_req_zone' in nginx
        assert 'limit_req zone=auth' in nginx
        assert '/api/(auth/login' in nginx
