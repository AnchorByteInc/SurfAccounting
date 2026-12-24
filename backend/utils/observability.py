"""What the application says about itself while it is running (M-20).

The review's complaint was that an installation could be failing and the only
evidence was a traceback on stdout: no request id tying a log line to the
response a person is looking at, no way to answer "how many 500s in the last
hour", a `/health` that answered `healthy` without touching the database, and
nowhere for an exception to go except a log nobody reads.

It is one module on purpose. Logging, the request hooks, the metric registry, the
health answers and the error hook all describe the *same* request and have to
agree about its id and its route, so `register_observability` wires them together
and `create_app` gains one call rather than five scattered edits.

The decisions encoded here:

* **A log line is a record, not prose.** `LOG_FORMAT=json` emits one object per
  line for a log shipper; the default `text` format carries the same fields as
  `key=value` for a person reading `docker logs`. Neither ever includes the query
  string — that is where a token used to travel (S-15) — so only the path is
  logged.
* **Metrics are labelled by route rule, never by the requested path.** A route
  label is the Flask rule (`/api/customers/<int:customer_id>`), and an unmatched
  URL folds into `route="unmatched"`. Labelling by the path would let one scanner
  walking a thousand ids create a thousand series, and an exposition as large as
  the log is not a metric.
* **Readiness asks the database; liveness does not.** `/health/live` claims only
  that the process is answering. `/health/ready` runs `SELECT 1` and compares the
  migration stamp. The container probes `/health`, which now gives the readiness
  answer, because a worker that cannot reach its database can only answer 500s
  and the image should say so instead of staying "healthy".
* **`/metrics` is not published by publishing the API.** With no token it answers
  a loopback caller only, and a deployment that exposes the API port exposes the
  numbers with it unless `METRICS_TOKEN` is set — see `_metrics_refusal`.
* **Nothing here may break a request.** A formatter that cannot serialise a value,
  a database probe that hangs up, an error report that cannot be delivered: each
  is caught, logged and stepped over. Observability that fails the request it was
  watching is worse than none.
"""

import hmac
import ipaddress
import json
import logging
import os
import threading
import time
import traceback
import urllib.request
from datetime import UTC, datetime

from flask import Response, current_app, g, has_app_context, jsonify, request
from sqlalchemy import text

from ..extensions import db
from .audit import new_request_id

logger = logging.getLogger(__name__)

#: The name every health answer and every error report gives this service.
SERVICE_NAME = 'surf-backend'

#: The route label for a URL no rule matched. Bounded on purpose: every 404 on
#: the internet shares one series instead of creating one per guessed path.
UNMATCHED_ROUTE = 'unmatched'

#: Fields a caller may put on a log record with `extra=` and expect to see in the
#: output, in this order. A whitelist rather than everything on the record: a
#: `LogRecord` carries twenty attributes of its own, and dumping them would bury
#: the one field someone is grepping for under the source file name.
LOG_EXTRA_FIELDS = (
    'request_id',
    'method',
    'path',
    'route',
    'status',
    'duration_ms',
    'response_bytes',
    'actor',
    'credential',
    'api_key_id',
)


def _extra_fields(record):
    """The whitelisted fields this record actually carries."""
    return {
        name: getattr(record, name)
        for name in LOG_EXTRA_FIELDS
        if getattr(record, name, None) is not None
    }


class JsonFormatter(logging.Formatter):
    """One JSON object per line: `time`, `level`, `logger`, `message`, and fields.

    A shipper (Loki, CloudWatch, `jq`) then needs no parser of its own, and a
    multi-line traceback stays one record because it is escaped inside the
    `traceback` string rather than appended as raw lines.
    """

    def format(self, record):
        payload = {
            'time': datetime.fromtimestamp(record.created, UTC)
            .isoformat(timespec='milliseconds')
            .replace('+00:00', 'Z'),
            'level': record.levelname,
            'logger': record.name,
            'message': record.getMessage(),
        }
        payload.update(_extra_fields(record))
        if record.exc_info:
            payload['traceback'] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


class TextFormatter(logging.Formatter):
    """The same fields as `key=value`, for a person reading a terminal."""

    def format(self, record):
        line = (
            f'{self.formatTime(record, "%Y-%m-%dT%H:%M:%S%z")} '
            f'{record.levelname} {record.name} {record.getMessage()}'
        )
        fields = _extra_fields(record)
        if fields:
            pairs = ' '.join(f'{name}={_text_value(value)}' for name, value in fields.items())
            line = f'{line} {pairs}'
        if record.exc_info:
            line = f'{line}\n{self.formatException(record.exc_info)}'
        return line


