# Surf Accounting

Surf Accounting is a full-featured, lightweight bookkeeping and invoicing application designed for small businesses and freelancers. It features a robust Flask-based REST API and a modern, responsive Vue.js frontend.

## Features

- **Dashboard**: Get a quick overview of your financial health.
- **Invoicing & Billing**: Create, manage, and track invoices for customers and bills from vendors.
- **Customer & Vendor Management**: Keep track of your business relationships.
- **Chart of Accounts**: Customize your accounting structure.
- **General Journal**: Record and manage manual journal entries.
- **Bank Accounts**: Manage multiple bank accounts and track balances.
- **Payments**: Record payments against invoices and bills.
- **Reports**: Generate essential financial reports (Balance Sheet, Profit & Loss).
- **Taxes**: Manage tax rates and tracking.
- **MCP Server**: Integrated Model Context Protocol server for AI-assisted accounting tasks.

## Tech Stack

### Backend

- **Framework**: [Flask](https://flask.palletsprojects.com/)
- **Database**: [SQLAlchemy](https://www.sqlalchemy.org/) with SQLite (default)
- **Migrations**: [Flask-Migrate](https://flask-migrate.readthedocs.io/)
- **Authentication**: [Flask-JWT-Extended](https://flask-jwt-extended.readthedocs.io/)
- **Serialization**: [Marshmallow](https://marshmallow.readthedocs.io/)

### Frontend

- **Framework**: [Vue.js 3](https://vuejs.org/)
- **Build Tool**: [Vite](https://vitejs.dev/)
- **State Management**: [Pinia](https://pinia.vuejs.org/)
- **Styling**: [Tailwind CSS 4](https://tailwindcss.com/)
- **Components**: [Material Web Components](https://github.com/material-components/material-web)
- **HTTP Client**: [Axios](https://axios-http.com/)
- **Charts**: [Chart.js](https://www.chartjs.org/)

## Getting Started

### Prerequisites

- **Python**: 3.13 or higher
- **Node.js**: v18 or higher
- **Package Manager**: [uv](https://github.com/astral-sh/uv) (recommended for Python) or `pip`

### Backend Setup

1.  **Clone the repository**:

    ```bash
    git clone https://github.com/yourusername/SurfAccounting.git
    cd SurfAccounting
    ```

2.  **Create and activate a virtual environment**:

    ```bash
    python3 -m venv .venv
    source .venv/bin/activate
    ```

    _Alternatively, if you use `uv`:_

    ```bash
    uv venv
    source .venv/bin/activate
    ```

3.  **Install dependencies**:

    ```bash
    pip install -e .
    ```

    _Alternatively, if you use `uv`:_

    ```bash
    uv sync
    ```

4.  **Configure environment variables**:

    ```bash
    cp .env.example .env
    ```

    Edit `.env` to set your secret keys and other settings.

5.  **Initialize the database**:

    ```bash
    python3 scripts/reset_db.py
    ```

6.  **Run the backend server**:
    ```bash
    python3 -m backend.app
    ```
    The API will be available at `http://localhost:5001`.

### Frontend Setup

1.  **Navigate to the frontend directory**:

    ```bash
    cd frontend
    ```

2.  **Install dependencies**:

    ```bash
    npm install
    ```

3.  **Run the development server**:
    ```bash
    npm run dev
    ```
    The frontend will be available at `http://localhost:5173`.

### MCP Server

Surf Accounting includes an MCP (Model Context Protocol) server that allows AI agents to interact with your accounting data securely.

To start the MCP server:

```bash
python3 -m mcp_server.server
```

For more detailed information on setup and usage, see the [mcp_server/README.md](mcp_server/README.md).

> The MCP server is a separate process and is **not** part of the Docker image;
> run it alongside the container (it talks to the same database).

## Running with Docker

The image serves the whole application: nginx on port 80 delivers the built Vue
SPA and proxies `/api`, `/uploads` and `/health` to gunicorn, which runs the
Flask API in the same container.

The image is built on [Docker Hardened Images](https://docs.docker.com/dhi/)
(`dhi.io/*`, pinned by digest) and ships these hardened defaults:

- **No shell, package manager or compiler** in the runtime image — all building
  happens in throwaway `*-dev` build stages.
- **Unprivileged**: everything runs as the DHI `nonroot` user (uid/gid `65532`).
- **Read-only friendly**: the root filesystem can be mounted read-only; only
  `/app/data` (SQLite) and `/app/uploads` need to be writable, and nginx writes
  its pid/temp files to `/tmp`.
- **Fail fast on missing secrets**: `FLASK_ENV=production`, so the container
  refuses to start without `SECRET_KEY` and `JWT_SECRET_KEY` instead of falling
  back to development keys.
- **Reproducible dependencies**: Python packages are installed from `uv.lock`
  with hash verification, `npm ci` builds the SPA from the lockfile.
- **Health**: the bundled `HEALTHCHECK` calls `/health` through nginx, so it
  covers the web tier and the API together.

### Quick start (Docker Compose)

```bash
cp .env.example .env        # set SECRET_KEY and JWT_SECRET_KEY
docker compose up -d --build
```

The application is then available at `http://localhost:8080`. The compose file
runs the container with `read_only: true`, `cap_drop: ALL` and
`no-new-privileges`, and keeps the database and uploads in named volumes.

### Quick start (docker run)

```bash
docker build -t surf-accounting .

docker run -d -p 8080:80 \
  -e SECRET_KEY=your_secret_key \
  -e JWT_SECRET_KEY=your_jwt_secret_key \
  -v surf-data:/app/data \
  -v surf-uploads:/app/uploads \
  -e DATABASE_URL=sqlite:////app/data/data.sqlite \
  --read-only --tmpfs /tmp --cap-drop ALL --security-opt no-new-privileges:true \
  --name surf-accounting \
  surf-accounting
```

> The image default for `DATABASE_URL` is still `sqlite:////app/data.sqlite`, so
> existing `-v $(pwd)/data.sqlite:/app/data.sqlite` mounts keep working. A
> read-only root filesystem needs the database inside a volume, hence the
> override above.

Named volumes inherit the image ownership (uid `65532`). If you bind-mount host
directories instead, make them writable for that user:

```bash
sudo chown -R 65532:65532 ./uploads ./data
```

### Container configuration

| Variable                       | Default                      | Purpose                                                        |
| ------------------------------ | ---------------------------- | -------------------------------------------------------------- |
| `SECRET_KEY`, `JWT_SECRET_KEY` | – (required)                 | Flask/JWT signing keys; the container will not start without them. |
| `PORT`                         | `80`                         | Port nginx listens on. Use e.g. `8080` where binding <1024 is not allowed (Kubernetes). |
| `DATABASE_URL`                 | `sqlite:////app/data.sqlite` | SQLAlchemy URL; `POSTGRES_*` variables are also honoured.      |
| `GUNICORN_WORKERS`             | CPU based, max 4             | Number of API worker processes.                                |
| `RUN_MIGRATIONS`               | `true`                       | Run `flask db upgrade` on start; set to `false` for extra replicas. |
| `SEED_DATABASE`                | `true`                       | Seed the default chart of accounts/admin user when the DB is empty. |

Database migrations and seeding run once at container start, before nginx and
gunicorn accept traffic.

## Administrative Utilities

### Database Regeneration

If the database (`data.sqlite`) is deleted or needs to be reset, use the `scripts/reset_db.py` script:

```bash
python3 scripts/reset_db.py --force
```

## Contributing

We welcome contributions! Please see our [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## Security

To report security vulnerabilities, please see our [SECURITY.md](SECURITY.md).

## License

This project is licensed under the terms of the MIT license.
