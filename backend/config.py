import logging
import os
import tomllib
from typing import ClassVar

from dotenv import load_dotenv

# Load .env file from the project root
# Using os.path.dirname(os.path.dirname(__file__)) to get to the root from backend/config.py
basedir = os.path.abspath(os.path.dirname(os.path.dirname(__file__)))
load_dotenv(os.path.join(basedir, '.env'))

logger = logging.getLogger(__name__)


def _flag(name, default=''):
    """Read an environment variable as a boolean."""
    return os.environ.get(name, default).strip().lower() in ('1', 'true', 'yes', 'on')


def _app_version():
    """The version in `pyproject.toml` — one place to bump it, and no dependency.

    `tomllib` is stdlib, so reading the file costs nothing. The runtime image
    installs the package from `pyproject.toml` but does not copy the file into
    `/app`, so the fallback is the installed distribution's metadata — the same
    answer `transfer.database.app_version()` gives a data snapshot.
    """
    try:
        with open(os.path.join(basedir, 'pyproject.toml'), 'rb') as handle:
            return tomllib.load(handle)['project']['version']
    except (OSError, KeyError, tomllib.TOMLDecodeError):
        return _installed_version()


def _installed_version():
    from importlib.metadata import PackageNotFoundError, version

    try:
        return version('surfaccounting')
    except PackageNotFoundError:
        return 'unknown'


# The default is `production`, not `development` (S-18). Falling back to
# development on a typo — or on a missing variable — used to enable the
# hard-coded signing keys below, so an operator who forgot one setting got
# forgeable JWTs and nothing but a log warning. The unsafe defaults now have to
# be asked for by name, with `FLASK_ENV=development`.
ENV = os.environ.get('FLASK_ENV', 'production').strip().lower()
DEVELOPMENT = ENV == 'development'

#: Where the SPA's development server runs. Only used to build the CORS
#: allow-list in development; the container serves the SPA and the API from one
#: origin and needs no CORS at all (S-03).
DEV_SERVER_ORIGIN = 'http://localhost:5173'


