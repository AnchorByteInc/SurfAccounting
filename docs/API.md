# Surf Accounting API Reference

The Surf Accounting API is a RESTful API built with Flask. All requests and responses use JSON.

## Base URL

The default development base URL is: `http://localhost:5001/api`

## Authentication

Most endpoints require a JWT token in the `Authorization` header:
`Authorization: Bearer <your_token>`

### API keys

API keys created under Settings → API Keys are bearer credentials too, so they
can be used on the same header:

```
Authorization: Bearer sk_...
```

The API tells the two apart by the `sk_` prefix. The legacy `X-API-Key: sk_...`
header is still accepted for existing integrations; new clients should use the
`Authorization` header.

### Auth Endpoints

- `POST /auth/login`: Authenticate a user and receive a JWT token.
- `POST /auth/forgot-password`: Request a password reset link.
- `POST /auth/reset-password`: Reset a password using a token.

## Resources

### Customers

- `GET /customers`: List all customers.
- `POST /customers`: Create a new customer.
- `GET /customers/<id>`: Get details for a specific customer.
- `PUT /customers/<id>`: Update a customer.
- `DELETE /customers/<id>`: Delete a customer.

### Vendors

- `GET /vendors`: List all vendors.
- `POST /vendors`: Create a new vendor.
- `GET /vendors/<id>`: Get details for a specific vendor.
- `PUT /vendors/<id>`: Update a vendor.
- `DELETE /vendors/<id>`: Delete a vendor.

### Invoices and bills: the document lifecycle

An invoice or a bill is `draft` until it is posted. `approved`, `sent`, `paid` and
`overdue` are the posted statuses — the document owns a ledger entry — and
`cancelled` means it has been voided.

- Only a **draft** may be edited or deleted.
- `status` is never writable through an update: each transition has its own
  endpoint, and each one validates the change (dates, lines, accounting period,
  payments).
- A posted document is corrected by **voiding** it — which keeps the document, its
  number and the entry it posted, and posts a reversing entry — and then entering
  a new one.

### Invoices

- `GET /invoices`: List all invoices.
- `POST /invoices`: Create a new invoice. It is always created as a `draft`.
- `GET /invoices/<id>`: Get details for a specific invoice.
- `PUT /invoices/<id>`: Update a **draft** invoice. `status` and `invoice_number`
  are not writable, and a posted invoice cannot be edited at all.
- `DELETE /invoices/<id>`: Delete a **draft** invoice. A posted one has to be
  voided instead.
- `POST /invoices/<id>/post`: Approve a draft invoice, posting it to the General Ledger (`draft` → `approved`).
- `POST /invoices/<id>/send`: Mark an approved invoice as sent to the customer (`approved` → `sent`); no ledger impact.
- `POST /invoices/<id>/mark-paid`: Complete a posted invoice issued with no value
  (`approved`/`sent`/`overdue` → `paid`). An invoice that has an amount is
  completed by recording a payment.
- `POST /invoices/<id>/void`: Void the invoice (`→ cancelled`). The document and
  the entry it posted are kept, and a reversing entry is posted on the optional
  `{"date": "YYYY-MM-DD"}` body field (today by default), which must fall in an
  open accounting period. Refused while payments are recorded against the
  invoice.

### Bills

- `GET /bills`: List all bills.
- `POST /bills`: Create a new bill. It is always created as a `draft`.
- `GET /bills/<id>`: Get details for a specific bill.
- `PUT /bills/<id>`: Update a **draft** bill. `status` is not writable, and a
  posted bill cannot be edited at all.
- `DELETE /bills/<id>`: Delete a **draft** bill. A posted one has to be voided
  instead.
- `POST /bills/<id>/post`: Approve a draft bill, posting it to the General Ledger.
- `POST /bills/<id>/void`: Void the bill, under the same rules as an invoice.

### Chart of Accounts

- `GET /accounts`: List all accounts.
- `POST /accounts`: Create a new account.
- `GET /accounts/<id>`: Get account details.

### Payments

- `GET /payments`: List all payments.
- `POST /payments`: Record a new payment.

### Reports

- `GET /reports/balance-sheet`: Generate a Balance Sheet.
- `GET /reports/profit-loss`: Generate a Profit and Loss statement.

## Error Handling

The API returns standard HTTP status codes:

- `200 OK`: Request successful.
- `201 Created`: Resource created successfully.
- `400 Bad Request`: Validation error or invalid input.
- `401 Unauthorized`: Authentication failed or missing token.
- `404 Not Found`: Resource not found.
- `409 Conflict`: Database integrity error (e.g., duplicate entry).
- `500 Internal Server Error`: An unexpected error occurred.
