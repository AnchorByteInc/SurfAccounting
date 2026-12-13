import pytest
from starlette.testclient import TestClient

# Ensure server card routes and tools are registered
import mcp_server.server  # noqa: F401
from mcp_server.instance import mcp


@pytest.fixture(scope="module")
def starlette_app():
    """Create a Starlette app from the FastMCP instance for testing custom routes."""
    return mcp.http_app()


@pytest.fixture(scope="module")
def client(starlette_app):
    return TestClient(starlette_app)


def test_server_card_returns_200(client):
    response = client.get("/.well-known/mcp/server-card.json")
    assert response.status_code == 200


def test_server_card_has_required_fields(client):
    response = client.get("/.well-known/mcp/server-card.json")
    card = response.json()
    assert "$schema" in card
    assert card["$schema"] == "https://static.modelcontextprotocol.io/schemas/2025-12-11/server.schema.json"
    assert "name" in card
    assert "title" in card
    assert "description" in card
    assert "version" in card


def test_server_card_has_icons(client):
    response = client.get("/.well-known/mcp/server-card.json")
    card = response.json()
    assert "icons" in card
    assert len(card["icons"]) > 0
    icon = card["icons"][0]
    assert "src" in icon
    assert icon["src"].endswith("/logo.svg")
    assert icon["mimeType"] == "image/svg+xml"


def test_server_card_has_remotes(client):
    response = client.get("/.well-known/mcp/server-card.json")
    card = response.json()
    assert "remotes" in card
    assert len(card["remotes"]) > 0
    remote = card["remotes"][0]
    assert remote["type"] == "streamable-http"
    assert remote["url"].endswith("/mcp")


def test_server_card_advertises_bearer_authorization(client):
    response = client.get("/.well-known/mcp/server-card.json")
    remote = response.json()["remotes"][0]
    headers = {header["name"].lower(): header for header in remote["headers"]}

    assert "authorization" in headers
    assert "x-api-key" not in headers
    authorization = headers["authorization"]
    assert authorization["isRequired"] is True
    assert authorization["isSecret"] is True
    assert "Bearer" in authorization["description"]


def test_server_card_has_tools(client):
    response = client.get("/.well-known/mcp/server-card.json")
    card = response.json()
    assert "tools" in card
    assert isinstance(card["tools"], list)
    # Should have at least the health/ping tools
    tool_names = [t["name"] for t in card["tools"]]
    assert len(tool_names) > 0
    for tool in card["tools"]:
        assert "name" in tool
        assert "description" in tool


def test_server_card_title_matches_mcp_name(client):
    response = client.get("/.well-known/mcp/server-card.json")
    card = response.json()
    assert card["title"] == mcp.name


def test_server_card_advertises_the_configured_public_url(client, monkeypatch):
    """MCP_PUBLIC_URL pins the origin, which is what a TLS terminator needs."""
    monkeypatch.setenv("MCP_PUBLIC_URL", "https://accounting.example.com/")

    card = client.get("/.well-known/mcp/server-card.json").json()

    assert card["remotes"][0]["url"] == "https://accounting.example.com/mcp"
    assert card["icons"][0]["src"] == "https://accounting.example.com/logo.svg"


def test_server_card_falls_back_to_the_proxy_headers(client, monkeypatch):
    """Without MCP_PUBLIC_URL the loopback hop must not leak into the card."""
    monkeypatch.delenv("MCP_PUBLIC_URL", raising=False)

    card = client.get(
        "/.well-known/mcp/server-card.json",
        headers={"x-forwarded-proto": "https", "x-forwarded-host": "acc.example.com"},
    ).json()

    assert card["remotes"][0]["url"] == "https://acc.example.com/mcp"
    assert "127.0.0.1" not in card["remotes"][0]["url"]
