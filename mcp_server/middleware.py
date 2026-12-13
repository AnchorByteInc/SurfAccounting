from fastmcp.exceptions import ToolError
from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware import Middleware

from backend.extensions import db
from backend.models.api_key import ApiKey
from mcp_server.utils.db import app as flask_app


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

        with flask_app.app_context():
            if ApiKey.authenticate(raw_key) is None:
                raise ToolError("Invalid or expired API key.")
            db.session.commit()

        return await call_next(context)
