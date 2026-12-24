"""The invoice lifecycle: creating, updating, posting, sending, completing,
voiding and deleting.

Every change an invoice can go through lives here, because each one has a rule
attached and they all have to validate the same things: the document's dates, the
accounting period it lands in, and the lines it posts. The API and the MCP tools
only ever call these functions, so a caller cannot reach a status that this module
would not have allowed — and the two doors cannot come to mean different things by
the same operation (Q-03).

A posted invoice is never erased. Voiding it keeps the document, its number and
the entry it posted, and posts a reversal on the date the void was recorded, so
what was reported stays reported and what changed is visible next to it.
"""

from datetime import date

from ..extensions import db
from ..models.account import Account
from ..models.credit_note import credit_note_balance
from ..models.customer import Customer
from ..models.document import LEDGER_STATUSES
from ..models.invoice import Invoice
from ..models.journal import JournalEntry
from ..utils.authz import check_approval_limit
from ..utils.currency import to_base_money
from ..utils.ledger import (
    INVOICE_MODULE,
    INVOICE_REVERSAL_MODULE,
    delete_source_journal,
    entry_is_current,
    entry_lines,
    find_source_journal,
    reverse_source_journal,
)
from ..utils.money import to_decimal, zero
from ..utils.validation import (
    validate_date_is_open,
    validate_date_order,
    validate_document_is_editable,
    validate_field_is_unchanged,
    validate_non_negative_amount,
    validate_positive_amount,
)
from .credit_service import ensure_within_credit_limit


def create_invoice(payload):
    """Create a draft invoice from the payload a request or a tool carried.

    The payload is loaded through the invoice schema, which is what makes the
    REST endpoint and the MCP tool the same operation: the customer and the
    accounts are checked, `tax_ids` are resolved into `Tax` rows, each line
    records which fields the caller supplied so the item defaults only fill the
    blanks, and the model numbers the invoice and applies the customer's currency
    and payment terms. Building an `Invoice` by hand — which the MCP tool used to
    do — skipped every one of those (Q-03).

    The document is a draft. The schema cannot set the status (`dump_only`) and
    the column default only lands at INSERT, so it is stated here rather than
    left to whichever path created the row.
    """
    # Imported here because `backend/invoices/__init__.py` imports this module: a
    # module-level import of its schema closes the cycle and fails whenever the
    # service is the entry point (the MCP tools import it first). The models defer
    # their service imports for the same reason.
    from ..invoices.schemas import invoice_schema

    invoice = invoice_schema.load(payload)
    invoice.status = 'draft'
    db.session.add(invoice)
    # The flush is what assigns the id and the number, and the caller answers
    # with both, so the document exists before it is described.
    db.session.flush()
    return invoice


def update_invoice(invoice, payload):
    """Apply a partial update to a draft invoice (F-02, F-08).

    `validate_invoice_update` runs first, so the status and the number cannot be
    written through an update and a posted invoice is refused; the schema then
    loads the rest onto the instance, validating it exactly as a create does.
    Both transports come through here, so neither can offer an update the other
    would have refused.
    """
    # See `create_invoice` for why the schema is imported here.
    from ..invoices.schemas import invoice_schema

    validate_invoice_update(invoice, payload)
    return invoice_schema.load(payload, instance=invoice, partial=True)


