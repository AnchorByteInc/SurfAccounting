# Surf Accounting API Reference

The Surf Accounting API is a RESTful API built with Flask. Requests and responses
are JSON unless an endpoint answers with a file — a PDF, a CSV export or a data
snapshot.

Two artefacts describe it, and both are **generated from the application's own
route table** rather than written beside it, so neither can omit an endpoint the
application has:

- [`docs/openapi.json`](openapi.json) — the machine-readable OpenAPI 3.1 document;
- the [endpoint index](#endpoint-index) at the bottom of this file.

The same document is served live at `GET /api/openapi.json`, which is public
because it describes the API's shape and carries no record, no setting and no
credential. Regenerate both files after changing a route, a docstring or a
permission:

```bash
python3 scripts/api_docs.py           # rewrite openapi.json and the index below
python3 scripts/api_docs.py --check   # what CI runs: fail if either is stale
```

## Base URL

The default development base URL is: `http://localhost:5001/api`

## Authentication

Most endpoints require a bearer credential in the `Authorization` header:

```
Authorization: Bearer <your_token>
```

### Sessions

`POST /api/auth/login` returns an **access token** (short lived) and a **refresh
token**. Send the access token as the bearer token; when it expires, exchange the
refresh token for a new pair with `POST /api/auth/refresh` — the refresh token you
present is spent, so always store the new one. Signing out revokes the access
token, and a password change or reset invalidates every token issued before it
(`401 session_ended`). A disabled account is refused on its next request, not at
its next sign-in.

### The second factor

An account may enrol an authenticator app (`POST /api/auth/mfa/enroll`, then
`confirm` with a code). Once it is on, a correct password returns
`{ mfa_required: true, mfa_token }` and **no session**: the pending token can do
exactly one thing — be exchanged with a code at `POST /api/auth/mfa/verify`.
Recovery codes replace each other and are stored only as hashes.

### API keys

API keys created under Settings → API Keys are bearer credentials too, so they can
be used on the same header:

```
Authorization: Bearer sk_...
```

The API tells the two apart by the `sk_` prefix. The legacy `X-API-Key: sk_...`
header is still accepted for existing integrations; new clients should use the
`Authorization` header.

A key carries **scopes**: `read` (the default) and `write`. A request that is not a
`GET`, `HEAD` or `OPTIONS` is refused with `403 scope_required` unless the key was
created with `write`. A key always has an expiry. Only an administrator signed in
with their own session can list, create or revoke keys — an API key cannot, even an
administrator's. Every write a key makes is recorded in the audit trail against
that key.

### Roles and write modules

Two roles. A **member** does the bookkeeping. An **administrator** additionally
manages users, API keys, settings, accounting periods and the data snapshot; those
endpoints answer `403 admin_required` for a member, and `403` for any API key.
`GET /api/auth/me` reports the role.

Within the bookkeeping, a member may be restricted to the **modules** they work in
and to an **amount they may commit alone**. A write to a module a member does not
hold answers `403 module_required`; a document, payment or journal entry above
their approval limit is refused with the figure it would have committed. **Reads
are never restricted**: everyone signed in to an installation sees the whole
ledger, because the installation is the company.

Each operation in the [endpoint index](#endpoint-index) names who may call it, and
the OpenAPI document carries the same facts as `security` plus the `x-admin-only`
and `x-module` extensions.

### First run

Nothing is seeded with a password. An installation with no users reports
`{"required": true}` at `GET /api/setup/status` and is claimed once through
`POST /api/setup`, which creates the first administrator with a password the person
choosing it has to meet. `409` afterwards.

## Conventions

### Lists, pagination and export

A list answers a page and the size of the whole match:

```json
{ "items": [ … ], "total": 42, "pages": 5, "current_page": 1, "per_page": 10 }
```

`?page` is 1-based. `?per_page` is bounded: a missing, unparsable or non-positive
value is the default page, and anything above the ceiling is the ceiling — asking
for a million rows is not a way to read the table. A few older collections answer a
bare array; the index does not distinguish them, the response does.

`?format=csv` on the same URL answers with a file instead of a page, built from the
same filter, so an export and the list on screen can never disagree about what
matched. The export is bounded by a row cap and refuses with `400` above it.

### Money, dates and rounding

Every amount is a decimal **string** in the currency the document is denominated
in — the ledger's, or the customer's where the document says so. Amounts are
rounded once, to that currency's own minor unit: a JPY ledger keeps whole amounts
and a BHD ledger keeps three decimals. Dates are `YYYY-MM-DD`. A rate is a decimal
fraction (`"0.08875"`), not a percentage.

**Statement accounts** (`/api/bank_accounts`, `/api/reconciliations`) report their
amounts the way the institution prints them: what a bank holds, or what a credit
card *owes*. A card's figures are the mirror image of the ledger's, which carries
that liability as a negative, so the API negates in both directions — a closing
balance is posted and read back as the positive number the statement shows.
`kind` on the account (`bank` or `credit_card`) says which it is.

### What every write goes through

- **Nothing posts outside an open accounting period.** A posting dated inside a
  closed period is refused; a correction to something already reported is a
  *reversal*, never a rewrite.
- **A posted document is never edited.** Its status is the ledger's view of it, so
  it is not writable through an update: each transition has its own endpoint and
  each one validates the change.
- **A correction is a reversal.** Voiding keeps the document, its number and the
  entry it posted, and posts a mirror image on the day of the void.
- **A payment cannot settle more than a document owes**, cannot be applied to
  another party's document, and cannot both be applied and be settled by a credit
  note.
- **Every change is recorded** in the audit trail with the actor, the credential,
  the API key and the field-level before and after. `GET /api/audit-log` reads it
  back; the table is append-only and a data snapshot never replaces it.

### The document lifecycle

An invoice or a bill is `draft` until it is posted. `approved`, `sent`, `paid` and
`overdue` are the posted statuses — the document owns a ledger entry — and
`cancelled` means it has been voided. Only a **draft** may be edited or deleted.
`overdue` is assigned by the application, not by a caller: the status sweep in
`scripts/run_scheduled.py` marks every posted document past its due date that still
owes something, and `POST /api/dunning/run` sweeps before it sends.

A **credit note** is a document of its own, numbered from the same counter as an
invoice, posted as the mirror image of what it corrects and applied to an invoice
later. A **quote** or a **purchase order** is converted into the invoice or bill it
becomes rather than retyped. A **recurring template** generates drafts and never
posts. A **reconciliation** imports a statement, matches it against the ledger and
is completed only when the difference is zero and every imported row is explained.

### Scheduled work

There is no scheduler inside the application: the container runs several gunicorn
workers, so a timer would run each job once per worker. One cron entry does
everything that is due — the overdue sweep, the recurring drafts and the dunning
letters:

```bash
5 0 * * * cd /app && python3 scripts/run_scheduled.py
```

`--dry-run` reports what the run would do and writes nothing. The same jobs are
available one at a time: `POST /api/recurring/run` and `POST /api/dunning/run`
(both accept `?dry_run=1`).

## Error Handling

Errors answer a JSON envelope, never an HTML page:

```json
{ "msg": "…", "message": "…", "error": "validation_error", "request_id": "…" }
```

- `400 Bad Request` — the payload or query string was refused
  (`error: "validation_error"`).
- `401 Unauthorized` — no credential, an expired one, or a session that ended
  (`token_expired`, `token_revoked`, `session_ended`, `mfa_required`).
- `403 Forbidden` — the credential is valid but may not do this
  (`admin_required`, `module_required`, `scope_required`).
- `404 Not Found` — no such record on this installation.
- `409 Conflict` — the change conflicts with the data: a duplicate, a record other
  rows still use, a closed period, or a snapshot that cannot be applied.
- `413 Payload Too Large` — the upload exceeds the request limit. Move a database
  snapshot of that size with `scripts/transfer.py`.
- `500 Internal Server Error` — an unexpected failure. The response carries a
  `request_id`; the trace is in the log under the same id, and never in the
  response.

## Health and metrics

`GET /health` is the readiness answer and touches the database; `GET
/health/ready` is the same check with detail, `GET /health/live` claims only that
the process is answering, and `GET /metrics` is the Prometheus exposition (a bearer
token or a loopback caller). All four are public, so a probe needs no credential.

<a id="endpoint-index"></a>
## Endpoint index

<!-- endpoints:begin -->

Every route this application answers, generated from its own route table: 228 operations on 33 blueprints. Do not edit this section by hand — run `python3 scripts/api_docs.py`, which is also what CI checks (M-19).

### `accounting_periods`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/accounting_periods` | Every period, newest first, as a bare array. | signed in |
| `POST` | `/api/accounting_periods` | Create accounting period | administrator session |
| `DELETE` | `/api/accounting_periods/{id}` | Delete a period that has never been closed (F-24). | administrator session |
| `POST` | `/api/accounting_periods/{id}/close` | Lock a period, recording who closed it and when (F-24). | administrator session |
| `POST` | `/api/accounting_periods/{id}/reopen` | Unlock a period that was closed by mistake, recording who did it (F-24). | administrator session |

### `accounts`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/accounts` | List accounts | signed in |
| `POST` | `/api/accounts` | Create account | member with the `accounts` module, or a key with `write` |
| `POST` | `/api/accounts/bulk-import` | Import a chart of accounts from a CSV (F-17). | member with the `accounts` module, or a key with `write` |
| `GET` | `/api/accounts/status` | Whether the accounts routes are answering | signed in |
| `GET` | `/api/accounts/{id}` | Get one account | signed in |
| `PUT` | `/api/accounts/{id}` | Update account | member with the `accounts` module, or a key with `write` |
| `DELETE` | `/api/accounts/{id}` | Delete account | member with the `accounts` module, or a key with `write` |

### `api_keys`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/api-keys` | Every key on the installation, newest first, as a bare array. | administrator session |
| `POST` | `/api/api-keys` | Create api key | administrator session |
| `DELETE` | `/api/api-keys/{id}` | Delete api key | administrator session |

### `attachments`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/attachments/status` | Whether the attachments routes are answering | signed in |
| `GET` | `/api/attachments/{id}` | Serve the stored bytes under the name the file was uploaded as. | signed in |
| `DELETE` | `/api/attachments/{id}` | Remove a supporting document. | signed in, or a key with `write` |
| `GET` | `/api/bills/{id}/attachments` | The files filed against a bill, without their bytes. | signed in |
| `POST` | `/api/bills/{id}/attachments` | File a supporting document against a bill. | signed in, or a key with `write` |
| `GET` | `/api/invoices/{id}/attachments` | The files filed against an invoice, without their bytes. | signed in |
| `POST` | `/api/invoices/{id}/attachments` | File a supporting document against an invoice. | signed in, or a key with `write` |

### `audit`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/audit-log` | One page of the trail, newest first. | administrator session |
| `GET` | `/api/audit-log/facets` | The filter values the trail actually contains, sorted and capped. | administrator session |
| `GET` | `/api/audit-log/{id}` | One entry. The trail is append-only, so an id that resolved once always does. | administrator session |

### `auth`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `POST` | `/api/auth/change-password` | Let a signed-in person change their own password (M-17's first half). | signed in, or a key with `write` |
| `POST` | `/api/auth/forgot-password` | Forgot password auth | public |
| `POST` | `/api/auth/login` | Login auth | public |
| `POST` | `/api/auth/logout` | End the session the request was made with. | signed in, or a key with `write` |
| `GET` | `/api/auth/me` | The signed-in identity, so the SPA knows the role it is showing. | signed in |
| `POST` | `/api/auth/mfa/confirm` | Turn the factor on once a code proves the secret reached the device. | signed in, or a key with `write` |
| `POST` | `/api/auth/mfa/disable` | Turn the factor off, with the password as proof that the owner asked. | signed in, or a key with `write` |
| `POST` | `/api/auth/mfa/enroll` | Issue a secret for a new authenticator device (M-17). | signed in, or a key with `write` |
| `POST` | `/api/auth/mfa/recovery-codes` | Replace the recovery codes, invalidating the ones handed out before. | signed in, or a key with `write` |
| `POST` | `/api/auth/mfa/verify` | The second half of signing in: a pending token and a code for a session. | public |
| `POST` | `/api/auth/refresh` | Exchange a refresh token for a new pair, spending the one presented. | refresh token |
| `POST` | `/api/auth/reset-password` | Reset password auth | public |
| `GET` | `/api/auth/status` | Whether the auths routes are answering | signed in |

### `bank_accounts`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/bank_accounts` | List bank accounts | signed in |
| `POST` | `/api/bank_accounts` | Create bank account | member with the `banking` module, or a key with `write` |
| `GET` | `/api/bank_accounts/status` | Whether the bank accounts routes are answering | signed in |
| `GET` | `/api/bank_accounts/{id}` | Get one bank account | signed in |
| `PUT` | `/api/bank_accounts/{id}` | Update bank account | member with the `banking` module, or a key with `write` |
| `DELETE` | `/api/bank_accounts/{id}` | Delete bank account | member with the `banking` module, or a key with `write` |

### `bills`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/bill_lines` | List bill lines | signed in |
| `POST` | `/api/bill_lines` | Create bill line | member with the `bills` module, or a key with `write` |
| `GET` | `/api/bill_lines/{id}` | Get one bill line | signed in |
| `PUT` | `/api/bill_lines/{id}` | Update bill line | member with the `bills` module, or a key with `write` |
| `DELETE` | `/api/bill_lines/{id}` | Delete bill line | member with the `bills` module, or a key with `write` |
| `GET` | `/api/bills` | List bills | signed in |
| `POST` | `/api/bills` | Create bill | member with the `bills` module, or a key with `write` |
| `GET` | `/api/bills/status` | Whether the bills routes are answering | signed in |
| `GET` | `/api/bills/{id}` | Get one bill | signed in |
| `PUT` | `/api/bills/{id}` | Update bill | member with the `bills` module, or a key with `write` |
| `DELETE` | `/api/bills/{id}` | Delete a draft bill. A posted one has to be voided instead (F-04). | member with the `bills` module, or a key with `write` |
| `GET` | `/api/bills/{id}/pdf` | The bill as a PDF, the printed form of what the vendor billed (M-07). | signed in |
| `POST` | `/api/bills/{id}/post` | Post bill | member with the `bills` module, or a key with `write` |
| `POST` | `/api/bills/{id}/void` | Void a bill, keeping it and reversing its ledger entry (F-04, F-05). | member with the `bills` module, or a key with `write` |

### `credit_notes`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/credit_note_lines` | List credit note lines | signed in |
| `POST` | `/api/credit_note_lines` | Create credit note line | member with the `credit_notes` module, or a key with `write` |
| `GET` | `/api/credit_note_lines/{id}` | Get one credit note line | signed in |
| `PUT` | `/api/credit_note_lines/{id}` | Update credit note line | member with the `credit_notes` module, or a key with `write` |
| `DELETE` | `/api/credit_note_lines/{id}` | Delete credit note line | member with the `credit_notes` module, or a key with `write` |
| `GET` | `/api/credit_notes` | List credit notes | signed in |
| `POST` | `/api/credit_notes` | Create credit note | member with the `credit_notes` module, or a key with `write` |
| `GET` | `/api/credit_notes/status` | Whether the credit notes routes are answering | signed in |
| `GET` | `/api/credit_notes/{id}` | Get one credit note | signed in |
| `PUT` | `/api/credit_notes/{id}` | Update credit note | member with the `credit_notes` module, or a key with `write` |
| `DELETE` | `/api/credit_notes/{id}` | Delete a draft credit note. A posted one has to be voided instead. | member with the `credit_notes` module, or a key with `write` |
| `POST` | `/api/credit_notes/{id}/apply` | Apply an open credit note to an invoice of the same customer. | member with the `credit_notes` module, or a key with `write` |
| `GET` | `/api/credit_notes/{id}/pdf` | The credit note as a PDF, the printed form of what was credited (M-07). | signed in |
| `POST` | `/api/credit_notes/{id}/post` | Post a draft credit note: debit the revenue and the tax, credit A/R. | member with the `credit_notes` module, or a key with `write` |
| `POST` | `/api/credit_notes/{id}/void` | Void a credit note, keeping it and reversing its ledger entry. | member with the `credit_notes` module, or a key with `write` |

### `customers`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/customers` | List customers | signed in |
| `POST` | `/api/customers` | Create customer | member with the `customers` module, or a key with `write` |
| `POST` | `/api/customers/bulk-import` | Import customers from a CSV, one row at a time (Q-02). | member with the `customers` module, or a key with `write` |
| `GET` | `/api/customers/status` | Whether the customers routes are answering | signed in |
| `GET` | `/api/customers/{id}` | Get one customer | signed in |
| `PUT` | `/api/customers/{id}` | Update customer | member with the `customers` module, or a key with `write` |
| `DELETE` | `/api/customers/{id}` | Delete customer | member with the `customers` module, or a key with `write` |

### `dashboard`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/dashboard` | This month's figures and the last six months' revenue and expenses. | signed in |
| `GET` | `/api/dashboard/status` | Whether the dashboards routes are answering | signed in |

### `dunning`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/dunning` | Every overdue invoice, most overdue first, with its reminders. | signed in |
| `POST` | `/api/dunning/run` | Mark what is overdue, then remind every invoice that can be reminded. | member with the `dunning` module, or a key with `write` |
| `GET` | `/api/dunning/{invoice_id}` | One invoice's reminders and state, overdue or not. | signed in |
| `POST` | `/api/dunning/{invoice_id}/remind` | Send the next reminder for one invoice, with the invoice attached. | member with the `dunning` module, or a key with `write` |

### `fx`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/fx/open-balances` | The foreign balances still open, per currency, before anything is posted. | signed in |
| `POST` | `/api/fx/revaluation` | Restate open foreign balances at the closing rate and post the difference. | member with the `journals` module, or a key with `write` |

### `health_check`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/health` | What the container probes, in the shape it has always answered. | public |

### `health_live`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/health/live` | The process is up and answering. Nothing about the database is claimed. | public |

### `health_ready`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/health/ready` | Whether this instance can serve: the database and the migration stamp. | public |

### `invoices`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/invoice_lines` | List invoice lines | signed in |
| `POST` | `/api/invoice_lines` | Create invoice line | member with the `invoices` module, or a key with `write` |
| `GET` | `/api/invoice_lines/{id}` | Get one invoice line | signed in |
| `PUT` | `/api/invoice_lines/{id}` | Update invoice line | member with the `invoices` module, or a key with `write` |
| `DELETE` | `/api/invoice_lines/{id}` | Delete invoice line | member with the `invoices` module, or a key with `write` |
| `GET` | `/api/invoices` | List invoices | signed in |
| `POST` | `/api/invoices` | Create invoice | member with the `invoices` module, or a key with `write` |
| `GET` | `/api/invoices/status` | Whether the invoices routes are answering | signed in |
| `GET` | `/api/invoices/{id}` | Get one invoice | signed in |
| `PUT` | `/api/invoices/{id}` | Update invoice | member with the `invoices` module, or a key with `write` |
| `DELETE` | `/api/invoices/{id}` | Delete a draft invoice. A posted one has to be voided instead (F-04). | member with the `invoices` module, or a key with `write` |
| `POST` | `/api/invoices/{id}/email` | E-mail the invoice to the customer with its PDF attached (M-07). | member with the `invoices` module, or a key with `write` |
| `POST` | `/api/invoices/{id}/mark-paid` | Complete a posted invoice that has nothing left to collect. | member with the `invoices` module, or a key with `write` |
| `GET` | `/api/invoices/{id}/pdf` | The invoice as a PDF, which is the copy the customer is sent (M-07). | signed in |
| `POST` | `/api/invoices/{id}/post` | Post invoice | member with the `invoices` module, or a key with `write` |
| `POST` | `/api/invoices/{id}/send` | Mark an approved invoice as sent to the customer. | member with the `invoices` module, or a key with `write` |
| `POST` | `/api/invoices/{id}/void` | Void a posted invoice, keeping it and reversing its ledger entry (F-04). | member with the `invoices` module, or a key with `write` |

### `items`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/items` | List items | signed in |
| `POST` | `/api/items` | Create item | member with the `items` module, or a key with `write` |
| `POST` | `/api/items/bulk-import` | Import products & services from a CSV, one row at a time (Q-02). | member with the `items` module, or a key with `write` |
| `GET` | `/api/items/{id}` | Get one item | signed in |
| `PUT` | `/api/items/{id}` | Update item | member with the `items` module, or a key with `write` |
| `DELETE` | `/api/items/{id}` | Delete item | member with the `items` module, or a key with `write` |

### `journals`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/journal_entries` | List journal entries | signed in |
| `POST` | `/api/journal_entries` | Create journal entrie | member with the `journals` module, or a key with `write` |
| `POST` | `/api/journal_entries/bulk-import` | Import a CSV of journal entries, one savepoint per entry (F-21). | member with the `journals` module, or a key with `write` |
| `GET` | `/api/journal_entries/status` | Whether the journal entries routes are answering | signed in |
| `GET` | `/api/journal_entries/{id}` | Get one journal entrie | signed in |
| `PUT` | `/api/journal_entries/{id}` | Update journal entrie | member with the `journals` module, or a key with `write` |
| `DELETE` | `/api/journal_entries/{id}` | Delete journal entrie | member with the `journals` module, or a key with `write` |
| `POST` | `/api/journal_entries/{id}/reverse` | Post the mirror image of an entry, leaving the original where it is (F-03). | member with the `journals` module, or a key with `write` |
| `GET` | `/api/journal_entry_lines` | List journal entry lines | signed in |
| `POST` | `/api/journal_entry_lines` | Create journal entry line | member with the `journals` module, or a key with `write` |
| `GET` | `/api/journal_entry_lines/{id}` | Get one journal entry line | signed in |
| `PUT` | `/api/journal_entry_lines/{id}` | Update journal entry line | member with the `journals` module, or a key with `write` |
| `DELETE` | `/api/journal_entry_lines/{id}` | Delete journal entry line | member with the `journals` module, or a key with `write` |

### `metrics`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/metrics` | The Prometheus text exposition of this worker's counters. | public |

### `openapi_document`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/openapi.json` | The OpenAPI 3.1 description of this API, generated from its own routes. | public |

### `opening_balances`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/opening_balances` | The guided table: the opening entry and every balance-sheet account. | signed in |
| `POST` | `/api/opening_balances` | Post a set of opening figures as one dated journal entry. | member with the `journals` module, or a key with `write` |
| `POST` | `/api/opening_balances/reverse` | Reverse the opening entry, leaving it in place, so a corrected set can follow. | member with the `journals` module, or a key with `write` |

### `payments`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/payments` | List payments | signed in |
| `POST` | `/api/payments` | Create payment | member with the `payments` module, or a key with `write` |
| `GET` | `/api/payments/status` | Whether the payments routes are answering | signed in |
| `GET` | `/api/payments/{id}` | Get one payment | signed in |
| `PUT` | `/api/payments/{id}` | Update payment | member with the `payments` module, or a key with `write` |
| `DELETE` | `/api/payments/{id}` | Delete payment | member with the `payments` module, or a key with `write` |
| `POST` | `/api/payments/{id}/apply` | Apply an unapplied receipt to the invoice it settles (M-05). | member with the `payments` module, or a key with `write` |
| `GET` | `/api/vendor_payments` | List vendor payments | signed in |
| `POST` | `/api/vendor_payments` | Create vendor payment | member with the `payments` module, or a key with `write` |
| `GET` | `/api/vendor_payments/{id}` | Get one vendor payment | signed in |
| `PUT` | `/api/vendor_payments/{id}` | Update vendor payment | member with the `payments` module, or a key with `write` |
| `DELETE` | `/api/vendor_payments/{id}` | Delete vendor payment | member with the `payments` module, or a key with `write` |
| `POST` | `/api/vendor_payments/{id}/apply` | Apply an unapplied vendor payment to the bill it settles (M-05). | member with the `payments` module, or a key with `write` |

### `purchase_orders`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/purchase_orders` | List purchase orders | signed in |
| `POST` | `/api/purchase_orders` | Create purchase order | member with the `purchase_orders` module, or a key with `write` |
| `GET` | `/api/purchase_orders/{id}` | Get one purchase order | signed in |
| `PUT` | `/api/purchase_orders/{id}` | Update purchase order | member with the `purchase_orders` module, or a key with `write` |
| `DELETE` | `/api/purchase_orders/{id}` | Delete a draft purchase order. Anything further along is cancelled instead. | member with the `purchase_orders` module, or a key with `write` |
| `POST` | `/api/purchase_orders/{id}/cancel` | Withdraw an open order, keeping it and its number on record. | member with the `purchase_orders` module, or a key with `write` |
| `POST` | `/api/purchase_orders/{id}/convert` | Raise the draft bill a received order becomes, and link the two. | member with the `purchase_orders` module, or a key with `write` |
| `GET` | `/api/purchase_orders/{id}/pdf` | The order as a PDF: the commitment as the vendor is sent it (M-07). | signed in |
| `POST` | `/api/purchase_orders/{id}/receive` | Record that the goods or services arrived, which is what may be billed. | member with the `purchase_orders` module, or a key with `write` |
| `POST` | `/api/purchase_orders/{id}/send` | Send a draft order, which turns it into what the vendor was asked to supply. | member with the `purchase_orders` module, or a key with `write` |

### `quotes`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/quotes` | List quotes | signed in |
| `POST` | `/api/quotes` | Create quote | member with the `quotes` module, or a key with `write` |
| `GET` | `/api/quotes/{id}` | Get one quote | signed in |
| `PUT` | `/api/quotes/{id}` | Update quote | member with the `quotes` module, or a key with `write` |
| `DELETE` | `/api/quotes/{id}` | Delete a draft quote. Anything further along is cancelled instead. | member with the `quotes` module, or a key with `write` |
| `POST` | `/api/quotes/{id}/accept` | Record that the customer accepted the offer. | member with the `quotes` module, or a key with `write` |
| `POST` | `/api/quotes/{id}/cancel` | Withdraw an open quote, keeping it and its number on record. | member with the `quotes` module, or a key with `write` |
| `POST` | `/api/quotes/{id}/convert` | Raise the draft invoice an accepted quote becomes, and link the two. | member with the `quotes` module, or a key with `write` |
| `POST` | `/api/quotes/{id}/decline` | Record that the customer turned the offer down. | member with the `quotes` module, or a key with `write` |
| `GET` | `/api/quotes/{id}/pdf` | The quote as a PDF: the offer as the customer is sent it (M-07). | signed in |
| `POST` | `/api/quotes/{id}/send` | Send a draft quote, which turns it into what the customer was offered. | member with the `quotes` module, or a key with `write` |

### `reconciliations`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/reconciliations` | Every reconciliation, newest period first, with its figures but no lines. | signed in |
| `POST` | `/api/reconciliations` | Create reconciliation | member with the `banking` module, or a key with `write` |
| `GET` | `/api/reconciliations/status` | Whether the reconciliations routes are answering | signed in |
| `GET` | `/api/reconciliations/{id}` | Get one reconciliation | signed in |
| `PUT` | `/api/reconciliations/{id}` | Update reconciliation | member with the `banking` module, or a key with `write` |
| `DELETE` | `/api/reconciliations/{id}` | Delete reconciliation | member with the `banking` module, or a key with `write` |
| `PUT` | `/api/reconciliations/{id}/cleared-lines` | Replace the set of ledger lines the person has ticked off. | member with the `banking` module, or a key with `write` |
| `POST` | `/api/reconciliations/{id}/complete` | Agree the period. The date defaults to today. | member with the `banking` module, or a key with `write` |
| `POST` | `/api/reconciliations/{id}/statement` | Take the bank's statement, as a CSV upload or as a `lines` list. | member with the `banking` module, or a key with `write` |

### `recurring`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/recurring` | List templates, optionally only those a run would act on right now. | signed in |
| `POST` | `/api/recurring` | Create a template, with the lines the next document will be built from. | member with the `recurring` module, or a key with `write` |
| `POST` | `/api/recurring/run` | Generate every document that is due, one per period owed. | member with the `recurring` module, or a key with `write` |
| `GET` | `/api/recurring/{id}` | Get one recurring | signed in |
| `PUT` | `/api/recurring/{id}` | Change a template that is still running: its lines are the next document. | member with the `recurring` module, or a key with `write` |
| `DELETE` | `/api/recurring/{id}` | Delete a template. The documents it already generated stay where they are. | member with the `recurring` module, or a key with `write` |
| `POST` | `/api/recurring/{id}/pause` | Suspend a template without ending it: resuming picks the series up. | member with the `recurring` module, or a key with `write` |
| `POST` | `/api/recurring/{id}/resume` | Let a paused template generate again, unless its end date has passed. | member with the `recurring` module, or a key with `write` |
| `POST` | `/api/recurring/{id}/run` | Generate the next document from one template, if it is due. | member with the `recurring` module, or a key with `write` |

### `reports`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/reports/ap-aging` | Ap aging report | signed in |
| `GET` | `/api/reports/ar-aging` | Ar aging report | signed in |
| `GET` | `/api/reports/balance-sheet` | Balance sheet report | signed in |
| `GET` | `/api/reports/cash-flow` | Cash flow report | signed in |
| `GET` | `/api/reports/customer-statement` | What one customer was charged and paid, with a running balance (F-18). | signed in |
| `GET` | `/api/reports/general-ledger` | The postings behind one account's balance (F-18). | signed in |
| `GET` | `/api/reports/income-statement` | Income statement report | signed in |
| `GET` | `/api/reports/integrity-check` | 12.3.1 Create balance verification dashboard (integrity checks) | signed in |
| `GET` | `/api/reports/profit-loss` | Profit loss report | signed in |
| `GET` | `/api/reports/tax-return` | Tax collected on sales and paid on purchases for a period (F-18). | signed in |
| `GET` | `/api/reports/trial-balance` | Every account's debits, credits and closing balance for a period (F-18). | signed in |
| `GET` | `/api/reports/vendor-statement` | What one vendor billed and was paid, with a running balance (F-18). | signed in |
| `POST` | `/api/reports/year-end-close` | Roll a fiscal year's result into retained earnings (F-18, M-13). | member with the `journals` module, or a key with `write` |

### `settings`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/permissions` | The modules an account can be granted write rights on (M-11). | signed in |
| `GET` | `/api/settings` | List settings | signed in |
| `POST` | `/api/settings` | Create setting | administrator session |
| `GET` | `/api/settings/logo/{kind}` | Serve a branding image straight from the database. | public |
| `GET` | `/api/settings/status` | Whether the settings routes are answering | signed in |
| `POST` | `/api/settings/upload-logo` | Store a branding image in the database and return the URL that serves it. | administrator session |
| `GET` | `/api/settings/{id}` | Get one setting | signed in |
| `PUT` | `/api/settings/{id}` | Update setting | administrator session |
| `DELETE` | `/api/settings/{id}` | Delete setting | administrator session |
| `GET` | `/api/users` | Every account on this installation, as a bare array. | administrator session |
| `POST` | `/api/users` | Create user | administrator session |
| `PUT` | `/api/users/{id}` | Change who a user is, what they may write and what they may approve (M-11). | administrator session |
| `DELETE` | `/api/users/{id}` | Delete user | administrator session |

### `setup`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `POST` | `/api/setup` | Create the first administrator account. | public |
| `GET` | `/api/setup/status` | Whether the first-run screen has to be shown. Public by design. | public |

### `taxes`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/taxes` | List taxes | signed in |
| `POST` | `/api/taxes` | Create taxe | member with the `taxes` module, or a key with `write` |
| `GET` | `/api/taxes/{id}` | Get one taxe | signed in |
| `PUT` | `/api/taxes/{id}` | Update taxe | member with the `taxes` module, or a key with `write` |
| `DELETE` | `/api/taxes/{id}` | Delete taxe | member with the `taxes` module, or a key with `write` |

### `transfer`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/transfer/export` | Download every application table as a snapshot file. | administrator session |
| `POST` | `/api/transfer/import` | Apply the uploaded snapshot to this database. | administrator session |
| `POST` | `/api/transfer/preview` | Report what applying the uploaded snapshot would do, without writing. | administrator session |
| `GET` | `/api/transfer/summary` | What the Data Transfer screen shows about the database it is attached to. | administrator session |

### `vendors`

| Method | Path | What it does | Who may call it |
| --- | --- | --- | --- |
| `GET` | `/api/vendors` | List vendors | signed in |
| `POST` | `/api/vendors` | Create vendor | member with the `vendors` module, or a key with `write` |
| `POST` | `/api/vendors/bulk-import` | Import vendors from a CSV, one row at a time (Q-02). | member with the `vendors` module, or a key with `write` |
| `GET` | `/api/vendors/status` | Whether the vendors routes are answering | signed in |
| `GET` | `/api/vendors/{id}` | Get one vendor | signed in |
| `PUT` | `/api/vendors/{id}` | Update vendor | member with the `vendors` module, or a key with `write` |
| `DELETE` | `/api/vendors/{id}` | Delete vendor | member with the `vendors` module, or a key with `write` |

<!-- endpoints:end -->
