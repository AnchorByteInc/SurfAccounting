#!/usr/bin/env python3
"""Container healthcheck for the Surf Accounting image.

Verifies every process the entrypoint supervises: the API through nginx (which
also covers the web tier, because nginx proxies ``/health``) and, when
``RUN_MCP`` is enabled, the MCP server's public server card.

Exits non-zero and names the failing component so ``docker inspect`` reports
something more useful than a bare "unhealthy".
"""

import sys

import probes


def checks():
    """Return the ``(name, url)`` pairs that must answer to be healthy."""
    pairs = [("api", probes.api_url())]
    if probes.flag("RUN_MCP"):
        pairs.append(("mcp", probes.mcp_url()))
    return pairs


def main():
    failed = [name for name, url in checks() if not probes.fetch(url)]
    if failed:
        print(f"unhealthy: no response from {', '.join(failed)}", flush=True)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