def sync_invoice_journal(invoice, delete=False):
    """
    Creates or updates the GL journal entry for an invoice.
    3.2.4 Generate journal entry for invoice (Debit A/R, Credit Revenue)

    A cancelled invoice keeps the entry it posted and gains a reversing one, so
    the document, its number and the period it was reported in all survive.
    """
    if not invoice:
        return

    with db.session.no_autoflush:
        # Journal entries only exist for posted invoices with a financial impact:
        # deleted, draft and cancelled invoices, invoices without lines, and
        # zero-value invoices (e.g. issued for documentation purposes) get none.
        # A zero-value entry would consist solely of zero-amount lines, which the
        # journal rules reject everywhere else.
        has_value = to_decimal(invoice.total or 0) > 0

        if invoice.status == 'cancelled' and not delete:
            reverse_source_journal(
                INVOICE_MODULE,
                INVOICE_REVERSAL_MODULE,
                invoice.id,
                invoice.cancelled_date or date.today(),
                f"Void invoice {invoice.invoice_number}",
                f"VOID-{invoice.invoice_number}",
            )
            return

        if delete or invoice.status not in LEDGER_STATUSES or not invoice.all_lines() or not has_value:
            # If a journal entry exists, delete it
            delete_source_journal(INVOICE_MODULE, invoice.id)
            delete_source_journal(INVOICE_REVERSAL_MODULE, invoice.id)
            return

        # Re-posting an invoice must not leave the reversal of an earlier void behind.
        delete_source_journal(INVOICE_REVERSAL_MODULE, invoice.id)

        # Find existing journal entry or create new one
        journal_entry = find_source_journal(INVOICE_MODULE, invoice.id)
        if not journal_entry:
            journal_entry = JournalEntry(
                source_module=INVOICE_MODULE,
                source_id=invoice.id,
                transaction_type="Invoice"
            )
            db.session.add(journal_entry)

        # What the entry should say, derived from the invoice as it stands now.
        rows = _invoice_entry_rows(invoice)
        header = {
            'date': invoice.issue_date,
            'memo': f"Invoice {invoice.invoice_number}",
            'reference': f"INV-{invoice.invoice_number}",
            'customer_id': invoice.customer_id,
        }
        if invoice.id:
            header['source_id'] = invoice.id

        # An entry that already says this is left alone: a status change on a
        # posted invoice (`sent`, `overdue`) touches nothing the entry is built
        # from, and rewriting it would replace lines that say the same thing with
        # new ones — new ids for the same rows, every night the sweep runs.
        if entry_is_current(journal_entry, rows, **header):
            return

        # Second line of defence (10.1.6): the posting services validate the date
        # themselves, but nothing forces a caller to go through them. An entry
        # that is only being re-derived on its own date restates nothing, so it
        # is allowed through without the check.
        if journal_entry.id is None or journal_entry.date != invoice.issue_date:
            validate_date_is_open(invoice.issue_date)

        for field, value in header.items():
            setattr(journal_entry, field, value)

        # The lines the entry carries are exactly the rows derived above.
        journal_entry.lines = entry_lines(rows)


def _invoice_entry_rows(invoice):
    """The ledger lines this invoice's entry should carry.

    `(account_id, debit, credit, description)` per line, in the order the entry is
    written: the receivable for the whole total, the revenue each line earns, then
    the tax on it. Derived from `all_lines()` and `tax_breakdown` — the same views
    the totals are calculated from — so the entry is exactly the debits and credits
    the header total is the sum of.
    """
    # Get Accounts Receivable account
    ar_account = Account.query.filter_by(subtype='Accounts Receivable').first()
    if not ar_account:
        ar_account = Account.query.filter_by(code='1200').first()

    if not ar_account:
        raise ValueError("Accounts Receivable account not found")

    # Debit A/R for the full invoice total
    rows = [(
        ar_account.id,
        to_base_money(invoice.total or zero()),
        zero(),
        f"Accounts Receivable - Invoice {invoice.invoice_number}",
    )]

    # Credit Revenue for each line. `all_lines` is the same view the totals are
    # calculated from, so lines added or removed in this flush are credited (or no
    # longer credited) and the entry stays balanced.
    for line in invoice.all_lines():
        rows.append((
            line.account_id,
            zero(),
            invoice.to_base(line.line_total or zero()),
            line.description,
        ))

    # Handle Tax if any
    for tax_item in invoice.tax_breakdown:
        amount = to_base_money(tax_item['amount'])
        if amount <= 0:
            continue

        tax_account_id = tax_item.get('liability_account_id')
        if not tax_account_id:
            # fallback to default
            tax_account = Account.query.filter_by(name='Sales Tax Payable').first()
            if not tax_account:
                tax_account = Account.query.filter_by(code='2200').first()

            if not tax_account:
                raise ValueError("Sales Tax Payable account not found")
            tax_account_id = tax_account.id

        rows.append((
            tax_account_id,
            zero(),
            amount,
            f"Tax ({tax_item['name']}) - Invoice {invoice.invoice_number}",
        ))

    return rows

