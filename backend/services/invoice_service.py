from ..extensions import db
from ..models.account import Account
from ..models.customer import Customer
from ..models.invoice import Invoice
from ..models.journal import JournalEntry, JournalEntryLine
from ..utils.money import to_decimal, zero
from ..utils.validation import (
    validate_date_is_open,
    validate_date_order,
    validate_non_negative_amount,
    validate_positive_amount,
)


def sync_invoice_journal(invoice, delete=False):
    """
    Creates or updates the GL journal entry for an invoice.
    3.2.4 Generate journal entry for invoice (Debit A/R, Credit Revenue)
    """
    if not invoice:
        return
    
    with db.session.no_autoflush:
        # Journal entries only exist for posted invoices with a financial impact:
        # deleted, draft and cancelled invoices, invoices without lines, and
        # zero-value invoices (e.g. issued for documentation purposes) get none.
        # A zero-value entry would consist solely of zero-amount lines, which the
        # journal rules reject everywhere else.
        valid_statuses = ['approved', 'sent', 'paid', 'overdue']
        has_value = to_decimal(invoice.total or 0) > 0
        if delete or invoice.status not in valid_statuses or not invoice.all_lines() or not has_value:
            # If a journal entry exists, delete it
            if invoice.id:
                existing_journal = JournalEntry.query.filter_by(source_module="INV", source_id=invoice.id).first()
                if existing_journal:
                    db.session.delete(existing_journal)
            return

        # Find existing journal entry or create new one
        journal_entry = None
        if invoice.id:
            # Check session first to avoid double creation during the same flush cycle
            for obj in db.session.new | db.session.dirty:
                if isinstance(obj, JournalEntry) and obj.source_module == "INV" and obj.source_id == invoice.id:
                    journal_entry = obj
                    break
            
            if not journal_entry:
                journal_entry = JournalEntry.query.filter_by(source_module="INV", source_id=invoice.id).first()
        
        if not journal_entry:
            journal_entry = JournalEntry(
                source_module="INV",
                source_id=invoice.id,
                transaction_type="Invoice"
            )
            db.session.add(journal_entry)

        # Update journal entry fields
        journal_entry.date = invoice.issue_date
        journal_entry.memo = f"Invoice {invoice.invoice_number}"
        journal_entry.reference = f"INV-{invoice.invoice_number}"
        journal_entry.customer_id = invoice.customer_id
        if invoice.id:
            journal_entry.source_id = invoice.id
        
        # Clear existing lines and rebuild them
        # (Cascade delete-orphan handles the actual deletion)
        journal_entry.lines = []
        
        # Get Accounts Receivable account
        ar_account = Account.query.filter_by(subtype='Accounts Receivable').first()
        if not ar_account:
            ar_account = Account.query.filter_by(code='1200').first()
        
        if not ar_account:
            raise ValueError("Accounts Receivable account not found")

        # Debit A/R for the full invoice total
        ar_line = JournalEntryLine(
            account_id=ar_account.id,
            debit=to_decimal(invoice.total or zero()),
            credit=zero(),
            description=f"Accounts Receivable - Invoice {invoice.invoice_number}"
        )
        journal_entry.lines.append(ar_line)
        
        # Credit Revenue for each line. `all_lines` is the same view the totals
        # are calculated from, so lines added or removed in this flush are
        # credited (or no longer credited) and the entry stays balanced.
        for line in invoice.all_lines():
            revenue_line = JournalEntryLine(
                account_id=line.account_id,
                debit=zero(),
                credit=to_decimal(line.line_total or zero()),
                description=line.description
            )
            journal_entry.lines.append(revenue_line)
            
        # Handle Tax if any
        tax_breakdown = invoice.tax_breakdown
        for tax_item in tax_breakdown:
            amount = to_decimal(tax_item['amount'])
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
                
            tax_line = JournalEntryLine(
                account_id=tax_account_id,
                debit=zero(),
                credit=amount,
                description=f"Tax ({tax_item['name']}) - Invoice {invoice.invoice_number}"
            )
            journal_entry.lines.append(tax_line)

def post_invoice(invoice_id):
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
    Completes a posted invoice that has nothing left to collect.

    This is the last step of the normal flow (draft -> approved -> sent -> paid) for
    invoices where no payment can be recorded, most notably zero-value invoices
    issued for documentation purposes: their balance is already 0, so the user
    completes them explicitly instead of recording a payment of 0.
    """
    invoice = db.session.get(Invoice, invoice_id)
    if not invoice:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    if invoice.status not in ('approved', 'sent', 'overdue'):
        raise ValueError(
            f"Cannot mark invoice {invoice.invoice_number} as paid because its status is "
            f"'{invoice.status}'. Only a posted invoice can be completed."
        )

    # Recalculate first so a stale balance cannot slip a paid invoice through.
    invoice.calculate_totals()
    if to_decimal(invoice.balance or 0) != zero():
        raise ValueError(
            f"Invoice {invoice.invoice_number} still has a balance of {invoice.balance}; "
            "record a payment instead."
        )

    invoice.status = 'paid'
    update_customer_balance(invoice.customer_id)

    db.session.flush()
    return invoice

def update_customer_balance(customer_id):
    """
    3.2.5 Update customer A/R balance
    Recalculates the total balance for a customer based on their invoices.
    """
    customer = db.session.get(Customer, customer_id)
    if not customer:
        raise ValueError(f"Customer with id {customer_id} not found")
    
    # Sum of all invoice balances
    total_balance = sum(invoice.balance for invoice in customer.invoices if invoice.status != 'cancelled')
    customer.balance = total_balance
    
    db.session.add(customer)
    return customer
