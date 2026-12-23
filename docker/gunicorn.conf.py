"""Gunicorn settings for the Surf Accounting container image.

The API is only reachable from nginx on the loopback interface; nginx is the
single public entry point of the container.  Every value can be overridden with
an environment variable so the same image works for small and large installs.
"""

import multiprocessing
import os

# Only bind to loopback: nginx (in the same container) proxies public traffic.
bind = os.environ.get("GUNICORN_BIND", "127.0.0.1:5001")

# ``sync`` workers are the safest default for Flask + SQLAlchemy.
worker_class = os.environ.get("GUNICORN_WORKER_CLASS", "sync")
workers = int(
    os.environ.get(
        "GUNICORN_WORKERS",
        str(min(4, (multiprocessing.cpu_count() or 1) * 2 + 1)),
    )
)

timeout = int(os.environ.get("GUNICORN_TIMEOUT", "60"))
graceful_timeout = int(os.environ.get("GUNICORN_GRACEFUL_TIMEOUT", "30"))
keepalive = int(os.environ.get("GUNICORN_KEEPALIVE", "5"))

# The worker heartbeat file needs a writable filesystem; /dev/shm is a tmpfs in
# containers, which keeps the writes off disk (and works with a read-only root).
worker_tmp_dir = os.environ.get("GUNICORN_WORKER_TMP_DIR", "/dev/shm")

# Log to stdout/stderr so the container runtime collects the output.
accesslog = "-"
errorlog = "-"
loglevel = os.environ.get("GUNICORN_LOG_LEVEL", "info")
# `%(r)s` is the whole request line, query string included, so a credential that
# travelled in a URL was written to this log (S-15). `%(m)s` and `%(U)s` give the
# method and the path without the query string, which is everything the log
# needs.
access_log_format = (
    '%(h)s %(l)s %(u)s %(t)s "%(m)s %(U)s %(H)s" %(s)s %(b)s "%(f)s" "%(a)s"'
)

# Load the application per worker: the master process stays free of application
# state (database connections, caches) and picks up config changes on reload.
preload_app = False

# Trust the X-Forwarded-* headers that nginx sets (loopback only).
forwarded_allow_ips = os.environ.get("GUNICORN_FORWARDED_ALLOW_IPS", "127.0.0.1")