def post_invoice(invoice_id, override_credit_limit=False):
    """
    Approves (posts) an invoice, the first step of the lifecycle
    draft -> approved -> sent -> paid:
    3.2.4 Generate journal entry for invoice (Debit A/R, Credit Revenue)
    3.2.5 Update customer A/R balance
    Also validates that the date is not in a closed period (10.1.6).

    A zero-value invoice (issued for documentation purposes) may be posted without
    line items; it follows the normal status flow and creates no ledger entry.
    """
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    # 10.1.1 Validation edge cases
    validate_date_order(invoice.issue_date, invoice.due_date)
    validate_date_is_open(invoice.issue_date)

    # Ensure totals are up to date before posting
    invoice.calculate_totals()

    if invoice.status != 'draft':
        raise ValueError(f"Invoice {invoice.invoice_number} is already posted or cancelled")

    # Approval is the step that commits the business (M-11), and the step that
    # creates the receivable, so it is where both the account's approval limit and
    # the customer's credit limit are checked (M-16).
    check_approval_limit(invoice.total, f"invoice {invoice.invoice_number}")
    ensure_within_credit_limit(invoice, override=override_credit_limit)

    # Line-level validation. Having no lines at all is allowed: the total is
    # derived from the lines, so a line-less invoice is necessarily zero-value and
    # may legitimately be issued for documentation only.
    for line in invoice.lines:
        validate_positive_amount(line.quantity, f"Line '{line.description}' quantity")
        validate_non_negative_amount(line.unit_price, f"Line '{line.description}' unit price")

    # Approval recognizes the revenue, so it is the step that posts to the ledger.
    # A zero-value invoice follows the same flow as any other: it is approved here,
    # marked as sent, and completed later with `mark_invoice_paid`.
    invoice.status = 'approved'

    # Generate/Sync journal entry
    sync_invoice_journal(invoice)

    # 3.2.5 Update customer A/R balance
    update_customer_balance(invoice.customer_id)

    db.session.flush()
    return invoice

def send_invoice(invoice_id):
    """
    Marks an approved invoice as sent, i.e. records that the document reached the
    customer.

    Sending has no financial impact: the ledger entry and the customer balance are
    already in place from the approval step, so this only advances the lifecycle
    (draft -> approved -> sent -> paid) and unlocks the payment step.
    """
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    if invoice.status != 'approved':
        raise ValueError(
            f"Cannot send invoice {invoice.invoice_number} because its status is "
            f"'{invoice.status}'. Only an approved invoice can be sent."
        )

    invoice.status = 'sent'

    db.session.flush()
    return invoice

def mark_invoice_paid(invoice_id):
    """
    Completes a posted invoice that has nothing to collect.

    This is the last step of the normal flow (draft -> approved -> sent -> paid)
    for a document issued with no value at all — an invoice for documentation
    purposes, whose balance is already 0 — so the user completes it explicitly
    instead of recording a payment of 0.

    An invoice that does have a value is completed by the payments recorded
    against it, and nothing else: accepting `paid` here would let a balance that
    was zeroed some other way stand in for money that never arrived (F-22).
    """
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    if invoice.status not in ('approved', 'sent', 'overdue'):
        raise ValueError(
            f"Cannot mark invoice {invoice.invoice_number} as paid because its status is "
            f"'{invoice.status}'. Only a posted invoice can be completed."
        )

    # Recalculate first so a stale total cannot slip a valued invoice through.
    invoice.calculate_totals()
    if to_decimal(invoice.total or 0) != zero():
        raise ValueError(
            f"Invoice {invoice.invoice_number} has a value of {invoice.total} and a "
            f"balance of {invoice.balance}; record a payment to complete it. Marking "
            "an invoice paid is only for a document issued with no value."
        )

    invoice.status = 'paid'
    update_customer_balance(invoice.customer_id)

    db.session.flush()
    return invoice

