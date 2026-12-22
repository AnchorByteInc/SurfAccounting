from backend.extensions import db
from backend.models import Bill, BillLine, Tax, Vendor
from backend.services import bill_service
from mcp_server.instance import mcp
from mcp_server.schemas import BillCreateSchema
from mcp_server.utils.db import get_db_session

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

    `currency` defaults to the vendor's own currency. A bill in a currency other
    than the ledger's needs an `exchange_rate` to be approved; save it as a draft
    first when the rate is still unknown.
    """
    try:
        with get_db_session():
            vendor = db.session.get(Vendor, bill_data.vendor_id)
            if not vendor:
                return f"Error: Vendor with ID {bill_data.vendor_id} not found."

            new_bill = Bill(
                vendor_id=bill_data.vendor_id,
                bill_number=bill_data.bill_number,
                issue_date=bill_data.issue_date,
                due_date=bill_data.due_date,
                status='draft',
                currency=bill_data.currency,
                exchange_rate=bill_data.exchange_rate,
                rate_source=bill_data.rate_source,
            )
            
            db.session.add(new_bill)
            db.session.flush()
            
            for line_data in bill_data.lines:
                line = BillLine(
                    item_id=line_data.item_id,
                    description=line_data.description,
                    quantity=line_data.quantity,
                    unit_cost=line_data.unit_price, # Bill uses unit_cost
                    account_id=line_data.account_id
                )
                if line_data.tax_ids:
                    line.taxes = db.session.query(Tax).filter(Tax.id.in_(line_data.tax_ids)).all()
                new_bill.lines.append(line)
            
            db.session.flush()
            result = (
                f"Successfully created draft bill '{new_bill.bill_number}' "
                f"(ID: {new_bill.id}) with {len(new_bill.lines)} lines. "
                f"Total: {new_bill.total}"
            )
            if new_bill.currency != new_bill.base_currency:
                result += (
                    f" ({new_bill.currency_total} {new_bill.currency} at "
                    f"{new_bill.exchange_rate or 'no rate yet'})"
                )
            return result
    except Exception as e:
        return f"Error creating bill: {e!s}"

@mcp.tool()
def update_bill(id: int, vendor_id: int | None = None, bill_number: str | None = None, issue_date: str | None = None, due_date: str | None = None) -> str:
    """
    Update a draft bill. Only draft bills can be updated.

    The status is not settable here: approve_bill and void_bill are the only ways
    a bill moves, and each of them validates the change and keeps the ledger in
    step.
    """
    from datetime import datetime
    try:
        with get_db_session():
            bill = db.session.get(Bill, id)
            if not bill:
                return f"Bill with ID {id} not found."
            
            if bill.status != 'draft':
                return f"Cannot update bill {bill.bill_number} because it is in '{bill.status}' status (only 'draft' bills can be updated)."
            
            updated_count = 0
            if vendor_id is not None:
                bill.vendor_id = vendor_id
                updated_count += 1
            if bill_number is not None:
                bill.bill_number = bill_number
                updated_count += 1
            if issue_date is not None:
                try:
                    bill.issue_date = datetime.strptime(issue_date, '%Y-%m-%d').date()
                    updated_count += 1
                except ValueError:
                    return "Error: Invalid issue_date format. Use YYYY-MM-DD."
            if due_date is not None:
                try:
                    bill.due_date = datetime.strptime(due_date, '%Y-%m-%d').date()
                    updated_count += 1
                except ValueError:
                    return "Error: Invalid due_date format. Use YYYY-MM-DD."
                
            if updated_count == 0:
                return "No valid fields provided for update."
                
            db.session.flush()
            return f"Successfully updated draft bill {bill.bill_number} (ID: {id})."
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
