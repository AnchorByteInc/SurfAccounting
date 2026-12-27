# Surf Accounting MCP Server

This directory contains the Model Context Protocol (MCP) server for Surf Accounting. The MCP server allows AI agents (like Claude Desktop) to interact with your accounting data securely using a standardized protocol.

## Features

The MCP server exposes two kinds of tool, and a key's scope decides which of them
it may call.

**Read** — what an assistant needs to answer a question about the books:

- **Accounting**: View the Chart of Accounts and search it by name, code, type or subtype.
- **Customers & Vendors**: List, search, and retrieve details for business contacts,
  including the terms, credit ceiling and tax registration number they trade on.
- **Invoices & Bills**: Query financial documents and their status.
- **Payments**: Read the receipt and payment registers — what was paid, by which
  method, through which account, and which document it settled — including the
  deposits and prepayments that settle nothing yet.
- **Statements and reports**: Balance sheet, income statement and profit & loss,
  trial balance, general ledger, cash flow, A/R and A/P aging, customer and vendor
  statements, the tax return, the integrity check and the dashboard. Every figure
  comes from `report_service`, the same function `GET /api/reports/...` answers
  with, so an assistant quotes the statement the application prints.
- **Health**: Monitor the status of the MCP server and its connection to the database.

**Write** — everything that changes the books: creating and updating drafts
(including replacing a draft's lines), approving, sending, voiding, deleting,
recording payments, applying a deposit to the document it settles and marking a
document paid. These need a key created with the **write** scope
(Settings → API Keys → Scopes); a read-only key is refused with a sentence naming
the tool it tried to call. `tools/scopes.py` is the classification, and a tool
that is not listed there is treated as a write, so a tool added later cannot
silently become reachable by a read-only key.

Write tools go through the same service functions as the REST API, so they refuse
exactly what it refuses — a posted document is voided rather than deleted, a void
keeps and reverses its ledger entry, and a status cannot be set through an update.
Every write is attributed: the audit trail records the key's id and the tool name
(`source = "mcp:<tool>"`) against each row the call changed.

## Setup

### Prerequisites

- Python 3.13 or higher
- The main Surf Accounting project must be set up (at least the database `data.sqlite` should exist in the root).

### Installation

The MCP server dependencies are included in the main project's `pyproject.toml` and `mcp_server/pyproject.toml`. If you've already run `uv sync` or `pip install -e .` in the root, you're ready to go.

The server needs no machine-learning model or writable cache: account search is a
plain SQL ranking, so it works offline and in a read-only container.

## Running the Server

### HTTP Transport (Default)

By default, this server runs over streamable HTTP on `127.0.0.1:8000`. The bind
address is deliberately loopback-only; put a reverse proxy in front of it (the
container image does exactly that, see below) rather than exposing the tools
directly to the network.

```bash
python3 -m mcp_server.server
```

| Variable          | Default     | Purpose                                                     |
| ----------------- | ----------- | ----------------------------------------------------------- |
| `MCP_HOST`        | `127.0.0.1` | Bind address. Leave it on loopback.                         |
| `MCP_PORT`        | `8000`      | Bind port.                                                  |
| `MCP_PUBLIC_URL`  | –           | Origin advertised in the server card, e.g. `https://acc.example.com`. |
| `DATABASE_URL`    | `data.sqlite` in the repo root | SQLAlchemy URL of the accounting database. |

Endpoints:

- `POST /mcp` — the streamable HTTP endpoint. Every tool call must present an
  `Authorization: Bearer <key>` header holding a key created in the application
  (Settings → API Keys); the middleware validates it against the `api_keys`
  table and rejects anything missing, expired or belonging to a disabled account,
  and enforces the key's scopes (see [Features](#features)). API keys are bearer
  credentials, so the header is the same one the REST API accepts for JWTs.
- `GET /.well-known/mcp/server-card.json` — the server card MCP clients discover
  first. It is unauthenticated and lists the tool names, so it is also used as
  the container health probe.

### In the Docker image

The container runs the MCP server as a supervised child process next to nginx
and gunicorn, and publishes it on the application origin:

- endpoint: `https://<your-host>/mcp`
- server card: `https://<your-host>/.well-known/mcp/server-card.json`

nginx proxies both, so no extra port is exposed. `RUN_MCP=false` disables the
process and makes both paths answer `404`.

### STDIO Transport

If you wish to use the server with tools that expect STDIO transport (like Claude Desktop), you can modify `mcp_server/server.py` or run a script that uses the `mcp` instance with the default transport.

## Connecting to Claude Desktop

To use this server with Claude Desktop, add the following to your `claude_desktop_config.json`:

```json
{
  "mcpServers": {
    "surf-accounting": {
      "command": "python3",
      "args": ["-m", "mcp_server.server"],
      "env": {
        "DATABASE_URL": "sqlite:////path/to/your/SurfAccounting/data.sqlite"
      }
    }
  }
}
```

_Note: Ensure you provide the absolute path to your `data.sqlite` file._

## Project Structure

- `server.py`: The entry point for the MCP server.
- `instance.py`: Initializes the FastMCP instance.
- `middleware.py`: API-key authentication and scope enforcement for tool calls.
- `tools/`: Contains the implementation of various MCP tools, and `tools/scopes.py`,
  which classifies each of them as read or write.
- `utils/`: Database session handling and account search.
- `schemas.py`: Data models and schemas.