def void_invoice(invoice_id, void_date=None):
    """
    Voids an invoice without erasing it (F-04).

    The document, its number and the entry it posted all stay where they are, and
    a reversing entry is posted on `void_date` (today by default), which has to be
    in an accounting period that is still open — the void lands in the current
    period instead of restating one that has been closed.

    An invoice with payments recorded is refused: the payments settle a document
    that is about to disappear from the subsidiary ledger, so they have to be
    deleted first, which puts the cash back where it came from.
    """
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    if invoice.status == 'cancelled':
        return invoice

    payments = invoice.all_payments()
    if payments:
        raise ValueError(
            f"Invoice {invoice.invoice_number} has {len(payments)} payment(s) "
            "recorded against it. Delete them before voiding the invoice, so the "
            "cash and the receivable are both taken back."
        )

    void_date = void_date or date.today()
    validate_date_is_open(void_date)

    invoice.status = 'cancelled'
    invoice.cancelled_date = void_date
    invoice.calculate_totals()

    # Reverses the posted entry, or does nothing for an invoice never posted.
    sync_invoice_journal(invoice)
    update_customer_balance(invoice.customer_id)

    db.session.flush()
    return invoice

def delete_invoice(invoice):
    """
    Deletes an invoice that never reached the ledger (F-04).

    A posted invoice must be retained and cancelled instead: erasing it would
    take its ledger entry and its number with it, which is exactly the audit
    trail a book of record is supposed to keep. A voided invoice is part of that
    record too, so it stays as well.
    """
    if invoice.status == 'cancelled':
        raise ValueError(
            f"Invoice {invoice.invoice_number} has been voided, so it cannot be "
            "deleted: a voided document and the entries it reversed are part of "
            "the record."
        )

    if not invoice.is_editable():
        raise ValueError(
            f"Invoice {invoice.invoice_number} is {invoice.status}, so it cannot be "
            "deleted. Void it instead: that keeps the document and its ledger entry "
            "and posts a reversal."
        )

    db.session.delete(invoice)
    return invoice

def validate_invoice_update(invoice, payload):
    """
    Refuses an update that would bypass the posting pipeline (F-02, F-08).

    The status is owned by the lifecycle functions above and the number is
    assigned once, so neither may be changed by a plain update; and once the
    invoice is posted its lines and amounts are in the ledger, so it is frozen.
    """
    validate_field_is_unchanged(
        invoice, payload, 'status', "The status",
        "It is set by the invoice's own endpoints (/post, /send, /mark-paid, /void), "
        "which validate the change and keep the ledger in step.",
    )
    validate_field_is_unchanged(
        invoice, payload, 'invoice_number', "The number",
        "An invoice number is assigned when the invoice is created and is never "
        "rewritten.",
    )
    validate_document_is_editable(invoice, "Invoice")

def update_customer_balance(customer_id):
    """
    3.2.5 Update customer A/R balance
    Recalculates the total balance for a customer based on their invoices.

    Only posted invoices count: a draft is not a receivable yet, and including it
    would make the subsidiary ledger disagree with the A/R control account
    whenever a draft exists (F-07).

    An open credit note is the other side of the same balance: it is money the
    customer holds rather than owes, so it comes off the total. A note that names
    an invoice is not subtracted here — it has already reduced that invoice's
    balance, and taking it off twice would understate what is owed.
    """
    customer = db.session.get(Customer, customer_id)
    if not customer:
        raise ValueError(f"Customer with id {customer_id} not found")

    # Sum of all posted invoice balances
    total_balance = sum(
        invoice.balance for invoice in customer.invoices
        if invoice.status in LEDGER_STATUSES
    )
    customer.balance = total_balance - credit_note_balance(customer)

    db.session.add(customer)
    return customer