def _text_value(value):
    """A field as `key=value` wants it: quoted only when it has to be."""
    rendered = str(value)
    if not rendered or any(character in rendered for character in ' "=\n'):
        return json.dumps(rendered)
    return rendered


class _Handler(logging.StreamHandler):
    """The one handler this module installs, so it can be recognised again.

    Recognising it is what makes `configure_logging` idempotent: a second
    `create_app` (every test builds one) rewrites this handler's formatter
    instead of adding another one that would print each line twice.
    """


#: Held while installing, because two apps can be built from two threads.
_install_lock = threading.Lock()

#: Loggers that add a handler of their own the first time they log, and therefore
#: have to be given this one explicitly rather than left to propagate.
_CHILD_LOGGERS = ('werkzeug',)


def configure_logging(app):
    """Install one handler, with the level and format the configuration asks for.

    Werkzeug is the reason this is not a three-line function. It adds a
    `StreamHandler` of its own the first time it logs anything, so clearing its
    handlers and letting it propagate would print every access log twice in two
    formats. It gets this handler and `propagate = False` instead, which is one
    line out, once. `app.logger` keeps propagating to the root logger — the same
    handler object — so the app's own messages take the same path as everything
    else and Flask's default stderr handler is dropped.
    """
    level = _level(app.config.get('LOG_LEVEL', 'INFO'))
    formatter = _formatter(app.config.get('LOG_FORMAT', 'text'))

    with _install_lock:
        root = logging.getLogger()
        handler = _install_handler(root, level, formatter)
        for name in _CHILD_LOGGERS:
            child = logging.getLogger(name)
            child.handlers = [handler]
            child.propagate = False
            child.setLevel(level)
        app.logger.handlers = []
        app.logger.propagate = True
        app.logger.setLevel(level)


def _install_handler(root, level, formatter):
    """Put this module's handler on `root`, or update the one already there."""
    handler = next(
        (existing for existing in root.handlers if isinstance(existing, _Handler)),
        None,
    )
    if handler is None:
        handler = _Handler()
        root.addHandler(handler)
    handler.setFormatter(formatter)
    root.setLevel(level)
    return handler


def _formatter(name):
    return JsonFormatter() if str(name).strip().lower() == 'json' else TextFormatter()


def _level(name):
    """`LOG_LEVEL` as a logging level, falling back to INFO rather than raising.

    A typo in an environment variable must not stop the application: an
    installation that refuses to start because someone wrote `LOG_LEVEL=verbose`
    is a worse outcome than a log at the wrong verbosity.
    """
    level = logging.getLevelNamesMapping().get(str(name).strip().upper())
    return level if isinstance(level, int) else logging.INFO


# --------------------------------------------------------------------------
# Metrics
# --------------------------------------------------------------------------

#: The metric families of the exposition: name, Prometheus type, `# HELP` line.
#: Listed rather than discovered, so the order is stable between scrapes.
METRIC_FAMILIES = (
    ('http_requests_total', 'counter', 'Requests answered, by method, status class and route.'),
    ('http_request_duration_seconds', 'summary',
     'Request duration in seconds, counted and summed.'),
    ('http_errors_total', 'counter', 'Responses that were a 4xx or a 5xx, by status class.'),
    ('app_info', 'gauge', 'The application version; the value is always 1.'),
)


