"""The credit note lifecycle: posting, applying, voiding and deleting.

A posted invoice is frozen (F-08), so correcting one is a document of its own
rather than an edit. A credit note is that document, and it has two shapes: one
that names the invoice it corrects, and one that names nothing and stays an open
credit the customer holds until there is an invoice to apply it to.

Both post the mirror image of the invoice they answer — debit the revenue, debit
the sales tax, credit A/R — so the correction is visible in the ledger next to what
it corrects instead of restating a period that was already reported on. Voiding a
note keeps it, its number and its entry, and posts a reversal on the date the void
was recorded, exactly as voiding an invoice does.

Every status change a credit note can go through lives here, because each one has
a ledger consequence and they all have to validate the same things: the date, the
accounting period it lands in, and the lines it posts. The API only ever calls
these functions, so a caller cannot reach a status this module would not allow.
"""

from datetime import date

from ..extensions import db
from ..models.account import Account
from ..models.credit_note import (
    POSTED_STATUSES,
    CreditNote,
)
from ..models.document import LEDGER_STATUSES
from ..models.invoice import Invoice
from ..models.journal import JournalEntry, JournalEntryLine
from ..services.invoice_service import update_customer_balance
from ..services.payment_service import resolve_ar_account
from ..utils.authz import check_approval_limit
from ..utils.configuration import document_prefix
from ..utils.currency import get_base_currency, to_base_money
from ..utils.ledger import (
    CREDIT_NOTE_MODULE,
    CREDIT_NOTE_REVERSAL_MODULE,
    delete_source_journal,
    find_source_journal,
    reverse_source_journal,
)
from ..utils.money import to_decimal, zero
from ..utils.validation import (
    validate_date_is_open,
    validate_document_is_editable,
    validate_field_is_unchanged,
    validate_non_negative_amount,
    validate_positive_amount,
)


def _tax_liability_account_id(tax):
    """The account a sales tax is debited to when a credit note takes it back.

    The rate carries its own liability account when the chart of accounts was set
    up that way; otherwise the same two fallbacks `sync_invoice_journal` uses, so a
    note credits back the account the invoice paid the tax into.
    """
    if tax.liability_account_id:
        return tax.liability_account_id

    account = Account.query.filter_by(name='Sales Tax Payable').first()
    if account is None:
        account = Account.query.filter_by(code='2200').first()
    if account is None:
        raise ValueError("Sales Tax Payable account not found")
    return account.id


def _credit_note_reference(note):
    """The reference the ledger shows for this note: `CN-0001`.

    `prepare_document` already assigns numbers in that form, so the number is used
    as it stands; a note imported with a number of its own gets the prefix added.
    """
    number = note.credit_note_number or ''
    prefix = document_prefix('credit_note')
    if number.startswith(f'{prefix}-'):
        return number
    return f'{prefix}-{number}'


def sync_credit_note_journal(note, delete=False):
    """Create, update, reverse or remove a credit note's ledger entry.

    The entry is the mirror image of the one the invoice posted (3.2.4): every line
    is debited to the account the invoice credited, each tax is debited to the
    account it was paid into, and A/R is credited for the note total. A draft, a
    note with no value and a note being deleted have no entry at all; a cancelled
    one keeps the entry it posted and gains a reversal, so the document, its number
    and the period it was reported in all survive.
    """
    if not note:
        return

    with db.session.no_autoflush:
        has_value = to_decimal(note.total or 0) > 0

        if note.status == 'cancelled' and not delete:
            reverse_source_journal(
                CREDIT_NOTE_MODULE,
                CREDIT_NOTE_REVERSAL_MODULE,
                note.id,
                note.cancelled_date or date.today(),
                f"Void credit note {note.credit_note_number}",
                f"VOID-{note.credit_note_number}",
            )
            return

        if delete or note.status not in POSTED_STATUSES or not note.all_lines() or not has_value:
            # A draft is not in the ledger yet, and a zero-value note has nothing
            # to post: an entry of zero-amount lines is refused by the journal
            # rules everywhere else.
            delete_source_journal(CREDIT_NOTE_MODULE, note.id)
            delete_source_journal(CREDIT_NOTE_REVERSAL_MODULE, note.id)
            return

        # Posting a note that was voided before must not leave the reversal behind.
        delete_source_journal(CREDIT_NOTE_REVERSAL_MODULE, note.id)

        journal_entry = find_source_journal(CREDIT_NOTE_MODULE, note.id)
        if not journal_entry:
            journal_entry = JournalEntry(
                source_module=CREDIT_NOTE_MODULE,
                source_id=note.id,
                transaction_type='Credit note',
            )
            db.session.add(journal_entry)

        # Second line of defence (10.1.6): the lifecycle functions validate the
        # date themselves, but nothing forces a caller to go through them. An entry
        # that is only being re-derived on its own date restates nothing, so it is
        # allowed through without the check.
        if journal_entry.id is None or journal_entry.date != note.issue_date:
            validate_date_is_open(note.issue_date)

        # The entry has to post the totals the note reports, including a line that
        # was added or removed in the same flush.
        note.calculate_totals()

        memo = f"Credit note {note.credit_note_number}"
        invoice = note.invoice
        if invoice is not None:
            memo = f"{memo} for invoice {invoice.invoice_number}"

        journal_entry.date = note.issue_date
        journal_entry.memo = memo
        journal_entry.reference = _credit_note_reference(note)
        journal_entry.customer_id = note.customer_id
        if note.id:
            journal_entry.source_id = note.id

        # Clear existing lines and rebuild them (cascade delete-orphan removes the
        # rows themselves).
        journal_entry.lines = []

        own_currency = note.document_currency()
        for line in note.all_lines():
            line_total = note.to_base(line.line_total or zero())
            if line_total > 0:
                journal_entry.lines.append(JournalEntryLine(
                    account_id=line.account_id,
                    debit=line_total,
                    credit=zero(),
                    description=line.description,
                ))

            for tax, line_tax_amount in line.tax_amounts(own_currency):
                amount = note.to_base(line_tax_amount)
                if amount <= 0:
                    continue
                journal_entry.lines.append(JournalEntryLine(
                    account_id=_tax_liability_account_id(tax),
                    debit=amount,
                    credit=zero(),
                    description=(
                        f"Tax ({tax.name}) - Credit note {note.credit_note_number}"
                    ),
                ))

        # Credit A/R for the whole note: the receivable the invoice raised is what
        # the credit reduces, whether or not the note names that invoice.
        journal_entry.lines.append(JournalEntryLine(
            account_id=resolve_ar_account().id,
            debit=zero(),
            credit=to_base_money(note.total or zero()),
            description=f"Accounts Receivable - Credit note {note.credit_note_number}",
        ))


