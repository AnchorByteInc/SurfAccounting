"""Customer and vendor payments: validation, the ledger entry, and corrections.

A payment is the second half of a document's life: it moves money through a
bank, cash or card account and settles what a customer owes (A/R) or what a
vendor is owed (A/P). Both kinds follow the same rules, which live here once —
how much a document can still take, which account the money moves through, and
what the ledger entry looks like — so the REST API and the MCP tools cannot
drift apart on what a payment means.

Nothing is written before a payment is known to be acceptable: the checks run
first, so a refusal leaves the session untouched instead of half-applying a
payment the caller was told had failed.

A payment need not settle anything. A receipt recorded with no `invoice_id` (or
a disbursement with no `bill_id`) is a deposit or a prepayment: the cash is in
the ledger against A/R (or A/P) and no document has been settled yet.
`apply_unapplied_payment` names the document it was for once there is one, which
restates no amount — only the memo and the reference of the entry that was
already posted.

A payment is then immutable. `update_payment` accepts only the descriptive
fields (`method`, `reference`), because changing the amount, the date, the
account or the document a payment settles would restate a ledger entry that has
already been reported on. Correcting a payment means deleting it — which also
removes its entry — and recording the replacement.
"""

from ..extensions import db
from ..models.account import Account
from ..models.bill import Bill
from ..models.invoice import Invoice
from ..models.journal import JournalEntry, JournalEntryLine
from ..models.payment import Payment, VendorPayment
from ..services.bill_service import update_vendor_balance
from ..services.fx_service import get_fx_account
from ..services.invoice_service import update_customer_balance
from ..utils.authz import check_approval_limit
from ..utils.currency import to_base_money
from ..utils.ledger import (
    PAYMENT_MODULE,
    VENDOR_PAYMENT_MODULE,
    delete_source_journal,
    ensure_sufficient_cash,
    find_source_journal,
)
from ..utils.money import zero
from ..utils.validation import validate_date_is_open, validate_positive_amount

#: Statuses in which a document has been posted to the ledger and can take a
#: payment. A draft owes nothing yet and a cancelled document owes nothing any
#: more, so neither may be settled.
INVOICE_PAYABLE_STATUSES = ('approved', 'sent', 'paid', 'overdue')
BILL_PAYABLE_STATUSES = ('approved', 'paid', 'overdue')

#: Fields that only describe how a payment was made. Everything else moves money
#: or a balance, so it is fixed once the payment has been posted.
CUSTOMER_PAYMENT_FIXED_FIELDS = ('amount', 'date', 'customer_id', 'invoice_id', 'account_id')
VENDOR_PAYMENT_FIXED_FIELDS = (
    'amount', 'settlement_amount', 'date', 'vendor_id', 'bill_id', 'account_id',
)


# ---------------------------------------------------------------------------
# Accounts the money moves through
# ---------------------------------------------------------------------------

def resolve_payment_account(account_id):
    """The asset account a payment moves money through (bank, cash or card)."""
    if account_id:
        account = db.session.get(Account, account_id)
        if account is None:
            raise ValueError(f"Payment account with id {account_id} not found")
        return account

    account = Account.query.filter_by(name='Cash').first()
    if account is None:
        account = Account.query.filter_by(code='1000').first()
    if account is None:
        raise ValueError("Cash/Bank account not found")
    return account


def _resolve_control_account(subtype, code, label):
    """The A/R or A/P control account the ledger entry posts against."""
    account = Account.query.filter_by(subtype=subtype).first()
    if account is None:
        account = Account.query.filter_by(code=code).first()
    if account is None:
        raise ValueError(f"{label} account not found")
    return account


def resolve_ar_account():
    """The Accounts Receivable control account customer payments credit."""
    return _resolve_control_account('Accounts Receivable', '1200', 'Accounts Receivable')


def resolve_ap_account():
    """The Accounts Payable control account vendor payments debit."""
    return _resolve_control_account('Accounts Payable', '2000', 'Accounts Payable')


# ---------------------------------------------------------------------------
# What a document can still take
# ---------------------------------------------------------------------------

