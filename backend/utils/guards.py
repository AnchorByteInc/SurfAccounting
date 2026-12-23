"""Refusals for deleting a record the ledger still points at (F-09).

SQLite now enforces the foreign keys the models declare, which stops the worst of
it — a deleted tax used to leave dangling rows in the line/tax association tables,
after which a document's tax breakdown quietly lost that tax and its posted total
no longer reconciled. Enforcement alone is not a good message though: an
`IntegrityError` from a nullable join table says nothing useful, and a `NOT NULL`
foreign key turns "this account is in use" into a database error.

These guards turn the same facts into a sentence, and they are deliberately
stricter than the constraints: an account with journal lines, a tax on any
document line, an item on a posted document. In each case the right answer is to
deactivate the record rather than to erase the history that refers to it.
"""

from sqlalchemy import func

from ..extensions import db
from ..models.bill import Bill, BillLine
from ..models.document import LEDGER_STATUSES
from ..models.invoice import Invoice, InvoiceLine
from ..models.item import item_taxes
from ..models.journal import JournalEntryLine
from ..models.tax import bill_line_taxes, invoice_line_taxes


def _count(query):
    return query.scalar() or 0


def account_usage(account):
    """`(journal_lines, document_lines)` that post to `account`."""
    journal_lines = _count(db.session.query(func.count(JournalEntryLine.id)).filter(
        JournalEntryLine.account_id == account.id
    ))
    document_lines = _count(db.session.query(func.count(InvoiceLine.id)).filter(
        InvoiceLine.account_id == account.id
    )) + _count(db.session.query(func.count(BillLine.id)).filter(
        BillLine.account_id == account.id
    ))
    return journal_lines, document_lines


def ensure_account_is_unused(account):
    """Refuse to delete an account that carries postings (F-09)."""
    journal_lines, document_lines = account_usage(account)
    if not journal_lines and not document_lines:
        return account

    raise ValueError(
        f"Account {account.code} {account.name} is used by {journal_lines} journal "
        f"line(s) and {document_lines} document line(s), so deleting it would take "
        "the history of those postings with it. Deactivate it instead: an inactive "
        "account keeps its history and stops being offered for new entries."
    )


def tax_usage(tax):
    """`(document_lines, items)` that refer to `tax`."""
    document_lines = _count(db.session.query(func.count(invoice_line_taxes.c.invoice_line_id)).filter(
        invoice_line_taxes.c.tax_id == tax.id
    )) + _count(db.session.query(func.count(bill_line_taxes.c.bill_line_id)).filter(
        bill_line_taxes.c.tax_id == tax.id
    ))
    items = _count(db.session.query(func.count(item_taxes.c.item_id)).filter(
        item_taxes.c.tax_id == tax.id
    ))
    return document_lines, items


def tax_posted_usage(tax):
    """How many lines of *posted* documents carry `tax`.

    A draft is still data entry and may be recalculated at the current rate, so it
    does not pin the rate down; once a document is in the ledger its tax is part
    of what was reported, and the rate that produced it has to stay what it was
    (F-16).
    """
    invoice_lines = _count(
        db.session.query(func.count(invoice_line_taxes.c.invoice_line_id))
        .select_from(invoice_line_taxes)
        .join(InvoiceLine, InvoiceLine.id == invoice_line_taxes.c.invoice_line_id)
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .filter(invoice_line_taxes.c.tax_id == tax.id, Invoice.status.in_(LEDGER_STATUSES))
    )
    bill_lines = _count(
        db.session.query(func.count(bill_line_taxes.c.bill_line_id))
        .select_from(bill_line_taxes)
        .join(BillLine, BillLine.id == bill_line_taxes.c.bill_line_id)
        .join(Bill, Bill.id == BillLine.bill_id)
        .filter(bill_line_taxes.c.tax_id == tax.id, Bill.status.in_(LEDGER_STATUSES))
    )
    return invoice_lines + bill_lines


def ensure_tax_is_unused(tax):
    """Refuse to delete a tax that a document or an item refers to (F-09)."""
    document_lines, items = tax_usage(tax)
    if not document_lines and not items:
        return tax

    raise ValueError(
        f"Tax {tax.name} is used by {document_lines} document line(s) and {items} "
        "item(s), so deleting it would leave those documents without the tax they "
        "were posted with. Deactivate it instead."
    )


def item_usage(item):
    """`(invoice_lines, bill_lines)` of *posted* documents that bill `item`."""
    invoice_lines = _count(
        db.session.query(func.count(InvoiceLine.id))
        .join(Invoice, Invoice.id == InvoiceLine.invoice_id)
        .filter(InvoiceLine.item_id == item.id, Invoice.status.in_(LEDGER_STATUSES))
    )
    bill_lines = _count(
        db.session.query(func.count(BillLine.id))
        .join(Bill, Bill.id == BillLine.bill_id)
        .filter(BillLine.item_id == item.id, Bill.status.in_(LEDGER_STATUSES))
    )
    return invoice_lines, bill_lines


def ensure_item_is_unused(item):
    """Refuse to delete an item a posted document bills (F-09).

    A draft may still be edited, so it does not pin the item down; once the
    document is in the ledger its lines are evidence, and the item they name has
    to stay nameable.
    """
    invoice_lines, bill_lines = item_usage(item)
    if not invoice_lines and not bill_lines:
        return item

    raise ValueError(
        f"{item.name} is billed on {invoice_lines} posted invoice line(s) and "
        f"{bill_lines} posted bill line(s), so it cannot be deleted: those lines "
        "are part of the record. Stop offering it by clearing 'sellable' and "
        "'purchaseable' instead."
    )
