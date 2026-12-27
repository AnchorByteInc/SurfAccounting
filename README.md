# Surf Accounting

Surf Accounting is a full-featured, lightweight bookkeeping and invoicing application designed for small businesses and freelancers. It features a robust Flask-based REST API and a modern, responsive Vue.js frontend.

## Features

- **Dashboard**: Get a quick overview of your financial health.
- **Invoicing & Billing**: Create, manage, and track invoices for customers and bills from vendors.
- **Quotes & Purchase Orders**: Offer a price and place an order as documents of their own, then convert the one the customer accepts into an invoice (or the order into the bill it becomes).
- **Recurring Documents**: Put a retainer or a rent bill on a schedule; it generates the drafts and you review them.
- **Dunning**: Chase an overdue invoice by letter level, with a cooling-off period between letters.
- **Credit Notes**: Correct a posted invoice without erasing it — a numbered document that posts the mirror image of what it fixes and stays linked to it.
- **Customer & Vendor Management**: Keep track of your business relationships, including their tax registration number, payment terms and credit limit.
- **Chart of Accounts**: Customize your accounting structure.
- **General Journal**: Record and manage manual journal entries.
- **Opening Balances**: Enter what the business already had when the books were opened, and post it as one balanced entry.
- **Bank Accounts & Reconciliation**: Import a statement, match it against the ledger and agree the balance before closing the month — for a bank account or for the credit card you spend from, whose statement is printed the other way round and translated for you.
- **Payments**: Record payments against invoices and bills, or take a deposit before you know which document it settles and apply it later.
- **Supporting Documents**: File the receipt or contract behind an invoice or a bill, and read it back with the record.
- **PDF & E-mail**: Download any document as a PDF, and e-mail an invoice to the customer with that PDF attached.
- **Reports**: Generate essential financial reports (Balance Sheet, Profit & Loss, Trial Balance, General Ledger, cash flow, A/R and A/P aging, customer and vendor statements, tax return), and close a fiscal year into retained earnings.
- **Taxes**: Manage tax rates and tracking.
- **Audit Trail**: Read every change the application has recorded — who made it, through which credential, and the before and after of each field.
- **MCP Server**: Integrated Model Context Protocol server for AI-assisted accounting tasks.

## Scope

