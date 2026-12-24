# syntax=docker/dockerfile:1

# ---------------------------------------------------------------------------
# Surf Accounting container image
#
# The image serves the whole application: nginx delivers the built Vue SPA,
# proxies /api and /health to gunicorn (the Flask API) and /mcp to the MCP
# server, all inside this one container and all on the loopback interface except
# nginx itself.
#
# Every stage is based on a Docker Hardened Image (dhi.io/...): a minimal,
# continuously patched userland with (near) zero known CVEs that ships without a
# shell or a package manager. Consequences for this file:
#
#   * all building happens in `*-dev` stages, which are never shipped;
#   * the runtime stage contains no RUN instruction - it only copies files into
#     place, so nothing can install itself into the final image;
#   * the container runs as the unprivileged DHI user (uid/gid 65532) and works
#     with a read-only root filesystem (see compose.yaml).
#
# Base images are pinned by digest for reproducible builds. Refresh a digest with
#   docker buildx imagetools inspect dhi.io/python:3.13-debian13
# ---------------------------------------------------------------------------

ARG PYTHON_IMAGE=dhi.io/python:3.13-debian13@sha256:4d31c13cafd4fba538e61bec426c2458313e532555e9f5758c1e084cfd8a6328
ARG PYTHON_DEV_IMAGE=dhi.io/python:3.13-debian13-dev@sha256:733a93eee7efc58099b14e6e8dfdc4db70e6bb9742e1144ce0d0ab437f7cc934
ARG NODE_IMAGE=dhi.io/node:22-alpine-dev@sha256:18304cd6408096da4c3feb8ba07c585337219fb1c205186bf8275cacb267bf7c
ARG NGINX_IMAGE=dhi.io/nginx:1-debian13@sha256:59efd54ca22cdb2a73283fb1ff3567300c124cb7fa47ae0f9abeb36ffd0ceab3

# --- Stage 1: build the Vue single-page application ------------------------
FROM ${NODE_IMAGE} AS frontend-builder

WORKDIR /src

# Install from the lockfile only, so editing application code does not bust the
# dependency layer.
COPY frontend/package.json frontend/package-lock.json ./
RUN npm ci --no-audit --no-fund

COPY frontend/ ./

# The SPA calls the API through nginx on the same origin (relative /api path),
# which keeps CORS and CSP strict.
ENV VITE_API_BASE_URL=/api
RUN npm run build

# --- Stage 2: resolve and install the Python runtime dependencies -----------
FROM ${PYTHON_DEV_IMAGE} AS python-deps

# The -dev variant is the only DHI python image that carries pip and a shell; it
# is used exclusively for building and is not part of the published image.
# hadolint ignore=DL3002
USER 0

ENV UV_LINK_MODE=copy \
    UV_PYTHON_DOWNLOADS=never \
    UV_PROJECT_ENVIRONMENT=/opt/venv

WORKDIR /build

RUN pip install --no-cache-dir "uv==0.9.15"

# Export the exact, hash-pinned dependency set from uv.lock so the image never
# resolves versions (or picks up a compromised upload) at build time.
COPY pyproject.toml uv.lock ./
COPY mcp_server/pyproject.toml ./mcp_server/pyproject.toml
RUN uv export --frozen --no-dev --no-emit-project --format requirements-txt \
        --output-file /tmp/requirements.txt \
 && uv venv --python /usr/bin/python3.13 /opt/venv \
 && uv pip install --python /opt/venv/bin/python --no-cache --require-hashes \
        -r /tmp/requirements.txt \
 && uv pip install --python /opt/venv/bin/python --no-cache "gunicorn==23.0.0" \
 # Directories the unprivileged runtime user must own. COPY below carries the
 # ownership over, which is why the runtime stage needs no chown (and no shell).
 # /app/data exists so a volume mounted there inherits the right ownership.
 # Nothing else is written at runtime: uploaded logos live in the database.
 && mkdir -p /app/data

