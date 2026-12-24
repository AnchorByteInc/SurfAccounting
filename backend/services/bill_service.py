"""The bill lifecycle: approval, voiding and deletion.

A bill is the mirror image of an invoice — the vendor is owed rather than the
customer owing — so the same rules apply and live in the same places: approval
posts to the ledger and validates the dates and lines, a posted bill is frozen,
and voiding keeps the document and reverses its entry instead of erasing it.
"""

from datetime import date

from ..extensions import db
from ..models.account import Account
from ..models.bill import Bill
from ..models.document import LEDGER_STATUSES
from ..models.journal import JournalEntry, JournalEntryLine
from ..models.vendor import Vendor
from ..utils.authz import check_approval_limit
from ..utils.currency import get_base_currency, to_base_money
from ..utils.ledger import (
    BILL_MODULE,
    BILL_REVERSAL_MODULE,
    delete_source_journal,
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


def post_bill(bill_id, override_credit_limit=False):
    """
    Finalizes a bill:
    3.4.2 Generate journal entry (Debit Expense, Credit A/P)
    3.4.3 Update vendor A/P balance
    Also validates that the date is not in a closed period (10.1.6).
    """
    bill = db.session.get(Bill, bill_id)
    if not bill:
        raise ValueError(f"Bill with id {bill_id} not found")
    
    # 10.1.1 Validation edge cases
    validate_date_order(bill.issue_date, bill.due_date)
    
    if not bill.all_lines():
        raise ValueError("Cannot post a bill with no lines.")
        
    for line in bill.all_lines():
        validate_positive_amount(line.quantity, f"Line '{line.description}' quantity")
        validate_non_negative_amount(line.unit_cost, f"Line '{line.description}' unit cost")

    validate_date_is_open(bill.issue_date)
    
    if bill.status != 'draft':
        raise ValueError(f"Bill {bill.bill_number} is already approved or cancelled")

    # Approving a bill commits the business (M-11) and creates the payable, so the
    # account's approval limit and the vendor's credit limit are both checked here
    # (M-16) — the same place an invoice checks them.
    check_approval_limit(bill.total, f"bill {bill.bill_number}")
    ensure_within_credit_limit(bill, override=override_credit_limit)

    # A foreign bill cannot be posted until its rate is known: the ledger has to
    # be debited in the functional currency, and guessing one would post an
    # expense that does not match what the vendor was paid.
    base_currency = get_base_currency()
    if bill.currency != base_currency and not bill.exchange_rate:
        raise ValueError(
            f"Bill {bill.bill_number} is in {bill.currency}. Enter the exchange "
            f"rate to {base_currency} before approving it."
        )

    # 3.4.1 Calculate bill totals
    bill.calculate_totals()

    # Update bill status
    bill.status = 'approved'
    
    # Sync GL
    sync_bill_gl(bill.id)
    
    # 3.4.3 Update vendor A/P balance
    update_vendor_balance(bill.vendor_id)
    
    db.session.flush()
    return bill

def sync_bill_gl(bill_id, delete=False):
    """
    Creates or updates the GL transaction for a bill.
    Used when a bill is approved, when a flush touches a posted bill, and — with
    `delete` — when the bill itself is removed.

    A cancelled bill keeps the entry it posted and gains a reversing one, so the
    document, its number and the period it was reported in all survive.
    """
    bill = db.session.get(Bill, bill_id)
    if not bill:
        return

    with db.session.no_autoflush:
        if delete:
            delete_source_journal(BILL_MODULE, bill_id)
            delete_source_journal(BILL_REVERSAL_MODULE, bill_id)
            return

        if bill.status == 'cancelled':
            reverse_source_journal(
                BILL_MODULE,
                BILL_REVERSAL_MODULE,
                bill.id,
                bill.cancelled_date or date.today(),
                f"Void bill {bill.bill_number}",
                f"VOID-{bill.bill_number}",
            )
            return

        # Only sync for approved/paid/overdue status
        if bill.status not in LEDGER_STATUSES or not bill.all_lines():
            delete_source_journal(BILL_MODULE, bill.id)
            delete_source_journal(BILL_REVERSAL_MODULE, bill.id)
            return

        # Re-approving a bill must not leave the reversal of an earlier void behind.
        delete_source_journal(BILL_REVERSAL_MODULE, bill.id)

        # Find or create JournalEntry
        journal_entry = find_source_journal(BILL_MODULE, bill.id)
        if not journal_entry:
            journal_entry = JournalEntry(
                source_module=BILL_MODULE,
                source_id=bill.id,
                transaction_type="Bill"
            )
            db.session.add(journal_entry)

        # Second line of defence (10.1.6): approval validates the date itself, but
        # nothing forces a caller to go through it. An entry that is only being
        # re-derived on its own date restates nothing, so it is allowed through.
        if journal_entry.id is None or journal_entry.date != bill.issue_date:
            validate_date_is_open(bill.issue_date)

        # Ensure totals are up to date
        bill.calculate_totals()

        # Update header
        journal_entry.date = bill.issue_date
        journal_entry.memo = f"Bill {bill.bill_number}"
        # `BILL-` in front of the bill's own number, exactly as an invoice's entry
        # is `INV-` in front of its number: the reference names the document it
        # came from, whether that number is the vendor's or one this application
        # assigned.
        journal_entry.reference = f"BILL-{bill.bill_number}"
        journal_entry.vendor_id = bill.vendor_id

        # Clear existing lines to rebuild them
        journal_entry.lines = []

        # Get Accounts Payable account
        ap_account = Account.query.filter_by(subtype='Accounts Payable').first()
        if not ap_account:
            ap_account = Account.query.filter_by(code='2000').first()
        
        if not ap_account:
            raise ValueError("Accounts Payable account not found")

        # Credit A/P for the full bill total
        ap_line = JournalEntryLine(
            account_id=ap_account.id,
            debit=zero(),
            credit=to_base_money(bill.total),
            description=f"Accounts Payable - Bill {bill.bill_number}"
        )
        journal_entry.lines.append(ap_line)
        
        # Debit Expense (or asset) for each line. `all_lines` is the same view the
        # totals are calculated from, so lines added or removed in this flush are
        # debited (or no longer debited) and the entry stays balanced. Amounts are
        # converted line by line at the bill's rate, which is also how `base_totals`
        # builds the A/P credit below, so the two always agree.
        for line in bill.all_lines():
            expense_line = JournalEntryLine(
                account_id=line.account_id,
                debit=bill.to_base(line.line_total),
                credit=zero(),
                description=line.description
            )
            journal_entry.lines.append(expense_line)
            
            # Handle taxes that revert to line account (no asset_account_id)
            for tax, line_tax_amount in line.tax_amounts(bill.document_currency()):
                if tax.asset_account_id:
                    continue
                tax_amount = bill.to_base(line_tax_amount)
                if tax_amount > 0:
                    tax_line = JournalEntryLine(
                        account_id=line.account_id,
                        debit=tax_amount,
                        credit=zero(),
                        description=f"Tax ({tax.name}) - {line.description}"
                    )
                    journal_entry.lines.append(tax_line)

        # Handle Tax breakdown for taxes with asset_account_id
        tax_breakdown = bill.tax_breakdown
        for tax_item in tax_breakdown:
            amount = to_decimal(tax_item['amount'])
            if amount <= 0:
                continue
            
            tax_account_id = tax_item.get('asset_account_id')
            if tax_account_id:
                tax_line = JournalEntryLine(
                    account_id=tax_account_id,
                    debit=amount,
                    credit=zero(),
                    description=f"Tax ({tax_item['name']}) - Bill {bill.bill_number}"
                )
                journal_entry.lines.append(tax_line)

def update_vendor_balance(vendor_id):
    """
    3.4.3 Update vendor A/P balance
    Recalculates the total balance for a vendor based on their bills.

    Only posted bills count: a draft is not a payable yet, and including it would
    make the subsidiary ledger disagree with the A/P control account whenever a
    draft exists (F-07).
    """
    vendor = db.session.get(Vendor, vendor_id)
    if not vendor:
        raise ValueError(f"Vendor with id {vendor_id} not found")
    
    # Sum of all posted bill balances
    total_balance = sum(
        bill.balance for bill in vendor.bills if bill.status in LEDGER_STATUSES
    )
    vendor.balance = total_balance
    
    db.session.add(vendor)
    return vendor

def void_bill(bill_id, void_date=None):
    """
    Voids a bill without erasing it (F-05, F-04).

    1. Refuses a bill that has payments recorded against it
    2. Sets the status to 'cancelled' and records the date of the void
    3. Posts a reversing entry for the bill's own entry, leaving it in place
    4. Updates the vendor A/P balance

    A partly paid bill used to be voidable, which deleted the bill's entry while
    the payment's entry stayed: the A/P control account then disagreed with the
    vendor balance for good. The payments have to be deleted first, which takes
    the cash back out of the ledger as well.
    """
    bill = db.session.get(Bill, bill_id)
    if not bill:
        raise ValueError(f"Bill with id {bill_id} not found")
    
    if bill.status == 'cancelled':
        return bill

    payments = bill.all_payments()
    if payments:
        raise ValueError(
            f"Bill {bill.bill_number} has {len(payments)} payment(s) recorded "
            "against it. Delete them before voiding the bill, so the cash and the "
            "payable are both taken back."
        )

    void_date = void_date or date.today()
    validate_date_is_open(void_date)

    bill.status = 'cancelled'
    bill.cancelled_date = void_date
    bill.calculate_totals() # This will set balance to 0 as per Bill model
    
    # Sync GL (this reverses the bill's entry, leaving it visible)
    sync_bill_gl(bill.id)
    
    # Update vendor balance
    update_vendor_balance(bill.vendor_id)
    
    db.session.flush()
    return bill

def delete_bill(bill):
    """
    Deletes a bill that never reached the ledger (F-04).

    A posted bill must be retained and voided instead: erasing it would take its
    ledger entry with it, and the vendor's payable would lose its evidence. A
    voided bill is part of that record too, so it stays as well.
    """
    if bill.status == 'cancelled':
        raise ValueError(
            f"Bill {bill.bill_number} has been voided, so it cannot be deleted: a "
            "voided document and the entries it reversed are part of the record."
        )

    if not bill.is_editable():
        raise ValueError(
            f"Bill {bill.bill_number} is {bill.status}, so it cannot be deleted. "
            "Void it instead: that keeps the document and its ledger entry and "
            "posts a reversal."
        )

    db.session.delete(bill)
    return bill

def validate_bill_update(bill, payload):
    """
    Refuses an update that would bypass the posting pipeline (F-02, F-08).

    The status is owned by the lifecycle functions above, and a posted bill is
    frozen because its lines and amounts are already in the ledger. The vendor's
    number stays editable while the bill is a draft — it is data entry until the
    document is posted — and is covered by that freeze afterwards.
    """
    validate_field_is_unchanged(
        bill, payload, 'status', "The status",
        "It is set by the bill's own endpoints (/post, /void), which validate the "
        "change and keep the ledger in step.",
    )
    validate_document_is_editable(bill, "Bill")

def get_unpaid_bills(vendor_id=None):
    """
    Returns a list of bills that have a balance > 0 and are not draft or cancelled.
    """
    query = Bill.query.filter(Bill.balance > 0, Bill.status.in_(['approved', 'overdue']))
    if vendor_id:
        query = query.filter(Bill.vendor_id == vendor_id)
    return query.all()