def _outstanding(document):
    """How much of `document` a payment may still cover.

    The document's stored balance is deliberately not used: it is only as fresh
    as the last flush, and an overpayment has to be caught before the session is
    touched. The payments are summed directly instead, including the pending
    ones this flush is about to write.

    A posted credit note has already taken its part off the document, so it is
    subtracted as well: without it a payment could overpay an invoice a credit
    note has reduced, and the excess would post to A/R while the balance clamped
    at zero. A bill has no credits, and `applied_credits_total` is zero for it.
    """
    settled = sum(
        (to_base_money(payment.amount or 0) for payment in document.all_payments()),
        zero(),
    )
    credited = to_base_money(document.applied_credits_total())
    return to_base_money(document.total or 0) - settled - credited


def _invoice_to_pay(invoice_id, customer_id, amount):
    """The invoice this payment settles, once it is clear it may take it.

    The ownership check lives here rather than in the schema because it needs
    both sides of the payment: an invoice belonging to another customer must be
    refused before it reduces that customer's A/R.
    """
    invoice = db.session.get(Invoice, invoice_id)
    if invoice is None:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    if invoice.customer_id != customer_id:
        raise ValueError(
            f"Invoice {invoice.invoice_number} belongs to customer "
            f"{invoice.customer_id}, not {customer_id}."
        )

    if invoice.status not in INVOICE_PAYABLE_STATUSES:
        raise ValueError(
            f"Cannot pay invoice {invoice_id} because its status is "
            f"{invoice.status}. It must be approved first."
        )

    outstanding = _outstanding(invoice)
    if amount > outstanding:
        raise ValueError(
            f"Payment of {amount} exceeds the {outstanding} still outstanding on "
            f"invoice {invoice.invoice_number}. Record the excess as a separate "
            "payment or a customer credit."
        )
    return invoice


def _bill_to_pay(bill_id, vendor_id, amount):
    """The bill this payment settles, once it is clear it may take it."""
    bill = db.session.get(Bill, bill_id)
    if bill is None:
        raise ValueError(f"Bill with id {bill_id} not found")

    if bill.vendor_id != vendor_id:
        raise ValueError(
            f"Bill {bill.bill_number} belongs to vendor {bill.vendor_id}, "
            f"not {vendor_id}."
        )

    if bill.status not in BILL_PAYABLE_STATUSES:
        raise ValueError("Bill must be approved before payment.")

    outstanding = _outstanding(bill)
    if amount > outstanding:
        raise ValueError(
            f"Payment of {amount} exceeds the {outstanding} still outstanding on "
            f"bill {bill.bill_number}. Record the excess as a separate payment or "
            "a vendor credit."
        )
    return bill


# ---------------------------------------------------------------------------
# Ledger entries
# ---------------------------------------------------------------------------

def _payment_entry(payment, module):
    """This payment's ledger entry, created if the payment has none yet."""
    entry = find_source_journal(module, payment.id)
    if entry is None:
        entry = JournalEntry(
            source_module=module,
            source_id=payment.id,
            transaction_type='Payment',
        )
        db.session.add(entry)
    return entry


def _post_customer_payment(payment, payment_account, ar_account):
    """Debit the account the money arrived in, credit A/R, book any FX difference (3.3.3).

    The receivable is cleared by `amount` and the account is charged
    `settled_amount`; a foreign invoice posted at one rate and received at another
    leaves the difference between the two, which is a realised exchange gain or
    loss rather than a residue on A/R.
    """
    entry = _payment_entry(payment, PAYMENT_MODULE)

    # The header is filled in before any amount is converted: reading the ledger's
    # currency queries the settings row, and an autoflush at that point would try
    # to insert an entry with no date.
    entry.date = payment.date
    entry.memo = (
        f"Payment from customer {payment.customer_id}"
        + (f" for invoice {payment.invoice_id}" if payment.invoice_id else "")
    )
    entry.reference = f"PAY-{payment.id}"
    entry.customer_id = payment.customer_id
    entry.vendor_id = None

    amount = to_base_money(payment.amount)
    settled = to_base_money(payment.settled_amount)

    lines = [
        JournalEntryLine(
            account_id=ar_account.id,
            debit=zero(),
            credit=amount,
            description=f"Accounts Receivable - Customer Payment {payment.id}",
        ),
    ]

    exchange_difference = settled - amount
    if exchange_difference != 0:
        # Receiving more than the receivable clears is a gain, less is a loss.
        gain = exchange_difference > 0
        fx_account = get_fx_account(gain=gain)
        lines.append(JournalEntryLine(
            account_id=fx_account.id,
            debit=zero() if gain else abs(exchange_difference),
            credit=abs(exchange_difference) if gain else zero(),
            description=(
                f"Exchange {'gain' if gain else 'loss'} - "
                f"Customer Payment {payment.id}"
            ),
        ))

    lines.append(JournalEntryLine(
        account_id=payment_account.id,
        debit=settled,
        credit=zero(),
        description=f"Payment - {payment.method or 'Cash'}",
    ))
    entry.lines = lines
    return entry