def post_credit_note(note_id):
    """Post a draft credit note, which is what puts the credit in the ledger.

    Posting recognizes the correction, so it is the step that debits the revenue
    and the tax and credits A/R. A note that names an invoice is posted as
    `applied`, because its credit is already spent on that invoice's receivable; one
    that names nothing is `approved`, an open credit the customer holds.

    Nothing is written before the note is known to be acceptable: an empty or
    zero-value note corrects nothing, a foreign note cannot be converted without a
    rate, and the date has to fall in a period that is still open (10.1.6).
    """
    note = db.session.get(CreditNote, note_id)
    if not note:
        raise ValueError(f"Credit note with id {note_id} not found")

    if note.status != 'draft':
        raise ValueError(
            f"Credit note {note.credit_note_number} is {note.status}, so it cannot be "
            "posted again. Only a draft can be posted."
        )

    validate_date_is_open(note.issue_date)

    # Ensure the totals are up to date before the note is judged.
    note.calculate_totals()

    if not note.all_lines():
        raise ValueError(
            f"Credit note {note.credit_note_number} has no lines, so there is nothing "
            "to credit."
        )

    if to_decimal(note.total or 0) <= 0:
        raise ValueError(
            f"Credit note {note.credit_note_number} has no value, and a credit note "
            "with no value corrects nothing."
        )

    # Posting the note commits the business to giving the money back, so it is a
    # commitment like any other (M-11).
    check_approval_limit(note.total, f"credit note {note.credit_note_number}")

    # A foreign note cannot be posted until its rate is known: the ledger has to be
    # debited in the functional currency, and guessing a rate would credit back an
    # amount the customer was never charged.
    base_currency = get_base_currency()
    if note.currency != base_currency and not note.exchange_rate:
        raise ValueError(
            f"Credit note {note.credit_note_number} is in {note.currency}. Enter the "
            f"exchange rate to {base_currency} before posting it."
        )

    for line in note.all_lines():
        validate_positive_amount(line.quantity, f"Line '{line.description}' quantity")
        validate_non_negative_amount(line.unit_price, f"Line '{line.description}' unit price")

    # The credit is spent the moment it is posted when the note names the invoice it
    # corrects; otherwise it stays available to apply later.
    note.status = 'applied' if note.invoice_id else 'approved'
    note.calculate_totals()

    sync_credit_note_journal(note)

    # The invoice's balance follows the credit, so it is restated with it.
    if note.invoice is not None:
        note.invoice.calculate_totals()

    update_customer_balance(note.customer_id)

    db.session.flush()
    return note


