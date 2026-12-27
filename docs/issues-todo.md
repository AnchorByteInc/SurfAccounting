# Issues & Missing Features — Review TODO

A review of the whole application from two angles: **financial integrity** (does the
ledger stay true?) and **security** (who can do what, and what happens if they
shouldn't). Everything below is a finding with a suggested fix, ordered so that the
first items are the ones that can silently lose or misstate money.

- **Reviewed:** `backend/` (Flask API, models, services, utils), `mcp_server/`
  (MCP tool server), `frontend/` (Vue SPA), `docker/` + `Dockerfile` +
  `compose.yaml` (deployment), `migrations/`, `tests/`.
- **Baseline at time of review:** `pytest` → **293 passed**, `flask db heads` ==
  `flask db current` == `b7f3c2d81a94`. The test suite is green; none of the
  defects below are covered by it.
- **Since then:** 1054 backend, 67 MCP and 644 frontend tests pass, the migration
  head is `b1d4c8e2f7a3` (credit cards as statement accounts, [M-24](#m-24)), and
  [A.1](#a1-payments), [A.2](#a2-documents-invoices-and-bills),
  [A.3](#a3-journal-entries-and-the-general-ledger),
  [A.4](#a4-posting-rules-taxes-and-currency), [A.5](#a5-periods-fx-and-controls),
  **all of [Part B](#part-b--security)**, **[Part C.1](#c1-blocks-day-to-day-bookkeeping)**,
  **[Part C.2](#c2-blocks-growth-and-compliance)**,
  **[Part C.3](#c3-operability-and-developer-experience)** and
  **[Part D](#part-d--reliability-and-code-health)** are fixed in full — see
  [Done since this review](#suggested-sequencing).
- **Method:** static reading of every module plus targeted runtime reproduction
  against an in-memory SQLite app. Findings marked **[verified]** were reproduced
  with the snippets in [Appendix A](#appendix-a--reproduction-recipes); the rest
  are established by reading the code (file:line given).

Severity legend:

| Severity | Meaning |
| --- | --- |
| **P0 — Critical** | Silently corrupts the ledger, destroys audit history, or grants unauthorised access. Fix before any real data is entered. |
| **P1 — High** | Produces wrong financial statements/reports, or a realistic privilege/session compromise. |
| **P2 — Medium** | Weakens controls, degrades data quality, or blocks a normal workflow. |
| **P3 — Low** | Correctness nits, hardening, developer-experience. |

---

## Executive summary — the ten things to fix first

1. **`POST /api/payments` records a payment twice and posts nothing to the ledger**
   when the invoice is not payable. The route catches the service's `ValueError`
   and falls back to a "plain CRUD save" *after* the service already flushed the
   first row. `[verified]` → [F-01](#f-01) · ✅ **Fixed**
2. **`status` is client-writable on invoices and bills.** One `PUT` approves a
   draft inside a *closed* accounting period (no date check, no line validation),
   or marks an invoice `paid` with **zero** cash received. `[verified]` →
   [F-02](#f-02) · ✅ **Fixed**
3. **Double entry is not enforced on journal *lines*.** `POST/PUT/DELETE
   /api/journal_entry_lines` bypasses the balance check entirely; editing one line
   of a posted entry leaves the trial balance permanently non-zero. `[verified]` →
   [F-03](#f-03) · ✅ **Fixed**
4. **Deleting a posted invoice/bill hard-deletes the document *and* its ledger
   entry.** The audit trail and the invoice-number history disappear together.
   `[verified]` → [F-04](#f-04) · ✅ **Fixed**
5. **Voiding a partially paid bill erases the bill's entry but keeps the payment's**
   — A/P GL and vendor balance then disagree forever. `[verified]` → [F-05](#f-05) · ✅ **Fixed**
6. **Deleting a payment leaves its journal entry behind**, so cash and A/R stay
   overstated. `[verified]` → [F-06](#f-06) · ✅ **Fixed**
7. **Draft invoices/bills are counted in customer/vendor balances and in the A/R /
   A/P aging reports**, so the subsidiary ledger never matches the GL whenever a
   draft exists — and the built-in integrity check therefore always fails.
   `[verified]` → [F-07](#f-07) · ✅ **Fixed**
8. **A default `admin` / `admin123` user is seeded and the container seeds by
   default.** → [S-01](#s-01) · ✅ **Fixed** (there is no seeded account; the first
   visit creates the administrator with a chosen password)
9. **There is no authorisation model.** `is_admin` is never checked anywhere: any
   authenticated user (or any API key) can create other users *including admins*,
   mint and revoke API keys, and rewrite settings. `[verified]` → [S-02](#s-02) · ✅ **Fixed**
10. **API keys are unscoped master keys, and the MCP server exposes write tools.**
    A key minted for read-only AI assistance can approve, void and pay invoices.
    → [S-07](#s-07), [S-08](#s-08) · ✅ **Fixed**

---

## Part A — Financial integrity

The ledger is the product. Every issue in this part either breaks the
`Assets = Liabilities + Equity` invariant, desynchronises the general ledger from
its subsidiary ledgers (customer/vendor balances, document balances), or destroys
the evidence needed to reconstruct what happened.

### A.1 Payments

**Status:** all five findings in this section are fixed — [F-01](#f-01),
[F-10](#f-10), [F-11](#f-11), [F-12](#f-12), [F-13](#f-13). Each item's
**Fixed** note says what changed and which test pins it down.

<a id="f-01"></a>
#### F-01 — A rejected payment is still persisted, and the API then saves a second one `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/payments/__init__.py:36-44` (and `:145-161` for vendor
  payments), `backend/services/payment_service.py:30-40` + `:43-50`,
  `:132-154`.
- **What happens:** `apply_payment()` creates the `Payment`, calls
  `db.session.add()` and `db.session.flush()` *before* it validates that the
  invoice is payable. When the invoice is a draft it raises `ValueError`. The
  route's `except ValueError:` branch then loads the JSON payload **again** and
  commits it as a second, unposted payment.
- **Observed:** paying a draft invoice returns `201` with `2` `payments` rows,
  `0` `PAY` journal entries, invoice `balance = 0.00`, invoice status still
  `draft`.
- **Why it matters:** the customer balance, the payment register and the cash
  account disagree three ways; the money never reaches the GL; and the caller is
  told the write succeeded. The same path swallows the "Insufficient cash
  balance" and "closed accounting period" refusals, i.e. **every deliberate
  guard in the payment service can be bypassed by triggering it.**
- **Fix:** delete the fallback branch. Let the service own the write, catch
  `ValueError` → `400` with the message, and never re-load the payload. Validate
  *before* mutating the session (or wrap the whole service call in
  `db.session.begin_nested()` and roll back on error).
- **Done when:** a test asserts `POST /api/payments` against a draft invoice
  returns `400`, leaves `Payment.query.count() == 0` and creates no journal entry.
- **Fixed:** the fallback branch is gone. `backend/payments/__init__.py` now loads
  the payload, hands it to `payment_service.apply_payment()` /
  `apply_vendor_payment()` and turns the service's `ValueError` into a `400`
  without re-reading the JSON. The service validates *before* it creates the row —
  open period, positive amount, document payable, ownership, overpayment — so a
  refusal leaves no `payments` row and no journal entry behind. Covered by
  `tests/test_payment_controls.py`:
  `test_a_payment_against_a_draft_invoice_is_refused_and_not_persisted`,
  `test_a_payment_to_a_draft_bill_is_refused_and_not_persisted`,
  `test_a_payment_in_a_closed_period_is_refused_and_not_persisted` and
  `test_a_posted_payment_writes_exactly_one_row_and_one_entry`.

<a id="f-10"></a>
#### F-10 — Overpayments are silently swallowed · **P1** · ✅ **Fixed**

- **Where:** `backend/models/document.py:233-245` (`balance = max(total - total_paid, 0)`),
  `backend/services/payment_service.py:18-107`, `:109-237`.
- **What happens:** nothing checks `amount <= document.balance`. A 500 payment on
  a 100 invoice credits A/R (or debits A/P) with 500 while the document balance
  clamps to 0. The excess is not recorded as a customer credit, prepayment or
  vendor credit anywhere.
- **Why it matters:** A/R goes negative in the GL with no explanation, the
  customer's statement shows 0, and the integrity check reports a subsidiary
  mismatch. In practice the user's only recovery is a manual journal entry.
- **Fix:** reject `amount > balance` with a clear message, and model unapplied
  cash explicitly (a `CustomerCredit`/prepayment account) if partial overpayment
  is a legitimate case.
- **Fixed:** `apply_payment()` / `apply_vendor_payment()` refuse an amount above
  what the document still owes, before anything is written. The outstanding
  amount is summed from the document's payments
  (`payment_service._outstanding`) rather than read from the `balance` column,
  which is only as fresh as the last flush. Unapplied cash is still not modelled,
  so the message tells the user to record the excess as a separate receipt;
  a prepayment account remains **M-05**. Covered by
  `test_a_payment_larger_than_the_outstanding_balance_is_refused`,
  `test_payments_may_clear_a_document_exactly_but_never_beyond_it` and
  `test_a_vendor_payment_larger_than_the_outstanding_balance_is_refused`.

<a id="f-11"></a>
#### F-11 — A payment can be applied to another party's document · **P1** · ✅ **Fixed**

- **Where:** `backend/services/payment_service.py:43-50` (invoice),
  `:147-154` (bill), `backend/payments/schemas.py:43-48`, `:102-107`.
- **What happens:** the schema only checks that the invoice/bill *exists*; the
  service never compares `invoice.customer_id` with the `customer_id` on the
  payment. `{"customer_id": 1, "invoice_id": 99}` (invoice 99 belonging to
  customer 2) is accepted and reduces customer 2's invoice while crediting
  customer 1's A/R.
- **Fix:** validate ownership in the service (single place), not in the schema.
- **Fixed:** ownership is checked in `payment_service._invoice_to_pay()` and
  `_bill_to_pay()`, the one place both sides of the payment are in hand: the
  document's `customer_id`/`vendor_id` must equal the payment's, and the message
  names both parties. The schema keeps only the existence check that produces a
  field-level error. Covered by
  `test_a_payment_cannot_settle_another_customers_invoice` and
  `test_a_vendor_payment_cannot_settle_another_vendors_bill`.

<a id="f-12"></a>
#### F-12 — Editing or deleting a payment does not touch the ledger · **P1** · ✅ **Fixed**

- **Where:** `backend/payments/__init__.py:103-125` (`PUT`, `DELETE`),
  `:220-242` (vendor equivalents).
- **What happens:** `PUT` can change `amount`, `date`, `invoice_id`,
  `account_id` on an existing payment; the `PAY-<id>` journal entry is never
  re-derived. `DELETE` removes the payment and leaves the journal entry
  `[verified]` ([F-06](#f-06)).
- **Fix:** make payments immutable-after-posting (void + re-enter, as most
  bookkeeping systems do), or re-derive the entry from the payment on every
  change and delete it on removal. Add a closed-period check on both.
- **Fixed:** payments are immutable after posting. `PUT /api/payments/<id>` and
  `PUT /api/vendor_payments/<id>` accept `method` (and `reference` on a vendor
  payment) and refuse `amount`, `date`, `account_id`, `customer_id`/`vendor_id`,
  `invoice_id`/`bill_id` and `settlement_amount` with a message pointing at
  delete-and-re-enter. A descriptive edit re-derives the `PAY`/`VPAY` entry so
  its descriptions stay in step. `DELETE` removes the entry through the shared
  `utils/ledger.delete_source_journal()` and recalculates the document, putting
  an invoice or bill back from `paid` to `approved` when the removed payment
  leaves a balance owing. Both refuse a payment dated inside a closed period.
  Covered by
  `test_deleting_a_payment_removes_its_journal_entry_and_reopens_the_invoice`,
  `test_deleting_a_vendor_payment_removes_its_journal_entry`,
  `test_the_amount_of_a_posted_payment_cannot_be_edited`,
  `test_a_descriptive_edit_keeps_the_entry_in_step` and
  `test_a_payment_in_a_closed_period_cannot_be_deleted`.

<a id="f-13"></a>
#### F-13 — Negative-cash protection is asymmetric · **P2** · ✅ **Fixed**

- **Where:** `backend/services/payment_service.py:188-195` (vendor payment checks
  the linked bank balance) vs `:18-107` (customer payment does not).
- **What happens:** paying a vendor is blocked when it would overdraw the linked
  bank account; receiving a customer payment that *increases* cash is checked
  while a customer *refund* (which decreases it) is not. There is also no
  equivalent guard on journal entries that debit a bank account.
- **Fix:** move the check into one helper used by every path that credits a bank
  or cash account, or drop it entirely and rely on reporting (a half-applied
  control is worse than none).
- **Fixed:** the check now lives in one helper,
  `utils/ledger.ensure_sufficient_cash()`, and every path that credits a bank,
  cash or card account calls it — today that is the vendor payment, which is the
  only outflow in the payment API. A customer payment debits cash, so it is an
  inflow and is correctly not checked; a future refund path must call the same
  helper rather than growing a second rule. Manual journal entries are
  deliberately left unguarded: they are the escape hatch for adjustments, and
  blocking them would only push the same entry through a different door, so the
  control is applied where money actually moves rather than half-applied
  everywhere. Covered by
  `test_a_vendor_payment_cannot_overdraw_the_linked_bank_account` and
  `test_cash_received_is_not_blocked_by_the_outflow_guard`.

### A.2 Documents (invoices and bills)

**Status:** all eight findings in this section are fixed — [F-02](#f-02),
[F-04](#f-04), [F-05](#f-05), [F-06](#f-06), [F-07](#f-07), [F-08](#f-08),
[F-19](#f-19), [F-22](#f-22). Each item's **Fixed** note says what changed and
which test pins it down. The through-line is one rule: a document's status is the
ledger's view of it, so only a `draft` may be edited or deleted, every other
status is reached through a function that validates, and leaving the flow is a
*void* — which keeps the document and posts a reversing entry — rather than a
delete.

<a id="f-02"></a>
#### F-02 — `status` is mass-assignable, bypassing the whole posting pipeline `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/invoices/schemas.py:54`, `backend/bills/schemas.py:48`
  (both loadable), reached via `backend/invoices/__init__.py:86-102` and
  `backend/bills/__init__.py:86-107`.
- **What happens:** `PUT /api/invoices/<id> {"status": "approved"}` writes a
  journal entry through `sync_invoice_journal()` — which performs **no**
  `validate_date_is_open`, no `validate_date_order` and no line validation.
  `PUT {"status": "paid"}` sets `balance` to `0` with no payment at all.
  `PUT {"status": "cancelled"}` voids a paid invoice.
- **Observed:** a draft invoice dated `2024-01-15` was approved via `PUT` while
  the 2024 accounting period was **closed**, and a GL entry dated `2024-01-15`
  was created. A second `PUT {"status": "paid"}` returned `200` with
  `balance = 0.00` and `payments = 0`.
- **Why it matters:** the closed-period lock, the posting validations and the
  payment requirement are all optional. This is the single most direct route to
  a falsified ledger.
- **Fix:** mark `status` (and `invoice_number` / `bill_number`) `dump_only` in
  both schemas; expose status changes only through the lifecycle endpoints
  (`/post`, `/send`, `/mark-paid`, `/void`), each of which validates. Add a
  `validate_date_is_open()` call inside `sync_invoice_journal()` /
  `sync_bill_gl()` as a second line of defence.
- **Fixed:** `status` is `dump_only` in both schemas, so the loader cannot set it
  at all, and `validate_invoice_update()` / `validate_bill_update()` refuse an
  update that *changes* it or the document number — echoing the value back
  unchanged, which is what a form that loads a document and saves it does, is
  still accepted. Every status now moves through a lifecycle function that
  validates it (`/post`, `/send`, `/mark-paid` and the new `/void`), and
  `sync_invoice_journal()` / `sync_bill_gl()` call `validate_date_is_open()`
  themselves whenever they create an entry or change its date, so no caller can
  post into a closed period even by bypassing the services. The MCP tools lost
  their `status` parameter for the same reason. Covered by
  `test_approving_an_invoice_through_an_update_is_refused`,
  `test_marking_an_invoice_paid_through_an_update_is_refused`,
  `test_the_invoice_number_cannot_be_rewritten`,
  `test_the_ledger_sync_refuses_a_posting_into_a_closed_period` and
  `test_status_cannot_be_set_through_an_update` (invoices and bills).

<a id="f-08"></a>
#### F-08 — Posted documents stay fully editable and silently rewrite their ledger entry · **P0** · ✅ **Fixed**

- **Where:** `backend/invoices/__init__.py:86-102`, `:221-243`,
  `backend/bills/__init__.py:86-107`, `:203-238`,
  `backend/models/document.py:291-343`, `backend/services/invoice_service.py:15-125`,
  `backend/services/bill_service.py:67-177`.
- **What happens:** `prepare_documents()` recalculates totals and calls
  `sync_ledger()` for every touched document. `sync_invoice_journal()` then
  **deletes and rebuilds** the entry's lines. So editing a line description on a
  `paid` invoice in a closed month silently restates that month's revenue and
  A/R, with no re-approval, no closed-period check, no reversal and no record of
  what changed.
- **Fix:** freeze posted documents (`approved`/`sent`/`paid`) at the API layer —
  edits must go through an explicit "amend"/"credit note" flow that posts a
  reversal plus a corrected entry, and is refused for closed periods.
- **Fixed:** a posted document is frozen. `PUT /api/invoices/<id>` and
  `PUT /api/bills/<id>` refuse every change once the status has left `draft`, and
  so do the line endpoints (`POST`/`PUT`/`DELETE` on `/api/invoice_lines` and
  `/api/bill_lines`), so the entry cannot be rewritten from any direction. The
  correction path is the void below — it reverses the posting and the user enters
  a corrected document, which leaves what was reported and what changed side by
  side instead of overwriting one with the other; a dedicated amend/credit-note
  flow remains **M-03**. The SPA turns the form read-only and replaces Save with
  Void once a document is posted. Covered by
  `test_a_posted_invoice_cannot_be_updated`,
  `test_a_posted_bill_cannot_be_updated`,
  `test_a_line_of_a_posted_bill_cannot_be_edited`,
  `test_a_line_cannot_be_added_to_a_posted_invoice`,
  `test_a_line_cannot_be_deleted_from_a_posted_invoice` and
  `test_a_draft_invoice_can_still_be_updated`.

<a id="f-04"></a>
#### F-04 — Deleting a posted document destroys the ledger entry and the numbering history `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/invoices/__init__.py:104-109`,
  `backend/bills/__init__.py:109-114`, `backend/models/document.py:325-328`
  (`sync_ledger(delete=True)`), `backend/services/invoice_service.py:31-37`.
- **What happens:** `DELETE /api/invoices/<id>` is unconditional. The ORM cascade
  removes the lines, the `before_flush` hook removes the journal entry, and the
  invoice number is freed for reuse by the `max(number)+1` generator.
- **Observed:** deleting an approved invoice returned `200`; the invoice and its
  GL entry both ceased to exist.
- **Why it matters:** in most jurisdictions a posted sales document must be
  retained and cancelled, never erased; and reused document numbers are a
  classic audit finding. The MCP server is stricter here (`delete_invoice`
  refuses non-drafts) — the REST API is not, and the frontend offers "Delete" on
  every row (`frontend/src/views/invoices/InvoiceListView.vue:201-209`).
- **Fix:** allow deletion of drafts only; for anything else require
  `void`/`cancel`, which sets `status='cancelled'` and posts a **reversing**
  entry instead of deleting the original.
- **Fixed:** `DELETE` is drafts-only (`delete_invoice()` / `delete_bill()`, both
  refusing a voided document as well). Anything posted is voided instead:
  `POST /api/invoices/<id>/void` and `POST /api/bills/<id>/void` set
  `status='cancelled'`, record `cancelled_date`, and post a *reversing* entry
  (`source_module` `INVR` / `BILLR`) dated on the day of the void — which must
  fall in an open period — leaving the original entry, the document and its
  number exactly where they were. The number is no longer reusable either
  ([F-19](#f-19)). The SPA offers Delete only on a draft and Void on a posted
  document. Covered by `test_a_posted_invoice_cannot_be_deleted`,
  `test_a_posted_bill_cannot_be_deleted`,
  `test_deleting_a_draft_invoice_leaves_no_ledger_entry_behind`,
  `test_voiding_an_invoice_keeps_it_and_reverses_its_entry`,
  `test_voiding_a_bill_keeps_it_and_reverses_its_entry`,
  `test_an_invoice_cannot_be_voided_into_a_closed_period`,
  `test_cancelling_a_bill_through_the_model_still_reverses_its_entry` and
  `test_invoice_cancellation`.

<a id="f-05"></a>
#### F-05 — Voiding a partially paid bill leaves the payment posted `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/services/bill_service.py:195-221`.
- **What happens:** `void_bill()` refuses only `status == 'paid'`. A bill with a
  50 payment against a 200 total is `approved` with `balance = 150`, so it can be
  voided: the bill's journal entry is deleted, the `VPAY` payment entry survives,
  and the vendor balance is recalculated to 0.
- **Observed:** after voiding, `vendor.balance = 0.00` while the A/P GL balance
  (credit − debit) was `-50.00`, with one orphaned `VPAY` entry.
- **Fix:** refuse to void a bill with any payments, or reverse the bill entry
  *and* every payment entry in the same operation, leaving both visible.
- **Fixed:** `void_bill()` refuses a bill that has any payments recorded and tells
  the user to delete them first — deleting a payment removes its `VPAY` entry
  ([F-12](#f-12)), so the cash and the payable are taken back together and the
  A/P control account keeps agreeing with the vendor balance. Voiding then posts
  a reversal of the bill's own entry rather than deleting it. The same rule
  guards an invoice. Covered by `test_a_partly_paid_bill_cannot_be_voided` and
  `test_an_invoice_with_payments_cannot_be_voided`.

<a id="f-06"></a>
#### F-06 — Deleting a payment orphans its journal entry `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/payments/__init__.py:120-125`, `:237-242`. Nothing anywhere
  deletes entries with `source_module in ('PAY', 'VPAY')` (grep confirms only
  `INV` and `BILL` are ever cleaned up).
- **Observed:** one `PAY` journal entry before `DELETE`, still one after.
- **Fix:** a single `delete_source_journal(module, id)` helper called from every
  delete path, plus a periodic consistency check that reports entries whose
  source no longer exists.
- **Fixed:** fixed with [F-12](#f-12) — every delete path calls
  `utils/ledger.delete_source_journal()`, which is what removes the `PAY` /
  `VPAY` entry, and `backend/utils/ledger.py` now owns the module names in one
  place (`SOURCE_MODELS`). The consistency check the finding also asks for now
  exists: `get_integrity_check()` reports `orphaned_entries` — entries whose
  `source_module`/`source_id` no longer resolve — and the integrity view shows
  them as a card of their own. Covered by
  `test_the_integrity_check_reports_an_entry_whose_source_is_gone`,
  `test_deleting_a_payment_leaves_no_orphaned_entry`,
  `test_deleting_a_payment_removes_its_journal_entry_and_reopens_the_invoice` and
  `test_deleting_a_vendor_payment_removes_its_journal_entry`.

<a id="f-07"></a>
#### F-07 — Drafts are counted as receivables/payables, so the subsidiary ledger never matches the GL `[verified]` · **P1** · ✅ **Fixed**

- **Where:** `backend/models/document.py:236-245` (a draft's `balance` = its
  total), `:370-391` (`_recalculate_balance` excludes only `cancelled`),
  `backend/services/invoice_service.py:229-243`,
  `backend/services/bill_service.py:178-193`,
  `backend/services/report_service.py:416-420` and `:476-480` (aging filters
  exclude only `cancelled`).
- **Observed:** a 100.00 draft invoice gives `customer.balance = 100.00` while the
  A/R GL balance is `0`.
- **Why it matters:** (a) the A/R and A/P aging reports overstate what is owed;
  (b) `get_integrity_check()` compares `sum(Customer.balance)` against the A/R
  account, so **it reports "fail" on any installation that has a draft** — which
  trains users to ignore the one control that would catch F-03/F-05/F-06.
- **Fix:** treat a draft's open amount as zero for balances and aging (report
  drafts separately as "not yet issued"), or restrict the subsidiary balance to
  posted statuses (`approved`/`sent`/`overdue`/`paid`).
- **Fixed:** `LEDGER_STATUSES` (`approved`/`sent`/`paid`/`overdue`, in
  `backend/models/document.py`) is now the single filter for everything that
  derives a number from documents: the customer and vendor balances
  (`_recalculate_balance`, `update_customer_balance`, `update_vendor_balance`)
  and both aging reports. A draft is still listed as a document, just not as
  money owed, and the integrity check now passes on an installation that has
  drafts. Covered by `test_a_draft_invoice_is_not_a_receivable`,
  `test_a_draft_bill_is_not_a_payable`,
  `test_posting_a_draft_moves_it_into_the_balance` and the draft row added to
  `test_aging_reports`.

<a id="f-19"></a>
#### F-19 — Document numbering is not a sequence · **P2** · ✅ **Fixed**

- **Where:** `backend/models/invoice.py:49-74`.
- **What happens:** the next number is `max(INV-####) + 1` read from the most
  recently *inserted* row, inside a flush. Concurrent creates race (the unique
  constraint turns the loser into a `400`), deletions leave gaps, and `PUT`
  allows `invoice_number` to be rewritten at will (also mass-assignable).
- **Fix:** a per-year sequence table (or a database sequence) with the number
  assigned on first save and immutable afterwards; refuse gaps in a "finalised"
  state.
- **Fixed:** numbers now come from `document_sequences`
  (`backend/models/document_sequence.py`), a per-document-type counter advanced
  by a single `UPDATE` — so the row lock, not a re-read of the documents,
  decides the next number — that never moves backwards, so a deleted invoice's
  number is never handed out again. The counter is seeded from the numbers
  already in the table the first time it is used, and a document that arrives
  pre-numbered (an import, or a hand-entered number) *reserves* its number so the
  next one cannot collide with it. `invoice_number` is refused on update. Per-year
  numbering would change the printed format, so it is left as a deliberate
  decision rather than folded in here. Covered by
  `test_a_deleted_invoice_number_is_not_handed_out_again`,
  `test_an_explicitly_numbered_invoice_moves_the_counter_past_it`,
  `test_invoice_numbers_are_generated_sequentially` and the schema guard in
  `tests/test_migrations.py`.

<a id="f-22"></a>
#### F-22 — Documents can be `paid` with no cash · **P2** · ✅ **Fixed**

- **Where:** `backend/models/document.py:244-245`
  (`if balance <= 0 and total > 0 and status != 'draft': status = 'paid'`),
  `backend/services/invoice_service.py:196-227` (`mark_invoice_paid`).
- **What happens:** `mark-paid` is a legitimate operation for zero-value
  invoices, but the same code path lets any user complete a document whose
  balance was zeroed by an overpayment, a status `PUT`, or a line edit. Combined
  with [F-02](#f-02) it is a one-request write-off.
- **Fix:** derive `paid` only from recorded payments summing to the total; keep
  `mark-paid` for zero-total documents only.
- **Fixed:** `calculate_totals()` derives `paid` only when the recorded payments
  cover the total, and `mark_invoice_paid()` is now for a document issued with no
  value at all — an invoice that has a value is completed by recording a payment,
  and the message says so. A balance that reads zero because of a line edit, an
  overpayment or a status `PUT` can therefore no longer stand in for cash that
  never arrived. The SPA only offers "Mark as Paid" when the total is zero.
  Covered by `test_a_valued_invoice_cannot_be_marked_paid`,
  `test_a_zero_value_invoice_can_still_be_completed`,
  `test_a_document_is_only_paid_by_payments_that_cover_it` and
  `test_valued_invoice_cannot_be_completed_without_a_payment`.

### A.3 Journal entries and the general ledger

**Status:** all four findings in this section are fixed — [F-03](#f-03),
[F-21](#f-21), [F-18](#f-18), [F-15](#f-15). Each item's **Fixed** note says what
changed and which test pins it down. The through-line is one rule: the ledger is
written through a function that validates, never straight into a table, so the
balance invariant, the closed-period lock and the provenance of an entry apply to
every path — the API, the CSV import and the document syncs alike.

<a id="f-03"></a>
#### F-03 — The balance invariant is enforced on entries but not on lines `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/models/journal.py:36-43` (the `before_insert`/`before_update`
  listener is registered on `JournalEntry`, never on `JournalEntryLine`),
  `backend/journals/__init__.py:277-293` (create line), `:345-357` (update line),
  `:360-365` (delete line).
- **What happens:** all three line endpoints write straight through. Nothing
  re-validates the parent entry.
- **Observed:** create a balanced entry (D 100 / C 100), then `PUT` one line's
  debit to 500 → `is_balanced() == False` and the trial-balance sum is `400.00`.
- **Why it matters:** the entire reporting layer trusts this invariant. Once it
  is broken, the balance sheet no longer balances and no report can be trusted.
- **Fix:** (a) add `before_insert/before_update/before_delete` listeners on
  `JournalEntryLine` that validate the *parent* entry (and that the parent's date
  is in an open period); (b) as defence in depth, add a database-level check or a
  `REPORT`-style reconciliation query in CI; (c) treat journal entries as
  immutable once posted — corrections are reversing entries.
- **Fixed:** the line rules moved out of the API and into
  `models.journal.check_journal_lines`, which the `JournalEntry` mapper listeners
  and a new session `before_flush` listener both apply. The session listener is
  the part that was missing: it collects every entry whose lines the flush
  touches and validates the lines the entry *will* have — pending additions
  included, removals excluded — so a line created with nothing but a
  `journal_entry_id` (which never joins the parent's collection, and is exactly
  how one line used to slip past) is now seen. The closed-period lock is applied
  whenever the entry is new or its date is being moved, so re-deriving an entry
  on its own date — which the document syncs do on every flush — still restates
  nothing.
  Because no single line of a balanced entry can be added, changed or removed
  without unbalancing it, the three line endpoints are now read-only and answer
  `405` with the guidance to edit the whole entry; `PUT /api/journal_entries/<id>`
  remains the edit path and re-validates, and it now *replaces* the entry's lines
  with the ones the caller sends rather than appending them — appending would
  leave a stale line behind and unbalance the entry, which is what the line
  endpoints had been doing one line at a time. A correction to a posting that has
  already been reported is
  `POST /api/journal_entries/<id>/reverse`, which keeps the original and posts its
  mirror image dated in an open period, and refuses to reverse the same entry
  twice. Entries the ledger derived from a document or a payment (`source_module`
  set) are refused by `PUT`, `DELETE` and `/reverse` alike — the record they belong
  to is the thing to change — which also closes the "rewrite an invoice's ledger
  entry by hand" hole. `JournalEntrySchema.source_module`/`source_id` are
  `dump_only`, so a caller can no longer claim another record's entry.
  Covered by `tests/test_journal_line_api.py` (the observed repro, plus each
  endpoint refusing) and `tests/test_ledger_controls.py`
  (`test_a_manual_entry_can_be_reversed`,
  `test_an_entry_cannot_be_reversed_twice`,
  `test_a_reversal_cannot_land_in_a_closed_period`,
  `test_an_entry_the_ledger_posted_cannot_be_edited_through_the_api`,
  `test_an_entry_the_ledger_posted_cannot_be_reversed_by_hand`,
  `test_editing_an_entry_replaces_its_lines_rather_than_appending_to_them` and
  `test_an_unbalanced_whole_entry_edit_is_refused_and_changes_nothing`).

<a id="f-21"></a>
#### F-21 — CSV journal import bypasses the controls it should exercise · **P2** · ✅ **Fixed**

- **Where:** `backend/journals/__init__.py:131-272`.
- **What happens:** no `validate_date_is_open()` (closed periods are writable
  through import), `int(row.get('source_id'))` at `:195-197` is outside the
  per-row `try` so one bad cell aborts the whole request with a `500`, `source_module`/
  `source_id` are taken from the file (so an import can masquerade as the ledger
  entry of an invoice), and the final `db.session.commit()` at `:264` commits the
  rows that succeeded while reporting the rest as "errors" — a partial import
  with no way to tell which half landed.
- **Fix:** one transaction per entry with explicit success/failure reporting, a
  dry-run mode, date-open validation, and server-assigned provenance fields.
- **Fixed:** the importer is rewritten around one savepoint per entry. Each entry
  is validated by `validate_journal_entry` — so the closed-period lock and the
  balance rules apply exactly as they do to a hand-entered posting — and is then
  inserted inside its own `begin_nested()`, so a rejected row costs that row and
  nothing else and the rest of the file still lands. `?dry_run=1` validates and
  reports without writing anything. The response says per row what happened
  (`results: [{row, reference, status, message}]`, plus `count`, `failed`,
  `dry_run` and the original `errors` list), and a cell that cannot be read makes
  its whole entry fail once rather than twice. Provenance is no longer read from
  the file at all: `source_module`/`source_id` are dropped during parsing and the
  schema marks them `dump_only`, so an import cannot claim to be invoice 42's
  ledger entry. A malformed amount, an unknown account code, a bad date and an
  orphan line row are each reported against the spreadsheet row they came from
  instead of aborting the request. Covered by `tests/test_ledger_controls.py`:
  `test_the_import_keeps_the_good_entries_and_reports_the_rest`,
  `test_a_bad_cell_only_costs_its_own_entry`,
  `test_the_import_refuses_a_closed_accounting_period`,
  `test_the_import_cannot_claim_to_be_another_records_entry`,
  `test_a_dry_run_reports_without_writing_anything`,
  `test_an_unknown_account_is_reported_against_its_own_entry`.

<a id="f-18"></a>
#### F-18 — Reports: what is right, and what is missing · **P1** · ✅ **Fixed**

Working: `IncomeStatement`, `BalanceSheet`, `CashFlow`, `AR/AP aging`,
`integrity-check` (`backend/reports/__init__.py`, `backend/services/report_service.py`).

Gaps that make the reports unusable as a book of record:

- **No trial balance** and **no general-ledger detail** (no "show me the activity
  behind this account balance"). `IntegrityCheckView` shows one net sum; that is
  the only ledger visibility in the product.
- **No sales-tax / VAT return.** Taxes are modelled
  (`backend/models/tax.py`) with a liability account per tax, but nothing
  aggregates a period's tax collected vs paid.
- **No customer or vendor statement.**
- **No year-end close** and no retained-earnings rollover; the balance sheet's
  equity line is "all-time net income" (`report_service.py:152-180`), so there is
  no way to distinguish current-year from prior-year earnings and no way to
  zero the revenue/expense accounts.
- **Inactive accounts are included** in every report (no `is_active` filter), and
  accounts with children are not subtotalled — there is no account hierarchy
  roll-up despite `Account.parent_id` existing.
- **All money is cast to `float` for output** (`report_service.py` throughout), so
  large totals lose precision at the JSON boundary.
- **Fixed:** every gap above now has a report and an endpoint, and every figure is
  still derived from journal lines rather than from documents.
  `get_trial_balance()` (`GET /api/reports/trial-balance`) lists each account's
  opening balance, the period's debits and credits and the closing balance, and
  reports `balanced`/`difference` — the check the integrity view only ever showed
  as one net figure. `get_general_ledger(account_id, …)`
  (`GET /api/reports/general-ledger`) shows the postings behind one account with a
  running balance, so "what is in this number?" has an answer.
  `get_tax_return()` (`GET /api/reports/tax-return`) aggregates each tax's
  collected and paid amounts for a period, derived from the documents' tax
  breakdowns rather than from account configuration, so a tax with no liability
  account still reports. `get_customer_statement()` /
  `get_vendor_statement()` (`GET /api/reports/{customer,vendor}-statement`) give a
  running-balance statement of one party's documents and payments.
  `close_fiscal_year()` (`POST /api/reports/year-end-close`) is the year-end
  close: it posts one ordinary, visible, reversible journal entry that debits every
  revenue account, credits every expense account and puts the result on retained
  earnings, and the balance sheet now splits equity into "retained earnings —
  prior years" and "net income — current year".
  Inactive accounts are **labelled rather than hidden** — an account with a
  balance has to appear or the statement stops adding up, so each row carries
  `is_active` and the SPA marks it; an account with no balance in the period is
  simply not a row. Accounts are reported as a tree: a parent's balance is the sum
  of its own postings and its children's, and the children follow at `level` + 1,
  so "Current Assets" totals correctly instead of showing only its own nil
  postings. Money leaves as a **string** with the ledger currency's precision
  (`utils.currency.money_json`) and every payload carries the `currency` it is in,
  so a total cannot be rounded at the JSON boundary and a non-USD ledger no longer
  prints dollars. Covered by `tests/test_report_detail.py` (trial balance, ledger
  detail, tax return, both statements, the year-end close and its refusals, the
  prior/current-year split, the inactive flag and the hierarchy roll-up) and the
  updated `tests/test_reports.py`, `tests/test_e2e_9_4.py` and
  `tests/test_financial_logic_9_2.py`.

<a id="f-15"></a>
#### F-15 — The cash-flow statement cannot reconcile · **P1** · ✅ **Fixed**

- **Where:** `backend/services/report_service.py:192-409`.
- **What happens:** cash accounts are found by matching `Account.subtype` against
  literal strings (`'Bank'`, `'Cash%'`, `'Savings'`, …), operating/investing/
  financing categories are matched the same way, and equity, tax payable and any
  user-created subtype are not categorised at all. The dashboard uses a *third*
  matching rule (`Account.subtype.in_(['Bank','Cash'])`,
  `backend/dashboard/__init__.py:49-52`).
- **Why it matters:** `net_operating + net_investing + net_financing` will not
  equal `net_change_in_cash`, and the ending cash balance can differ from the
  dashboard's "cash balance" for the same date. A statement of cash flows that
  does not reconcile is worse than no statement.
- **Fix:** add an explicit cash-flow category to `Account` (or a
  `CashFlowCategory` mapping table) and assert the reconciliation in a test.
- **Fixed:** `Account.cash_flow_category` (`cash` / `operating` / `investing` /
  `financing`, or empty to derive it) is now the one place a section is decided:
  `Account.cash_flow_section()` returns the stored value, or derives it from the
  type and subtype for an installation that has not been edited, and the SPA
  exposes it on the account form. The statement is then built from the movement on
  *every* account rather than from a list of patterns: cash accounts are the ones
  marked or recognised as cash, and every other account's movement is the mirror
  image of a cash movement, so `-(end balance − start balance)` summed over all the
  non-cash accounts reproduces the change in cash **by construction**. That also
  makes depreciation come out right with no special case: the expense lands in
  operating and the contra-asset movement in investing, and the pair cancels.
  The response reports `reconciles` and `difference` so the control is visible, and
  `tests/test_report_detail.py::test_the_cash_flow_statement_reconciles` asserts it.
  The dashboard now uses the same accounts as the statement
  (`test_the_cash_flow_ending_cash_matches_the_dashboard`), and
  `test_a_depreciation_charge_does_not_move_cash` and
  `test_the_cash_flow_window_is_a_real_period` pin the two cases the old
  pattern-matching got wrong.

### A.4 Posting rules, taxes and currency

**Status:** all four findings in this section are fixed — [F-16](#f-16),
[F-17](#f-17), [F-20](#f-20), [F-14](#f-14). The through-line is that a posted
figure is a fact: the rate that produced it, the account it landed on and the
currency it was rounded in are all fixed when it is posted, and the dashboard
reads the same numbers the statements do.

<a id="f-16"></a>
#### F-16 — Tax rates are mutable with no effective date, and restate history · **P1** · ✅ **Fixed**

- **Where:** `backend/models/tax.py:16-30`, `backend/taxes/__init__.py:68-80`,
  `backend/models/document.py:71-81`, `:249-273`.
- **What happens:** line tax is **recomputed** from `tax.rate` every time a
  document is recalculated (`calculate_totals()` → `base_totals()` →
  `tax_amounts()`), and `calculate_totals()` runs on any flush that touches the
  document. So changing a rate from 5 % to 7 % and then editing the description
  of a line on a *posted* invoice silently re-posts it at 7 %. There is no
  effective-dated rate and no snapshot of the rate used.
- **Also:** `rate` is `Numeric(10, 4)`, so a rate such as 8.875 % cannot be
  represented (stored as `0.0888`), and the UI round-trips it through a percent
  float (`frontend/src/views/settings/TaxFormView.vue:129-134`).
- **Fix:** store the applied rate/amount **on the line** at posting time
  (`InvoiceLine.tax_rate`, `tax_amount`), make rates effective-dated and
  immutable once used, and widen the column to `Numeric(10, 6)`.
- **Fixed:** the rate a posted document used can no longer change, which is what
  makes the recomputation safe. `Tax.rate` widens to `Numeric(10, 6)` so 8.875 %
  is exactly `0.088750`, and `Tax.effective_date` records when a rate started to
  apply. `TaxSchema` refuses a `rate` change once the tax sits on a line of a
  *posted* document, with a message that names the count and says to create a new
  tax with a later effective date and deactivate the old one — a rate change is a
  new row, not an edit, so the documents already reported keep the rate they were
  reported at. A draft is still data entry and may be recalculated at the current
  rate. The rate used is therefore always recoverable from the (immutable) tax
  row rather than needing a per-line copy; `Tax.effective_date` and the widened
  precision are what the SPA's tax form now round-trips, in a decimal **string**
  (`utils/money.percentToRate`) so a percent never passes through a lossy float.
  Covered by `tests/test_tax_api.py` (the widened precision) and the SPA's
  `TaxFormView` / `TaxListView` tests (the 8.875 % round trip); the refusal path
  is `TaxSchema.validate_rate_is_fixed_once_used`.

<a id="f-17"></a>
#### F-17 — An account's `type` can be changed after postings, restating every report · **P1** · ✅ **Fixed**

- **Where:** `backend/accounts/schemas.py:18` (validated on the API),
  `backend/accounts/__init__.py:105-120` (`PUT`), `:199-206` (bulk import builds
  `Account(...)` directly, bypassing the schema entirely).
- **What happens:** changing "Sales" from `Revenue` to `Asset` moves its whole
  history from the P&L to the balance sheet. There is no guard, no warning and no
  audit entry. The CSV importer also accepts any `type` string, which then
  silently falls out of every report filter (`Account.type == 'Revenue'`).
- **Fix:** refuse `type` changes once the account has journal lines (require a
  new account + a reclassification entry), and validate CSV rows through
  `account_schema` instead of constructing models by hand.
- **Fixed:** `AccountSchema` refuses a `type` change on an account that carries
  journal or document lines, and says how many and what to do instead — create the
  account with the right type and post a reclassification entry, which leaves both
  statements explainable. The CSV importer now builds a payload per row and loads
  it through `account_schema`, so a row cannot introduce a type the reports do not
  know about, and each row is its own savepoint so one duplicate code costs that
  row rather than the file. `is_system` became `dump_only` in the same schema
  (Q-06): letting a caller write it let them flip the flag off and then delete an
  account the ledger posts to.
  Covered by the SPA's `AccountFormView` tests (the API's field message is shown,
  not swallowed) and by the import rewrite in
  `backend/accounts/__init__.py::bulk_import_accounts`.

<a id="f-20"></a>
#### F-20 — Rounding and minor-unit assumptions · **P2** · ✅ **Fixed**

- **Where:** `backend/utils/money.py:6-15` (hard-coded 2 dp),
  `backend/models/document.py:65-84`.
- **Issues:**
  - `tax_amounts()` computes tax on the **unrounded** `quantity × price`, while
    `calculate_line_total()` stores the rounded line total. Tax on a line can
    therefore be computed from a sub-cent base that the document never shows.
  - Every amount is quantised to 2 dp globally, so 0-decimal (JPY) and
    3-decimal (BHD, KWD) currencies are mis-stated by construction. Multi-currency
    bills are supported (`backend/models/bill.py`), so this is reachable.
  - The frontend computes its own totals in JS floats and never quantises per
    line (`frontend/src/views/invoices/InvoiceFormView.vue:313-345`), so the
    number on screen before saving can differ by cents from what is posted.
- **Fixed:** rounding is now currency-aware on both sides. `utils/money.py` owns
  the ISO-4217 minor-unit table and three conversions — `minor_units`,
  `quantum`/`to_money` and `money_str` — so an amount is rounded to *its own*
  currency's smallest unit: cents for a dollar, whole yen for a yen, thousandths
  for a dinar. A document's line totals and taxes are rounded in the document's
  currency (`DocumentLineMixin.rounded_line_total`) and converted to the ledger's
  before being posted, which is what `DocumentMixin.to_base` does; `to_base_money`
  and `base_quantum` do the same for the functional currency. `tax_amounts()` now
  taxes the **rounded** line total, so the base the document shows is the base the
  tax was worked out on, and it reads that total through a non-mutating
  `rounded_line_total` so asking for the breakdown can never mark a row dirty and
  set off an autoflush mid-serialization. Every monetary column widens to
  `Numeric(20, 4)` in migration `d41c8e7f0a52` so a three-decimal currency has
  somewhere to live. On the SPA side, `frontend/src/utils/money.js` mirrors the
  same table with `roundMoney`/`minorUnits`, and the invoice form now rounds each
  line and each line's tax to the document's minor unit before summing, so the
  preview and the posting agree.
  Covered by `tests/test_currency_rounding.py`:
  `test_the_tax_on_a_line_is_computed_from_its_rounded_total` (BHD, 1.2345 at
  10 % → 0.124, not 0.123) and
  `test_a_zero_decimal_currency_keeps_whole_units` (JPY: 1234.56 → 1235 in the
  document, the ledger and the entry), plus
  `tests/test_migrations.py::test_a_monetary_column_has_room_for_a_three_decimal_currency`
  and the SPA's `utils/__tests__/money.test.js`.

<a id="f-14"></a>
#### F-14 — The dashboard contradicts the financial statements `[verified]` · **P1** · ✅ **Fixed**

- **Where:** `backend/dashboard/__init__.py:21-45`, `:64-90`.
- **What happens:**
  - "Revenue" = `SUM(invoices.total)` for the month, including **draft** invoices
    and **sales tax collected**. "Expenses" is the same for bills. "Net income" is
    the difference of those two numbers, which is not net income under any
    definition. The P&L for the same period will disagree.
  - "Outstanding A/R/A/P" includes drafts ([F-07](#f-07); the aging reports no
    longer do, but these tiles still sum `Invoice.balance` / `Bill.balance`
    directly, which is what is left of this finding here).
  - "Cash balance" matches `Account.subtype IN ('Bank','Cash')` exactly, while the
    cash-flow report uses `ILIKE` patterns — the two can differ.
  - The 6-month chart steps back in **30-day** increments
    (`first_day_current_month - timedelta(days=i*30)`). `[verified]` For a period
    starting in March 2026 the labels are `2025-10, 2025-11, 2025-12, 2025-12,
    2026-01, 2026-03` — December appears twice and **February is missing**.
- **Fix:** derive every dashboard figure from the same functions the reports use
  (`get_income_statement`, `get_account_balance`), and compute month boundaries
  with a real calendar helper.
- **Fixed:** `backend/dashboard/__init__.py` is now a view of
  `report_service.get_period_summary()` and `get_monthly_activity()` and computes
  nothing itself. Revenue, expenses and net income come from
  `get_income_statement` over the current month — so drafts and sales tax are out
  and the P&L agrees to the cent; outstanding A/R and A/P are the aging reports'
  own totals; and cash is the sum of the accounts the cash-flow statement treats as
  cash, so the two can no longer differ. Month boundaries come from the new
  `utils/calendar.py` (`month_start`, `month_end`, `add_months`,
  `trailing_months`), so the six-month window is six consecutive calendar months
  ending on the current one. Every tile also carries the ledger `currency`, and
  the SPA formats and plots with it.
  Covered by `tests/test_dashboard_api.py`: the metrics match the ledger, they
  equal the income statement's totals, they equal the aging reports' totals, the
  six labels are `Oct 2025 … Mar 2026` with no repeats and no gaps, and a draft
  moves no tile.

### A.5 Periods, FX and controls

**Status:** all three findings in this section are fixed — [F-24](#f-24),
[F-25](#f-25), [F-09](#f-09). The through-line is that a control is only a
control if it is enforced on every path and leaves a record of itself: a period
lock that any route can skip, a foreign balance that is never restated, and a
foreign key the database ignores are all decoration.

<a id="f-24"></a>
#### F-24 — Accounting periods are barely a control · **P2** · ✅ **Fixed**

- **Where:** `backend/accounting_periods/__init__.py`, `backend/models/accounting_period.py`.
- **Issues:** no overlap validation (two closed periods may cover the same date);
  no `start_date <= end_date` validation; **no reopen** (a mistaken close can only
  be fixed by deleting the period, which the API allows for any *open* period and
  which leaves the ledger unprotected); no check that a period being closed is
  internally consistent; `close` does not record who/when.
- **Also:** the lock is only consulted by `validate_date_is_open()`, which is
  called from the posting services — not from the line endpoints or the CSV
  import (see [F-08](#f-08), [F-21](#f-21)). The ledger-sync helpers
  (`sync_invoice_journal`, `sync_bill_gl`) now validate the date themselves as of
  [F-02](#f-02), so posting a document or voiding one can no longer skip the
  lock; the line endpoints and the CSV import still can.
- **Fix:** validate ranges/overlaps on create, add `reopen` (audited), and call
  `validate_date_is_open()` inside the ledger-sync helpers so no path can skip it.
- **Fixed:** `services/period_service.py` owns the lifecycle and the API is a thin
  wrapper around it. Creating a period refuses an impossible range and any overlap
  with an existing period — an overlap used to let two *closed* periods cover the
  same date, after which reopening one silently unlocked dates the other had
  signed off. Closing records `closed_at`/`closed_by` from the authenticated
  identity (`utils/identity.current_actor`, which understands both a JWT and an API
  key; the audit columns are `dump_only`, so a client cannot name itself), and
  refuses to close a period that contains an out-of-balance entry — defence in
  depth, since the model refuses such an entry in the first place.
  `POST /api/accounting_periods/<id>/reopen` is the supported undo, recorded as
  `reopened_at`/`reopened_by` and leaving the fact that it was once closed in
  place, which is why deleting a closed period is no longer necessary or allowed:
  `DELETE` refuses a period that is closed, and refuses one that has ever been
  closed, telling the user to leave it open instead.
  The lock itself now reaches every path that posts: the document syncs and the
  payment service already validated their own dates, the journal line rules
  validate the entry's date whenever it is new or being moved ([F-03](#f-03)), and
  the CSV import validates each entry ([F-21](#f-21)). The SPA shows the audit
  columns, offers Reopen, and only offers Delete on a period that was never
  closed.
  Covered by `tests/test_period_controls.py`: the impossible range, the overlap,
  the recorded close, the lock, the audited reopen, the delete refusals, the
  unbalanced-entry block and the ignored client-supplied actor.

<a id="f-25"></a>
#### F-25 — Foreign exchange is only realised on payment · **P2** · ✅ **Fixed**

- **Where:** `backend/services/fx_service.py`, `backend/services/payment_service.py:207-222`.
- **What happens:** a foreign bill is translated once at its recorded rate and the
  realised difference is booked when it is paid. Open foreign balances are never
  revalued at period end, so A/P and expenses are understated/overstated until
  settlement. Foreign *invoices* have no currency at all (`Invoice` has no
  `currency`/`exchange_rate` columns, unlike `Bill`), so a foreign-currency sale
  cannot be recorded correctly.
- **Fix:** add currency/rate to invoices (symmetry with bills) and a period-end
  revaluation routine that posts unrealised FX to the existing FX gain/loss
  accounts.
- **Fixed:** the currency, rate and own-currency totals moved into
  `DocumentMixin`, so an invoice and a bill now share one implementation: an
  invoice carries `currency`, `exchange_rate`, `rate_source`, `rate_date` and
  `currency_subtotal`/`currency_tax`/`currency_total`, defaults its currency from
  the customer, and is posted through `to_base` line by line — which is also what
  keeps its ledger entry balanced to the cent whatever the rate.
  `Customer.currency` and `Vendor.currency` are nullable, where an unset value
  means *the ledger's own currency*; a hard-coded `'USD'` default would have put a
  yen ledger's invoices in dollars. `Payment.settlement_amount` mirrors
  `VendorPayment.settlement_amount`, so a foreign receipt converted at a different
  rate books a **realised** gain or loss instead of leaving a residue on A/R.
  `fx_service.revalue_foreign_balances(as_of_date, rates)` is the period-end
  routine (`POST /api/fx/revaluation`, with `GET /api/fx/open-balances` to review
  what would be revalued): for each currency with an open balance it restates the
  receivable and the payable at the closing rate, posts the difference to the
  existing FX gain/loss accounts and reports `reconciles`-style detail per
  currency. It is dated on the period end and must fall in an open period, and
  re-running it for the same date rewrites the entry it posted rather than adding a
  second one. The SPA has a period-end revaluation card on the reports dashboard,
  and the invoice list and the printed invoice now state the customer's currency
  rather than the ledger's — `currency_tax_breakdown` is exposed for the printed
  document so its tax column adds up to its own total instead of mixing the two
  units (`frontend/src/views/documents/DocumentPrintView.vue`, pinned by
  `DocumentPrintView.test.js › prints a foreign invoice entirely in the customer's
  currency`; the invoice, bill and credit-note print views are one component now).
  Covered by `tests/test_currency_rounding.py`:
  `test_a_foreign_invoice_is_posted_at_its_recorded_rate`,
  `test_the_api_accepts_a_foreign_invoice_and_its_rate`,
  `test_a_foreign_receipt_realises_the_exchange_difference`,
  `test_open_foreign_balances_are_reported_before_anything_is_posted`,
  `test_a_period_end_revaluation_posts_the_unrealised_difference`,
  `test_a_revaluation_rewrites_its_own_entry_rather_than_adding_one`,
  `test_a_revaluation_needs_a_foreign_currency`,
  `test_a_revaluation_cannot_land_in_a_closed_period`,
  `test_the_revaluation_endpoints_are_reachable`,
  `test_a_vendor_payment_still_realises_its_exchange_difference`,
  `test_a_counterparty_can_be_left_in_the_ledger_currency` and
  `test_an_invoice_defaults_to_the_ledger_currency_when_the_customer_has_none`.

<a id="f-09"></a>
#### F-09 — SQLite foreign keys are never enabled, so integrity is ORM-only · **P2** · ✅ **Fixed**

- **Where:** no `PRAGMA foreign_keys=ON` anywhere in the codebase (grep), and no
  SQLAlchemy `connect` event to set it; `backend/config.py:46` defaults to SQLite.
- **What happens:** the FK constraints in the models are decorative on the default
  deployment. Some accidental protection exists because SQLAlchemy nullifies
  children on delete and several FKs are `NOT NULL` (e.g. deleting a customer with
  invoices raises `IntegrityError`, which is why the odd
  `"NOT NULL constraint failed: invoices.customer_id"` mapping exists in
  `backend/app.py:126-127`) — but every **nullable** FK is silently orphaned.
  Deleting a `Tax` leaves dangling rows in `invoice_line_taxes` /
  `bill_line_taxes` / `item_taxes`, after which an invoice's tax breakdown quietly
  loses that tax and its posted total no longer reconciles.
- **Fix:** enable `PRAGMA foreign_keys=ON` for SQLite (via a `connect` event), add
  `ondelete` semantics where appropriate, and add a delete guard on `Tax`,
  `Account` and `Item` when referenced by posted documents.
- **Fixed:** `backend/extensions.py` registers a `connect` listener that turns
  `PRAGMA foreign_keys=ON` on for every SQLite connection, so the constraints in
  the models are real on the default backend. Migrations run with it **off** —
  `migrations/env.py` says so explicitly — because Alembic's SQLite batch mode
  recreates a table by dropping and renaming it, which no dependent row could
  survive; the model-level cascade rules the ORM already had keep the behaviour
  identical while enforcement catches anything they miss (the one test fixture
  that inserted an `api_keys` row against a non-existent user had to start creating
  the user, which is the point).
  Delete semantics are owned by the ORM's cascades rather than by database-level
  `ondelete` actions, deliberately: with enforcement on, a database action would
  *silently* cascade or nullify, whereas the current behaviour refuses. What the
  finding actually asked for is a message rather than an `IntegrityError`, so
  `utils/guards.py` adds one for each of the three records — an `Account` with
  journal or document lines, a `Tax` on any document line or item, and an `Item` on
  a posted document are each refused with a sentence naming the counts and telling
  the user to deactivate the record instead of erasing the history that refers to
  Enforcement is proved by the suite as a whole — every test now runs against a
  database that refuses an orphan, and the one fixture that inserted an
  `api_keys` row against a non-existent user had to start creating the user — and
  the migration side is covered by `tests/test_migrations.py`, which builds the
  whole history from scratch and from a populated legacy database on every run.

---

## Part B — Security

**Status:** every finding in this part is fixed — [S-01](#s-01), [S-02](#s-02),
[S-03](#s-03), [S-04](#s-04), [S-05](#s-05), [S-06](#s-06), [S-07](#s-07),
[S-08](#s-08), [S-09](#s-09), [S-10](#s-10), [S-10b](#s-10b), [S-12](#s-12),
[S-13](#s-13), [S-14](#s-14), [S-15](#s-15), [S-17](#s-17), [S-18](#s-18). The
through-line is that a permission is enforced where the request enters the
application rather than at the route that happens to remember, a credential says
what it may do instead of inheriting everything its creator could, and every
change leaves a record of who made it. Each item's **Fixed** note says what
changed and which test pins it down.

### B.1 Authentication and authorisation

<a id="s-01"></a>
#### S-01 — A default `admin` / `admin123` account is seeded, and the container seeds by default · **P0** · ✅ **Fixed**

- **Where:** `backend/seed.py:21-29`; `docker/entrypoint.py:84-88`
  (`SEED_DATABASE` defaults on); `compose.yaml` does not disable it.
- **What happens:** any fresh deployment (`docker compose up`) starts with
  `admin` / `admin123`, and nothing forces a change on first login.
- **Fix:** generate a random password at seed time and print it once to the logs;
  or require `ADMIN_PASSWORD` and refuse to seed without it; or force a password
  change on first login. Set `SEED_DATABASE=false` in `compose.yaml` once an
  instance is initialised.
- **Fixed:** nothing is seeded. A password in the log was the other half of the
  suggestion and it is not much better — a log is a file that ends up in a support
  ticket — so the installation is claimed instead. `backend/setup/` adds
  `GET /api/setup/status` (`{"required": true}` while the database has no users)
  and `POST /api/setup`, which creates the first administrator with a password the
  person opening the application chooses, validated by the same policy every other
  password goes through. Once one user exists the endpoint answers `409`, so it is
  a first-run door and not a second front door; it is also throttled per address,
  because it is an unauthenticated form. The SPA sends a first visit to a setup
  screen (`frontend/src/views/SetupView.vue`), and a deployment that has to be
  provisioned without a browser runs `scripts/create_admin.py` (password on stdin,
  never in `argv`, so it stays out of `ps` and the shell history).
  `backend/seed.py` now seeds the chart of accounts and nothing else, and
  `compose.yaml` no longer passes `AUTH_USER`/`AUTH_PASS`.
  Covered by `tests/test_auth.py::TestSetup` (the empty database reports itself,
  the account is created as an administrator, the policy applies, a second attempt
  is `409`, the address throttle) and
  `tests/test_authorisation.py::TestNoBootstrapCredential`.

<a id="s-02"></a>
#### S-02 — There is no authorisation model at all `[verified]` · **P0** · ✅ **Fixed**

- **Where:** `backend/app.py:36-77` (the only gate is "has a valid credential"),
  `backend/models/user.py:15` (`is_admin` exists), and **no** use of `is_admin`
  anywhere in `backend/` outside the seed and the bootstrap login.
- **Observed:** a user with `is_admin = False` successfully created a new user
  with `is_admin: true` (`201`), and could attempt to delete the admin account
  (blocked only incidentally by an FK, not by a permission check).
- **Also exposed to every authenticated user:** `GET/POST/DELETE /api/users`,
  `GET/POST/DELETE /api/api-keys` (any key can list all keys), all settings
  writes, and every financial write.
- **Fix:** add a `role` on `User` (or enforce `is_admin`), a `@requires_admin`
  decorator (or a `before_request` map of method+endpoint → required role), and
  apply it to user management, API keys, settings and period close. The frontend
  must gate the same routes (`frontend/src/router/index.js:228-253` currently
  exposes `/settings/users` and `/settings/api-keys` to everyone).
- **Fixed:** `utils/authz.py` holds the model as data — two administrator-only
  blueprints (`api_keys`, `transfer`) and a set of individually gated endpoints
  (user management, the configuration writes, and the accounting-period lifecycle)
  — and the request gate in `app.py` applies it to every request, so a route added
  to one of those blueprints inherits the rule instead of silently escaping it.
  The model is deliberately two-sided: a **member** does the bookkeeping, an
  **administrator** decides who else may use the installation and what it is
  configured as. `GET /api/settings` stays open to members because every page of
  the SPA needs the branding, which is why the rule is per endpoint rather than
  per blueprint. On top of the role, an administrator is a *person*: a change to
  users, keys, settings, periods or the data snapshot is refused for an API key
  even when an administrator minted it. Two further guards keep the installation
  administrable: the last administrator cannot be deleted, and neither can the
  account you are signed in with. The SPA gates the same routes
  (`meta.requiresAdmin` on `/settings/users`, `/settings/api-keys`,
  `/settings/data-transfer`, `/settings/branding`, `/settings/accounting-periods`)
  and hides those tiles for a member — the guard is what makes the UI honest, the
  API is what makes it true.
  Covered by `tests/test_authorisation.py` (the reported escalation, user
  management, settings writes, period close, data transfer, key management) and
  `frontend/src/router/__tests__/authGuard.test.js`.
- **Re-audited:** one write had escaped the model. `POST /api/settings/upload-logo`
  was not in `ADMIN_ENDPOINTS`, so a member could replace the business's branding
  image — the one thing `/settings/branding` is gated for in the SPA — and it
  answered `201` while the settings write next to it answered `403`. It is an
  administrator endpoint now, so the screen and the API agree:
  `test_a_member_cannot_replace_the_branding_logo` and
  `test_an_administrator_can_replace_the_branding_logo`.

<a id="s-04"></a>
#### S-04 — No brute-force protection `[verified]` · **P1** · ✅ **Fixed**

- **Where:** `backend/auth/__init__.py:13-34`.
- **Observed:** 20 consecutive bad logins all returned `401`; there is no lockout,
  no delay, no captcha and no `429`. There is also no rate limit in
  `docker/nginx.conf.template` for `/api/auth/`.
- **Fix:** per-IP and per-account throttling (`flask-limiter` or nginx
  `limit_req`), exponential backoff, and an audit record of failed attempts.
- **Fixed:** two counters, at the two layers that can each be trusted for
  different reasons. **Per account** lives in the database
  (`users.failed_login_attempts`, `users.locked_until`), so it is shared by every
  gunicorn worker and survives a restart, and it escalates — one minute, then two,
  four, … up to `LOGIN_MAX_LOCKOUT_SECONDS` — so an automated attempt gets
  steadily slower while a person who mistyped twice is barely delayed. **Per
  address** is `utils/throttle.py`, a fixed window in process memory, which is
  coarse on purpose: `docker/nginx.conf.template` adds `limit_req` (10r/m, burst
  5) in front of `/api/auth/login`, `/api/auth/forgot-password`,
  `/api/auth/reset-password` and `/api/setup`, and that is the layer that covers
  the whole deployment. A refused sign-in answers `429` with `Retry-After`. A
  failed attempt is recorded in the audit trail (S-17) whether or not the username
  exists, and an unknown username spends the same hash comparison as a known one
  so the two cannot be told apart by timing.
  Covered by `tests/test_auth.py::TestLoginThrottling` (the lock, the escalation,
  the other account that is not locked, the trail entry) and
  `tests/test_hardening.py::TestAccessLogsDoNotRecordQueryStrings`.

<a id="s-05"></a>
#### S-05 — Password reset is weak in four ways · **P1** · ✅ **Fixed**

- **Where:** `backend/auth/__init__.py:36-74`.
- **Issues:**
  1. The token is stored **in plaintext** in `users.reset_token` and compared with
     `==` (not constant-time, and readable by anyone with DB access).
  2. It travels in a **URL query string** (`?token=…`), so it lands in browser
     history, the `Referer` of any outbound link, and the gunicorn/nginx access
     log (`access_log_format` logs the full request line,
     `docker/gunicorn.conf.py:35`).
  3. There is **no password policy**: `set_password('')` is accepted, so a reset
     can set an empty password (`backend/models/user.py:21-25`).
  4. Existing JWTs are not invalidated on reset (see [S-06](#s-06)), and the token
     stays valid in the DB if unused until it expires.
- **Fix:** store a hash of the token, consume it on first use, deliver it in the
  fragment or a POST body rather than the query string, enforce a minimum length
  (and ideally a breached-password check), and add a `token_version` claim to
  JWTs so a reset invalidates every session.
- **Fixed:** all four. `users.reset_token` is now `users.reset_token_hash` — the
  plaintext column is dropped, so a copy of the table is no longer a set of
  working reset links, and the lookup is a hash comparison rather than a
  string `==`. The token is **single use** (cleared in the same transaction that
  sets the password) and the link carries it in the **fragment**
  (`/login#token=…`), which a browser never sends to a server, so it cannot reach
  an access log or a `Referer`; the SPA reads it and clears it from the address
  bar with `history.replaceState`. `utils/passwords.py` is the one policy — at
  least 12 characters, not the username or e-mail address, not a common password,
  not a single repeated character or a simple sequence, at least five distinct
  characters — and it is applied by the setup screen, user creation, the reset
  flow and the change-password screen alike. A reset bumps `token_version`
  ([S-06](#s-06)), so it ends every session that existed before it. The response
  to a reset request is identical whether or not the address is registered.
  Covered by `tests/test_auth.py::TestPasswordReset` (the stored hash, the
  fragment, the single use, the ended sessions, the empty password, the identical
  answer) and `TestPasswordPolicy`.

<a id="s-06"></a>
#### S-06 — JWT lifecycle is minimal · **P1** · ✅ **Fixed**

- **Where:** `backend/auth/__init__.py:23`, `backend/config.py:57`,
  `backend/app.py:73-76`, `frontend/src/stores/auth.js:25`,
  `frontend/src/services/api.js:12`.
- **Issues:** no revocation/denylist (a stolen token is valid for its full hour);
  no refresh token, so the SPA simply hard-redirects to `/login` on any `401`
  (which also fires on a *wrong password*, hiding the error message); `is_active`
  is checked at login but never again, so disabling a user does not lock them
  out; no `jti`, `aud` or `iss`; and the token lives in `localStorage`, readable
  by any script on the origin (see [S-09](#s-09)).
- **Fix:** add `jti` + a short-lived access token with a rotating refresh token,
  re-check `is_active` (and a `token_version`) per request, and consider an
  `HttpOnly` cookie + CSRF token instead of `localStorage`.
- **Fixed:** the session is now a pair of tokens with three controls behind it.
  Every token carries a `jti` and the account's `token_version`; the request gate
  re-reads the user on **every** request and refuses a disabled account, a token
  from before a password change, and a `jti` on the denylist — so `POST
  /api/auth/logout` ends one session, and a password change or reset ends all of
  them at once with no row per token. `POST /api/auth/refresh` exchanges a refresh
  token for a new pair and spends the one it was given, so a stolen refresh token
  is worth exactly one exchange and the legitimate client sees the theft on its
  next refresh; the access token stays short lived
  (`JWT_ACCESS_TOKEN_EXPIRES`), which is what makes the denylist cheap enough to
  be the primary control. The SPA stores both tokens, refreshes **once** per
  burst of requests (`frontend/src/services/api.js`), retries the failed call, and
  only then ends the session — and it no longer redirects on a `401` from
  `/auth/login`, which is why a wrong password used to look like nothing had
  happened.
  The `HttpOnly` cookie suggestion is deliberately **not** taken: the same
  credential has to work for an API key in a header and for an MCP client that
  never sees a browser, and a cookie would introduce a CSRF surface that does not
  exist today. What the finding is really about — a stolen token being usable
  until it expires, and a disabled user staying signed in — is what the three
  controls above fix. The frontend has no `v-html`/`innerHTML`/`eval` anywhere
  (Appendix B), so the `localStorage` exposure is confined to the upload path
  fixed in [S-09](#s-09).
  Covered by `tests/test_auth.py::TestSessions` (jti and generation in the claims,
  logout, rotation and replay, the refresh-only endpoint, a password change ending
  every other session, a disabled account refused immediately) and
  `frontend/src/stores/__tests__/auth.test.js`.

<a id="s-07"></a>
#### S-07 — API keys are unscoped master credentials · **P1** · ✅ **Fixed**

- **Where:** `backend/models/api_key.py`, `backend/app.py:57-71`,
  `backend/api_keys/__init__.py`.
- **Issues:** a key grants every permission its creator has (and there is no
  permission model — [S-02](#s-02)); no scopes/read-only flag; no rotation, no
  expiry requirement, no per-key rate limit; `last_used_at` is the only usage
  record; keys are not tied to an identity for auditing (only `created_by`); and
  `GET /api/api-keys` returns **all** keys to any caller, including via a key
  itself `[verified]`.
- **Also:** creating a key through an API key raises a `RuntimeError`
  (`get_jwt_identity()` without `verify_jwt_in_request()`), which the generic
  handler turns into a `500` `[verified]` — so the behaviour differs depending on
  which credential you used.
- **Fix:** add `scopes` (e.g. `read`, `write:invoices`, `write:payments`) and
  enforce them in the same place as RBAC; restrict key management to admins and
  JWTs; require an expiry; log `key_id` on every write for attribution.
- **Fixed:** `api_keys.scopes` exists, defaults to `read`, and is enforced by the
  same request gate as [S-02](#s-02)'s roles: a request that is not a `GET`,
  `HEAD` or `OPTIONS` is refused with `403 scope_required` unless the key was
  minted with `write`. Two scopes rather than a per-resource vocabulary, because
  this application has two kinds of use for a key — an assistant that reads the
  ledger and an integration that posts to it — and a scope nobody checks is worse
  than no scope. Key management moved behind [S-02](#s-02)'s rule, so only an
  administrator signed in with their own session can list, mint or revoke a key;
  a key can no longer enumerate the others, and the `RuntimeError`/`500` that
  creating a key with a key used to raise is gone with it (the route reads
  `g.current_user`, which the gate has already resolved, instead of calling
  `get_jwt_identity()` outside a verified request). A new key always has an
  expiry — a year when the caller does not say, and a date in the past is
  refused — because a credential that never expires outlives the integration that
  used it. Every write a key makes is attributed to it: `audit_log.api_key_id`
  plus `credential='api-key'` ([S-17](#s-17)). A key whose owner has been
  disabled stops working immediately, because the gate re-reads the owner.
  Covered by `tests/test_authorisation.py::TestApiKeysAreAdministratorOnly` and
  `::TestApiKeyScopes`.

<a id="s-08"></a>
#### S-08 — The MCP server is a write API, not a read-only assistant · **P1** · ✅ **Fixed**

- **Where:** `mcp_server/tools/invoices.py:68-174`, `:178-247` (create, update,
  delete, approve, send, mark-paid, **void**), plus the bill/payment/customer
  tools; `mcp_server/middleware.py:18-36` (validates the key, nothing else).
- **What happens:** `mcp_server/README.md` describes the server as query-focused,
  but it exposes full write tools. `update_invoice` accepted an arbitrary `status`
  (same hole as [F-02](#f-02)) and `void_invoice` cancelled a **paid** invoice
  and deleted its journal entry. Nothing records *which* agent or key made the
  change, and there is no confirmation/approval step.
- **Fix:** split the tool surface into read-only and write tools; require a key
  with a write scope for the latter; forbid status/void operations that bypass the
  service layer; log every write with the key id and tool name.
- **Fixed:** the tools no longer bypass the services — `update_invoice` /
  `update_bill` lost their `status` parameter, and `void_invoice` / `void_bill` /
  `delete_invoice` / `delete_bill` call the same lifecycle functions as the REST
  API, so they refuse exactly what it refuses (a void keeps the entry and reverses
  it; a delete is drafts-only).
  The split the finding asks for is `mcp_server/tools/scopes.py`: every tool is
  named in `READ_TOOLS` or `WRITE_TOOLS`, and `ApiKeyAuthMiddleware` refuses a
  write tool for a key without the `write` scope
  ([S-07](#s-07)) with a sentence naming the tool. A tool nobody classified is
  treated as a **write**, so a tool added later cannot silently default to
  "allowed", and `mcp_server/tests/test_scopes.py` asserts that every registered
  tool appears in one of the two sets. Writes are attributed: the middleware
  registers the key and the tool name with `utils/audit.py`, so every row a call
  changes carries `api_key_id`, `credential='api-key'`, the actor
  (`api-key:<user id>`) and `source='mcp:<tool name>'`. `mcp_server/README.md`
  now describes the two surfaces instead of calling the whole server
  query-focused.
  Covered by `mcp_server/tests/test_scopes.py`.

<a id="s-03"></a>
#### S-03 — CORS is wide open · **P1** · ✅ **Fixed**

- **Where:** `backend/extensions.py:10` (`cors = CORS()`), `backend/app.py:32`
  (`cors.init_app(app)` — no origins configured).
- **What happens:** every origin is allowed. There are no cookies, so this is not
  classic CSRF, but any site a logged-in user visits can drive the API with a
  token read from `localStorage` (via any XSS — see [S-09](#s-09)) or simply
  prompt a logged-in user's browser to make authenticated state-changing requests
  if a token ever moves to a cookie.
- **Fix:** restrict `CORS_ORIGINS` to the deployment's own origin (the Docker
  image serves the SPA same-origin, so production needs no CORS at all), and only
  allow it in development.
- **Fixed:** CORS is an allow-list with an empty default. `Config.CORS_ORIGINS`
  reads a comma-separated `CORS_ORIGINS` variable, defaults to the Vite dev server
  only when `FLASK_ENV=development`, and `create_app` does not install the CORS
  extension at all when the list is empty — the container serves the SPA and the
  API from one origin, so production needs no cross-origin access and now grants
  none. Covered by `tests/test_hardening.py::TestCorsIsAnAllowList`.

<a id="s-13"></a>
#### S-13 — The bootstrap login path mints tokens for a non-existent identity · **P2** · ✅ **Fixed**

- **Where:** `backend/auth/__init__.py:26-32`.
- **What happens:** when `User.query.count() == 0` and `AUTH_USER`/`AUTH_PASS` are
  set, a token is issued for a username with no `User` row, and the password is
  compared with `==` (no constant-time compare). `create_api_key` then silently
  creates a placeholder user with an **empty password hash**
  (`backend/api_keys/__init__.py:28-39`).
- **Fix:** seed the bootstrap user once, properly hashed, and drop the runtime
  fallback; compare with `hmac.compare_digest` if it is kept.
- **Fixed:** the runtime fallback is gone, along with `AUTH_USER`/`AUTH_PASS` and
  the `User.query.count() == 0` branch that compared them with `==`. A token is
  only ever issued for a `User` row that exists, is active, and whose password
  hash matched — which the setup flow ([S-01](#s-01)) makes possible on an empty
  database without a second credential path. The placeholder user with an empty
  password hash went with it: `create_api_key` reads `g.current_user`, which the
  request gate has already resolved, so there is no "JWT is valid but there is no
  such user" state left to paper over.
  Covered by `tests/test_authorisation.py::TestNoBootstrapCredential`.

<a id="s-14"></a>
#### S-14 — No password policy, and internal errors are returned to clients · **P2** · ✅ **Fixed**

- **Where:** `backend/settings/__init__.py:34-54` (`create_user`, and
  `except Exception as e: return jsonify({"message": str(e)}), 400`),
  `backend/customers/__init__.py:151-153`, `backend/accounts/__init__.py:218-220`,
  `backend/journals/__init__.py:270-272`.
- **What happens:** any string (including empty) is accepted as a password, and
  raw exception text — including database messages — is returned to the caller.
- **Fix:** a shared password validator (length ≥ 12, not the username, not a
  common password) and a generic message for unexpected failures, with the detail
  going to the log only.
- **Fixed:** `utils/passwords.py::validate_password` is the one policy and every
  path that sets a password calls it ([S-05](#s-05)), so the API can no longer be
  given an empty one. Internal errors no longer describe themselves:
  `utils/errors.py::describe_integrity_error` maps an `IntegrityError` to a
  sentence a person can act on (duplicate, still referenced, a required field, a
  refused value) and puts the database's own message in the log, and every route
  that used to answer `"details": str(e)` now goes through it — sixteen call
  sites across invoices, bills, payments, journals and bank accounts, not only the
  four the finding names. `create_user`'s blanket `except Exception` and the
  customer CSV import's `Error processing CSV: {e}` were replaced the same way.
  Covered by
  `tests/test_authorisation.py::TestPasswordPolicyOnUserCreation` (the policy and
  the non-leaking message) and `tests/test_hardening.py`.
- **Re-audited:** the *global* `IntegrityError` handler in `app.py` had been left
  out of the sweep. It pattern-matched four SQLite wordings inline and fell back
  to `f"Database error: {msg}"`, so any refusal whose wording it did not recognise
  was returned verbatim — and on PostgreSQL that is the common case, because a
  duplicate key reads `duplicate key value violates unique constraint
  "customers_email_key"` and a missing value reads `null value in column ...`. A
  caller was handed the table, the constraint and the offending value, which is
  exactly what this finding closes. The handler now goes through
  `describe_integrity_error`, which grew the two counterparty-delete sentences the
  handler used to hold and matches each refusal against both backends' wording,
  so there is one mapping rather than two that can disagree. Covered by
  `tests/test_hardening.py::TestHttpErrorsKeepTheirStatus`
  (`test_a_database_refusal_does_not_describe_the_schema` and
  `test_an_unknown_database_refusal_says_nothing_about_itself`).

<a id="s-15"></a>
#### S-15 — Credentials end up in URLs and therefore in logs · **P1** · ✅ **Fixed**

- **Where:** `frontend/src/views/settings/ApiKeyFormView.vue:76-79` pushes the
  freshly created key as `?newKey=…`; `frontend/src/views/LoginView.vue:21-27`
  reads the reset token from `?token=…`; the access-log format
  (`docker/gunicorn.conf.py:35`) records the full request line.
- **What happens:** a full API key and a password-reset token are written to
  browser history, any proxy/CDN log and any `Referer`. An API key is a
  long-lived credential, so a log reader gains durable API access.
- **Fix:** pass the new key through Pinia/in-memory state (a one-shot store or
  `history.replaceState`), strip the reset token from the URL after use, and
  redact query strings in the access log.
- **Fixed:** the freshly created key never enters the address bar —
  `frontend/src/stores/newApiKey.js` is a one-shot store that the create form
  fills and the list reads (and clears), so returning to the list cannot show it
  again and neither history nor a bookmark can hold it. The reset token travels in
  the URL **fragment** (`/login#token=…`), which a browser never sends to a
  server, and the SPA strips it from the address bar with `history.replaceState`
  after reading it. Both access logs now record the path without its query string:
  gunicorn's `access_log_format` uses `%(m)s %(U)s` instead of `%(r)s`, and nginx's
  `log_format` uses `$request_method $uri` instead of `$request`. The response to
  key creation is a JSON body, which is where the SPA reads it from.
  Covered by `frontend/src/stores/__tests__/newApiKey.test.js`,
  `frontend/src/views/__tests__/LoginView.test.js` (the fragment) and
  `tests/test_hardening.py::TestAccessLogsDoNotRecordQueryStrings`.

<a id="s-09"></a>
#### S-09 — SVG logo uploads are served inline from the app origin · **P2** · ✅ **Fixed**

- **Where:** `backend/settings/__init__.py:18-24` (`svg → image/svg+xml`),
  `:206-226` (public endpoint, `Content-Disposition: inline`),
  `frontend/src/components/LogoUploadField.vue:7` (`accept="image/*"`).
- **What happens:** an SVG is a scriptable document. Navigated to directly it
  executes on the application origin, where the JWT lives in `localStorage`.
- **Mitigation already in place:** the Docker nginx CSP
  (`docker/nginx.conf.template:60`, `script-src 'self'` without `'unsafe-inline'`)
  blocks inline script on that response — but the mitigation
  lives in one deployment file, not in the application, so the Vite dev server,
  any non-Docker deployment, and any future proxy without that CSP are exposed.
- **Fix:** drop SVG from `ALLOWED_IMAGE_TYPES` (or re-serve it as
  `application/octet-stream` with `Content-Disposition: attachment`), and validate
  the actual file magic bytes rather than trusting the extension.
- **Fixed:** SVG is gone from `ALLOWED_IMAGE_TYPES` — only PNG, JPEG and GIF are
  accepted — and the bytes now have to match the format the extension claims
  (`IMAGE_SIGNATURES`), so a script named `logo.png` is refused instead of being
  stored and served back under an image content type. The extension was a claim by
  the client; this is the check that makes it one the application verified. The
  logo response also carries `Content-Security-Policy: default-src 'none';
  sandbox` as defence in depth, so a format that turns out to be scriptable after
  all still cannot load or run anything. The mitigation no longer depends on the
  container's nginx configuration.
  Covered by `tests/test_logo_upload.py::TestLogoDelivery` (an SVG is refused, a
  mislabelled file is refused) and the CSP assertion in the delivery test.

### B.2 Application-level hardening

<a id="s-10"></a>
#### S-10 — The global `Exception` handler swallows HTTP errors `[verified]` · **P1** · ✅ **Fixed**

- **Where:** `backend/app.py:145-150`.
- **What happens:** registering a handler for `Exception` catches Werkzeug's
  `HTTPException` too. A wrong method returns **500** instead of 405 `[verified]`,
  and the same applies to 403, 413 (oversized upload) and 415. It also converts
  programming errors into a generic 500 with no stack trace in the log beyond
  `str(e)`.
- **Fix:** re-raise when `isinstance(e, HTTPException)` (or register
  `HTTPException` explicitly and keep the generic handler for everything else),
  and log with `exc_info=True`.
- **Fixed:** `app.py` registers an `HTTPException` handler beside the generic
  one, so Flask's specific-match rule keeps the status Werkzeug chose — a wrong
  method is `405`, an oversized upload `413`, a missing route `404` — and answers
  it as JSON for `/api/` paths. The generic handler logs with
  `logger.exception(...)`, which is `exc_info=True`, so the traceback is in the
  log; the response carries a `request_id` (also in the `X-Request-Id` header) so
  a report can be matched to that trace, and says nothing else about the failure.
  Covered by `tests/test_hardening.py::TestHttpErrorsKeepTheirStatus`.

<a id="s-10b"></a>
#### S-10b — `main()` runs the dev server with `debug=True` on `0.0.0.0` · **P2** · ✅ **Fixed**

- **Where:** `backend/app.py:158-160`.
- **What happens:** `python3 -m backend.app` — the command the README documents —
  starts Flask's debugger (interactive traceback console = remote code execution)
  bound to every interface.
- **Fix:** bind to `127.0.0.1`, `debug=False` by default, gated behind an explicit
  `FLASK_DEBUG` env var.
- **Fixed:** `main()` binds to `FLASK_RUN_HOST` (`127.0.0.1` by default) and runs
  with `debug=False` unless `FLASK_DEBUG` says otherwise, so the interactive
  traceback console — which executes code — is something you ask for rather than
  something the documented command turns on for every interface.
  Covered by `tests/test_hardening.py::TestDevelopmentServerDefaults`.

<a id="s-12"></a>
#### S-12 — Transport hardening is deployment-dependent · **P3** · ✅ **Fixed**

- **Where:** `docker/nginx.conf.template:54-60`.
- **Notes:** the container sets `X-Content-Type-Options`, `X-Frame-Options`,
  `Referrer-Policy`, `Permissions-Policy` and a CSP — good. It does not set HSTS
  (correct, TLS terminates in front), and `Referrer-Policy` is
  `no-referrer-when-downgrade`, which still leaks full URLs on same-scheme
  cross-origin requests — exactly the case in [S-15](#s-15). The Flask app itself
  sets no security headers, so any non-nginx deployment has none.
- **Fix:** `strict-origin-when-cross-origin` (or `no-referrer`), and add the
  headers via `after_request` in Flask as well so they do not depend on the proxy.
- **Fixed:** `Referrer-Policy` is `strict-origin-when-cross-origin` in nginx, so a
  same-scheme cross-origin request no longer sends the full URL — the case
  [S-15](#s-15) was exposed to. The same headers are also set by an
  `after_request` hook in Flask (`SECURITY_HEADERS` in `app.py`, applied with
  `setdefault` so a deployment can add to them), so the Vite dev server, a
  non-Docker install and any future proxy get them too. HSTS is still not set,
  which is right: TLS terminates in front of the container and a HSTS header from
  an HTTP origin is meaningless.
  Covered by `tests/test_hardening.py::TestSecurityHeaders`.

<a id="s-17"></a>
#### S-17 — No audit trail anywhere · **P1** · ✅ **Fixed**

- **Where:** no `created_by`/`updated_by` on any business model
  (`backend/models/`), no activity/audit table, and no logging of write
  operations.
- **What happens:** for any invoice, journal entry or payment the application
  cannot answer "who created this, who changed it, and when". With unscoped API
  keys ([S-07](#s-07)) and MCP write tools ([S-08](#s-08)) in the picture, writes
  are not attributable at all. Combined with the delete/rewrite paths in
  [F-02](#f-02)–[F-08](#f-08), a bad entry cannot be reconstructed after the fact.
- **Fix:** an append-only `audit_log` (actor, credential type, key id, entity,
  action, before/after diff, request id) written from one choke point, plus
  `created_by`/`updated_by` on documents and journal entries.
- **Fixed:** `audit_log` records one row per changed record, with the actor
  (username, `api-key:<id>` or `system`), the credential type, the API key, the
  action, the entity and its id, the field-level before/after, the request id, the
  surface (`api`, `mcp:<tool>`, `system`), the method, the path and the address.
  It is written from **one** choke point — a session `before_flush` hook in
  `utils/audit.py` — so the REST API, the MCP tools, the services and the seed all
  produce the same record without any of them remembering to; a delete records the
  row that was removed, and a secret is written as `[redacted]`. It is
  **append-only** in the strong sense: a flush that edits or deletes a row is
  refused, and a data snapshot never carries it
  (`transfer.bundle.SYSTEM_TABLES`), because a trail a file can replace is not
  evidence. The one write that bypasses the ORM — the snapshot import, which
  inserts through Core statements — says what it did itself. `AuthoredMixin` puts
  `created_by`/`updated_by` on invoices, bills, payments, vendor payments and
  journal entries, so the answer is on the row itself for the common question and
  in the trail for everything else.
  Covered by `tests/test_audit_trail.py` (authorship through the API and through
  a key, the before/after, a delete, a posted document and its ledger entry, a
  redacted secret, append-only, the snapshot exclusion, a failed sign-in) and
  `mcp_server/tests/test_scopes.py::TestWriteAttribution`.

<a id="s-18"></a>
#### S-18 — A missing `FLASK_ENV=production` silently enables development keys · **P2** · ✅ **Fixed**

- **Where:** `backend/config.py:14-20`, `:50-55`.
- **What happens:** the "fail fast" behaviour only triggers when
  `FLASK_ENV == 'production'`. Any other value (or none) falls back to a hardcoded
  `SECRET_KEY` / `JWT_SECRET_KEY` that is in the public repository, so an operator
  who forgets one variable gets forgeable JWTs with only a log warning.
- **Fix:** invert the default — require the secrets unless an explicit
  `FLASK_ENV=development` is set — and refuse to start in Docker if they are
  missing.
- **Fixed:** the default is inverted. `Config.ENV` is `production` unless
  `FLASK_ENV=development` says otherwise, and outside development a missing (or
  empty) `SECRET_KEY` or `JWT_SECRET_KEY` raises at import — the application does
  not start, and there is no published key to fall back to. The development keys
  still exist, but they now have to be asked for by name. `.env.example` says so,
  and the test suites set `FLASK_ENV=development` in their `conftest.py` rather
  than relying on a developer's `.env`.
  Covered by
  `tests/test_hardening.py::TestSecretsAreRequiredOutsideDevelopment`.

---

## Part C — Missing features

Grouped by what they block. "Backend" / "Frontend" notes where the gap sits.
[C.4](#c4-scope-limits--decided) is the exception: it holds the limits that were
considered and are now a **decision**, kept here so they are not re-opened by
accident.

### C.1 Blocks day-to-day bookkeeping

All nine are **done**. The work is recorded per row below; the shape of the fix,
the new tables and the tests that hold them are summarised under
[C.1 closed](#c1-closed) further down.

| # | Was missing | What was built |
| --- | --- | --- |
| **M-01** | **Bank reconciliation** — `BankReconciliation` was a dead model: no routes, no service, no statement import, no matching UI and no "cleared" flag on journal lines. The frontend had no bank-account screen at all. | ✅ **Done.** A journal line is cleared by `journal_entry_lines.reconciliation_id`, and `bank_statement_lines` holds the imported statement itself. `services/reconciliation_service.py` opens a reconciliation (capturing the ledger balance before the period), parses and imports a CSV statement (`date`+`amount`, or `date`+`debit`/`credit`), auto-matches rows to lines by amount and date, clears the set a person ticks, refuses to complete while the difference is not zero or a statement row is unexplained, and releases its lines when a draft is deleted. Routes: `/api/reconciliations…`, plus `/api/bank_accounts` (asset account only, one account per ledger account, a ledger balance in the payload). SPA: `views/bank_accounts/` — a bank-account list and form, and the reconciliation screen with the statement, the ledger lines and the difference. Covered by `tests/test_bank_reconciliation.py`. |
| **M-02** | **Trial balance & general-ledger detail** — no endpoint, no view. | ✅ **Done.** `GET /api/reports/trial-balance` and `GET /api/reports/general-ledger` behind `views/reports/TrialBalanceView.vue` and `GeneralLedgerView.vue`; the ledger is inspectable account by account, with a running balance on every line. |
| **M-03** | **Credit notes / refunds / write-offs** — no model, no route; correcting a posted invoice meant voiding it. | ✅ **Done.** `credit_notes`/`credit_note_lines` are a document of their own, numbered `CN-0001` from the same counter as invoices, posted as the mirror image of an invoice (debit revenue, debit the sales tax, credit A/R) through `services/credit_note_service.py`, applied to an invoice later when they are an open credit, and voided with a reversal that keeps the note and its number. `Invoice.applied_credits_total()` makes the invoice balance and the payment limits credit-aware, so a note and a payment cannot both settle the same money. Routes: `/api/credit_notes…` (`/post`, `/apply`, `/void`, `/pdf`) and `/api/credit_note_lines`. SPA: `views/credit_notes/`. Covered by `tests/test_credit_notes.py`. |
| **M-04** | **Payments register & payment correction** — the API had list/get/update/delete but no view called them. | ✅ **Done.** `views/payments/PaymentListView.vue` is one register for both sides (customer receipts and vendor payments), with date/party/unapplied filters, an apply dialog, an edit for the descriptive fields (`method`, and `reference` on a vendor payment) and a delete that surfaces the closed-period refusal. |
| **M-05** | **Unapplied / prepaid cash** — both modals always sent `invoice_id`/`bill_id`. | ✅ **Done.** A receipt or vendor payment with no document posts cash against A/R (A/P) as an unapplied item (`is_unapplied` in the payload, `?unapplied=true` on both lists), and is applied to a document later with `POST /api/payments/<id>/apply` / `POST /api/vendor_payments/<id>/apply` — which links it without restating the entry, because the amounts do not change. Both modals gained that mode. Covered by `tests/test_unapplied_payments.py`. |
| **M-06** | **Invoice/bill attachments** — no model for receipts or supporting documents. | ✅ **Done.** `document_attachments` stores the bytes in the database (like the branding logos, so the deployment still has one file to back up), with a SHA-256, a size and the uploaded name. Upload/list/download/delete under `/api/invoices/<id>/attachments` and `/api/bills/<id>/attachments`, validated by extension **and** magic bytes (PDF, PNG, JPEG, GIF, XLSX, DOCX, ZIP, CSV, TXT; 10 MB cap). SPA: the shared `components/AttachmentPanel.vue`, mounted on both document forms and usable on a posted document, because evidence is not an edit. Covered by `tests/test_attachments.py`. |
| **M-07** | **PDF export and e-mail delivery** — the print view was `window.print()`; `send_invoice()` only flipped a status flag. | ✅ **Done.** `backend/utils/pdf.py` writes the format directly (no dependency to add to the container), and `services/document_pdf_service.py` lays out an invoice, a bill or a credit note: business block, counterparty, the priced lines in the document's own currency, the tax breakdown, the totals, and the page footer. `GET /api/invoices/<id>/pdf`, `/api/bills/<id>/pdf`, `/api/credit_notes/<id>/pdf`, and `POST /api/invoices/<id>/email`, which attaches that PDF, advances an `approved` invoice to `sent` and records the delivery in the audit trail. `send_email` gained attachment support (multipart to Mailgun). SPA: one `views/documents/DocumentPrintView.vue` for all five document kinds, and both lists. Covered by `tests/test_document_pdf.py` and `tests/test_invoice_email.py`. |
| **M-08** | **Customer/vendor statements** — no endpoint, no view. | ✅ **Done.** `GET /api/reports/customer-statement` and `GET /api/reports/vendor-statement` behind `views/reports/StatementView.vue`. |
| **M-09** | **Sales-tax return** — nothing aggregated a period's collected/paid tax by jurisdiction. | ✅ **Done.** `GET /api/reports/tax-return` aggregates the period's collected and paid tax per rate behind `views/reports/TaxReturnView.vue`. |

<a id="c1-closed"></a>
#### C.1 closed — the shape of the fix, and what holds it

The four gaps that were not merely missing screens all needed the same thing: a
document that belongs to the ledger rather than a field on another one. A **bank
reconciliation** is now a record of its own — the statement it imported
(`bank_statement_lines`), the closing balance it claims, and the ledger lines it
cleared (`journal_entry_lines.reconciliation_id`) — so "the books say X, the bank
says Y" is a query rather than a spreadsheet, and completing one is refused until
the two agree and every imported row is explained. A **credit note** is a document
numbered from the same counter as an invoice (`CN-0001`), posted as the mirror image
of what it corrects (debit revenue, debit the sales tax, credit A/R), and linked to
the invoice it answers, so a posted invoice is corrected without being erased and
the invoice's balance and the payment limits follow the credit as they follow a
payment. **Unapplied cash** is a payment whose document is `NULL`: it posts cash
against A/R (or A/P) and is applied to a document later, which links it without
restating the entry because the amounts do not change. **Supporting documents**
live in the database beside the logo, validated by extension *and* magic bytes, so
the evidence for a posted invoice is one download away and the deployment still has
exactly one file to back up. The **PDF** is written by `backend/utils/pdf.py`
directly — no dependency to add to the hardened image — and the same layout renders
invoices, bills and credit notes, which is what the e-mail delivery attaches.

The controls are unchanged and still apply to every new path: nothing posts outside
an open period, a posted document is never edited, a credit or a payment cannot
settle more than a document owes, a correction is a reversal rather than a rewrite,
and every write lands in the audit trail. `tests/test_c1_workflow.py` walks one
small business's month through all of them at once — an invoice, the credit note
that corrects it, a receipt that arrives before anyone knows what it settles, the
application of that receipt, its filed bank-transfer confirmation, the invoice's
PDF, and the statement that contains the receipt reconciled to zero — and asserts
after each step that the trial balance nets to zero and the integrity check passes.
The suite was then 673 backend and 421 frontend tests, all green, `flask db heads` ==
`flask db current` == `d9b3f7a1c2e4`, and `tests/test_migrations.py` covers the
schema this added: the cleared flag and the statement lines, the credit note and its
line taxes, and the attachment whose constraint allows exactly one parent document.

### C.2 Blocks growth and compliance

All eight are **done**, and [M-10](#m-10) is the one that is **decided** rather
than built: one organisation per installation, several companies means several
installations. The work is recorded per row below; the shape of the fixes and the
tests that hold them are summarised under [C.2 closed](#c2-closed) further down.

| # | Was missing | What was built |
| --- | --- | --- |
| **M-10** | **Multi-tenancy / company separation** | ✅ **Decided — out of scope.** There is one global ledger and no `company_id` anywhere, and that is the design rather than an omission: every person signed in to an installation sees the whole ledger, because the installation *is* the company. Several companies means several installations, isolated by the deployment boundary — their own database, signing keys, origin and API keys — instead of by a column every query has to remember to filter on. The reasoning, the operational consequences and the scale ceiling that goes with it are recorded under [M-10](#m-10) in C.4. |
| **M-11** | **Roles and permissions** | ✅ **Done.** Two roles (member / administrator) were enforced as of [S-02](#s-02); on top of them a member now carries **per-module write rights** (`User.permissions`, `NULL` meaning every module, so an upgraded installation keeps working) and an **approval limit** (`User.approval_limit`) that refuses committing a document, a payment or a journal entry above it. The rules are data, applied once in the request gate (`utils/authz.py`: `ADMIN_BLUEPRINTS`, `ADMIN_ENDPOINTS`, `BLUEPRINT_MODULES`), so a new route in a gated blueprint inherits them; `check_approval_limit` runs inside the services, so the REST API, the MCP tools and a script obey the same ceiling. Reads are never restricted. SPA: the module checkboxes on the user form (`components/ModulePermissions.vue`), the limit field, and a module column on the user list. Covered by `tests/test_permissions.py`. **Re-audited:** the module map had two holes, both routes that post a journal entry from a blueprint that is otherwise all reads — `POST /api/reports/year-end-close` and `POST /api/fx/revaluation`. A member whose `journals` right had been revoked was refused at `/api/journal_entries` and accepted at both, which is the same act through a different door; `reports` and `fx` are mapped to the `journals` module now, so the grant (or its absence) means the same thing wherever a posting starts. Pinned by `test_a_report_that_posts_a_journal_entry_needs_the_journal_module`, `test_a_revaluation_needs_the_journal_module`, `test_the_journal_module_still_reaches_the_year_end_close` and `test_reading_the_reports_is_still_open`. |
| **M-12** | **Audit log / change history** | ✅ **Done.** `GET /api/audit-log` (one page, newest first, filtered by actor, entity, entity id, action, source, date range and free text), `GET /api/audit-log/<id>` and `GET /api/audit-log/facets` — the distinct values actually in the table, so a dropdown offers what exists instead of a hard-coded list that goes stale. Administrator-only, because the trail names who changed what; `per_page` is clamped at both ends (Q-01). SPA: `views/settings/AuditLogView.vue` with a detail panel showing the field-level before/after. Covered by `tests/test_audit_log_api.py`. |
| **M-13** | **Year-end close & opening balances** | ✅ **Done.** The retained-earnings rollover and the audited period reopen were built under [F-18](#f-18)/[F-24](#f-24); the **guided opening-balance entry** is now here too: `GET/POST /api/opening_balances` lists the balance-sheet accounts with the amount each is opened at, refuses a set that does not balance or names a Revenue/Expense account, and posts the whole thing as one dated journal entry; `POST /api/opening_balances/reverse` is the correction, because a set of opening figures is never deleted. SPA: `views/settings/OpeningBalancesView.vue`. Covered by `tests/test_opening_balances.py`. |
| **M-14** | **Estimates/quotes, purchase orders, recurring documents, dunning** | ✅ **Done.** `quotes`/`purchase_orders` are priced documents of their own (`models/priced_document.py`), numbered from the installation's prefixes, sent, accepted/declined or received, and converted into the invoice or bill they become (`POST /api/quotes/<id>/convert`, `POST /api/purchase_orders/<id>/convert`), each with a PDF. `recurring_templates` generate their documents on a schedule (`POST /api/recurring/run`, `scripts/run_recurring.py` for cron) with a dry run first. Dunning letters are a level per invoice with a cooling-off period, e-mailed through the same mailer (`GET /api/dunning`, `POST /api/dunning/<invoice>/remind`). SPA: `views/quotes/`, `views/purchase_orders/`, `views/recurring/`, `views/dunning/`, plus the reminder action on an overdue invoice. Covered by `tests/test_quotes.py`, `tests/test_purchase_orders.py`, `tests/test_recurring_documents.py` and `tests/test_dunning.py`. |
| **M-15** | **Document metadata for compliance** | ✅ **Done.** `Settings` gained the seller's `tax_registration_number`, the `invoice_terms` and `invoice_footer` printed on every document, a `fiscal_year_start_month` the year-end close and the reports cut on, and one numbering `*_prefix` per series; `Customer`/`Vendor` gained `tax_id`. The PDF renders all of it — the business block with the registration number, the counterparty's tax ID, the terms under the lines and the footer on every page — so a VAT invoice produced here carries what a VAT invoice has to carry. SPA: `views/settings/BrandingSettingsView.vue` and the trading-terms section of the customer and vendor forms. Covered by `tests/test_document_pdf.py` and `tests/test_settings_api.py`. |
| **M-16** | **Payment terms & credit limits** | ✅ **Done.** `payment_terms_days` on the settings row, overridden per `Customer`/`Vendor`, defaults a document's `due_date` from its issue date when the caller omits one. `credit_limit` on either side is a control rather than a note: `services/credit_service.py` refuses the **posting** that would take the counterparty past it (a draft is not a receivable, so preparing one is never refused), the refusal carries `error: "credit_limit_exceeded"` and the figures, and an administrator may exceed it deliberately (`?override_credit_limit=true`, re-checked against the role in the service). SPA: the trading-terms fields on both forms, a warning on the invoice and bill forms before the posting is attempted (`components/CreditLimitNotice.vue`), and the "post anyway" step offered to an administrator when the API refuses. Covered by `tests/test_trading_terms.py`. |
| **M-17** | **Password change, MFA, session management** | ✅ **Done.** Password change and the session rules landed under [S-06](#s-06); the **second factor** is now here: `POST /api/auth/mfa/enroll` issues a TOTP secret, `confirm` turns it on once a code proves the device has it, `disable` needs the password, and `recovery-codes` replaces a set of one-time codes stored only as hashes. Sign-in answers an account with a factor with `{ mfa_required, mfa_token }` and **no session**: the pending token is good for `POST /api/auth/mfa/verify` and nothing else, so a password alone never becomes a session. `backend/utils/totp.py` implements RFC 6238 (no dependency added to the hardened image). SPA: `components/MfaCard.vue` in Settings → Your Account, and the code screen the login form becomes. Covered by `tests/test_mfa.py`. |
| **M-18** | **Inventory, payroll, fixed assets** | ✅ **Stated as out of scope.** The README's [Scope](README.md#scope) section says what this application is for and, in the same breath, that inventory, payroll and fixed assets are not part of it — an installation that needs them keeps those in another system. Stating it is the fix: expectations are set before somebody imports a year of payroll into a bookkeeping product. |
| <a id="m-24"></a>**M-24** | **Credit cards could be paid from but not reconciled** — a card was a payment account (`?type=payment` offered it, and a vendor payment could be charged to it) but `POST /api/bank_accounts` refused it, because a bank account had to point at an *asset*. The second statement most small businesses receive every month had nowhere to be agreed. | ✅ **Done.** A `BankAccount` may now point at the credit-card liability (`Account.is_credit_card()`, the same test the `?type=payment` filter applies), carries the issuer's `credit_limit`, and reports `kind` (`bank` or `credit_card`). The work was the sign, not the filter: a card statement prints a purchase as a positive amount while the ledger holds it as a credit to the liability, so `models/bank.statement_sign` — with `to_ledger_amount`/`to_statement_amount` — is the one place that maps between them, applied once on the way in (imported rows, a typed closing balance) and once on the way out (every figure `summary` reports). A card's reconciliation therefore reads exactly like the statement in a person's hand, and a bank's is untouched. `ensure_sufficient_cash` became type-aware as well: an asset may not go below zero, a card may go down to its limit and no further, and a card with no recorded limit is not blocked. SPA: the form offers the `payment` accounts and a credit-limit field for a card, the list marks the row, and the reconciliation screen words the closing balance and the import for the kind it is looking at. Covered by `tests/test_credit_card_accounts.py`. |


<a id="c2-closed"></a>
#### C.2 closed — the shape of the fix, and what holds it

The growth-and-compliance gaps were mostly not missing screens but missing
*policy*, and the policy had to land in one place each:

- **Authorisation is data, not a decorator.** `utils/authz.py` holds the module
  catalogue, the blueprint→module map and the administrator-only endpoints, and
  the request gate in `app.py` applies them once — so a route added to a gated
  blueprint inherits the rule instead of escaping it. The account's approval limit
  is checked in the *services* that commit money, not in the routes, which is why
  the REST API, the MCP tools and a script all obey the same ceiling. The map is
  keyed by **blueprint**, so the thing to check when a write is added is which
  blueprint it lands in: `reports` and `fx` are reads except for one posting each,
  and they are in the map (as `journals`) for that reason — a blueprint that is
  "only reads" is exactly where an ungated write hides.
- **The audit trail gained a read side, not a second write side.** `audit_log` was
  already append-only; `/api/audit-log` answers "who changed this, when, and from
  what to what" and takes its filter values from the table itself, so the screen
  cannot go stale when a blueprint is added.
- **The sales and purchasing cycle is documents, not fields.** A quote and a
  purchase order are priced documents of their own, numbered from the
  installation's prefixes, and they are *converted* into the invoice or bill they
  become rather than retyped into it. A recurring template generates drafts and
  never posts: the person who would have raised the document still reviews it, and
  the generation is a dry run first. A dunning letter is a level with a
  cooling-off period, so a customer cannot be chased twice in a day.
- **Compliance metadata is the settings row, printed.** The seller's registration
  number, the terms, the footer, the fiscal-year start and the numbering series
  live in one row and are read by the PDF and by the numbering, so the document
  and the configuration cannot disagree.
- **A credit limit is enforced where a receivable exists.** Posting is the moment
  the money is owed, so that is where `ensure_within_credit_limit` runs: a draft
  can be prepared over a limit (it is not a receivable), a posting cannot, the
  refusal carries the figures so the SPA can warn before the attempt and offer an
  administrator the deliberate override, and the override is re-checked against
  the role inside the service rather than trusted from the query string.
- **Opening balances are a journal entry, not an import format.** The guided
  screen asks for the balance-sheet accounts only, refuses a set that does not
  balance, posts one dated entry, and corrects it by reversal — the same rules a
  CSV import has to satisfy, asked in the words of the person opening the books.
- **A second factor is a step in signing in, not a flag.** A pending token can do
  exactly one thing — `POST /api/auth/mfa/verify` — so a password alone never
  becomes a session, and the TOTP implementation is in `utils/totp.py` rather than
  a new dependency in the hardened image.
- **A statement is translated at the boundary, not throughout.** The ledger keeps
  one sign convention (`debit - credit`), and an institution prints its own: a bank
  and the ledger agree, a card's statement is the mirror image because a purchase
  is a *credit* to the liability. [M-24](#m-24) put that mapping in one function
  (`models/bank.statement_sign`) and called it once on the way in and once on the
  way out, so the matcher, the arithmetic and the completion check never ask what
  kind of account they are looking at — and a bank account is reconciled exactly as
  it was before.

The controls from Parts A and B are unchanged and still apply to every new path:
nothing posts outside an open period, a posted document is never edited, a
correction is a reversal, reads are never restricted but every write is
authorised and audited, and an API key is never wider than the person who minted
it. `tests/test_trading_terms.py` states both contracts end to end —
including that the override flag is one permission and not a master key, because a
closed period still refuses it. The suite was then 870 backend and 568 frontend
tests, all green, and `flask db heads` == `flask db current` == `8100024c825b`
(the migration that added the permissions, the trading terms, the compliance
metadata and the second factor).

### C.3 Operability and developer experience

All five are **done**. The work is recorded per row below; the shape of the fixes,
and what holds them, are summarised under [C.3 closed](#c3-closed) further down.

| # | Was missing | What was built |
| --- | --- | --- |
| **M-19** | **API documentation** — `docs/API.md` was 96 hand-written lines and already stale: it documented a `409` no endpoint returned and omitted `bank_accounts`, `vendor_payments`, `journals`, `api-keys`, `accounting_periods`, `cash-flow`, `ar/ap-aging` and `integrity-check`. No OpenAPI spec existed, so nothing kept shapes in sync with the code. | ✅ **Done.** The reference is **generated from the application's own route table**: `backend/utils/openapi.py` walks the `url_map` into an OpenAPI 3.1 document — every path and method, its typed path parameters, the query parameters its handler actually reads (`?page`/`?per_page`/`?format=csv`, detected from the handler's own calls), the credential it needs, the role and write module that may call it, and the view's docstring as the description. `scripts/api_docs.py` writes `docs/openapi.json` and the endpoint index inside `docs/API.md` (228 operations on 157 paths); the same document is served live at `GET /api/openapi.json`, which is public because it carries no record, setting or credential. `python3 scripts/api_docs.py --check` fails when either file is stale, and CI runs it. Covered by `tests/test_api_docs.py`. |
| **M-20** | **Observability** — no structured logging, no request ids, no metrics, no `/health/ready` vs `/health/live` split, no error reporting hook; `/health` returned `healthy` without touching the database. | ✅ **Done.** `backend/utils/observability.py`: one handler on the root logger in `LOG_FORMAT=text` or `json`, every line carrying the request id, method, path (never the query string, S-15), status and duration; `X-Request-Id` on every response; Prometheus counters at `/metrics` (loopback or `METRICS_TOKEN`, `METRICS_ENABLED` to switch off); `/health/live` that keeps answering when the database is gone, `/health/ready` and `/health` that `SELECT 1` and compare the migration stamp with the code's head, answering 503 only for a database that does not answer and a warning for a stamp mid-upgrade; and `ERROR_REPORT_URL`/`ERROR_REPORT_TIMEOUT` for an error sink, unset by default. Covered by `tests/test_observability.py`. |
| **M-21** | **Background jobs** — no scheduler, which is why `status = 'overdue'` was never set by anything. | ✅ **Done.** The jobs exist and are driven explicitly: `services/ageing_service.py` (`mark_overdue`) assigns `overdue` to every posted invoice and bill past its due date that still owes something, `services/scheduler_service.py` (`run_due`) composes the sweep, `recurring_service.run_due` and `dunning_service.run_reminders` in that order, and `scripts/run_scheduled.py` is the one cron entry (`--dry-run`, `--as-of`, `--database-url`). `POST /api/dunning/run` sweeps before it sends. There is deliberately **no timer inside the app**: gunicorn runs several workers, so a timer would run each job once per worker. Covered by `tests/test_scheduled_work.py`. |
| **M-22** | **Export** — no CSV/Excel export for reports or document lists. | ✅ **Done.** `utils/export.py`: `?format=csv` on a list URL answers the **whole filtered set** as a file built from the same query, with columns read from the schema the endpoint dumps with, amounts written as the decimal strings the API already produces, and `MAX_EXPORT_ROWS` refusing rather than truncating. Every list and every report takes it, and the SPA offers it on 22 screens as an **Export CSV entry in the action bar's "more" menu** (`composables/useCsvExport.js` holds the request, the in-flight guard and the refusal; `utils/navActions.js` builds the entry, `menuOnly` so it never competes with the screen's own action). Covered by `tests/test_csv_export.py`, `frontend/src/utils/__tests__/export.test.js` and `frontend/src/composables/__tests__/useCsvExport.test.js`. |
| **M-23** | **Frontend linting/type-checking** — no `lint` script and no type checker, so nothing caught the hard-coded `currency: "USD"` formatters or the float money math mechanically. | ✅ **Done.** `frontend/eslint.config.js` (flat config, ESLint 10 + `eslint-plugin-vue` 10, both pinned exactly) with `npm run lint` / `lint:fix`, and three project rules that make the two named bug classes impossible to reintroduce: no `Intl.NumberFormat` or currency `toLocaleString` outside `utils/currencies.js`, no ISO-4217 code literal outside it, and no `parseFloat`/`Number`/`toFixed` on a money-named operand outside `utils/money.js` (a compare-with-zero and `roundMoney`/`sumMoney` are the allowed forms). CI runs `npm run lint` beside the existing `prettier --check`. Its one limit — a `{{ }}` template expression is not covered, because a declarative selector cannot reach it — is stated at the top of the config. |

<a id="c3-closed"></a>
#### C.3 closed — the shape of the fix, and what holds it

The five were the same kind of problem in five places: something a person has to
remember, where a machine could have known.

- **The reference is derived, so it cannot go stale.** A hand-written list of
  endpoints is a second description of the code that only one of the two gets
  updated; the generator reads the `url_map`, the view's docstring and the same
  `utils/authz` tables the request gate applies, so the document describes the
  authorisation the application actually enforces. What is *not* derived is the
  request body, and that is deliberate: this application validates a payload with
  a marshmallow schema inside a handler, and guessing which schema a route loads
  from outside it is exactly the hand-maintained guess the generator exists to
  remove. The handler's docstring — which sits next to the validation it
  describes — carries the payload, and `--check` in CI fails when the committed
  files no longer match the routes.
- **Observability answers the three questions an operator has.** *Is this
  instance able to serve?* (`/health`, `/health/ready` — database plus migration
  stamp), *is the process alive at all?* (`/health/live`), and *what happened in
  this request?* (one log line and one `X-Request-Id`, which the 500 body also
  carries so a report can be matched to a trace). A readiness check that does not
  touch the database is a check that reports a broken installation as healthy,
  which is what `/health` used to do.
- **A job is a service plus an explicit run.** The overdue sweep, the recurring
  drafts and the dunning letters are three services that each own their rules;
  `scheduler_service.run_due` only decides the order (sweep, then drafts, then
  letters — a letter is only sent for an invoice the sweep has already marked) and
  puts three reports in one envelope. No timer lives in the application, because
  the application is served by several gunicorn workers and a timer would run
  every job once per worker; cron runs it once, and the same run can be made by
  hand, watched and repeated.
- **An export is the list, not a second report.** `?format=csv` on the URL a
  person has already filtered answers the whole match from the same query, with
  the schema's own columns, so the file and the screen cannot disagree; it refuses
  above the row cap instead of truncating, because a file that silently stops is a
  file somebody reconciles against and gets a wrong answer from.
- **A lint rule is how a fixed bug stays fixed.** The hard-coded `currency: "USD"`
  formatters and the float money arithmetic were both found by reading code, which
  is not a control. They are now rules with the file each one is allowed in, and
  the two modules they point at are the shared helpers (`formatMoney`,
  `roundMoney`, `sumMoney`, `moneyString`) rather than a second way to do it.

The controls from Parts A and B are unchanged: the sweep posts nothing (a status
change re-derives the document's entry and `utils.ledger.entry_is_current` leaves
it alone when it already says the same thing), an export reads what the list
reads, and every route the reference describes is the route the gate protects.

### C.4 Scope limits — decided

Not every row in Part C is a gap waiting to be filled. This section records the
limits that were considered and are now a **decision**, so they are not re-opened
by accident and nobody starts a change that would have to be undone.

<a id="m-10"></a>
#### M-10 — One organisation per installation · **Decided, out of scope**

- **Decision:** Surf Accounting is a single-organisation product. There is no
  `company_id`, no tenant table and no per-company scoping in the API, the MCP
  tools or the SPA. A customer, a vendor, an account, an invoice, a journal
  entry, a user and an API key all belong to the installation, because the
  installation is the company. Keeping the books of two companies means running
  two installations.
- **Why:** isolation is then something the deployment enforces instead of
  something every query has to remember. A container, a volume, a hostname and a
  set of signing keys cannot be forgotten in a `WHERE` clause; a `company_id`
  can, and the one query that forgets it hands one company's ledger to another.
  The controls this application is trusted through — the trial-balance
  invariant, the closed-period lock, the append-only audit trail, the
  subsidiary-to-GL reconciliation — are each stated *per ledger*, and every one
  of them would have to be restated per tenant to stay true.
- **What it means operationally:** one installation per company, each with its
  own database (`DATABASE_URL`), its own `SECRET_KEY` / `JWT_SECRET_KEY`, its own
  origin and TLS certificate and its own API keys. Nothing is shared: the chart
  of accounts, the customers and vendors, the users, the accounting periods, the
  audit trail and the settings row are all per installation, and a data snapshot
  (`scripts/transfer.py`, Settings → Data Transfer) moves one company's books at
  a time. `MCP_PUBLIC_URL` and the server card are per installation for the same
  reason — a key is a key to exactly one company's ledger.
- **The ceiling, stated:** the product is sized for one small business's
  bookkeeping — SQLite by default, one application and one database, reports
  computed in Python from journal lines, and no consolidation across entities.
  That is where the scale of this application deliberately ends. An organisation
  that wants one login spanning several companies, or consolidated statements
  across them, needs a different product; exporting each installation's snapshot
  and combining them outside the application is the supported answer.
- **What would have to change to revisit it:** every table would gain a tenant
  column, and every query, report, integrity check, MCP tool and audit-trail hook
  would have to filter on it — and a partial version (documents scoped, journal
  entries not, or the reverse) would break `get_integrity_check()`, which is the
  control everything else is checked against. That is why this is a decision
  rather than a backlog item: a half-built tenancy is worse than none, and the
  answer here is a smaller surface rather than a larger one.

---

## Part D — Reliability and code health

All ten are **done**. The work is recorded per row below; the shape of the fixes,
and what holds them, are summarised under [Part D closed](#part-d-closed) further
down.

| # | Was | What was built |
| --- | --- | --- |
| **Q-01** | **Unbounded list endpoints.** `per_page <= 0` returned the entire table and nothing capped `?per_page=1000000`. `[verified]` | ✅ **Done.** `utils/query.py` is the one rule — `pagination_args`, `pagination_body`, `paginated` — and it reads a missing, unparsable or non-positive page size as the default page and anything above `MAX_PER_PAGE` (200) as the ceiling. Twenty-two list routes had their own copy of the same eight lines before this; they now share one, and `tests/test_pagination.py` holds every list endpoint to it rather than one at a time. |
| **Q-02** | **`except Exception` returning `str(e)`** in bulk imports and user creation leaked internals and hid bugs. | ✅ **Done.** The bulk importers (accounts, customers, vendors, items) go through `utils/csv_import.py`: one savepoint per row, the traceback to the log with `logger.exception`, and a sentence to the caller ("The import could not be completed.") instead of the driver's message. The journal import keeps its own per-entry savepoint (F-21) for the same reason, and user create/update do the same (`S-14`). Covered by `tests/test_bulk_import.py`. |
| **Q-03** | **The MCP tools duplicated business rules** instead of calling the services, so the REST API and the MCP server would drift. | ✅ **Done.** Every write tool calls the service the REST endpoint calls — `invoice_service.create_invoice`/`update_invoice`, `bill_service.create_bill`/`update_bill`/`post_bill`/`void_bill`, `payment_service.apply_payment`/`apply_vendor_payment` — so the schema, the closed-period lock, the approval limit, the credit limit and the audit trail apply to both doors, and `status` is no longer settable through an update from either. `mcp_server/utils/refusals.py` flattens a marshmallow error into the sentence a tool answers with. A field the tool names differently from the API is translated at the boundary (`BillCreateSchema.payload`: the tool's `unit_price` becomes the API's `unit_cost`) rather than left to the schema's `unknown = EXCLUDE` to drop, because a silently dropped price is a silently zero-priced line. Covered by `mcp_server/tests/`. |
| **Q-04** | **Blocking mail send with no timeout.** `urllib.request.urlopen(req)` had no `timeout`, called synchronously from the request thread. | ✅ **Done.** `MAILGUN_TIMEOUT` (10 s by default) is passed to `urlopen`, so a mail provider that stops answering costs one request a bounded delay instead of the worker. |
| **Q-05** | **Client-controlled provenance.** `JournalEntrySchema` accepted `source_module`/`source_id`, so a caller could create an entry that claimed to be invoice N's ledger entry. | ✅ **Done.** Both are `dump_only`: an entry's provenance is written by the ledger's own writers (`utils.ledger.find_source_journal` and the document services), never by a caller. |
| **Q-06** | **`is_system` was client-writable**, so the "cannot delete a system account" guard could be bypassed by flipping the flag first. | ✅ **Done.** `is_system` is `dump_only` on the account schema, and the guard reads the column rather than trusting the payload. |
| **Q-07** | **Tests did not cover any invariant above.** | ✅ **Done.** The suite is now **1029 backend** tests and the invariants have files of their own: `test_payment_controls.py`, `test_document_controls.py`, `test_ledger_controls.py`, `test_period_controls.py`, `test_currency_rounding.py`, `test_report_detail.py`, `test_authorisation.py`, `test_hardening.py`, `test_audit_trail.py`, `test_migrations.py` (schema drift, which `db.create_all()` cannot catch) and, for the work in this pass, `test_pagination.py`, `test_csv_export.py`, `test_observability.py`, `test_bulk_import.py`, `test_scheduled_work.py` and `test_api_docs.py`. |
| **Q-08** | **Inconsistent money typing at the boundaries.** | ✅ **Done.** Two helpers, one per side, and no third way: `utils/money.py` on the way out (`to_money` in the currency's own minor unit, `money_str` as the decimal string JSON carries), `frontend/src/utils/money.js` on the way in (`roundMoney`, `sumMoney`, `moneyString`, `rateToPercent`), with `useLedgerCurrency()` supplying the code a screen formats in. A report leaves amounts as strings, so no amount crosses into JSON as a float. |
| **Q-09** | **Duplicated frontend money formatting.** 16 copies of `Intl.NumberFormat("en-US", {currency: "USD"})` and hard-coded `$` labels, so a non-USD ledger printed dollars on invoices and reports. | ✅ **Done.** Every screen formats with `formatMoney(amount, currency)` in the ledger's own currency (or the document's, where the document says so); the copies and the `$` labels are gone, and the ESLint rules from [M-23](#c3-operability-and-developer-experience) refuse a new formatter or a currency literal outside `utils/currencies.js`. |
| **Q-10** | **`overdue` was a dead status** — never assigned, only read. | ✅ **Done.** `services/ageing_service.py` is the one writer: a posted invoice or bill past its due date that still owes something is marked `overdue`, a draft, a paid, a cancelled or a settled one is not, and the run is idempotent. It is driven by `scripts/run_scheduled.py` and by `POST /api/dunning/run`, and it posts nothing — see [M-21](#c3-operability-and-developer-experience). Covered by `tests/test_scheduled_work.py`. |

<a id="part-d-closed"></a>
#### Part D closed — the shape of the fix, and what holds it

Part D was not ten bugs. It was one habit: the same rule written once per call
site, so a fix landed in nineteen places and missed the twentieth.

- **One rule, one place, one test that walks every route.** A page size
  (`utils/query.py`), an export (`utils/export.py`), a money conversion
  (`utils/money.py`, `frontend/src/utils/money.js`), a refusal (`utils/errors.py`,
  `mcp_server/utils/refusals.py`), a credential and a role (`utils/authz.py`,
  `app.py`). Where the rule is a property of *every* list endpoint, the test is
  written against a list of every list endpoint, because the original bug was that
  there were twenty-two rules and not that one of them was wrong.
- **The MCP server stopped being a second implementation.** It was a parallel
  write path with its own model construction and its own idea of what a status
  may be; it is now a second *door* onto the same services, which is why the
  controls it inherited cost no new code and why the two cannot disagree about
  what a posting is.
- **A fix that can come back is not a fix.** The two frontend bug classes are
  lint rules with the module each one belongs in; the API reference is generated
  and checked in CI; the money boundary is two functions rather than a convention.
  Each of those turns "remember to" into "cannot".
- **A no-op write is still a write.** Deriving a document's ledger entry on every
  flush is what keeps an edit in step with the ledger, but it also rewrote every
  late document's entry every night once the status sweep existed — same values,
  new line ids. `utils.ledger.entry_is_current` compares the derivation with what
  the entry already says and writes nothing when they agree, so a relabelling
  leaves the rows, their ids and the audit trail alone, and the closed-period check
  is skipped only when there is literally nothing to write.
- **A dead value is a bug with no symptom.** `overdue` sat in the status
  vocabulary, the aging reports and the payment rules for the whole life of the
  product and nothing ever set it. What found it was grepping for the assignment
  rather than the read — worth doing for every enum in the schema.

---

## Suggested sequencing

**Phase 1 — stop the bleeding (P0, small diffs, big effect).**
[S-01](#s-01) default admin ✅ (no seeded account; the first visit claims the
installation) · [S-02](#s-02) admin enforcement on `/api/users`,
`/api/api-keys`, `/api/settings` ✅ · [F-01](#f-01) remove the payment
fallback ✅ · [F-02](#f-02) `status`/number fields `dump_only` ✅ ·
[F-03](#f-03) line-level balance listeners ✅ · [F-04](#f-04) delete drafts only ✅ ·
[F-05](#f-05)/[F-06](#f-06) reverse instead of delete; clean up `PAY`/`VPAY` ✅.

**Phase 2 — make the numbers true (P1 financial).**
[F-07](#f-07) drafts out of balances and aging ✅ · [F-08](#f-08) freeze posted
documents ✅ · [F-10](#f-10)/[F-11](#f-11) payment validation ✅ · [F-14](#f-14)
dashboard on the report functions ✅ · [F-16](#f-16) snapshot tax rates ✅ ·
[F-17](#f-17) guard account type changes ✅.

**Phase 3 — controls and evidence.**
[S-17](#s-17) audit log ✅ · [F-24](#f-24) periods (validate, reopen, enforce in
every path) ✅ · [S-04](#s-04)/[S-05](#s-05)/[S-06](#s-06) auth hardening ✅ ·
[S-07](#s-07)/[S-08](#s-08) API-key scopes ✅ · [S-03](#s-03) CORS allow-list ✅ ·
**Q-07** tests for each invariant fixed above ✅ (for every item fixed so far).

**Phase 4 — close the product gaps.**
**M-01** bank reconciliation ✅ · **M-02** trial balance + GL detail ✅ ·
**M-03** credit notes ✅ · **M-04** payments register ✅ · **M-05** unapplied cash ✅ ·
**M-06**/**M-07** attachments and PDF delivery ✅ · **M-08** statements ✅ ·
**M-09** tax return ✅ · **M-11** module rights and approval limits ✅ ·
**M-12** the audit-trail screen ✅ · **M-13** year-end close and opening
balances ✅ · **M-14** quotes, purchase orders, recurring documents and dunning ✅ ·
**M-15** compliance metadata ✅ · **M-16** payment terms and credit limits ✅ ·
**M-17** the second factor ✅ · **M-18** stated as out of scope ✅ ·
**M-10** multi-tenancy — **decided, out of scope**: one organisation per
installation, several companies means several installations
([C.4](#c4-scope-limits--decided)). [Part C.1](#c1-blocks-day-to-day-bookkeeping)
and [Part C.2](#c2-blocks-growth-and-compliance) are closed in full — see
[C.1 closed](#c1-closed) and [C.2 closed](#c2-closed).

**Phase 5 — make it operable, and keep it that way.**
[Part C.3](#c3-operability-and-developer-experience) in full — **M-19** a
generated API reference and an OpenAPI document ✅ · **M-20** logs, request ids,
metrics and a readiness check that touches the database ✅ · **M-21** the overdue
sweep, the recurring drafts and the dunning letters behind one cron entry ✅ ·
**M-22** `?format=csv` on every list and report ✅ · **M-23** ESLint, and the two
money rules that stop Q-08/Q-09 coming back ✅ — and [Part D](#part-d--reliability-and-code-health)
in full — **Q-01** one pagination rule ✅ · **Q-02** a refusal instead of a
traceback ✅ · **Q-03** the MCP tools through the services ✅ · **Q-04** a bounded
mail send ✅ · **Q-05**/**Q-06** provenance and `is_system` off the writable
surface ✅ · **Q-07** a test per invariant ✅ · **Q-08**/**Q-09** one money helper
per side ✅ · **Q-10** `overdue` assigned ✅. See
[C.3 closed](#c3-closed) and [Part D closed](#part-d-closed).

**Done since this review.** [A.1 Payments](#a1-payments) in full —
[F-01](#f-01), [F-10](#f-10), [F-11](#f-11), [F-12](#f-12) and
[F-13](#f-13) — with the regression tests in `tests/test_payment_controls.py`;
[A.2 Documents](#a2-documents-invoices-and-bills) in full —
[F-02](#f-02), [F-04](#f-04), [F-05](#f-05), [F-06](#f-06), [F-07](#f-07),
[F-08](#f-08), [F-19](#f-19) and [F-22](#f-22) — with the regression tests in
`tests/test_document_controls.py`; and the three remaining sections —
[A.3](#a3-journal-entries-and-the-general-ledger) ([F-03](#f-03),
[F-21](#f-21), [F-18](#f-18), [F-15](#f-15)), [A.4](#a4-posting-rules-taxes-and-currency)
([F-16](#f-16), [F-17](#f-17), [F-20](#f-20), [F-14](#f-14)) and
[A.5](#a5-periods-fx-and-controls) ([F-24](#f-24), [F-25](#f-25),
[F-09](#f-09)) — with the regression tests in `tests/test_ledger_controls.py`,
`tests/test_period_controls.py`, `tests/test_report_detail.py` and
`tests/test_currency_rounding.py`; and **[Part B](#part-b--security) in full** —
[S-01](#s-01), [S-02](#s-02), [S-03](#s-03), [S-04](#s-04), [S-05](#s-05),
[S-06](#s-06), [S-07](#s-07), [S-08](#s-08), [S-09](#s-09), [S-10](#s-10),
[S-10b](#s-10b), [S-12](#s-12), [S-13](#s-13), [S-14](#s-14), [S-15](#s-15),
[S-17](#s-17) and [S-18](#s-18) — with the regression tests in
`tests/test_authorisation.py`, `tests/test_auth.py`, `tests/test_audit_trail.py`,
`tests/test_hardening.py` and `mcp_server/tests/test_scopes.py`; and
**[Part C.1](#c1-blocks-day-to-day-bookkeeping) in full** — [M-01](#c1-blocks-day-to-day-bookkeeping),
[M-02](#c1-blocks-day-to-day-bookkeeping), [M-03](#c1-blocks-day-to-day-bookkeeping),
[M-04](#c1-blocks-day-to-day-bookkeeping), [M-05](#c1-blocks-day-to-day-bookkeeping),
[M-06](#c1-blocks-day-to-day-bookkeeping), [M-07](#c1-blocks-day-to-day-bookkeeping),
[M-08](#c1-blocks-day-to-day-bookkeeping) and [M-09](#c1-blocks-day-to-day-bookkeeping)
— with the regression tests in `tests/test_bank_reconciliation.py`,
`tests/test_credit_notes.py`, `tests/test_unapplied_payments.py`,
`tests/test_attachments.py`, `tests/test_document_pdf.py`,
`tests/test_invoice_email.py` and `tests/test_c1_workflow.py`; and
**[Part C.2](#c2-blocks-growth-and-compliance) in full** —
[M-11](#c2-blocks-growth-and-compliance) (module rights and approval limits),
[M-12](#c2-blocks-growth-and-compliance) (the audit-trail screen),
[M-13](#c2-blocks-growth-and-compliance) (opening balances, on top of the
year-end close), [M-14](#c2-blocks-growth-and-compliance) (quotes, purchase
orders, recurring documents and dunning),
[M-15](#c2-blocks-growth-and-compliance) (compliance metadata),
[M-16](#c2-blocks-growth-and-compliance) (payment terms and credit limits),
[M-17](#c2-blocks-growth-and-compliance) (the second factor) and
[M-18](#c2-blocks-growth-and-compliance) (stated as out of scope) — with the
regression tests in `tests/test_permissions.py`, `tests/test_audit_log_api.py`,
`tests/test_opening_balances.py`, `tests/test_quotes.py`,
`tests/test_purchase_orders.py`, `tests/test_recurring_documents.py`,
`tests/test_dunning.py`, `tests/test_trading_terms.py` and `tests/test_mfa.py`; and
**[Part C.3](#c3-operability-and-developer-experience) in full** —
[M-19](#c3-operability-and-developer-experience) (a reference generated from the
routes, plus `docs/openapi.json` and `GET /api/openapi.json`),
[M-20](#c3-operability-and-developer-experience) (logs, request ids, metrics and a
readiness check that touches the database),
[M-21](#c3-operability-and-developer-experience) (the overdue sweep, and one cron
entry for the three calendar jobs),
[M-22](#c3-operability-and-developer-experience) (`?format=csv` on every list and
report) and [M-23](#c3-operability-and-developer-experience) (ESLint, and the money
rules that stop Q-08/Q-09 coming back) — with the regression tests in
`tests/test_observability.py`, `tests/test_csv_export.py`,
`tests/test_scheduled_work.py` and `tests/test_api_docs.py`; and
**[Part D](#part-d--reliability-and-code-health) in full** —
[Q-01](#part-d--reliability-and-code-health) (one pagination rule),
[Q-02](#part-d--reliability-and-code-health) (a refusal instead of a traceback),
[Q-03](#part-d--reliability-and-code-health) (the MCP tools through the services),
[Q-04](#part-d--reliability-and-code-health) (a bounded mail send),
[Q-05](#part-d--reliability-and-code-health)/[Q-06](#part-d--reliability-and-code-health)
(provenance and `is_system` off the writable surface),
[Q-07](#part-d--reliability-and-code-health) (a test per invariant),
[Q-08](#part-d--reliability-and-code-health)/[Q-09](#part-d--reliability-and-code-health)
(one money helper per side) and [Q-10](#part-d--reliability-and-code-health)
(`overdue` assigned) — with the regression tests in `tests/test_pagination.py`,
`tests/test_bulk_import.py` and the frontend suite.
The suite is now
1037 backend, 67 MCP and 634 frontend tests, all green, `flask db heads` == `flask db
current` == `8100024c825b`, and `tests/test_migrations.py` covers the schema every
fix added — the void dates and the number counter, the cash-flow category, the
exact tax rate, the audited period close, the foreign-currency invoice columns,
the widened monetary precision, the session generation, the hashed reset token,
the API-key scopes, the token denylist, the audit trail, the cleared flag
and statement lines of a reconciliation, the credit note with its line taxes, the
attachment that belongs to exactly one document, the permission list, the
approval limit, the trading terms, the compliance metadata and the second
factor. This pass added no schema change — `overdue` was already in the status
column's vocabulary, which is what made it a bug that nothing set it.

The shape of the A.2 fix, in one paragraph: a document's `status` is now the
ledger's view of it rather than a field a client may write, so only a `draft` can
be edited or deleted, every other status is reached through a function that
validates (dates, lines, open periods, payments), and leaving the flow is a
*void* — `POST /api/invoices/<id>/void` / `POST /api/bills/<id>/void` — which
keeps the document, its number and the entry it posted, and posts a reversing
entry dated on the day of the void. Invoice numbers come from a counter that
never goes backwards. The Appendix A recipes for F-01, F-02, F-04/F-06, F-05 and
F-07 have been updated to the behaviour they now produce.

The shape of the A.3–A.5 fix, in one paragraph: the ledger is written through a
function that validates, never straight into a table — `models.journal.check_journal_lines`
behind a session listener for every line write, `validate_journal_entry` for every
posting, `validate_date_is_open` from every path that posts, and one savepoint per
entry in the CSV import — so the balance invariant, the closed-period lock and the
provenance of an entry apply wherever a row appears; a correction to something
already reported is a *reversal* (`POST /api/journal_entries/<id>/reverse`) rather
than a rewrite, and an entry the ledger derived from a document belongs to that
document. Every figure a report prints comes from journal lines and leaves as a
string in the ledger currency, rounded to that currency's own minor unit; the
cash-flow statement is built from an explicit section per account so it
reconciles by construction; the dashboard is a view of the reports; a posted tax
rate, a posted account type and a closed period are all fixed; and a foreign
invoice, like a foreign bill, is posted at a recorded rate, realised on payment
and revalued at a period end. The Appendix A recipes for F-03, F-14, F-24 and
F-25 have been added, and F-03's has been rewritten to the behaviour it now
produces.

The shape of the Part B fix, in one paragraph: authentication and authorisation
happen once, in the request gate in `app.py`, which resolves the credential (a
JWT, a refresh token or an API key), re-reads the account behind it, refuses a
disabled user, a token issued before a password change and a revoked session, and
then applies the role and scope rules from `utils/authz.py` and
`models/api_key.py` — so a new route inherits the rule instead of escaping it.
There is no seeded account any more: an empty installation is claimed through
`POST /api/setup` with a password the person choosing it has to meet, and a
password is set nowhere without `utils/passwords.py`. A session is two tokens —
a short-lived access token carrying a `jti` and the account's `token_version`, and
a refresh token that is spent when it is exchanged — so signing out ends one
session and a password change ends all of them. An API key is `read` unless
`write` was asked for, always expires, and is managed only by an administrator
signed in with their own session; the MCP server classifies every tool as read or
write for the same reason. Credentials stay out of URLs (the reset token is in the
fragment, the new key is in a one-shot store, both access logs record the path
without its query string), and everything else that used to leak — an SVG that
could run script, a debugger on `0.0.0.0`, a missing `FLASK_ENV` enabling the
published signing keys, a database message returned to a caller — is closed.
Every change is recorded in `audit_log` from a single session hook, with the
actor, the credential, the API key and the field-level before/after, and the
records a person edits carry `created_by`/`updated_by`; the trail is append-only
and a data snapshot never replaces it.

The shape of the C.3 and Part D fix, in one paragraph: every item in both parts was
the same rule written once per call site, so each fix is that rule moved to one
place and given a test that walks every caller. A page size is
`utils/query.py` (twenty-two copies became one, and `tests/test_pagination.py`
holds every list endpoint to it); an export is `utils/export.py` answering the same
filtered query as the list; a money conversion is `utils/money.py` on the way out
and `frontend/src/utils/money.js` on the way in, with `useLedgerCurrency()`
supplying the code a screen formats in and ESLint refusing a new formatter, a
currency literal or a `parseFloat` on an amount; a refusal is a sentence from
`utils/errors.py` and a traceback in the log rather than a driver message in the
response; and the MCP server stopped being a second implementation — every write
tool calls the service the REST endpoint calls, so both doors refuse the same
things. The calendar jobs became three services plus one explicit run: the overdue
sweep (`services/ageing_service.py`) is the only thing that assigns `overdue`, and
`services/scheduler_service.py` composes it with the recurring drafts and the
dunning letters behind `scripts/run_scheduled.py`, because a timer inside an
application served by several gunicorn workers would run each job once per worker.
The API reference is generated from the `url_map` (`backend/utils/openapi.py`,
`scripts/api_docs.py`, `docs/openapi.json`, `GET /api/openapi.json`) and CI fails
when it no longer matches the routes, which is the only version of "the docs are
current" that survives a busy week. The one ledger change this needed is that a
derived entry which already says what the derivation says is left alone
(`utils.ledger.entry_is_current`): re-deriving on every flush is what keeps an edit
in step with the ledger, but rewriting the same lines with new ids every night is
not.

### Verified against the code

Every finding above was re-checked against the code, the route table and a green
suite rather than against the notes that closed it. What that pass found:

- **The controls hold.** All 89 test names cited in this document exist, all 136
  file paths resolve, `flask db heads` == `flask db current` == `8100024c825b`,
  `scripts/check_schema.py` reports the schema matching the models, and
  `scripts/api_docs.py --check` passes — 228 operations on 157 paths, exactly what
  the reference says. `pytest` is 1037 backend and 67 MCP tests, `vitest` 634
  frontend tests, `ruff` and `npm run lint` clean.
- **Three writes had escaped the model**, and each is fixed and pinned by a test:
  the *global* `IntegrityError` handler still returned the driver's own message
  for a refusal it did not pattern-match, which on PostgreSQL is the common
  duplicate-key case ([S-14](#s-14)); `POST /api/reports/year-end-close` and
  `POST /api/fx/revaluation` post journal entries from blueprints that were not in
  the module map, so a member with `journals` revoked was refused at
  `/api/journal_entries` and accepted there ([M-11](#c2-blocks-growth-and-compliance));
  and `POST /api/settings/upload-logo` was not administrator-only although the
  branding screen it serves is ([S-02](#s-02)).
- **The lesson is the one Part D already states**: the hole is never the rule, it
  is the one place the rule was not applied. A `before_request` gate that is
  correct for every route it knows about still has to be asked, once, which routes
  it does not know about — so the check to run after adding a write is not "did I
  gate this route?" but "does every write route in the `url_map` resolve to a
  gate?", which is what the enumeration below answers:

  ```bash
  python3 - <<'PY'
  from backend.app import create_app
  from backend.utils.authz import is_admin_only, module_for

  app = create_app()
  for rule in app.url_map.iter_rules():
      methods = sorted(set(rule.methods) - {'GET', 'HEAD', 'OPTIONS'})
      if not methods:
          continue
      blueprint = rule.endpoint.split('.')[0]
      gated = is_admin_only(rule.endpoint, blueprint) or module_for(blueprint)
      if not gated:
          print('ungated:', rule.endpoint, methods)
  PY
  ```

  Every name it prints today is a deliberate one: the `auth` routes, which act on
  the caller's own account; `setup.complete_setup`, which is the first-run door;
  and the `attachments` routes, which are evidence attached to a document rather
  than an edit of it.

---

## Appendix A — Reproduction recipes

Run against an in-memory app, e.g. `backend.app.create_app(TestConfig)` with
`SQLALCHEMY_DATABASE_URI='sqlite:///:memory:'`, after `db.create_all()` and
seeding the four accounts (`1000` Cash/Bank, `1200` A/R, `2000` A/P,
`4000` Sales) plus a `Settings` row. Log in via `POST /api/auth/login` to obtain a
token and send it as `Authorization: Bearer …`.

**F-01 — double payment, no ledger entry** *(fixed: now a `400` that writes nothing)*

```python
# a DRAFT invoice with one line of 100
r = client.post('/api/payments', json={"date": "2025-02-15", "amount": "100.00",
                                       "customer_id": 1, "invoice_id": draft_id}, headers=H)
# -> 400 {"message": "Cannot pay invoice 1 because its status is draft. ..."}
# Payment.query.count() == 0 ; PAY journal entries == 0
# invoice.balance == 100.00 ; invoice.status == 'draft'
```

**F-02 — closed-period posting and free "paid"** *(fixed: both are refused now)*

```python
# AccountingPeriod(2024-01-01..2024-12-31, is_closed=True); draft invoice dated 2024-01-15
client.put(f'/api/invoices/{id}', json={"status": "approved"}, headers=H)
# -> 400 {"message": "The status of INV-0001 cannot be changed. It is set by the
#           invoice's own endpoints (/post, /send, /mark-paid, /void), ..."}
client.put(f'/api/invoices/{id}', json={"status": "paid"}, headers=H)
# -> 400 ; invoice.status == 'draft' ; invoice.balance == 100.00 ; Payment.query.count() == 0
# The lifecycle endpoints are the only way through, and they validate:
client.post(f'/api/invoices/{id}/post', headers=H)
# -> 400 {"message": "Transaction date 2024-01-15 falls within a closed accounting period."}
```

**F-03 — unbalancing a posted entry** *(fixed: the line is refused and the ledger stays balanced)*

```python
je = ...                      # balanced entry: D 100 cash / C 100 sales
je.lines[0].debit = Decimal('500')
db.session.commit()
# -> ValueError: Journal entry is not balanced. Total Debits: 500.00, Total Credits: 100.00
db.session.rollback()
je.is_balanced()              # True ; sum(debit - credit) == 0.00

# The line endpoints cannot be used to get around it:
client.put(f'/api/journal_entry_lines/{line_id}', json={"debit": "500.00"}, headers=H)
# -> 405 {"message": "A journal entry is posted as a complete, balanced set of lines. ..."}
client.post(f'/api/journal_entry_lines', json={"journal_entry_id": je.id, ...}, headers=H)
# -> 405

# The correction path keeps the original and posts its mirror image:
client.post(f'/api/journal_entries/{je.id}/reverse', headers=H)
# -> 201 {"transaction_type": "Reversal", "reference": "REV-<id>", ...}
client.post(f'/api/journal_entries/{je.id}/reverse', headers=H)
# -> 400 {"message": "Journal entry <id> has already been reversed by entry <n>."}

# An entry the ledger posted from a document belongs to that document:
client.put(f'/api/journal_entries/{invoice_entry_id}', json={"memo": "x"}, headers=H)
# -> 400 {"message": "... was posted by the ledger from INV <id> and is read-only. ..."}
```

**F-04 / F-06 — delete erases or orphans ledger entries**
*(fixed: deleting is drafts-only, and a void reverses instead of erasing)*

```python
client.delete(f'/api/invoices/{posted_id}', headers=H)
# -> 400 {"message": "Invoice INV-0001 is approved, so it cannot be deleted.
#           Void it instead: that keeps the document and its ledger entry ..."}
client.post(f'/api/invoices/{posted_id}/void', headers=H)
# -> 200 {"status": "cancelled", "cancelled_date": "...", "balance": "0.00"}
# JournalEntry(source_module='INV',  source_id=posted_id) is still there, same date
# JournalEntry(source_module='INVR', source_id=posted_id) is its mirror image
# get_account_balance(ar_account.id) == 0.00

client.delete(f'/api/payments/{payment_id}', headers=H)  # -> 200, the PAY entry goes too
# get_integrity_check()['orphaned_entries']['status'] == 'pass'
```

*Both halves are fixed:* `DELETE` now removes the entry a payment posted and
reopens the invoice it settled, a posted document is voided rather than erased
([F-04](#f-04)), and the integrity check reports any entry whose source has gone.

**F-05 — voiding a partially paid bill** *(fixed: refused until the payments are gone)*

```python
post_bill(bill_id)                                   # 200 total
apply_vendor_payment(50, ..., bill_id=bill_id)       # balance 150, status approved
client.post(f'/api/bills/{bill_id}/void', headers=H)
# -> 400 {"message": "Bill BILL-1 has 1 payment(s) recorded against it. Delete them
#           before voiding the bill, so the cash and the payable are both taken back."}
# bill.status == 'approved' ; bill.balance == 150.00
# -get_account_balance(ap_account.id) == vendor.balance   (A/P and the vendor agree)
```

Deleting the payment first takes its `VPAY` entry with it, and the bill can then
be voided: its own entry stays and a `BILLR` reversal is posted against it.

**F-07 — drafts inflate the subsidiary ledger** *(fixed: a draft is not money owed)*

```python
# one DRAFT invoice, total 100, no posting
Customer.query.first().balance                     # 0.00
get_account_balance(ar_account.id)                 # 0
get_ar_aging(date.today())['summary']['total']     # '0.00'
get_integrity_check()['ar_subsidiary']['status']   # 'pass'
```

**F-21 — the CSV journal import** *(fixed: one savepoint per entry, a dry run, no imported provenance)*

```python
# a file with one balanced entry and one that does not balance
client.post('/api/journal_entries/bulk-import?dry_run=1', data={'file': (...)}, headers=H)
# -> 200 {"count": 1, "failed": 1, "dry_run": true,
#         "results": [{"row": 2, "status": "valid", ...},
#                     {"row": 4, "status": "error", "message": "... not balanced ..."}],
#         "errors": ["Row 4: ..."]}
# JournalEntry.query.count() == 0        -- a dry run writes nothing
client.post('/api/journal_entries/bulk-import', data={'file': (...)}, headers=H)
# -> 201 ; only the balanced entry exists, and its source_module/source_id are None
# even when the file carried an INV/42 pair.
```

**F-14 — dashboard month labels** *(fixed: real calendar months, and the tiles come from the ledger)*

```python
get_monthly_activity(date(2026, 3, 15), months=6)
# ['Oct 2025', 'Nov 2025', 'Dec 2025', 'Jan 2026', 'Feb 2026', 'Mar 2026']
# -> six consecutive months, no repeats, no gaps

# One DRAFT invoice of 999 and one POSTED invoice of 1000:
client.get('/api/dashboard', headers=H).get_json()['metrics']
# {'currency': 'USD', 'revenue': '1000.00', 'expenses': '400.00',
#  'net_income': '600.00', 'outstanding_ar': '1000.00',
#  'outstanding_ap': '400.00', 'cash_balance': '5000.00'}
# -> the same numbers get_income_statement / get_ar_aging / get_ap_aging report
```

**F-24 — a period is a control** *(fixed: validated, audited, reopenable)*

```python
client.post('/api/accounting_periods', json={"name": "P", "start_date": "2026-12-31",
                                             "end_date": "2026-01-01"}, headers=H)
# -> 400 {"message": "... the start date cannot be after the end date."}
client.post('/api/accounting_periods', json={"name": "P2", "start_date": "2026-06-01",
                                             "end_date": "2026-12-31"}, headers=H)
# -> 400 {"message": "... overlaps the existing period 'P' ..."}

client.post(f'/api/accounting_periods/{id}/close', json={"closed_by": "eve"}, headers=H)
# -> 200 {"is_closed": true, "closed_by": "admin", "closed_at": "..."}   # the claim is ignored
validate_date_is_open(date(2026, 5, 1))
# -> ValueError: Transaction date 2026-05-01 falls within a closed accounting period.

client.post(f'/api/accounting_periods/{id}/reopen', headers=H)
# -> 200 {"is_closed": false, "reopened_by": "admin", "closed_by": "admin"}
client.delete(f'/api/accounting_periods/{id}', headers=H)
# -> 400 {"message": "'P' has been closed before (by admin), so it is part of the
#           audit trail and cannot be deleted. ..."}
```

**F-25 — a foreign invoice and a period-end revaluation**

```python
# customer.currency == 'EUR'; the invoice defaults to it
invoice = Invoice(customer_id=1, invoice_number="INV-EUR", issue_date=d, due_date=d,
                  exchange_rate=Decimal('1.10'))     # one line of 100.00 EUR
post_invoice(invoice.id)
invoice.currency          # 'EUR'
invoice.currency_total    # Decimal('100.00')   -- as the customer printed it
invoice.total             # Decimal('110.00')   -- what the ledger posts

# Received 112.00 for a 110.00 receivable: a realised gain of 2.00
apply_payment(amount=Decimal('110.00'), date_paid=d, customer_id=1, invoice_id=invoice.id,
              settlement_amount=Decimal('112.00'))
get_account_balance(ar.id)                       # 0.00
get_account_balance(cash.id)                     # 112.00
get_account_balance(fx_gain.id)                  # -2.00

# A bill in EUR at 1.10 for 100 EUR is a 110.00 payable; at a 1.20 closing rate:
client.post('/api/fx/revaluation', json={"as_of_date": d.isoformat(),
                                         "rates": {"EUR": "1.20"}}, headers=H)
# -> 201 {"rows": [{"currency": "EUR", "payable_booked": "110.00",
#                   "payable_revalued": "120.00", "net_difference": "-10.00", ...}]}
# -> 400 on a second run for a date in a closed period, or for a base currency
```

**S-01 — the first-run door** *(fixed: the installation is claimed, not shipped)*

```python
client.get('/api/setup/status')            # -> {"required": true, "default_username": "admin"}
client.post('/api/setup', json={"username": "admin", "email": "you@example.com",
                                "password": "short"})
# -> 400 {"message": "The password must be at least 12 characters long."}
client.post('/api/setup', json={"username": "admin", "email": "you@example.com",
                                "password": "A-Chosen-Passphrase!"})
# -> 201 {"user": {...}, "message": "Setup complete. Sign in with the password you chose."}
client.post('/api/setup', json={...})      # -> 409 {"error": "already_set_up"}
```

**S-02 — privilege escalation** *(fixed: 403, and the role is unchanged)*

```python
# logged in as a non-admin user
client.post('/api/users', json={"username": "eve", "email": "e@e.c",
                                "password": "An-Ordinary-Passphrase!",
                                "is_admin": True}, headers=MEMBER)
# -> 403 {"message": "Only an administrator can do this.", "error": "admin_required"}
# User(username='member').is_admin is still False
```

**S-06 — a session that ends when it should**

```python
headers = login_as('admin')                # access + refresh token
client.post('/api/auth/logout', headers=headers)          # -> 200
client.get('/api/customers', headers=headers)             # -> 401 (the jti is on the denylist)

other = login_as('admin')
client.post('/api/auth/change-password', headers=other,
            json={"current_password": "...", "new_password": "Another-Passphrase!"})
client.get('/api/customers', headers=other)               # -> 401 {"error": "session_ended"}
```

**S-07 — a read-only key cannot write**

```python
key = client.post('/api/api-keys', json={"name": "reader"}, headers=H).get_json()['key']
client.get('/api/customers', headers={'Authorization': f'Bearer {key}'})   # -> 200
client.post('/api/customers', json={"name": "nope"},
            headers={'Authorization': f'Bearer {key}'})
# -> 403 {"message": "... read-only ...", "error": "scope_required"}
```

**S-10 — HTTP errors become 500** *(fixed: the status is preserved)*

```python
client.delete('/api/invoices', headers=H)   # -> 405, not 500
client.get('/api/nothing-here', headers=H)  # -> 404 {"error": "not_found"}
```

**Q-01 — unbounded listing**

```python
client.get('/api/invoices?per_page=0', headers=H)        # -> 200, every row
client.get('/api/invoices?per_page=100000', headers=H)   # -> 200, accepted
```

---

## Appendix B — What is already good

Worth preserving while fixing the above:

- The double-entry *model* is sound: `JournalEntry.is_balanced()` plus the
  mapper-level listener, `CheckConstraint`s on amounts (`debit >= 0`,
  `credit >= 0`, `balance >= 0`, `due_date >= issue_date`), and a single
  `DocumentMixin` that keeps invoice and bill totals, tax breakdown and ledger
  entry derived from **one** view of the lines (`all_lines()`). The bug in
  [F-03](#f-03) is a gap in coverage, not a wrong design.
- Money is `Decimal` end-to-end in the services, with `ROUND_HALF_UP` and
  per-line conversion in `base_totals()` so the ledger entry always balances to
  the cent regardless of the exchange rate.
- The container is genuinely hardened: non-root, read-only rootfs, `cap_drop: ALL`,
  no shell in the runtime image, hash-pinned dependencies, loopback-only API and
  MCP processes, a real CSP and a healthcheck that covers all three tiers.
- `before_flush`/`after_flush_postexec` are used correctly (no `after_insert`
  session mutation), and `get_db_session()` in the MCP server rolls back on any
  escaping exception.
- The test suite is comprehensive in breadth — 73 backend files plus 90 frontend
  test files — and green. It is no longer *fast*: the invariant tests each build
  an app and a chart of accounts, so the backend run takes about four minutes.
  That is the price of the controls Part A asked for, and it is paid once per
  push rather than per edit.
- The frontend has **no** `v-html`/`innerHTML`/`eval` anywhere, so Vue's escaping
  is intact. The one path that could have executed script on the application's
  own origin — an SVG served inline — is closed ([S-09](#s-09)): only raster
  formats are accepted, the bytes have to match the extension, and the logo
  response carries `default-src 'none'; sandbox`.