# --- Stage 3: nginx, taken from the hardened nginx image -------------------
# The application image is based on the DHI python runtime, which has no package
# manager, so nginx is copied from the hardened nginx image instead of being
# installed. Both images share the same Debian 13 base, so the binary and its
# configuration are ABI-compatible with the runtime.
FROM ${NGINX_IMAGE} AS nginx-src

# --- Stage 4: runtime -----------------------------------------------------
FROM ${PYTHON_IMAGE} AS runtime

ARG VERSION=0.2.0
ARG REVISION=unknown

LABEL org.opencontainers.image.title="Surf Accounting" \
      org.opencontainers.image.description="Bookkeeping and invoicing application (Flask API + Vue SPA)" \
      org.opencontainers.image.version="${VERSION}" \
      org.opencontainers.image.revision="${REVISION}" \
      org.opencontainers.image.licenses="MIT" \
      org.opencontainers.image.base.name="dhi.io/python:3.13-debian13"

# nginx binary, its configuration and the one library the python runtime image
# does not ship (libpcre2). /usr/lib is on the default loader search path.
COPY --from=nginx-src /usr/sbin/nginx /usr/sbin/nginx
COPY --from=nginx-src /etc/nginx /etc/nginx
COPY --from=nginx-src /usr/lib/nginx /usr/lib/nginx
COPY --from=nginx-src /usr/lib/*-linux-gnu*/libpcre2-8.so.0* /usr/lib/

# Prebuilt virtualenv and the writable data directory from the build stage.
COPY --from=python-deps --chown=65532:65532 /opt/venv /opt/venv
COPY --from=python-deps --chown=65532:65532 /app/data /app/data

# Application code, owned by the runtime user. These COPY instructions create
# /app with uid 65532, which keeps the default SQLite database writable without
# a chown (the runtime image has no shell to run one).
COPY --chown=65532:65532 backend/ /app/backend/
COPY --chown=65532:65532 mcp_server/ /app/mcp_server/
COPY --chown=65532:65532 migrations/ /app/migrations/
COPY --chown=65532:65532 scripts/ /app/scripts/
COPY --chown=65532:65532 docker/ /app/docker/
COPY --chown=65532:65532 --from=frontend-builder /src/dist /app/frontend/dist

WORKDIR /app

ENV PYTHONUNBUFFERED=1 \
    PYTHONDONTWRITEBYTECODE=1 \
    PYTHONFAULTHANDLER=1 \
    PATH="/opt/venv/bin:/usr/local/sbin:/usr/local/bin:/usr/sbin:/usr/bin:/sbin:/bin" \
    HOME=/tmp \
    TMPDIR=/tmp \
    FLASK_APP="backend.app" \
    FLASK_ENV="production" \
    DATABASE_URL="sqlite:////app/data.sqlite" \
    PORT="80" \
    GUNICORN_BIND="127.0.0.1:5001" \
    RUN_MCP="true" \
    MCP_HOST="127.0.0.1" \
    MCP_PORT="8000"

# Unprivileged user of the Docker Hardened Images (user "nonroot").
USER 65532:65532

# Only nginx is reachable from outside the container. The API (5001) and the MCP
# server (8000) bind to loopback and are reached through nginx, so they are
# deliberately not published.
EXPOSE 80
STOPSIGNAL SIGTERM

# The healthcheck is served through nginx, so this verifies the web tier and the
# API together, plus the MCP server's server card when RUN_MCP is enabled. The
# probe is a Python script because the image ships no curl/wget.
HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD ["/opt/venv/bin/python3", "/app/docker/healthcheck.py"]

# entrypoint.py migrates the database, waits for the MCP server, then supervises
# nginx + gunicorn + the MCP server as PID 1.
ENTRYPOINT ["/opt/venv/bin/python3", "/app/docker/entrypoint.py"]
