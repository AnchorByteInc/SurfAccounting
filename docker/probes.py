"""Helpers shared by the container entrypoint and the image healthcheck.

The runtime image is a Docker Hardened Image with no curl or wget, so every
probe here is plain :mod:`urllib`.  Keeping the URLs and the environment-flag
parsing in one module means the entrypoint's readiness gate and the HEALTHCHECK
can never disagree about what "up" means.
"""

import os
import urllib.error
import urllib.request

DEFAULT_TIMEOUT = 3.0

# Binding a server to a wildcard address does not make it reachable *at* that
# address, so probes always connect over loopback.
_WILDCARD_HOSTS = {"", "0.0.0.0", "::", "[::]"}


def flag(name, default=True):
    """Read a boolean environment flag (``1/true/yes/on``)."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _loopback(host):
    """Return a connectable address for ``host``."""
    return "127.0.0.1" if host.strip() in _WILDCARD_HOSTS else host.strip()


def api_url():
    """URL of the API health endpoint, reached through nginx."""
    return f"http://127.0.0.1:{os.environ.get('PORT', '80')}/health"


def mcp_url():
    """URL of the MCP server card.

    The server card is the only unauthenticated MCP route (the tool calls all
    require an API key), which makes it the right thing to probe.
    """
    host = _loopback(os.environ.get("MCP_HOST", "127.0.0.1"))
    port = os.environ.get("MCP_PORT", "8000")
    return f"http://{host}:{port}/.well-known/mcp/server-card.json"


def fetch(url, timeout=DEFAULT_TIMEOUT):
    """Return ``True`` when ``url`` answers with a non-error HTTP status."""
    try:
        with urllib.request.urlopen(url, timeout=timeout) as response:
            response.read()
            return 200 <= response.status < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False
