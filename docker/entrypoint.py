#!/usr/bin/env python3
"""Container entrypoint for the Surf Accounting image.

The runtime image is built on a Docker Hardened Image, which ships neither a
shell nor a package manager.  This script therefore replaces the former
``entrypoint.sh`` and, as PID 1:

1. renders the nginx configuration into ``/tmp`` so the container can run with a
   read-only root filesystem,
2. applies database migrations and seeds the chart of accounts,
3. starts the MCP server and waits for it to answer, then
4. starts nginx and gunicorn and forwards termination signals to all of them.

Everything is configured through environment variables, so no environment
specific configuration is baked into the image:

===========================  ===========================================
``PORT``                     Port nginx listens on (default ``80``).
``API_UPSTREAM``             ``host:port`` of the gunicorn API
                             (default: ``GUNICORN_BIND``).
``RUN_MIGRATIONS``           ``flask db upgrade`` on start (default on).
``SEED_DATABASE``            Seed the chart of accounts and settings on start
                             (default on). No user account is ever seeded: the
                             first administrator is created through the setup
                             screen, or by ``scripts/create_admin.py``.
``RUN_MCP``                  Supervise the MCP server (default on).  When
                             disabled, nginx answers ``/mcp`` with 404.
``MCP_HOST``, ``MCP_PORT``   Loopback address of the MCP server
                             (default ``127.0.0.1:8000``).
``MCP_PUBLIC_URL``           Public origin advertised in the MCP server
                             card (default: derived from nginx headers).
``NGINX_RUNTIME_DIR``        Writable directory for the rendered nginx
                             configuration (default ``/tmp/nginx``).
===========================  ===========================================
"""

import os
import signal
import subprocess
import sys
import time
from pathlib import Path

from probes import fetch, flag, mcp_url

APP_DIR = Path(os.environ.get("APP_DIR", "/app"))
NGINX_BINARY = os.environ.get("NGINX_BINARY", "/usr/sbin/nginx")
NGINX_TEMPLATE = APP_DIR / "docker" / "nginx.conf.template"
NGINX_MCP_TEMPLATE = APP_DIR / "docker" / "nginx-mcp.conf.template"
NGINX_MCP_DISABLED_TEMPLATE = APP_DIR / "docker" / "nginx-mcp-disabled.conf.template"
GUNICORN_CONFIG = APP_DIR / "docker" / "gunicorn.conf.py"
RUNTIME_DIR = Path(os.environ.get("NGINX_RUNTIME_DIR", "/tmp/nginx"))

# How long the MCP server gets to answer its server card before the container is
# declared broken.  Generous enough for a cold start on a slow volume, short
# enough that a crash-looping deploy fails visibly instead of hanging.
MCP_STARTUP_TIMEOUT = 30.0

# Signals used for a graceful shutdown, per service.
STOP_SIGNALS = {
    "nginx": signal.SIGQUIT,
    "gunicorn": signal.SIGTERM,
    "mcp": signal.SIGTERM,
}


def log(message):
    """Write a prefixed, unbuffered line to the container log."""
    print(f"[entrypoint] {message}", flush=True)


def run_step(description, command):
    """Run a one-shot command, aborting the container when it fails."""
    log(f"{description}...")
    completed = subprocess.run(command, cwd=str(APP_DIR), check=False)
    if completed.returncode != 0:
        raise SystemExit(f"[entrypoint] {description} failed (exit {completed.returncode})")


def prepare_database():
    """Bring the database up to date before any request is served."""
    if flag("RUN_MIGRATIONS"):
        run_step(
            "Applying database migrations",
            [sys.executable, "-m", "flask", "db", "upgrade"],
        )
    if flag("SEED_DATABASE"):
        run_step(
            "Seeding the chart of accounts",
            [sys.executable, str(APP_DIR / "scripts" / "seed_db.py")],
        )


def mcp_upstream():
    """Return the ``host:port`` the MCP server listens on."""
    host = os.environ.get("MCP_HOST", "127.0.0.1")
    port = os.environ.get("MCP_PORT", "8000")
    return f"{host}:{port}"


def render_mcp_include():
    """Render the MCP route file that nginx includes inside its server block."""
    template = NGINX_MCP_TEMPLATE if flag("RUN_MCP") else NGINX_MCP_DISABLED_TEMPLATE
    path = RUNTIME_DIR / "mcp.conf"
    # Renderable on its own, not only via render_nginx_config().
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    path.write_text(
        template.read_text(encoding="utf-8").replace("__MCP_UPSTREAM__", mcp_upstream()),
        encoding="utf-8",
    )
    return path


