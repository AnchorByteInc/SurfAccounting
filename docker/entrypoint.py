#!/usr/bin/env python3
"""Container entrypoint for the Surf Accounting image.

The runtime image is built on a Docker Hardened Image, which ships neither a
shell nor a package manager.  This script therefore replaces the former
``entrypoint.sh`` and, as PID 1:

1. renders the nginx configuration into ``/tmp`` so the container can run with a
   read-only root filesystem,
2. applies database migrations and seeds bootstrap data,
3. starts nginx and gunicorn and forwards termination signals to both.

Everything is configured through environment variables, so no environment
specific configuration is baked into the image:

===========================  ===========================================
``PORT``                     Port nginx listens on (default ``80``).
``API_UPSTREAM``             ``host:port`` of the gunicorn API
                             (default: ``GUNICORN_BIND``).
``RUN_MIGRATIONS``           ``flask db upgrade`` on start (default on).
``SEED_DATABASE``            Seed bootstrap data on start (default on).
``NGINX_RUNTIME_DIR``        Writable directory for the rendered nginx
                             configuration (default ``/tmp/nginx``).
===========================  ===========================================
"""

import os
import signal
import subprocess
import sys
from pathlib import Path

APP_DIR = Path(os.environ.get("APP_DIR", "/app"))
NGINX_BINARY = os.environ.get("NGINX_BINARY", "/usr/sbin/nginx")
NGINX_TEMPLATE = APP_DIR / "docker" / "nginx.conf.template"
GUNICORN_CONFIG = APP_DIR / "docker" / "gunicorn.conf.py"
RUNTIME_DIR = Path(os.environ.get("NGINX_RUNTIME_DIR", "/tmp/nginx"))

# Signals used for a graceful shutdown, per service.
STOP_SIGNALS = {"nginx": signal.SIGQUIT, "gunicorn": signal.SIGTERM}


def log(message):
    """Write a prefixed, unbuffered line to the container log."""
    print(f"[entrypoint] {message}", flush=True)


def flag(name, default=True):
    """Read a boolean environment flag (``1/true/yes/on``)."""
    raw = os.environ.get(name)
    if raw is None or not raw.strip():
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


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
            "Seeding bootstrap data",
            [sys.executable, str(APP_DIR / "scripts" / "seed_db.py")],
        )


def render_nginx_config():
    """Render the nginx template into a writable directory and return its path."""
    template = NGINX_TEMPLATE.read_text(encoding="utf-8")
    port = os.environ.get("PORT", "80")
    upstream = os.environ.get("API_UPSTREAM") or os.environ.get("GUNICORN_BIND", "127.0.0.1:5001")

    rendered = template.replace("__LISTEN_PORT__", port).replace("__API_UPSTREAM__", upstream)

    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    config_path = RUNTIME_DIR / "nginx.conf"
    config_path.write_text(rendered, encoding="utf-8")
    log(f"Rendered nginx configuration for port {port} in {config_path}")
    return config_path


def gunicorn_command():
    """Return the gunicorn invocation, using the virtualenv console script."""
    script = Path(sys.executable).with_name("gunicorn")
    executable = [str(script)] if script.exists() else [sys.executable, "-m", "gunicorn"]
    return [*executable, "--config", str(GUNICORN_CONFIG), "backend.app:create_app()"]


def start_services():
    """Start nginx and gunicorn and return the running processes by name."""
    nginx_config = render_nginx_config()
    commands = {
        # `-e /dev/stderr` also routes the startup error log to the container log;
        # without it nginx tries the unwritable compiled-in default path first.
        "nginx": [NGINX_BINARY, "-c", str(nginx_config), "-e", "/dev/stderr", "-g", "daemon off;"],
        "gunicorn": gunicorn_command(),
    }

    services = {}
    for name, command in commands.items():
        log(f"Starting {name}...")
        services[name] = subprocess.Popen(command, cwd=str(APP_DIR))
    return services


def supervise(services):
    """Reap children as PID 1 and forward shutdown signals to every service.

    A container stops as soon as one of the two processes dies: serving the API
    without the web tier (or the reverse) is never a valid state.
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
