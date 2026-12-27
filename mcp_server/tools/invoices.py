from marshmallow import ValidationError

from backend.extensions import db
from backend.models import Invoice
from backend.services import invoice_service
from backend.utils.money import to_decimal, zero
from mcp_server.instance import mcp
from mcp_server.schemas import InvoiceCreateSchema, InvoiceLineSchema, invoice_lines_payload
from mcp_server.utils.db import get_db_session
from mcp_server.utils.refusals import flatten_messages

# --- Section 4.1: Sales Workflow: Invoices ---

@mcp.tool()
def get_invoices(customer_id: int | None = None, status: str | None = None) -> str:
    """
    List invoices, optionally filtered by customer_id or status.
    """
    with get_db_session():
        query = Invoice.query
        if customer_id:
            query = query.filter(Invoice.customer_id == customer_id)
        if status:
            query = query.filter(Invoice.status == status)
        
        invoices = query.all()
        if not invoices:
            return "No invoices found."
        
        result = "Invoices:\n"
        for inv in invoices:
            customer_name = inv.customer.name if inv.customer else "Unknown"
            result += f"- ID: {inv.id}, Number: {inv.invoice_number}, Customer: {customer_name}, Date: {inv.issue_date}, Total: {inv.total}, Status: {inv.status}\n"
        return result

@mcp.tool()
def get_invoice(id: int) -> str:
    """
    Detailed view of a single invoice, including its line items.
    """
    with get_db_session():
        invoice = db.session.get(Invoice, id)
        if not invoice:
            return f"Invoice with ID {id} not found."
        
        customer_name = invoice.customer.name if invoice.customer else "Unknown"
        result = f"Invoice #{invoice.invoice_number} (ID: {invoice.id})\n"
        result += f"- Customer: {customer_name} (ID: {invoice.customer_id})\n"
        result += f"- Issue Date: {invoice.issue_date}\n"
        result += f"- Due Date: {invoice.due_date}\n"
        result += f"- Status: {invoice.status}\n"
        result += f"- Subtotal: {invoice.subtotal}\n"
        result += f"- Tax: {invoice.tax}\n"
        result += f"- Total: {invoice.total}\n"
        result += f"- Balance: {invoice.balance}\n"
        if invoice.notes:
            result += f"- Notes: {invoice.notes}\n"
        result += "\nLine Items:\n"
        
        for line in invoice.lines:
            result += f"  - {line.description or 'No description'}: {line.quantity} x {line.unit_price} = {line.line_total} (Account: {line.account.name if line.account else 'N/A'})\n"
            
        return result

@mcp.tool()
def create_invoice(invoice_data: InvoiceCreateSchema) -> str:
    """
    Create a new draft invoice.

    The payload goes through the same service the REST API calls, so the customer
    and the accounts are checked, the taxes are resolved and the currency and
    payment terms come from the customer — a refusal here is the refusal the API
    would have given.
    """
    try:
        with get_db_session():
            invoice = invoice_service.create_invoice(invoice_data.payload())
            return (
                f"Successfully created draft invoice '{invoice.invoice_number}' "
                f"(ID: {invoice.id}) with {len(invoice.lines)} lines. "
                f"Total: {invoice.total}"
            )
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error creating invoice: {e!s}"

@mcp.tool()
def update_invoice(id: int, customer_id: int | None = None, issue_date: str | None = None, due_date: str | None = None, invoice_number: str | None = None, notes: str | None = None, currency: str | None = None, exchange_rate: float | None = None, rate_source: str | None = None, lines: list[InvoiceLineSchema] | None = None) -> str:
    """
    Update a draft invoice. Only draft invoices can be updated, and the number the
    invoice was given cannot be rewritten.

    `lines` replaces the draft's lines wholesale: give the whole set you want the
    invoice to have, not just the one that changed. Each line may carry the `id`
    of an existing line to change it in place; a line without one is added. A line
    left without `tax_ids` inherits its item's taxes, and an empty list is this
    line carrying none.

    The status is not settable here: approve_invoice, send_invoice,
    mark_invoice_paid and void_invoice are the only ways an invoice moves, and
    each of them validates the change and keeps the ledger in step.
    """
    payload = {
        field: value for field, value in (
            ('customer_id', customer_id),
            ('issue_date', issue_date),
            ('due_date', due_date),
            ('invoice_number', invoice_number),
            ('notes', notes),
            ('currency', currency),
            ('exchange_rate', exchange_rate),
            ('rate_source', rate_source),
        ) if value is not None
    }
    if lines is not None:
        payload['lines'] = invoice_lines_payload(lines)
    if not payload:
        return "No valid fields provided for update."

    try:
        with get_db_session():
            invoice = db.session.get(Invoice, id)
            if not invoice:
                return f"Invoice with ID {id} not found."

            # The service refuses a posted invoice and protects the number and the
            # status, exactly as PUT /api/invoices/<id> does (F-02, F-08).
            invoice_service.update_invoice(invoice, payload)
            # The totals are re-derived when the session flushes, which the commit
            # at the end of this block would do after the message was written; the
            # flush puts the new total in the answer instead of the old one.
            db.session.flush()
            return (
                f"Successfully updated draft invoice {invoice.invoice_number} "
                f"(ID: {id}). Total: {invoice.total} in {len(invoice.lines)} lines."
            )
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error updating invoice: {e!s}"

