from marshmallow import ValidationError

from backend.extensions import db
from backend.models import Bill
from backend.services import bill_service
from mcp_server.instance import mcp
from mcp_server.schemas import BillCreateSchema, BillLineSchema, bill_lines_payload
from mcp_server.utils.db import get_db_session
from mcp_server.utils.refusals import flatten_messages

# --- Section 5.1: Purchase Workflow: Bills ---

@mcp.tool()
def get_bills(vendor_id: int | None = None, status: str | None = None) -> str:
    """
    List bills, optionally filtered by vendor_id or status.
    """
    with get_db_session():
        query = Bill.query
        if vendor_id:
            query = query.filter(Bill.vendor_id == vendor_id)
        if status:
            query = query.filter(Bill.status == status)
        
        bills = query.all()
        if not bills:
            return "No bills found."
        
        result = "Bills:\n"
        for bill in bills:
            vendor_name = bill.vendor.name if bill.vendor else "Unknown"
            result += f"- ID: {bill.id}, Number: {bill.bill_number}, Vendor: {vendor_name}, Date: {bill.issue_date}, Total: {bill.total}, Status: {bill.status}\n"
        return result

@mcp.tool()
def get_bill(id: int) -> str:
    """
    Detailed view of a single bill, including its line items.
    """
    with get_db_session():
        bill = db.session.get(Bill, id)
        if not bill:
            return f"Bill with ID {id} not found."
        
        vendor_name = bill.vendor.name if bill.vendor else "Unknown"
        result = f"Bill #{bill.bill_number} (ID: {bill.id})\n"
        result += f"- Vendor: {vendor_name} (ID: {bill.vendor_id})\n"
        result += f"- Issue Date: {bill.issue_date}\n"
        result += f"- Due Date: {bill.due_date}\n"
        result += f"- Status: {bill.status}\n"
        result += f"- Subtotal: {bill.subtotal}\n"
        result += f"- Tax: {bill.tax}\n"
        result += f"- Total: {bill.total}\n"
        if bill.currency != bill.base_currency:
            result += (
                f"- Currency: {bill.currency} (billed {bill.currency_total}, "
                f"posted in {bill.base_currency} at {bill.exchange_rate or 'no rate yet'})\n"
            )
        result += f"- Balance: {bill.balance}\n"
        result += "\nLine Items:\n"
        
        for line in bill.lines:
            result += f"  - {line.description or 'No description'}: {line.quantity} x {line.unit_cost} = {line.line_total} (Account: {line.account.name if line.account else 'N/A'})\n"
            
        return result

@mcp.tool()
def create_bill(bill_data: BillCreateSchema) -> str:
    """
    Create a new draft bill.

    The payload goes through the same service the REST API calls, so the vendor
    and the accounts are checked and the taxes are resolved. `currency` defaults
    to the vendor's own currency. A bill in a currency other than the ledger's
    needs an `exchange_rate` to be approved; save it as a draft first when the
    rate is still unknown.
    """
    try:
        with get_db_session():
            bill = bill_service.create_bill(bill_data.payload())
            result = (
                f"Successfully created draft bill '{bill.bill_number}' "
                f"(ID: {bill.id}) with {len(bill.lines)} lines. "
                f"Total: {bill.total}"
            )
            if bill.currency != bill.base_currency:
                result += (
                    f" ({bill.currency_total} {bill.currency} at "
                    f"{bill.exchange_rate or 'no rate yet'})"
                )
            return result
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error creating bill: {e!s}"

@mcp.tool()
def update_bill(id: int, vendor_id: int | None = None, bill_number: str | None = None, issue_date: str | None = None, due_date: str | None = None, notes: str | None = None, currency: str | None = None, exchange_rate: float | None = None, rate_source: str | None = None, lines: list[BillLineSchema] | None = None) -> str:
    """
    Update a draft bill. Only draft bills can be updated.

    `lines` replaces the draft's lines wholesale: give the whole set you want the
    bill to have, not just the one that changed. Each line may carry the `id` of an
    existing line to change it in place; a line without one is added. A line left
    without `tax_ids` inherits its item's taxes, and an empty list is this line
    carrying none. The unit price is called `unit_price` here, as on a sale.

    The status is not settable here: approve_bill and void_bill are the only ways
    a bill moves, and each of them validates the change and keeps the ledger in
    step.
    """
    payload = {
        field: value for field, value in (
            ('vendor_id', vendor_id),
            ('bill_number', bill_number),
            ('issue_date', issue_date),
            ('due_date', due_date),
            ('notes', notes),
            ('currency', currency),
            ('exchange_rate', exchange_rate),
            ('rate_source', rate_source),
        ) if value is not None
    }
    if lines is not None:
        payload['lines'] = bill_lines_payload(lines)
    if not payload:
        return "No valid fields provided for update."

    try:
        with get_db_session():
            bill = db.session.get(Bill, id)
            if not bill:
                return f"Bill with ID {id} not found."

            # The service refuses a posted bill and protects the status, exactly as
            # PUT /api/bills/<id> does (F-02, F-08).
            bill_service.update_bill(bill, payload)
            # See `update_invoice`: the totals are re-derived on flush, and the
            # commit that would flush happens after this message is built.
            db.session.flush()
            return (
                f"Successfully updated draft bill {bill.bill_number} "
                f"(ID: {id}). Total: {bill.total} in {len(bill.lines)} lines."
            )
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error updating bill: {e!s}"

@mcp.tool()
def delete_bill(id: int) -> str:
    """
    Delete a draft bill. A posted bill has to be voided instead, so that its
    ledger entry survives.
    """
    try:
        with get_db_session():
            bill = db.session.get(Bill, id)
            if not bill:
                return f"Bill with ID {id} not found."

            number = bill.bill_number
            bill_service.delete_bill(bill)
            return f"Successfully deleted draft bill {number} (ID: {id})."
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error deleting bill: {e!s}"

# --- Section 5.2: Purchase Workflow: Bill Processing ---

@mcp.tool()
def approve_bill(id: int) -> str:
    """
    Approve a draft bill, posting it to the ledger.
    """
    try:
        with get_db_session():
            bill = bill_service.post_bill(id)
            return f"Successfully approved and posted bill '{bill.bill_number}' (ID: {bill.id}). Total: {bill.total}"
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error approving bill: {e!s}"

@mcp.tool()
def void_bill(id: int) -> str:
    """
    Void a bill, keeping it and reversing its ledger entry.

    The bill, its number and the entry it posted all stay in place; a reversal is
    posted against them so the payable nets to zero. A bill with payments recorded
    has to have them deleted first.
    """
    try:
        with get_db_session():
            bill = bill_service.void_bill(id)
            return f"Successfully voided bill {bill.bill_number} (ID: {id}). Its ledger entry was reversed, not deleted."
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error voiding bill: {e!s}"

@mcp.tool()
def get_unpaid_bills(vendor_id: int | None = None) -> str:
    """
    List unpaid bills (balance > 0).
    """
    with get_db_session():
        query = Bill.query.filter(Bill.balance > 0, Bill.status != 'draft', Bill.status != 'cancelled')
        if vendor_id:
            query = query.filter(Bill.vendor_id == vendor_id)
        
        bills = query.all()
        if not bills:
            return "No unpaid bills found."
        
        result = "Unpaid Bills:\n"
        for bill in bills:
            vendor_name = bill.vendor.name if bill.vendor else "Unknown"
            result += f"- ID: {bill.id}, Number: {bill.bill_number}, Vendor: {vendor_name}, Date: {bill.issue_date}, Total: {bill.total}, Balance: {bill.balance}, Status: {bill.status}\n"
        return result