class MetricsRegistry:
    """A few numbers in a dict behind a lock — "metrics" without a dependency.

    Every sample is a float under a `(name, labels)` key, which is all a counter
    and both halves of a summary need. The registry is per process: a mean is
    therefore the mean of the requests *this worker* answered, which is what an
    operator wants when one worker is misbehaving and another is not, and what
    `sum()` across instances resolves when they want the whole service.
    """

    def __init__(self):
        self._lock = threading.Lock()
        self._series = {}

    def observe_request(self, method, status_class, route, duration_seconds):
        """Count one answered request and its duration."""
        duration_labels = (('method', method), ('route', route))
        with self._lock:
            self._add(
                'http_requests_total',
                (('method', method), ('route', route), ('status_class', status_class)),
                1,
            )
            if status_class in ('4xx', '5xx'):
                self._add('http_errors_total', (('status_class', status_class),), 1)
            self._add('http_request_duration_seconds_count', duration_labels, 1)
            self._add('http_request_duration_seconds_sum', duration_labels, duration_seconds)

    def set_info(self, version):
        """Record the version as an `app_info` sample, so a scrape dates itself."""
        with self._lock:
            self._series[('app_info', (('version', str(version)),))] = 1

    def reset(self):
        """Forget every series. For tests that count from zero."""
        with self._lock:
            self._series.clear()

    def render(self):
        """The registry in Prometheus text exposition format, version 0.0.4."""
        with self._lock:
            series = dict(self._series)

        lines = []
        for family, kind, help_text in METRIC_FAMILIES:
            samples = [
                (name, labels, value)
                for (name, labels), value in series.items()
                if name == family or name.startswith(f'{family}_')
            ]
            if not samples:
                continue
            lines.append(f'# HELP {family} {help_text}')
            lines.append(f'# TYPE {family} {kind}')
            for name, labels, value in sorted(samples):
                lines.append(f'{name}{_render_labels(labels)} {_render_number(value)}')
        return '\n'.join(lines) + '\n'

    def _add(self, name, labels, amount):
        key = (name, tuple(sorted(labels)))
        self._series[key] = self._series.get(key, 0) + amount


#: The process-wide registry the hooks write to and `/metrics` reads.
METRICS = MetricsRegistry()


def render_metrics():
    """The process's metrics as Prometheus text exposition format."""
    return METRICS.render()


def _render_labels(labels):
    if not labels:
        return ''
    rendered = ','.join(f'{name}="{_escape_label_value(value)}"' for name, value in labels)
    return f'{{{rendered}}}'


def _escape_label_value(value):
    """Escape a label value the way the exposition format requires."""
    return str(value).replace('\\', '\\\\').replace('"', '\\"').replace('\n', '\\n')


def _render_number(value):
    """An integer for a count, six decimals for a duration: both valid samples."""
    return str(int(value)) if float(value).is_integer() else f'{value:.6f}'


# --------------------------------------------------------------------------
# Health
# --------------------------------------------------------------------------

def probe_database():
    """Ask the database a question only a live connection can answer.

    `SELECT 1` proves the connection is usable; it says nothing about the schema,
    which is what the migration stamp below is for. Separated from
    `health_payload` so a test can make the database fail without a broken
    engine.
    """
    with db.engine.connect() as connection:
        connection.execute(text('SELECT 1'))


def health_payload(app):
    """The readiness answer, and the status code that goes with it.

    Two things are asked, in the order that fails first:

    * **Does the database answer?** A worker that cannot reach its database can
      answer nothing but 500s, so this is the one condition that makes the answer
      a 503.
    * **Is the migration stamp the head the code expects?** Read from
      `alembic_version` — through `transfer.database.alembic_revision`, the same
      reader an export uses — and compared with the single head of `migrations/`,
      the way `scripts/check_schema.py` compares them.

    The schema itself is deliberately *not* inspected here. That is a table by
    table comparison (`utils/schema_drift`): the right thing for
    `scripts/check_schema.py` and for a deployment gate, and too expensive to run
    on a probe every thirty seconds.

    A stamp that is not the head is a **warning that still answers 200**, not a
    503. A live database can legitimately be mid-upgrade — the container runs
    `flask db upgrade` before the API accepts traffic, and a replica started with
    `RUN_MIGRATIONS=false` can be probed before another instance's migration
    lands — and marking every instance unready in that window takes the whole
    service out of the load balancer over a revision the queries may not even
    touch. A database that does not answer has no such excuse.

    The body names the component that is wrong, never the driver's own message:
    `/health` is public, and a database error names tables and columns (S-14).
    The detail goes to the log, where the operator is.
    """
    problems = []
    warnings = []

    try:
        probe_database()
        database = 'ok'
    except Exception:
        database = 'unreachable'
        problems.append('database: no answer (the detail is in the server log)')
        logger.warning('Readiness check: the database did not answer', exc_info=True)

    migration = 'unknown'
    if database == 'ok':
        try:
            stamped, expected = _migration_state()
        except Exception:
            logger.warning('Readiness check: the migration stamp could not be read', exc_info=True)
            stamped, expected = None, None

        if expected is None:
            warnings.append(
                'database: the migration history could not be read, so the stamp '
                'is unverified'
            )
        elif stamped == expected:
            migration = 'current'
        elif stamped is None:
            migration = 'unstamped'
            warnings.append(
                f'database: never migrated, but the code expects {expected}; '
                'run `flask db upgrade`'
            )
        else:
            migration = 'stale'
            warnings.append(
                f'database: stamped at {stamped} but the code expects {expected}; '
                'run `flask db upgrade`'
            )

    ready = not problems
    payload = {
        'status': 'healthy' if ready else 'unhealthy',
        'service': SERVICE_NAME,
        'version': _version(app),
        'database': database,
        'migration': migration,
    }
    if warnings:
        payload['warnings'] = warnings
    if problems:
        payload['problems'] = problems
    return payload, 200 if ready else 503


