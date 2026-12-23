"""API-key authentication for MCP tool calls.

Two rules apply to every call (S-08):

* the key has to be valid — present, unexpired, not revoked, and owned by an
  enabled account;
* a tool that changes something needs a key minted with the `write` scope. The
  tool surface used to be one undifferentiated list, so a key handed to an AI
  assistant for reading the ledger could also approve, void and pay invoices.

What the key *did* is attributed to it: the actor is registered with
`backend.utils.audit` here, which is what writes the key's id against every row a
tool call changes. Without that, a write made through this server could not be
told apart from one made in the browser.
"""

from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware import Middleware

from backend.extensions import db
from backend.models.api_key import ApiKey
from backend.models.user import User
from backend.utils.audit import reset_context, set_context
from mcp_server.tools.scopes import tool_requires_write
from mcp_server.utils.db import app as flask_app


def _tool_name(context):
    """The name of the tool being called, whichever shape the context has.

    FastMCP hands a `MiddlewareContext` to `on_call_tool`, whose `message` is the
    `CallToolRequestParams`; the tests call the middleware with a plain dict.
    """
    message = getattr(context, 'message', context)
    name = getattr(message, 'name', None)
    if name is None and isinstance(message, dict):
        name = message.get('name')
    return name


class ApiKeyAuthMiddleware(Middleware):
    """Middleware that validates the API key on every MCP tool call.

    API keys are bearer credentials: clients send ``Authorization: Bearer
    sk_...``, the same header a JWT access token travels in on the REST API, so
    one credential type and one challenge cover every Surf endpoint.
    """

    async def on_call_tool(self, context, call_next):
        try:
            http_request = get_http_request()
            authorization = http_request.headers.get("authorization")
        except RuntimeError:
            authorization = None

        raw_key = ApiKey.extract_bearer_token(authorization)
        if not raw_key:
            raise ToolError(
                "Missing bearer token. Send 'Authorization: Bearer <API key>' with a "
                "key created under Settings > API Keys."
            )

        tool_name = _tool_name(context)

        with flask_app.app_context():
            api_key = ApiKey.authenticate(raw_key)
            if api_key is None:
                raise ToolError("Invalid or expired API key.")

            owner = User.query.filter_by(id=api_key.created_by).first()
            if owner is None or not owner.is_active:
                raise ToolError("The owner of this API key is disabled.")

            if tool_requires_write(tool_name) and not api_key.has_scope('write'):
                raise ToolError(
                    f"'{tool_name}' changes the books, so it needs an API key with the "
                    "'write' scope. This key is read-only."
                )

            db.session.commit()

            # The tool runs in its own app context, so the attribution is handed
            # over as a context variable rather than left on `g`.
            token = set_context(
                f"api-key:{api_key.created_by}",
                credential='api-key',
                key_id=api_key.id,
                source=f"mcp:{tool_name}" if tool_name else 'mcp',
            )

        try:
            return await call_next(context)
        finally:
            reset_context(token)