@mcp.tool()
def delete_invoice(id: int) -> str:
    """
    Delete a draft invoice. A posted invoice has to be voided instead, so that
    its ledger entry and its number survive.
    """
    try:
        with get_db_session():
            invoice = db.session.get(Invoice, id)
            if not invoice:
                return f"Invoice with ID {id} not found."

            number = invoice.invoice_number
            invoice_service.delete_invoice(invoice)
            return f"Successfully deleted draft invoice {number} (ID: {id})."
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error deleting invoice: {e!s}"

# --- Section 4.2: Invoice Processing ---

@mcp.tool()
def approve_invoice(id: int) -> str:
    """
    Approve a draft invoice, posting it to the ledger and moving it to 'approved'.
    A zero-value invoice (issued for documentation purposes) is approved without a
    ledger entry. Call send_invoice afterwards to mark it as sent to the customer.
    """
    try:
        with get_db_session():
            invoice = invoice_service.post_invoice(id)
            if to_decimal(invoice.total or 0) == zero():
                return f"Successfully approved zero-value invoice '{invoice.invoice_number}' (ID: {invoice.id}). It is for documentation only, so no ledger entry was created; send it and mark it as paid to complete it."
            return f"Successfully approved and posted invoice '{invoice.invoice_number}' (ID: {invoice.id}). Total: {invoice.total}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error approving invoice: {e!s}"

@mcp.tool()
def send_invoice(id: int) -> str:
    """
    Mark an approved invoice as sent to the customer. Sending has no financial
    impact (the ledger entry was created on approval); it only advances the
    lifecycle to 'sent' so the invoice can be paid.
    """
    try:
        with get_db_session():
            invoice = invoice_service.send_invoice(id)
            return f"Successfully marked invoice '{invoice.invoice_number}' (ID: {invoice.id}) as sent."
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error sending invoice: {e!s}"

@mcp.tool()
def mark_invoice_paid(id: int) -> str:
    """
    Complete a posted invoice that has nothing left to collect, such as a
    zero-value invoice issued for documentation purposes.
    """
    try:
        with get_db_session():
            invoice = invoice_service.mark_invoice_paid(id)
            return f"Successfully marked invoice '{invoice.invoice_number}' (ID: {invoice.id}) as paid. Balance: {invoice.balance}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error marking invoice as paid: {e!s}"

@mcp.tool()
def void_invoice(id: int) -> str:
    """
    Void an invoice, keeping it and reversing its ledger entry.

    The invoice, its number and the entry it posted all stay in place; a reversal
    is posted against them so the receivable nets to zero. An invoice with
    payments recorded has to have them deleted first.
    """
    try:
        with get_db_session():
            invoice = invoice_service.void_invoice(id)
            return f"Successfully voided invoice {invoice.invoice_number} (ID: {id}). Its ledger entry was reversed, not deleted."
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error voiding invoice: {e!s}"

@mcp.tool()
def get_unpaid_invoices(customer_id: int | None = None) -> str:
    """
    List unpaid invoices (balance > 0).
    """
    with get_db_session():
        query = Invoice.query.filter(Invoice.balance > 0, Invoice.status != 'draft', Invoice.status != 'cancelled')
        if customer_id:
            query = query.filter(Invoice.customer_id == customer_id)
        
        invoices = query.all()
        if not invoices:
            return "No unpaid invoices found."
        
        result = "Unpaid Invoices:\n"
        for inv in invoices:
            customer_name = inv.customer.name if inv.customer else "Unknown"
            result += f"- ID: {inv.id}, Number: {inv.invoice_number}, Customer: {customer_name}, Date: {inv.issue_date}, Total: {inv.total}, Balance: {inv.balance}, Status: {inv.status}\n"
        return result
