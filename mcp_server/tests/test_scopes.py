"""Read/write scopes on the MCP tool surface (S-08).

The server card calls this an assistant for querying the books, but the tool list
also contains create/update/delete/approve/void operations. A key minted for
read-only assistance could approve, void and pay invoices, and nothing recorded
which agent did it.
"""

import pytest
from fastmcp.exceptions import ToolError

import mcp_server.middleware as middleware_module
from backend.extensions import db
from backend.models.api_key import ApiKey
from backend.models.audit import AuditLog
from backend.models.user import User
from mcp_server.tests.test_middleware import call_tool
from mcp_server.tools.scopes import READ_TOOLS, WRITE_TOOLS, tool_requires_write


@pytest.fixture
def middleware_app(setup_test_app, clean_db, monkeypatch):
    monkeypatch.setattr(middleware_module, "flask_app", setup_test_app)
    return setup_test_app


@pytest.fixture
def key_owner(middleware_app):
    with middleware_app.app_context():
        user = User(username='mcpowner', email='mcpowner@example.com', is_admin=True)
        user.set_password('mcpowner-passphrase')
        db.session.add(user)
        db.session.commit()
        return user.id


def make_key(app, owner_id, scopes):
    raw_key, prefix, key_hash = ApiKey.generate_key()
    with app.app_context():
        db.session.add(ApiKey(
            name=f"scopes-{scopes}",
            key_prefix=prefix,
            key_hash=key_hash,
            created_by=owner_id,
            scopes=scopes,
        ))
        db.session.commit()
    return raw_key


class TestToolClassification:
    def test_a_read_tool_does_not_need_the_write_scope(self):
        assert tool_requires_write('get_invoices') is False

    def test_a_write_tool_needs_the_write_scope(self):
        assert tool_requires_write('void_invoice') is True

    def test_an_unclassified_tool_is_treated_as_a_write(self):
        """A tool nobody classified must not be reachable with a read-only key."""
        assert tool_requires_write('some_future_tool') is True

    def test_the_two_sets_do_not_overlap(self):
        assert frozenset() == READ_TOOLS & WRITE_TOOLS

    def test_every_registered_tool_is_classified(self, setup_test_app):
        """A new tool cannot silently default to 'allowed'."""
        import asyncio

        from mcp_server.instance import mcp

        names = {tool.name for tool in asyncio.run(mcp.list_tools())}
        unclassified = names - READ_TOOLS - WRITE_TOOLS

        assert unclassified == set(), (
            f"These tools are not classified in mcp_server/tools/scopes.py: "
            f"{sorted(unclassified)}"
        )


class TestScopeEnforcement:
    def test_a_read_only_key_can_call_a_read_tool(self, middleware_app, key_owner):
        raw_key = make_key(middleware_app, key_owner, 'read')

        result, handled = call_tool(
            {"authorization": f"Bearer {raw_key}"}, tool="get_invoices"
        )

        assert result == "tool result"
        assert len(handled) == 1

    def test_a_read_only_key_cannot_call_a_write_tool(self, middleware_app, key_owner):
        raw_key = make_key(middleware_app, key_owner, 'read')

        with pytest.raises(ToolError, match="'write' scope"):
            call_tool({"authorization": f"Bearer {raw_key}"}, tool="void_invoice")

    def test_a_write_key_can_call_a_write_tool(self, middleware_app, key_owner):
        raw_key = make_key(middleware_app, key_owner, 'read,write')

        result, _ = call_tool({"authorization": f"Bearer {raw_key}"}, tool="void_invoice")

        assert result == "tool result"

    def test_a_key_of_a_disabled_user_is_refused(self, middleware_app, key_owner):
        raw_key = make_key(middleware_app, key_owner, 'read,write')

        with middleware_app.app_context():
            user = db.session.get(User, key_owner)
            user.is_active = False
            db.session.commit()

        with pytest.raises(ToolError, match="disabled"):
            call_tool({"authorization": f"Bearer {raw_key}"}, tool="get_invoices")


class TestWriteAttribution:
    def test_a_write_is_attributed_to_the_key_and_the_tool(self, middleware_app, key_owner):
        raw_key = make_key(middleware_app, key_owner, 'read,write')

        with middleware_app.app_context():
            key_id = ApiKey.query.filter_by(name='scopes-read,write').one().id

        def call_next(context):
            """Stand in for a tool that changes something."""
            from backend.models.customer import Customer

            async def inner(_context):
                with middleware_app.app_context():
                    db.session.add(Customer(name='Written by an agent'))
                    db.session.commit()
                return 'done'

            return inner(context)

        import asyncio

        from fastmcp.server.http import set_http_request

        from mcp_server.tests.test_middleware import build_request

        middleware = middleware_module.ApiKeyAuthMiddleware()

        async def main():
            with set_http_request(build_request({'authorization': f'Bearer {raw_key}'})):
                return await middleware.on_call_tool({'name': 'create_customer'}, call_next)

        assert asyncio.run(main()) == 'done'

        with middleware_app.app_context():
            entry = AuditLog.query.filter_by(entity='customers').order_by(
                AuditLog.id.desc()
            ).first()
            assert entry is not None
            assert entry.api_key_id == key_id
            assert entry.credential == 'api-key'
            assert entry.source == 'mcp:create_customer'
            assert entry.actor == f'api-key:{key_owner}'
