"""Guardrails for the container wiring.

These assert the pieces that used to be silently missing: the MCP package is
copied into the image, the entrypoint supervises it, and nginx proxies it.  They
read and exercise the real files, so a refactor that drops one of them fails here
instead of at runtime in a container nobody re-tested.
"""

import importlib.util
import os
import sys
from pathlib import Path
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
DOCKER_DIR = ROOT / "docker"

# Scripts that the container runs directly and that import each other by module
# name, so they must be registered in sys.modules before entrypoint.py executes.
DOCKER_MODULES = ("probes", "healthcheck", "entrypoint")


@pytest.fixture(scope="module")
def container():
    """Import the container scripts as modules (docker/ is not a package)."""
    previous = os.environ.get("APP_DIR")
    # APP_DIR is read at import time to derive the template paths, so it has to
    # point at the repository while the modules are loaded.
    os.environ["APP_DIR"] = str(ROOT)
    try:
        modules = {}
        for name in DOCKER_MODULES:
            spec = importlib.util.spec_from_file_location(name, DOCKER_DIR / f"{name}.py")
            module = importlib.util.module_from_spec(spec)
            sys.modules[name] = module
            spec.loader.exec_module(module)
            modules[name] = module
    finally:
        if previous is None:
            os.environ.pop("APP_DIR", None)
        else:
            os.environ["APP_DIR"] = previous
    return SimpleNamespace(**modules)


@pytest.fixture
def runtime_dir(container, monkeypatch, tmp_path):
    """Render into a temporary directory instead of /tmp/nginx."""
    monkeypatch.setattr(container.entrypoint, "RUNTIME_DIR", tmp_path)
    monkeypatch.delenv("MCP_HOST", raising=False)
    monkeypatch.delenv("MCP_PORT", raising=False)
    monkeypatch.delenv("PORT", raising=False)
    return tmp_path


def test_dockerfile_ships_the_mcp_package():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert "COPY --chown=65532:65532 mcp_server/ /app/mcp_server/" in dockerfile


def test_dockerfile_declares_loopback_mcp_defaults():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert 'RUN_MCP="true"' in dockerfile
    assert 'MCP_HOST="127.0.0.1"' in dockerfile
    assert 'MCP_PORT="8000"' in dockerfile
    # The MCP port must never be published; nginx is the only entry point.
    assert "EXPOSE 80\n" in dockerfile


def test_dockerfile_healthcheck_uses_the_probe_script():
    dockerfile = (ROOT / "Dockerfile").read_text(encoding="utf-8")

    assert 'CMD ["/opt/venv/bin/python3", "/app/docker/healthcheck.py"]' in dockerfile


def test_entrypoint_supervises_the_mcp_server(container):
    entrypoint = container.entrypoint

    assert "mcp" in entrypoint.STOP_SIGNALS
    assert entrypoint.mcp_command()[-2:] == ["-m", "mcp_server.server"]


def test_entrypoint_runs_mcp_by_default(container, monkeypatch):
    monkeypatch.delenv("RUN_MCP", raising=False)
    assert container.entrypoint.flag("RUN_MCP") is True

    monkeypatch.setenv("RUN_MCP", "false")
    assert container.entrypoint.flag("RUN_MCP") is False


def test_rendered_nginx_config_proxies_mcp(container, runtime_dir):
    config = container.entrypoint.render_nginx_config().read_text(encoding="utf-8")

    for placeholder in ("__LISTEN_PORT__", "__API_UPSTREAM__", "__MCP_UPSTREAM__", "__MCP_INCLUDE__"):
        assert placeholder not in config

    assert f"include {runtime_dir / 'mcp.conf'};" in config
    assert "server 127.0.0.1:8000;" in config

    routes = (runtime_dir / "mcp.conf").read_text(encoding="utf-8")
    # Anchored so that only /mcp and /mcp/ reach the tool server.
    assert "location ~ ^/mcp(/|$) {" in routes
    # `^~` is what lets the server card win over the dotfile deny rule.
    assert "location ^~ /.well-known/mcp/ {" in routes
    assert "proxy_pass http://surf_mcp;" in routes


def test_rendered_nginx_config_serves_every_health_route(container, runtime_dir):
    """A probe URL nginx does not route is answered by the SPA, with a 200.

    `/health/ready` claims the database answers, so a fallback to index.html would
    report a broken installation as ready and the probe would never fail. Every
    route the application answers is therefore proxied explicitly, and the bare
    `location = /health` form must not come back: it left `/health/live` and
    `/health/ready` to `location /` (M-20).
    """
    config = container.entrypoint.render_nginx_config().read_text(encoding="utf-8")

    assert "location ~ ^/health(/live|/ready)?$ {" in config
    assert "location = /health {" not in config
    # The health routes must be answered by the API, not by the SPA fallback.
    health_block = config.split("location ~ ^/health(/live|/ready)?$ {")[1].split("}")[0]
    assert "proxy_pass http://surf_api;" in health_block


def test_disabled_mcp_renders_404_instead_of_a_dead_upstream(container, runtime_dir, monkeypatch):
    monkeypatch.setenv("RUN_MCP", "false")

    container.entrypoint.render_nginx_config()

    routes = (runtime_dir / "mcp.conf").read_text(encoding="utf-8")
    assert "proxy_pass" not in routes
    assert routes.count("return 404;") == 2


def test_healthcheck_covers_mcp_only_when_enabled(container, monkeypatch):
    monkeypatch.setenv("MCP_PORT", "8123")
    monkeypatch.delenv("RUN_MCP", raising=False)

    assert dict(container.healthcheck.checks())["mcp"].endswith(":8123/.well-known/mcp/server-card.json")

    monkeypatch.setenv("RUN_MCP", "false")
    assert "mcp" not in dict(container.healthcheck.checks())


def test_probes_connect_over_loopback_for_a_wildcard_bind(container, monkeypatch):
    monkeypatch.setenv("MCP_HOST", "0.0.0.0")
    monkeypatch.setenv("MCP_PORT", "9001")

    assert container.probes.mcp_url() == "http://127.0.0.1:9001/.well-known/mcp/server-card.json"


def test_compose_passes_the_mcp_settings_through():
    compose = (ROOT / "compose.yaml").read_text(encoding="utf-8")

    assert "RUN_MCP:" in compose
    assert "MCP_PORT:" in compose
    assert "MCP_PUBLIC_URL:" in compose
