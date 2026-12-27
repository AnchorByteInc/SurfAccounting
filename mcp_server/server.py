import importlib.metadata
import os
import sys

# Add the project root to sys.path to allow imports from backend/ and mcp/
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from starlette.requests import Request  # noqa: E402
from starlette.responses import JSONResponse  # noqa: E402

import mcp_server.tools.accounting  # noqa: E402
import mcp_server.tools.bills  # noqa: E402
import mcp_server.tools.customers  # noqa: E402

# Import tools to register them
import mcp_server.tools.health  # noqa: E402
import mcp_server.tools.invoices  # noqa: E402
import mcp_server.tools.items  # noqa: E402
import mcp_server.tools.payments  # noqa: E402
import mcp_server.tools.reports  # noqa: E402
import mcp_server.tools.vendors  # noqa: E402, F401
from mcp_server.instance import mcp  # noqa: E402


def public_base_url(request: Request) -> str:
    """Return the externally visible base URL advertised in the server card.

    Inside the container this process only ever sees the loopback hop from
    nginx, so the request's own scheme and host describe ``127.0.0.1:8000``.
    Without ``MCP_PUBLIC_URL`` the proxy's ``X-Forwarded-*`` headers are used
    (see ``docker/nginx-mcp.conf.template``), which nginx derives from the
    request it received.

    Those headers are not a security boundary: nginx runs with a catch-all
    ``server_name``, so the ``Host`` a client sends is what ends up in the card.
    That only affects which URL the card advertises back to the same client, and
    a deployment behind a TLS terminator or ingress should pin the answer with
    ``MCP_PUBLIC_URL`` instead of relying on the derivation.
    """
    configured = os.environ.get("MCP_PUBLIC_URL", "").strip()
    if configured:
        return configured.rstrip("/")

    scheme = request.headers.get("x-forwarded-proto") or request.url.scheme
    # An HTTP/1.0 client may omit Host entirely; fall back to the loopback
    # address rather than advertising a URL with an empty authority.
    host = request.headers.get("x-forwarded-host") or request.url.netloc
    return f"{scheme}://{host}"


@mcp.custom_route("/.well-known/mcp/server-card.json", methods=["GET"])
async def server_card(request: Request) -> JSONResponse:
    # Auto-generate details from the MCP instance and project metadata
    try:
        meta = importlib.metadata.metadata("surfaccounting-mcp-server")
        name = meta["Name"] or "surfaccounting-mcp-server"
        version = meta["Version"] or "0.1.0"
        description = meta["Summary"] or ""
    except importlib.metadata.PackageNotFoundError:
        name = "surfaccounting-mcp-server"
        version = "0.1.0"
        description = "Model Context Protocol (MCP) server for Surf"

    # Collect tools from the MCP server
    mcp_tools = await mcp.list_tools()
    tools_list = []
    for tool in mcp_tools:
        tool_entry = {
            "name": tool.name,
            "description": tool.description or "",
        }
        if tool.parameters:
            tool_entry["inputSchema"] = tool.parameters
        tools_list.append(tool_entry)

    base_url = public_base_url(request)

    card = {
        "$schema": "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json",
        "name": name,
        "title": mcp.name,
        "description": description,
        "version": version,
        "icons": [
            {
                "src": f"{base_url}/logo.svg",
                "mimeType": "image/svg+xml",
            }
        ],
        "remotes": [
            {
                "type": "streamable-http",
                "url": f"{base_url}/mcp",
                "headers": [
                    {
                        "name": "Authorization",
                        "description": "Bearer token holding an API key created "
                                       "under Settings > API Keys (Bearer sk_...)",
                        "isRequired": True,
                        "isSecret": True
                    },
                ]
            }
        ],
        "tools": tools_list,
    }

    return JSONResponse(card)


if __name__ == "__main__":
    # HTTP (streamable) transport. The bind address is configurable because the
    # container runs this on loopback and proxies it through nginx; the defaults
    # keep `python -m mcp_server.server` reachable only from the local host
    # instead of exposing every accounting tool to the network.
    mcp.run(
        transport="http",
        host=os.environ.get("MCP_HOST", "127.0.0.1"),
        port=int(os.environ.get("MCP_PORT", "8000")),
    )