def _post_vendor_payment(payment, payment_account, ap_account):
    """Debit A/P, credit the account the money left, and book any FX difference (3.5.2).

    The liability is cleared by `amount` and the account is charged
    `settled_amount`; a foreign bill posted at one rate and settled at another
    leaves the difference between the two, which is a realised exchange gain or
    loss rather than a residue on A/P.
    """
    entry = _payment_entry(payment, VENDOR_PAYMENT_MODULE)

    # As above: the header first, so the currency lookup's autoflush has a
    # complete row to insert.
    entry.date = payment.date
    entry.memo = (
        f"Payment to vendor {payment.vendor_id}"
        + (f" for bill {payment.bill_id}" if payment.bill_id else "")
    )
    entry.reference = f"VPAY-{payment.id}"
    entry.vendor_id = payment.vendor_id
    entry.customer_id = None

    amount = to_base_money(payment.amount)
    settled = to_base_money(payment.settled_amount)

    lines = [
        JournalEntryLine(
            account_id=ap_account.id,
            debit=amount,
            credit=zero(),
            description=f"Accounts Payable - Vendor Payment {payment.id}",
        ),
    ]

    exchange_difference = settled - amount
    if exchange_difference != 0:
        gain = exchange_difference < 0
        fx_account = get_fx_account(gain=gain)
        lines.append(JournalEntryLine(
            account_id=fx_account.id,
            debit=zero() if gain else abs(exchange_difference),
            credit=abs(exchange_difference) if gain else zero(),
            description=(
                f"Exchange {'gain' if gain else 'loss'} - "
                f"Vendor Payment {payment.id}"
            ),
        ))

    lines.append(JournalEntryLine(
        account_id=payment_account.id,
        debit=zero(),
        credit=settled,
        description=f"Payment - {payment.method or 'Cash'}",
    ))
    entry.lines = lines
    return entry


def sync_customer_payment_journal(payment):
    """Re-derive the ledger entry of an already posted customer payment.

    Only an entry that exists is rewritten: a payment without one was never
    posted (or its entry was lost), and posting it now would put cash in the
    ledger for a document that may never have been recognised. `delete_payment`
    removes the entry instead.
    """
    if find_source_journal(PAYMENT_MODULE, payment.id) is None:
        return None
    return _post_customer_payment(
        payment,
        resolve_payment_account(payment.account_id),
        resolve_ar_account(),
    )


def sync_vendor_payment_journal(payment):
    """Re-derive the ledger entry of an already posted vendor payment."""
    if find_source_journal(VENDOR_PAYMENT_MODULE, payment.id) is None:
        return None
    return _post_vendor_payment(
        payment,
        resolve_payment_account(payment.account_id),
        resolve_ap_account(),
    )


# ---------------------------------------------------------------------------
# Recording a payment
# ---------------------------------------------------------------------------

def apply_payment(amount, date_paid, customer_id, invoice_id=None, method='Cash', account_id=None,
                  settlement_amount=None):
    """Record a payment from a customer (3.3.1-3.3.4).

    Every rule is checked before the payment row exists, so a rejected payment
    leaves neither a row nor a journal entry behind: the amount must fit what
    the invoice still owes, the invoice must belong to this customer and be
    posted, the date must fall in an open period (10.1.6) and the amount must be
    positive (10.1.1). A payment with no `invoice_id` is an unapplied receipt
    that only moves cash against A/R.

    `amount` clears the invoice's receivable and is in the ledger's functional
    currency. `settlement_amount` is what actually arrived in the account, also in
    the functional currency; it only differs from `amount` when a foreign invoice
    was received at a different rate on the way in, and the difference is posted
    as a realised exchange gain or loss.
    """
    validate_date_is_open(date_paid)
    validate_positive_amount(amount, "Payment amount")
    # A payment moves money, so it is a commitment like a posting: an account with
    # an approval limit may not move more than it at once (M-11).
    check_approval_limit(amount, "payment")
    amount = to_base_money(amount)

    if settlement_amount is not None:
        validate_positive_amount(settlement_amount, "Amount received into the account")
        settlement_amount = to_base_money(settlement_amount)

    payment_account = resolve_payment_account(account_id)
    ar_account = resolve_ar_account()
    if invoice_id:
        _invoice_to_pay(invoice_id, customer_id, amount)

    payment = Payment(
        amount=amount,
        settlement_amount=settlement_amount,
        date=date_paid,
        customer_id=customer_id,
        invoice_id=invoice_id,
        account_id=payment_account.id,
        method=method,
    )
    db.session.add(payment)
    # Flush for the id the entry's reference is built from.
    db.session.flush()

    _post_customer_payment(payment, payment_account, ar_account)

    # 3.3.2 Update the invoice balance, which `prepare_documents` has already
    # recalculated from the payment this flush inserted.
    update_customer_balance(customer_id)

    return payment