def apply_credit_note(note_id, invoice_id):
    """Apply an open credit to an invoice, settling part of its receivable.

    An open note is money the customer holds rather than owes. Applying it attaches
    it to one invoice of that same customer, which reduces that invoice's balance
    and takes the credit out of the customer's open balance — the money is not
    counted twice, and the customer's statement shows the invoice and its
    correction next to each other.

    The note may only take off what the invoice still owes: an invoice that has
    been paid, or credited, cannot absorb more than is left of it.
    """
    note = db.session.get(CreditNote, note_id)
    if not note:
        raise ValueError(f"Credit note with id {note_id} not found")

    if not note.is_posted():
        raise ValueError(
            f"Credit note {note.credit_note_number} is {note.status}, so it cannot be "
            "applied. Post it first."
        )

    if note.invoice_id is not None:
        attached = note.invoice.invoice_number if note.invoice is not None else note.invoice_id
        raise ValueError(
            f"Credit note {note.credit_note_number} is already applied to invoice "
            f"{attached}. Void it and issue a new note to move the credit elsewhere."
        )

    invoice = db.session.get(Invoice, invoice_id)
    if invoice is None:
        raise ValueError(f"Invoice with id {invoice_id} not found")

    if invoice.customer_id != note.customer_id:
        raise ValueError(
            f"Invoice {invoice.invoice_number} belongs to customer "
            f"{invoice.customer_id}, not {note.customer_id}. A credit can only settle "
            "a document of the customer who holds it."
        )

    if invoice.status not in LEDGER_STATUSES:
        raise ValueError(
            f"Cannot apply credit note {note.credit_note_number} to invoice "
            f"{invoice.invoice_number} because its status is {invoice.status}. Only a "
            "posted invoice can be credited."
        )

    # The stored balance is only as fresh as the last flush, and an over-application
    # has to be caught before the session is touched.
    invoice.calculate_totals()
    outstanding = to_decimal(invoice.balance or 0)
    if to_decimal(note.total or 0) > outstanding:
        raise ValueError(
            f"Credit note {note.credit_note_number} is for {note.total}, which is more "
            f"than the {outstanding} still outstanding on invoice "
            f"{invoice.invoice_number}. Apply a smaller credit note to it, or leave the "
            "rest as an open credit for another invoice."
        )

    note.invoice_id = invoice.id
    note.status = 'applied'
    note.calculate_totals()
    invoice.calculate_totals()

    # The entry's memo names the document the credit settles, so it is re-derived
    # here: applying changes no amount, which is why the entry still balances.
    sync_credit_note_journal(note)

    update_customer_balance(note.customer_id)

    db.session.flush()
    return note


def void_credit_note(note_id, void_date=None):
    """Void a credit note without erasing it.

    The note, its number and the entry it posted all stay where they are, and a
    reversing entry is posted on `void_date` (today by default), which has to be in
    an accounting period that is still open — the void lands in the current period
    instead of restating one that has been closed. The invoice the note corrected
    takes its balance back, because a voided note is no longer a credit.

    Voiding an already voided note is not an error: the second request finds
    nothing left to do and returns the note as it stands.
    """
    note = db.session.get(CreditNote, note_id)
    if not note:
        raise ValueError(f"Credit note with id {note_id} not found")

    if note.status == 'cancelled':
        return note

    void_date = void_date or date.today()
    validate_date_is_open(void_date)

    note.status = 'cancelled'
    note.cancelled_date = void_date
    note.calculate_totals()

    # Posts the reversal, or does nothing for a note that never reached the ledger.
    sync_credit_note_journal(note)

    if note.invoice is not None:
        note.invoice.calculate_totals()

    update_customer_balance(note.customer_id)

    db.session.flush()
    return note


def delete_credit_note(note):
    """Delete a credit note that never reached the ledger.

    A posted or voided note is part of the record and has to be voided instead:
    erasing it would take its number and its ledger entry with it, which is exactly
    the audit trail a book of record is supposed to keep.
    """
    if note.status == 'cancelled':
        raise ValueError(
            f"Credit note {note.credit_note_number} has been voided, so it cannot be "
            "deleted: a voided document and the entries it reversed are part of the "
            "record."
        )

    if not note.is_editable():
        raise ValueError(
            f"Credit note {note.credit_note_number} is {note.status}, so it cannot be "
            "deleted. Void it instead: that keeps the document and its ledger entry and "
            "posts a reversal."
        )

    # A draft has no entry, but nothing may be left in the ledger pointing at a
    # record that is about to disappear.
    sync_credit_note_journal(note, delete=True)

    db.session.delete(note)
    return note


def validate_credit_note_update(note, payload):
    """Refuse an update that would bypass the lifecycle above (F-02, F-08).

    The status is owned by `/post`, `/apply` and `/void`, and the number is assigned
    once, so neither may be changed by a plain update; and once the note is posted
    its lines and amounts are in the ledger, so it is frozen.
    """
    validate_field_is_unchanged(
        note, payload, 'status', "The status",
        "It is set by the credit note's own endpoints (/post, /apply, /void), which "
        "validate the change and keep the ledger in step.",
    )
    validate_field_is_unchanged(
        note, payload, 'credit_note_number', "The number",
        "A credit note number is assigned when the note is created and is never "
        "rewritten.",
    )
    validate_document_is_editable(note, "Credit note")
