import asyncio
from datetime import timedelta

import pytest
from fastmcp.exceptions import ToolError
from fastmcp.server.http import set_http_request
from starlette.requests import Request

import mcp_server.middleware as middleware_module
from backend.extensions import db
from backend.models.api_key import ApiKey
from backend.models.user import User
from backend.utils.clock import utcnow
from mcp_server.middleware import ApiKeyAuthMiddleware


def build_request(headers=None):
    """Build the minimal Starlette request the middleware inspects."""
    raw_headers = [(b"host", b"testserver")]
    for name, value in (headers or {}).items():
        raw_headers.append((name.encode(), value.encode()))
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/mcp",
        "raw_path": b"/mcp",
        "query_string": b"",
        "root_path": "",
        "headers": raw_headers,
        "client": ("127.0.0.1", 1234),
        "server": ("testserver", 80),
    })


def call_tool(headers=None, with_request=True, tool="ping"):
    """Run a tool call through the middleware.

    Returns the tool result and the list of contexts handed to ``call_next``.
    """
    handled = []

    async def call_next(context):
        handled.append(context)
        return "tool result"

    async def main():
        middleware = ApiKeyAuthMiddleware()
        if not with_request:
            return await middleware.on_call_tool({"name": tool}, call_next)
        with set_http_request(build_request(headers)):
            return await middleware.on_call_tool({"name": tool}, call_next)

    return asyncio.run(main()), handled


@pytest.fixture
def middleware_app(setup_test_app, clean_db, monkeypatch):
    """Point the middleware at the in-memory test database."""
    monkeypatch.setattr(middleware_module, "flask_app", setup_test_app)
    return setup_test_app


@pytest.fixture
def key_owner(middleware_app):
    """The user an API key is attributed to.

    `api_keys.created_by` is a real foreign key and SQLite now enforces it
    (F-09), so a key has to belong to a user rather than to a bare id.
    """
    with middleware_app.app_context():
        user = User(username='keyowner', email='keyowner@example.com', is_admin=True)
        user.set_password('keyowner-password')
        db.session.add(user)
        db.session.commit()
        return user.id


@pytest.fixture
def api_key(middleware_app, key_owner):
    raw_key, prefix, key_hash = ApiKey.generate_key()
    with middleware_app.app_context():
        key = ApiKey(
            name="MCP Test",
            key_prefix=prefix,
            key_hash=key_hash,
            created_by=key_owner,
        )
        db.session.add(key)
        db.session.commit()
    return raw_key


class TestBearerAuthentication:
    def test_bearer_token_authorizes_tool_call(self, middleware_app, api_key):
        result, handled = call_tool({"authorization": f"Bearer {api_key}"})

        assert result == "tool result"
        assert len(handled) == 1

    def test_bearer_token_is_case_insensitive(self, middleware_app, api_key):
        result, handled = call_tool({"authorization": f"bearer {api_key}"})

        assert result == "tool result"
        assert len(handled) == 1

    def test_use_is_recorded_on_the_key(self, middleware_app, api_key):
        call_tool({"authorization": f"Bearer {api_key}"})

        with middleware_app.app_context():
            key = ApiKey.query.filter_by(key_hash=ApiKey.hash_key(api_key)).one()
            assert key.last_used_at is not None

    def test_missing_authorization_header_rejected(self, middleware_app):
        with pytest.raises(ToolError, match="Missing bearer token"):
            call_tool()

    def test_x_api_key_header_is_not_accepted(self, middleware_app, api_key):
        with pytest.raises(ToolError, match="Missing bearer token"):
            call_tool({"x-api-key": api_key})

    def test_non_bearer_scheme_rejected(self, middleware_app, api_key):
        with pytest.raises(ToolError, match="Missing bearer token"):
            call_tool({"authorization": f"Basic {api_key}"})

    def test_invalid_key_rejected(self, middleware_app):
        with pytest.raises(ToolError, match="Invalid or expired API key"):
            call_tool({"authorization": "Bearer sk_not_a_real_key"})

    def test_revoked_key_rejected(self, middleware_app, api_key):
        with middleware_app.app_context():
            key = ApiKey.query.filter_by(key_hash=ApiKey.hash_key(api_key)).one()
            key.is_active = False
            db.session.commit()

        with pytest.raises(ToolError, match="Invalid or expired API key"):
            call_tool({"authorization": f"Bearer {api_key}"})

    def test_expired_key_rejected(self, middleware_app, key_owner):
        raw_key, prefix, key_hash = ApiKey.generate_key()
        with middleware_app.app_context():
            db.session.add(ApiKey(
                name="Expired",
                key_prefix=prefix,
                key_hash=key_hash,
                created_by=key_owner,
                expires_at=utcnow() - timedelta(minutes=1),
            ))
            db.session.commit()

        with pytest.raises(ToolError, match="Invalid or expired API key"):
            call_tool({"authorization": f"Bearer {raw_key}"})

    def test_missing_http_request_rejected(self, middleware_app):
        """Without an HTTP request (e.g. STDIO) there is nothing to validate."""
        with pytest.raises(ToolError, match="Missing bearer token"):
            call_tool(with_request=False)