def _migration_state():
    """`(the revision the database records, the revision the code expects)`."""
    # Imported here rather than at module level so that importing `backend.app`
    # does not pull in every model through the transfer package.
    from ..transfer.database import alembic_revision

    with db.engine.connect() as connection:
        stamped = alembic_revision(connection)
    return stamped, _head_revision()


#: The head revision once it has been read. The history cannot change under a
#: running process, so asking Alembic again on every probe would be work for the
#: same answer.
_head_cache = None


def _head_revision():
    """The single head of `migrations/`.

    The same question `scripts/check_schema.py` answers, asked the same way
    (Alembic's `ScriptDirectory`). The location is resolved from this file rather
    than from the working directory, so a probe answers the same thing whether
    the process was started in the repository or in `/app`. It raises when the
    history cannot be read, and the caller turns that into a warning rather than
    a refusal.

    Cached: the history cannot change under a running process, and a probe that
    re-read the versions directory every thirty seconds would be doing work to
    learn the same revision.
    """
    global _head_cache
    if _head_cache is None:
        from alembic.config import Config as AlembicConfig
        from alembic.script import ScriptDirectory

        config = AlembicConfig()
        config.set_main_option('script_location', _migrations_directory())
        _head_cache = ScriptDirectory.from_config(config).get_current_head()
    return _head_cache


def _migrations_directory():
    """The repository's `migrations/`, resolved from this file and not from the cwd.

    The container runs from `/app`, a test from the repository root, and a probe
    has to answer the same thing in both.
    """
    package = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(os.path.dirname(package), 'migrations')


# --------------------------------------------------------------------------
# Error reporting
# --------------------------------------------------------------------------

def report_error(exc_info, request_id, method, path):
    """Send one exception to the configured error sink, or do nothing.

    `ERROR_REPORT_URL` is empty by default, and empty means no reporting: an
    installation that has not chosen a sink should not be posting its tracebacks
    to a guess. When it is set, the payload is the small, boring thing a sink
    needs to group and route it — service, environment, version, the request that
    produced it, and the exception — and never the request body or the headers,
    which is where credentials are.

    It is synchronous with `ERROR_REPORT_TIMEOUT` and it never raises. The
    alternative, a thread per failure, buys a faster response at the price of
    work that outlives the request and can pile up while the sink is down; a
    request that has already failed can wait five seconds to be reported.
    """
    if not has_app_context():
        return
    url = current_app.config.get('ERROR_REPORT_URL')
    if not url:
        return

    exc_type, exc_value, exc_traceback = exc_info or (None, None, None)
    payload = {
        'service': SERVICE_NAME,
        'environment': current_app.config.get('ENV', 'unknown'),
        'version': _version(current_app),
        'request_id': request_id,
        'method': method,
        'path': path,
        'exception': (
            f'{exc_type.__name__}: {exc_value}' if exc_type is not None else None
        ),
        'traceback': (
            ''.join(traceback.format_exception(exc_type, exc_value, exc_traceback))
            if exc_type is not None
            else None
        ),
    }
    timeout = current_app.config.get('ERROR_REPORT_TIMEOUT', 5)

    try:
        report = urllib.request.Request(
            url,
            data=json.dumps(payload, default=str).encode('utf-8'),
            headers={'Content-Type': 'application/json'},
            method='POST',
        )
        with urllib.request.urlopen(report, timeout=timeout) as response:
            response.read()
    except Exception:
        # A sink that is down must not become a second failure to explain.
        logger.warning('Could not report an error to %s', url, exc_info=True)


# --------------------------------------------------------------------------
# Wiring
# --------------------------------------------------------------------------

def register_observability(app):
    """Wire logging, the request hooks, the health routes and `/metrics`.

    Called from `create_app` before the request gate, so that the first thing a
    request does is get an id and a start time: an error raised by the gate itself
    still produces a line, and the duration covers authentication as well as the
    view.
    """
    configure_logging(app)
    METRICS.set_info(_version(app))
    _register_hooks(app)
    _register_routes(app)