def apply_vendor_payment(amount, date_paid, vendor_id, bill_id=None, method='Cash', account_id=None,
                         settlement_amount=None, reference=None):
    """Record a payment to a vendor (3.5.1-3.5.3).

    `amount` clears the bill's liability and is in the ledger's functional
    currency. `settlement_amount` is what actually left the bank or credit card
    account, also in the functional currency; it only differs from `amount` when
    a foreign bill was converted at a different rate on the way out, and the
    difference is posted as a realised exchange gain or loss.

    Closed periods (10.1.6), positive amounts (10.1.1) and an account that can
    cover the outflow (10.1.5) are all checked before anything is written.
    """
    validate_date_is_open(date_paid)
    validate_positive_amount(amount, "Vendor payment amount")
    check_approval_limit(amount, "vendor payment")
    amount = to_base_money(amount)

    if settlement_amount is None:
        settled = amount
    else:
        validate_positive_amount(settlement_amount, "Amount charged to the account")
        settled = to_base_money(settlement_amount)

    payment_account = resolve_payment_account(account_id)
    ap_account = resolve_ap_account()
    if bill_id:
        _bill_to_pay(bill_id, vendor_id, amount)

    # The money leaves the account here, so it has to be there to leave.
    ensure_sufficient_cash(payment_account, settled)

    payment = VendorPayment(
        amount=amount,
        settlement_amount=settled,
        date=date_paid,
        vendor_id=vendor_id,
        bill_id=bill_id,
        account_id=payment_account.id,
        method=method,
        reference=reference,
    )
    db.session.add(payment)
    # Flush for the id the entry's reference is built from.
    db.session.flush()

    _post_vendor_payment(payment, payment_account, ap_account)

    # 3.5.3 Update the bill and vendor balances, which `prepare_documents` has
    # already recalculated from the payment this flush inserted.
    update_vendor_balance(vendor_id)

    return payment


# ---------------------------------------------------------------------------
# Applying an unapplied receipt
# ---------------------------------------------------------------------------

def apply_unapplied_payment(payment, invoice_id):
    """Attach an unapplied customer receipt to the invoice it settles.

    A receipt recorded with no `invoice_id` is a deposit: the money is in the
    account and the receivable has been credited, but nothing has been settled.
    Naming the invoice later moves that receipt onto the document it was for,
    which changes no amount — the entry was posted for exactly this money and
    stays as it is, and only the memo and the reference that name the document
    are re-derived. The invoice's balance and the customer's A/R follow.

    The document is judged the same way a payment recorded against it would be:
    it has to exist, belong to the customer who paid, be posted, and still owe
    at least the amount being applied. A payment is applied once — moving it to
    another document is a deletion and a fresh receipt, so the ledger keeps one
    story about where the money went.
    """
    if payment.invoice_id is not None:
        attached = (
            payment.invoice.invoice_number
            if payment.invoice is not None else payment.invoice_id
        )
        raise ValueError(
            f"Payment {payment.id} is already applied to invoice {attached}. Delete "
            "it and re-record the payment to move it to another invoice."
        )

    if invoice_id is None:
        raise ValueError("An invoice id is required to apply a payment.")

    invoice = _invoice_to_pay(
        invoice_id, payment.customer_id, to_base_money(payment.amount or 0)
    )

    payment.invoice_id = invoice.id
    # Flushed before the invoice is recalculated: its balance is read from the
    # payments recorded against it, and this one only points at it once the row
    # has been written.
    db.session.flush()

    # The amounts do not change, so re-deriving the entry keeps it balanced; what
    # changes is the document its memo and reference name.
    sync_customer_payment_journal(payment)
    invoice.calculate_totals()
    update_customer_balance(payment.customer_id)

    db.session.flush()
    return payment