Surf Accounting is built for **one organisation per installation**. There is no
company or tenant identifier anywhere in the schema: a customer, an invoice, a
journal entry and a user all belong to the installation, because there is only
one set of books for them to belong to. Everyone signed in to an installation can
see the whole ledger — that is what one company's bookkeeping means — and the
roles described under [Security](#security) decide who may change it.

Two companies means two installations. Each gets its own database, its own
signing keys, its own origin and its own API keys, so the isolation between them
is the deployment boundary — a container, a volume, a hostname — rather than a
column that every query has to remember to filter on. Nothing is shared: the
chart of accounts, the customers and vendors, the users, the accounting periods,
the audit trail and the settings are per installation, and a data snapshot (see
[Data transfer](#data-transfer-export-and-import)) moves one company's books at a
time.

That is also where the scale of this application deliberately ends. It is sized
for a small business's bookkeeping: SQLite by default, one application and one
database, reports computed in Python from journal lines, and no consolidation
across entities. An organisation that wants a single login spanning several
companies, or consolidated statements across them, needs a different product;
combining exported snapshots outside the application is the supported answer. The
decision, and what would have to change to revisit it, is recorded in
[docs/issues-todo.md](docs/issues-todo.md#m-10).

It is also deliberately a **bookkeeping and invoicing** product. **Inventory,
payroll and fixed assets are not part of it**, and will not be: a business that
needs them keeps stock in a stock system, runs payroll in a payroll product and
depreciates its equipment there, and this application records the journal entries
those systems produce. Saying so is the point — an installation that expects a
payroll run will import a year of it into the wrong product first.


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
- **Components**: In-house components in [`frontend/src/components`](frontend/src/components), built from the shared design tokens and classes in `frontend/src/style.css`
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

    This creates the schema by running the migration history. On a database that
    already exists, apply any migrations added since it was created instead —
    the server does not do this for you outside the container, and a missing
    migration surfaces as an "undefined column" error on the first query that
    touches a new column:

    ```bash
    python3 -m flask db upgrade
    ```

    `python3 -m flask db current` shows what the database is stamped at and
    `python3 -m flask db heads` what the code expects; the two must match.

    Matching stamps are necessary but not sufficient, because the stamp is a row
    in `alembic_version` while the columns live elsewhere: a database can be
    stamped at head and still be missing a column that revision adds. That happens
    when a table was carried over from an older schema — `db.create_all()` only
    creates the tables that are missing and never alters one that exists — and
    `flask db upgrade` will not repair it, because alembic believes the revision
    is already applied. Check the schema itself against the models:

    ```bash
    python3 scripts/check_schema.py
    ```

    It reports the stamp, the revision the code expects, and any table or column
    the models declare that the database does not have, exiting non-zero when
    they disagree. `--database-url` points it at another database, and it is safe
    to run against production.

6.  **Run the backend server**:
    ```bash
    python3 -m backend.app
    ```
    The API will be available at `http://localhost:5001`. It binds to loopback
    with the debugger off; set `FLASK_DEBUG=true` and `FLASK_RUN_HOST=0.0.0.0` if
    you want them, deliberately.

### First run — the administrator account

Nothing is seeded with a password. A database with no users reports that it has
not been set up, and the SPA sends the first visit to a setup screen where you
choose the administrator's username, e-mail address and password (at least 12
characters, and not your username or e-mail address). That account is created as
an administrator; every account after it is created from **Settings → Users** by
an administrator.

To provision the same account without a browser:

```bash
python3 scripts/create_admin.py --username admin --email you@example.com
```

The password is read from a prompt (or `--password-stdin`), never from the
command line, so it stays out of `ps` and the shell history.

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

To start the MCP server on its own (HTTP transport, loopback only):

```bash
python3 -m mcp_server.server
```

It listens on `http://127.0.0.1:8000/mcp` and advertises itself at
`/.well-known/mcp/server-card.json`. Every tool call must carry an
`Authorization: Bearer <key>` header holding a key created in the application;
the server validates it against the `api_keys` table.

Keys are scoped: a key created with **read** alone can query the books, and a
tool that creates, approves, voids or pays needs a key created with **write**.
Every write a key makes is recorded in the audit trail against that key.

`MCP_HOST`, `MCP_PORT` and `MCP_PUBLIC_URL` override the bind address, the port
and the origin advertised in the server card.

For more detailed information on setup and usage, see the [mcp_server/README.md](mcp_server/README.md).

> In the Docker image the MCP server runs as a supervised process inside the
> same container and is published at `/mcp` through nginx — see
> [Running with Docker](#running-with-docker).

## API documentation

The API reference is generated from the application's own route table, so it
cannot omit an endpoint the application has:

- [docs/API.md](docs/API.md) — the reference a person reads: authentication, the
  conventions every endpoint follows, the document lifecycle, and an index of every
  route with the credential it needs;
- [docs/openapi.json](docs/openapi.json) — the same thing as an OpenAPI 3.1
  document, for a client generator or a spec viewer. It is also served live at
  `GET /api/openapi.json`, which needs no credential.

After changing a route, a view's docstring or a permission, regenerate both and
commit the result:

```bash
python3 scripts/api_docs.py
```

`python3 scripts/api_docs.py --check` fails when either file is out of date with
the code, and CI runs it — a route that nobody documented cannot ship silently.

## Running with Docker

The image serves the whole application: nginx on port 80 delivers the built Vue
SPA and proxies `/api` and `/health` to gunicorn (the Flask API) and `/mcp` plus
`/.well-known/mcp/` to the MCP server, all in the same container.

The image is built on [Docker Hardened Images](https://docs.docker.com/dhi/)
(`dhi.io/*`, pinned by digest) and ships these hardened defaults:

- **No shell, package manager or compiler** in the runtime image — all building
  happens in throwaway `*-dev` build stages.
- **Unprivileged**: everything runs as the DHI `nonroot` user (uid/gid `65532`).
- **Read-only friendly**: the root filesystem can be mounted read-only; only
  `/app/data` (SQLite, which also holds the uploaded branding logos) needs to be
  writable, and nginx writes its pid/temp files to `/tmp`.
- **Fail fast on missing secrets**: `FLASK_ENV=production`, so the container
  refuses to start without `SECRET_KEY` and `JWT_SECRET_KEY` instead of falling
  back to development keys.
- **Reproducible dependencies**: Python packages are installed from `uv.lock`
  with hash verification, `npm ci` builds the SPA from the lockfile.
- **Single published port**: only nginx listens on a non-loopback address; the
  API (`127.0.0.1:5001`) and the MCP server (`127.0.0.1:8000`) are reachable
  through it and nowhere else.
- **Health**: the bundled `HEALTHCHECK` calls `/health` through nginx and, when
  the MCP server is enabled, its server card — so it covers the web tier, the API
  and the MCP tools together.

### Quick start (Docker Compose)

```bash
cp .env.example .env        # set SECRET_KEY and JWT_SECRET_KEY
docker compose up -d --build
```

The application is then available at `http://localhost:8080`. The compose file
runs the container with `read_only: true`, `cap_drop: ALL` and
`no-new-privileges`, and keeps the database in a named volume.

### Quick start (docker run)

```bash
docker build -t surf-accounting .

docker run -d -p 8080:80 \
  -e SECRET_KEY=your_secret_key \
  -e JWT_SECRET_KEY=your_jwt_secret_key \
  -v surf-data:/app/data \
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
sudo chown -R 65532:65532 ./data
```

### Container configuration

| Variable                       | Default                      | Purpose                                                        |
| ------------------------------ | ---------------------------- | -------------------------------------------------------------- |
| `SECRET_KEY`, `JWT_SECRET_KEY` | – (required)                 | Flask/JWT signing keys; the container will not start without them. |
| `PORT`                         | `80`                         | Port nginx listens on. Use e.g. `8080` where binding <1024 is not allowed (Kubernetes). |
| `DATABASE_URL`                 | `sqlite:////app/data.sqlite` | SQLAlchemy URL; `POSTGRES_*` variables are also honoured.      |
| `GUNICORN_WORKERS`             | CPU based, max 4             | Number of API worker processes.                                |
| `RUN_MIGRATIONS`               | `true`                       | Run `flask db upgrade` on start; set to `false` for extra replicas. |
| `SEED_DATABASE`                | `true`                       | Seed the default chart of accounts when the DB is empty. No account is ever seeded: the first visit creates the administrator. |
| `RUN_MCP`                      | `true`                       | Run the MCP server; `false` makes `/mcp` answer `404`.         |
| `MCP_HOST`, `MCP_PORT`         | `127.0.0.1`, `8000`          | Loopback address of the MCP server. Never bind it to `0.0.0.0`; nginx is the public entry point. |
| `MCP_PUBLIC_URL`               | derived from the request     | Canonical origin advertised in the MCP server card, e.g. `https://accounting.example.com`. Set it when a TLS terminator sits in front of the container. |
| `DATA_TRANSFER_ALLOW_IMPORT`   | `false`                      | Accept a data snapshot through Settings → Data Transfer in this deployment. Exporting is always allowed. Leave it off in production: importing replaces the books. |
| `CORS_ORIGINS`                 | – (none)                     | Comma-separated origins allowed to call the API cross-origin. Leave it empty: the container serves the SPA and the API from one origin. |
| `LOGIN_MAX_ATTEMPTS`, `LOGIN_LOCKOUT_SECONDS`, `LOGIN_MAX_LOCKOUT_SECONDS` | `5`, `60`, `900` | Sign-in throttling: consecutive failures before an account is locked, the first lockout, and the ceiling the doubling stops at. |
| `JWT_ACCESS_TOKEN_EXPIRES`, `JWT_REFRESH_TOKEN_EXPIRES` | `3600`, `1209600` | Session lifetimes in seconds. A password change or reset ends every session regardless. |

Database migrations and seeding run once at container start, before the MCP
server is started and before nginx and gunicorn accept traffic. Seeding creates
the chart of accounts; the administrator account is created on the first visit
(see [First run](#first-run--the-administrator-account)).

### Connecting an MCP client

The container publishes the MCP server on the same origin as the application:

- endpoint: `https://<your-host>/mcp` (streamable HTTP)
- server card: `https://<your-host>/.well-known/mcp/server-card.json`
- header: `Authorization: Bearer <key created in the app under Settings → API Keys>`

Because it shares the application origin, it inherits the same TLS certificate
and reverse-proxy rules — no second port needs to be exposed. Clients that
discover servers from the server card follow `MCP_PUBLIC_URL`; without it the
card falls back to the scheme and host of the incoming request.

## Administrative Utilities

### Data transfer (export and import)

A snapshot is one JSON file holding every row of every application table, and it
is how a copy of production gets into a development environment:

```bash
# on the production machine — export the database this environment points at
python3 scripts/transfer.py export -o prod-2026-03-19.json

# on the development machine — check it first, then apply it
python3 scripts/transfer.py inspect prod-2026-03-19.json
python3 scripts/transfer.py import prod-2026-03-19.json --dry-run
python3 scripts/transfer.py import prod-2026-03-19.json
```

Both commands act on the database the configuration selects, and both accept
`--database-url` so one machine can drive two databases without editing `.env`:

```bash
python3 scripts/transfer.py export --database-url sqlite:///data.sqlite -o prod.json
python3 scripts/transfer.py import prod.json --database-url sqlite:///dev.sqlite --yes
```

The same thing is available in the application under **Settings → Data Transfer**,
where the snapshot is downloaded and uploaded through the API. Importing there is
refused in a deployment configured as production unless
`DATA_TRANSFER_ALLOW_IMPORT=true`; exporting is always allowed. Uploads go through
the API's 16MB request limit, so move a larger database with the script.

What the import guarantees:

- **It is a copy, not a recalculation.** Rows are written as they were read, so
  totals, balances, invoice numbers and ledger entries come back exactly as the
  source had them. A snapshot is history — it is not re-posted, so an invoice in
  a period that is closed today still restores.
- **It is all or nothing.** The whole import runs in one transaction; a file the
  database refuses leaves the target untouched.
- **It verifies itself.** A checksum covers the rows, the columns are checked
  against the target schema before anything is written, and afterwards the row
  counts, the foreign keys and the trial balance are checked again.
- **It is reversible.** Unless `--no-backup` is passed, the target is exported to
  a `pre-import-backup-*.json` file first — that file restores the database as it
  was.
- **It asks before it destroys.** The CLI wants the mode typed back (`replace`),
  and the screen wants an explicit confirmation.

Two modes: `--mode replace` (the default) empties each table the snapshot covers
and writes the snapshot's rows, so the target ends up equal to the source;
`--mode merge` updates the rows whose primary key already exists, inserts the
rest, and leaves rows the snapshot does not mention alone. A snapshot can be
partial (`--exclude api_keys`), and the tables it does not cover are left
untouched rather than emptied.

### Scheduled work

There is no background scheduler in the application, so the work a calendar drives
is advanced by whoever asks for it: the buttons in the SPA (**Recurring → Generate
what is due**, **Dunning → Send all due reminders**), or one cron entry that does
all of it:

```bash
# in the deployment's crontab, shortly after midnight
5 0 * * * cd /app && python3 scripts/run_scheduled.py
```

One run does everything that is due, in the order the jobs depend on each other:
it marks every posted invoice and bill past its due date as `overdue` (a
relabelling — the ledger entry was written when the document was approved, and no
amount changes), raises the recurring documents, and sends the dunning letters for
the invoices that are late and outside the cooling-off period since the last
reminder. `scripts/run_recurring.py` remains the narrower run — the recurring
documents on their own — for a deployment that wants to drive one job and not the
others.

`--dry-run` prints what the run would do and writes nothing at all: no status
change, no draft, no letter. What the recurring half generates are **drafts**: a
draft posts nothing, so a run that fires on the wrong day costs an edit rather than
an unwound ledger entry, and the person who reviews the invoices posts them through
the ordinary lifecycle. A run catches up on periods it missed, and every part of it
is repeatable, so running it twice in a day does nothing the second time.

Why no scheduler inside the app: the container runs several gunicorn workers, so a
timer in the application would run each job once per worker — several letters for
one invoice, several drafts for one retainer. Cron runs it once.

### Database Regeneration

If the database (`data.sqlite`) is deleted or needs to be reset, use the `scripts/reset_db.py` script:

```bash
python3 scripts/reset_db.py --force
```

## Contributing

We welcome contributions! Please see our [CONTRIBUTING.md](CONTRIBUTING.md) for guidelines.

## Security

To report security vulnerabilities, please see our [SECURITY.md](SECURITY.md).

The application ships with these controls on by default:

- **No default credentials.** The first visit creates the administrator with a
  password the person choosing it has to meet (12+ characters, not their username
  or e-mail address, not a common password). The policy applies to every password
  the application sets.
- **Two roles, and what each member may change.** A member does the bookkeeping;
  an administrator additionally manages users, API keys, settings, accounting
  periods and the data snapshot. Those are refused for an API key even when an
  administrator minted it. Within the bookkeeping, a member may be restricted to
  the modules they work in and to an amount they may commit alone, so a junior
  can raise invoices up to the figure the business is willing to let them commit
  and no further.
- **Scoped API keys.** A key is read-only unless it was created with the `write`
  scope, it always has an expiry, and only an administrator signed in with their
  own session can create or revoke one.
- **Sessions that end.** Access tokens are short lived, refresh tokens are rotated
  on use, signing out revokes the token, and a password change or reset ends every
  session at once. A disabled account is refused on the next request, not at the
  next sign-in.
- **A second factor when you want one.** Any account can enrol an authenticator
  app. Once it is on, a correct password returns a pending token that can do
  exactly one thing — be exchanged with a code for a session — and one-time
  recovery codes (stored only as hashes) get you back in if the device is lost.
- **Throttled sign-in.** Repeated failures lock the account for a doubling delay,
  and nginx rate-limits the sign-in routes per address.
- **An audit trail.** Every change is recorded in `audit_log` with the actor, the
  credential, the API key and the field-level before/after, and can be read back
  under **Settings → Audit Trail**. The table is append-only and a data snapshot
  never replaces it.
- **Hardened defaults.** Signing keys are required outside `FLASK_ENV=development`,
  CORS is an allow-list, security headers are set by the application as well as by
  nginx, credentials never travel in a URL, and the access logs record the path
  without its query string.

The review that produced these, with the reasoning behind each one, is in
[docs/issues-todo.md](docs/issues-todo.md).

## License

This project is licensed under the terms of the MIT license.