def _register_hooks(app):
    @app.before_request
    def start_request():
        """Make sure the request has an id, and remember when it started.

        The gate in `app.py` mints one of its own for every request it sees, but
        it runs second: a request that fails in an earlier hook, a URL no route
        matches, or an error raised before authentication would otherwise reach
        the access log with no id at all. An id that is already there is kept, so
        registering this layer twice does not rename a request halfway through.
        """
        if not getattr(g, 'request_id', None):
            g.request_id = new_request_id()
        g.request_started = time.monotonic()

    @app.after_request
    def log_request(response):
        """One line and one set of counters per answered request.

        `request.path` and not `request.url`: the query string is where a token
        used to travel, and an access log is not the place to record one (S-15).
        """
        started = getattr(g, 'request_started', None)
        duration = time.monotonic() - started if started is not None else 0.0
        route = request.url_rule.rule if request.url_rule is not None else UNMATCHED_ROUTE
        status_class = f'{response.status_code // 100}xx'

        METRICS.observe_request(
            method=request.method,
            status_class=status_class,
            route=route,
            duration_seconds=duration,
        )
        logger.info(
            'request completed',
            extra={
                'request_id': getattr(g, 'request_id', None),
                'method': request.method,
                'path': request.path,
                'route': route,
                'status': response.status_code,
                'duration_ms': round(duration * 1000, 1),
                'response_bytes': response.content_length or 0,
                'actor': getattr(g, 'audit_actor', None),
                'credential': getattr(g, 'credential_type', None),
                'api_key_id': getattr(g, 'api_key_id', None),
            },
        )
        return response


def _register_routes(app):
    @app.route('/health', methods=['GET'])
    def health_check():
        """What the container probes, in the shape it has always answered.

        The image `HEALTHCHECK`, the entrypoint's readiness gate and nginx all
        probe this URL (`docker/probes.py` builds it), so it keeps its
        `status`/`service` keys and gains the readiness answer underneath them: it
        is now `/health/ready` with a different name, not a constant `healthy`.
        """
        payload, status = health_payload(app)
        return jsonify(payload), status

    @app.route('/health/live', methods=['GET'])
    def health_live():
        """The process is up and answering. Nothing about the database is claimed."""
        return jsonify({
            'status': 'alive',
            'service': SERVICE_NAME,
            'version': _version(app),
        }), 200

    @app.route('/health/ready', methods=['GET'])
    def health_ready():
        """Whether this instance can serve: the database and the migration stamp."""
        payload, status = health_payload(app)
        return jsonify(payload), status

    @app.route('/metrics', methods=['GET'])
    def metrics():
        """The Prometheus text exposition of this worker's counters."""
        refusal = _metrics_refusal(app)
        if refusal is not None:
            return refusal
        return Response(
            render_metrics(),
            content_type='text/plain; version=0.0.4; charset=utf-8',
        )


def _metrics_refusal(app):
    """Why `/metrics` may not answer this caller, or `None` when it may.

    Three states, and the middle one is the interesting decision:

    * `METRICS_ENABLED=false` answers 404 — the endpoint does not exist, which is
      what a deployment that publishes nothing should look like.
    * `METRICS_TOKEN` set means a bearer token is required, compared in constant
      time so the answer does not leak how much of it was right.
    * No token means **loopback only**. Metrics name every route, every status
      class and the version an installation is running; a deployment that
      publishes the API port must not publish that with it. The socket address is
      the only thing trusted here — `X-Forwarded-For` is a header, and a header
      anyone can send is not a network boundary. That cuts both ways: behind a
      reverse proxy every caller looks like loopback, so a deployment that proxies
      `/metrics` has to set `METRICS_TOKEN` for the guard to mean anything.
    """
    if not app.config.get('METRICS_ENABLED', True):
        return jsonify({'msg': 'Resource not found', 'error': 'not_found'}), 404

    token = app.config.get('METRICS_TOKEN')
    if token:
        supplied = request.headers.get('Authorization', '')
        if not hmac.compare_digest(supplied, f'Bearer {token}'):
            return jsonify({
                'msg': 'A metrics token is required.',
                'error': 'unauthorized',
            }), 401
        return None

    if not _is_loopback(request.remote_addr):
        return jsonify({
            'msg': 'Metrics are readable from this address only with METRICS_TOKEN set.',
            'error': 'forbidden',
        }), 403
    return None


def _is_loopback(address):
    try:
        return ipaddress.ip_address(address or '').is_loopback
    except ValueError:
        return False


def _version(app):
    return app.config.get('APP_VERSION') or 'unknown'