def render_nginx_config():
    """Render the nginx templates into a writable directory and return the path."""
    template = NGINX_TEMPLATE.read_text(encoding="utf-8")
    port = os.environ.get("PORT", "80")
    upstream = os.environ.get("API_UPSTREAM") or os.environ.get("GUNICORN_BIND", "127.0.0.1:5001")

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    mcp_include = render_mcp_include()

    rendered = (
        template.replace("__LISTEN_PORT__", port)
        .replace("__API_UPSTREAM__", upstream)
        .replace("__MCP_UPSTREAM__", mcp_upstream())
        .replace("__MCP_INCLUDE__", str(mcp_include))
    )

    config_path = RUNTIME_DIR / "nginx.conf"
    config_path.write_text(rendered, encoding="utf-8")
    log(f"Rendered nginx configuration for port {port} in {config_path}")
    return config_path


def gunicorn_command():
    """Return the gunicorn invocation, using the virtualenv console script."""
    script = Path(sys.executable).with_name("gunicorn")
    executable = [str(script)] if script.exists() else [sys.executable, "-m", "gunicorn"]
    return [*executable, "--config", str(GUNICORN_CONFIG), "backend.app:create_app()"]


def mcp_command():
    """Return the MCP server invocation (HTTP transport on the loopback address)."""
    return [sys.executable, "-m", "mcp_server.server"]


def start_process(name, command):
    """Start one supervised process and return its handle."""
    log(f"Starting {name}...")
    return subprocess.Popen(command, cwd=str(APP_DIR))


def start_mcp():
    """Start the MCP server and block until it answers its server card.

    nginx starts proxying ``/mcp`` as soon as it is up, so a cold MCP process
    would answer 502 to the first clients.  A process that dies during startup is
    reported immediately with its exit code; one that simply never answers is cut
    off after ``MCP_STARTUP_TIMEOUT``.  Failing fast beats serving a container in
    which half of the tools are missing.
    """
    process = start_process("mcp", mcp_command())
    url = mcp_url()
    deadline = time.monotonic() + MCP_STARTUP_TIMEOUT

    while time.monotonic() < deadline:
        exit_code = process.poll()
        if exit_code is not None:
            raise SystemExit(f"[entrypoint] MCP server exited during startup (exit {exit_code})")
        if fetch(url, timeout=1.0):
            log(f"MCP server is ready ({url})")
            return process
        time.sleep(0.2)

    raise SystemExit(
        f"[entrypoint] MCP server did not answer {url} within {MCP_STARTUP_TIMEOUT:.0f}s"
    )


def start_services():
    """Start the supervised processes in dependency order and return them by name."""
    services = {}
    if flag("RUN_MCP"):
        services["mcp"] = start_mcp()

    nginx_config = render_nginx_config()
    # `-e /dev/stderr` also routes the startup error log to the container log;
    # without it nginx tries the unwritable compiled-in default path first.
    services["nginx"] = start_process(
        "nginx",
        [NGINX_BINARY, "-c", str(nginx_config), "-e", "/dev/stderr", "-g", "daemon off;"],
    )
    services["gunicorn"] = start_process("gunicorn", gunicorn_command())
    return services


def supervise(services):
    """Reap children as PID 1 and forward shutdown signals to every service.

    A container stops as soon as one supervised process dies: serving the web
    tier without the API, or the API without its MCP tools, is never a valid
    state, and a silent half-up container is harder to notice than a restart.
    """
    names_by_pid = {process.pid: name for name, process in services.items()}
    running = set(services)
    shutting_down = False
    exit_code = 0

    def request_shutdown(signum, _frame=None):
        nonlocal shutting_down
        if shutting_down:
            return
        shutting_down = True
        log(f"Received {signal.Signals(signum).name}, stopping services...")
        for name, process in services.items():
            if process.returncode is None:
                process.send_signal(STOP_SIGNALS.get(name, signal.SIGTERM))

    signal.signal(signal.SIGTERM, request_shutdown)
    signal.signal(signal.SIGINT, request_shutdown)

    while running:
        try:
            pid, status = os.waitpid(-1, 0)
        except ChildProcessError:
            # No children left to reap; nothing else can happen here.
            break

        name = names_by_pid.pop(pid, None)
        if name is None:
            # A reparented grandchild (for example an orphaned nginx worker).
            continue

        code = os.waitstatus_to_exitcode(status)
        # The child was reaped above, so keep its Popen handle consistent.
        services[name].returncode = code
        running.discard(name)

        if shutting_down:
            log(f"{name} stopped (exit {code}).")
            continue

        exit_code = 128 + abs(code) if code < 0 else (code or 1)
        log(f"{name} exited unexpectedly (exit {code}), stopping container.")
        request_shutdown(signal.SIGTERM)

    return exit_code


def main():
    prepare_database()
    return supervise(start_services())


if __name__ == "__main__":
    sys.exit(main())