class Config:
    ENV = ENV
    DEVELOPMENT = DEVELOPMENT

    SECRET_KEY = os.environ.get('SECRET_KEY')
    if not SECRET_KEY:
        if not DEVELOPMENT:
            raise RuntimeError(
                "SECRET_KEY environment variable is required. Set it, or set "
                "FLASK_ENV=development to use the insecure development key."
            )
        logger.warning("SECRET_KEY not set, using default development key. DO NOT USE IN PRODUCTION.")
        SECRET_KEY = 'dev-key-keep-it-secret-a-bit-longer-now-32-bytes'

    # Database configuration
    # Check for Postgres environment variables first
    pg_host = os.environ.get('POSTGRES_HOST')
    pg_port = os.environ.get('POSTGRES_PORT', '5432')
    pg_db = os.environ.get('POSTGRES_DB')
    pg_user = os.environ.get('POSTGRES_USER')
    pg_pass = os.environ.get('POSTGRES_PASSWORD')
    pg_sslmode = os.environ.get('POSTGRES_SSLMODE', 'disable')
    pg_sslrootcert = os.environ.get('POSTGRES_SSLROOTCERT')

    if all([pg_host, pg_db, pg_user, pg_pass]):
        # Construct Postgres URI
        db_uri = f"postgresql://{pg_user}:{pg_pass}@{pg_host}:{pg_port}/{pg_db}"
        params = []
        if pg_sslmode:
            params.append(f"sslmode={pg_sslmode}")
        if pg_sslrootcert:
            params.append(f"sslrootcert={pg_sslrootcert}")

        if params:
            db_uri += "?" + "&".join(params)

        SQLALCHEMY_DATABASE_URI = db_uri
    else:
        SQLALCHEMY_DATABASE_URI = os.environ.get('DATABASE_URL', f"sqlite:///{os.path.join(os.path.dirname(os.path.dirname(__file__)), 'data.sqlite')}")

    SQLALCHEMY_TRACK_MODIFICATIONS = False

    JWT_SECRET_KEY = os.environ.get('JWT_SECRET_KEY')
    if not JWT_SECRET_KEY:
        if not DEVELOPMENT:
            raise RuntimeError(
                "JWT_SECRET_KEY environment variable is required. Set it, or set "
                "FLASK_ENV=development to use the insecure development key."
            )
        logger.warning("JWT_SECRET_KEY not set, using default development key. DO NOT USE IN PRODUCTION.")
        JWT_SECRET_KEY = 'jwt-dev-key-that-is-at-least-32-bytes-long-for-security'

    # A short access token is what makes the denylist and the `token_version`
    # check cheap enough to be the primary session control (S-06): a stolen
    # token stops working when it expires, and a password change or a disabled
    # account invalidates every token immediately rather than in an hour.
    JWT_ACCESS_TOKEN_EXPIRES = int(os.environ.get('JWT_ACCESS_TOKEN_EXPIRES', 3600))
    JWT_REFRESH_TOKEN_EXPIRES = int(os.environ.get('JWT_REFRESH_TOKEN_EXPIRES', 14 * 24 * 3600))

    # Request bodies (including logo uploads, which are capped separately in
    # backend/settings/__init__.py) are limited to 16MB.
    MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16MB max upload size

    # Sign-in throttling (S-04). The account lockout is stored on the user row,
    # so every worker shares it; the per-address counter is per process, and
    # nginx adds a `limit_req` in front of /api/auth/ as the outer layer.
    LOGIN_MAX_ATTEMPTS = int(os.environ.get('LOGIN_MAX_ATTEMPTS', 5))
    LOGIN_LOCKOUT_SECONDS = int(os.environ.get('LOGIN_LOCKOUT_SECONDS', 60))
    LOGIN_MAX_LOCKOUT_SECONDS = int(os.environ.get('LOGIN_MAX_LOCKOUT_SECONDS', 15 * 60))

    # Cross-origin access (S-03). The container serves the SPA and the API from
    # one origin, so production needs no CORS at all; a comma-separated
    # CORS_ORIGINS list is what a split deployment sets, and development defaults
    # to the Vite dev server.
    CORS_ORIGINS: ClassVar[list[str]] = [
        origin.strip()
        for origin in os.environ.get(
            'CORS_ORIGINS',
            DEV_SERVER_ORIGIN if DEVELOPMENT else '',
        ).split(',')
        if origin.strip()
    ]

    # Importing a data snapshot into this deployment. Exporting is always
    # allowed; importing replaces the books, so in production it stays off
    # until someone turns it on (see backend/transfer/__init__.py).
    DATA_TRANSFER_ALLOW_IMPORT = _flag('DATA_TRANSFER_ALLOW_IMPORT')

    # Mailgun (for password reset, etc.)
    MAILGUN_URL = os.environ.get('MAILGUN_URL')
    MAILGUN_KEY = os.environ.get('MAILGUN_KEY')
    MAILGUN_SEND_FROM_ADDRESS = os.environ.get('MAILGUN_SEND_FROM_ADDRESS')
    MAILGUN_TIMEOUT = int(os.environ.get('MAILGUN_TIMEOUT', 10))
    FRONTEND_URL = os.environ.get('FRONTEND_URL', DEV_SERVER_ORIGIN)

    # Observability (M-20). See backend/utils/observability.py for what each of
    # these changes.
    #
    # `text` is the format a person reading `docker logs` wants; `json` is the
    # one a shipper wants. The level defaults to INFO, which is where an access
    # log line per request lives — DEBUG would add SQL and would be a decision
    # someone has to make on purpose.
    LOG_LEVEL = os.environ.get('LOG_LEVEL', 'INFO').strip().upper()
    LOG_FORMAT = os.environ.get('LOG_FORMAT', 'text').strip().lower()

    # `/metrics` answers a loopback caller with no token, so switching it off is
    # how a deployment says "not even that". A token is what makes the numbers
    # readable from outside the container.
    METRICS_ENABLED = _flag('METRICS_ENABLED', 'true')
    METRICS_TOKEN = os.environ.get('METRICS_TOKEN') or None

    # Where an unhandled exception is reported, and how long the report may take.
    # Unset means the traceback goes to the log and nowhere else: an installation
    # that has not chosen a sink should not be posting its exceptions to a guess.
    ERROR_REPORT_URL = os.environ.get('ERROR_REPORT_URL') or None
    ERROR_REPORT_TIMEOUT = float(os.environ.get('ERROR_REPORT_TIMEOUT', 5))

    # Reported by `/health`, `/health/live`, `app_info` and every error report, so
    # an operator can tell which release a container is actually running.
    APP_VERSION = _app_version()