def apply_unapplied_vendor_payment(payment, bill_id):
    """Attach an unapplied vendor payment to the bill it settles.

    The mirror of `apply_unapplied_payment`: a payment recorded with no `bill_id`
    is a prepayment to a vendor, and naming the bill later settles it without
    restating the entry that already took the money out of the account.
    """
    if payment.bill_id is not None:
        attached = (
            payment.bill.bill_number if payment.bill is not None else payment.bill_id
        )
        raise ValueError(
            f"Vendor payment {payment.id} is already applied to bill {attached}. "
            "Delete it and re-record the payment to move it to another bill."
        )

    if bill_id is None:
        raise ValueError("A bill id is required to apply a vendor payment.")

    bill = _bill_to_pay(bill_id, payment.vendor_id, to_base_money(payment.amount or 0))

    payment.bill_id = bill.id
    # As above: the bill's balance is read from the payments recorded against it.
    db.session.flush()

    sync_vendor_payment_journal(payment)
    bill.calculate_totals()
    update_vendor_balance(payment.vendor_id)

    db.session.flush()
    return payment


# ---------------------------------------------------------------------------
# Correcting a payment
# ---------------------------------------------------------------------------

def _reject_fixed_fields(payment, changes, fixed_fields):
    """Refuse an edit that would restate a posted ledger entry."""
    rejected = sorted(field for field in fixed_fields if field in changes)
    if rejected:
        raise ValueError(
            f"Payment {payment.id} is already posted to the ledger, so "
            f"{', '.join(rejected)} cannot be changed. Delete it and record the "
            "correct payment instead."
        )


def _reopen(document):
    """Put a document back in the flow when a removed payment leaves a balance.

    Without this a document whose only payment was deleted stays `paid` while
    owing money again, and neither the workflow nor the aging report can see it.
    Recalculating after the status change is what restores the balance: while the
    document is still `paid` with no payments left, `calculate_totals` reads it as
    completed and pins the balance at zero.
    """
    if document is None or document.status != 'paid':
        return

    document.status = 'approved'
    document.calculate_totals()


def update_payment(payment, changes):
    """Apply the descriptive fields in `changes` to a posted customer payment.

    `changes` is the payload the caller sent, so a field that moves money can be
    recognised and refused instead of silently rewriting the ledger.
    """
    _reject_fixed_fields(payment, changes, CUSTOMER_PAYMENT_FIXED_FIELDS)
    validate_date_is_open(payment.date)

    if 'method' in changes:
        payment.method = changes['method']

    # The method appears in the entry's descriptions, so re-derive it. The
    # amounts are unchanged, which is why the entry still balances.
    sync_customer_payment_journal(payment)
    return payment


def update_vendor_payment(payment, changes):
    """Apply the descriptive fields in `changes` to a posted vendor payment."""
    _reject_fixed_fields(payment, changes, VENDOR_PAYMENT_FIXED_FIELDS)
    validate_date_is_open(payment.date)

    if 'method' in changes:
        payment.method = changes['method']
    if 'reference' in changes:
        payment.reference = changes['reference']

    sync_vendor_payment_journal(payment)
    return payment


def delete_payment(payment):
    """Remove a customer payment and the ledger entry it posted.

    Refused inside a closed accounting period: the entry is part of a month that
    has been reported on, and removing it there would restate figures that were
    signed off. The invoice balance is recalculated from the payments that are
    left, so the register, the customer balance and the ledger agree again.
    """
    validate_date_is_open(payment.date)

    customer_id = payment.customer_id
    invoice = payment.invoice
    delete_source_journal(PAYMENT_MODULE, payment.id)
    db.session.delete(payment)
    # Flush so `prepare_documents` recalculates the invoice without this payment.
    db.session.flush()

    _reopen(invoice)
    update_customer_balance(customer_id)
    return payment


def delete_vendor_payment(payment):
    """Remove a vendor payment and the ledger entry it posted."""
    validate_date_is_open(payment.date)

    vendor_id = payment.vendor_id
    bill = payment.bill
    delete_source_journal(VENDOR_PAYMENT_MODULE, payment.id)
    db.session.delete(payment)
    db.session.flush()

    _reopen(bill)
    update_vendor_balance(vendor_id)
    return payment
