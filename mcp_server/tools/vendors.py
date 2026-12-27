from marshmallow import ValidationError

from backend.extensions import db
from backend.models import Vendor
from backend.vendors.schemas import vendor_schema
from mcp_server.instance import mcp
from mcp_server.schemas import VendorCreateSchema, payload_from
from mcp_server.utils.db import get_db_session
from mcp_server.utils.refusals import flatten_messages

# --- Section 2.2: Vendor Management Tools ---

@mcp.tool()
def get_vendors(name_filter: str | None = None) -> str:
    """
    List vendors with an optional name filter for lookup and listing.
    """
    with get_db_session():
        query = Vendor.query
        if name_filter:
            query = query.filter(Vendor.name.ilike(f'%{name_filter}%'))
        
        vendors = query.all()
        if not vendors:
            return "No vendors found."
        
        result = "Vendors:\n"
        for v in vendors:
            result += f"- ID: {v.id}, Name: {v.name}, Email: {v.email or 'N/A'}, Balance: {v.balance}\n"
        return result

@mcp.tool()
def get_vendor(id: int) -> str:
    """
    Get detailed view of a vendor by ID.
    """
    with get_db_session():
        vendor = db.session.get(Vendor, id)
        if not vendor:
            return f"Vendor with ID {id} not found."
        
        result = f"Vendor Details (ID: {vendor.id}):\n"
        result += f"- Name: {vendor.name}\n"
        result += f"- Contact: {vendor.primary_contact_name or 'N/A'}\n"
        result += f"- Email: {vendor.email or 'N/A'}\n"
        result += f"- Phone: {vendor.phone or 'N/A'}\n"
        result += f"- Address: {vendor.address or 'N/A'}\n"
        result += f"- Tax ID: {vendor.tax_id or 'N/A'}\n"
        result += f"- Payment Terms: {vendor.payment_terms_days if vendor.payment_terms_days is not None else 'N/A'} days\n"
        result += f"- Credit Limit: {vendor.credit_limit if vendor.credit_limit is not None else 'not set'}\n"
        result += f"- Currency: {vendor.currency or 'not set'}\n"
        result += f"- Balance: {vendor.balance}\n"
        return result

@mcp.tool()
def create_vendor(vendor: VendorCreateSchema) -> str:
    """
    Create a new vendor record.

    The payload is loaded through the same schema `POST /api/vendors` uses, so a
    tax registration number or a length rule that refuses here refuses there too
    (Q-03).
    """
    try:
        with get_db_session():
            new_vendor = vendor_schema.load(payload_from(vendor))
            db.session.add(new_vendor)
            db.session.flush() # To get the ID
            return f"Successfully created vendor '{new_vendor.name}' with ID {new_vendor.id}."
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except Exception as e:
        return f"Error creating vendor: {e!s}"

@mcp.tool()
def update_vendor(id: int, name: str | None = None, email: str | None = None, phone: str | None = None, primary_contact_name: str | None = None, address: str | None = None, tax_id: str | None = None, payment_terms_days: int | None = None, credit_limit: float | None = None, currency: str | None = None) -> str:
    """
    Update an existing vendor record by ID.

    `payment_terms_days` is what a bill left without a due date falls due on, and
    `credit_limit` is the ceiling they may be owed before a bill needs someone
    else's approval.
    """
    updates = {}
    if name is not None:
        updates['name'] = name
    if email is not None:
        updates['email'] = email
    if phone is not None:
        updates['phone'] = phone
    if primary_contact_name is not None:
        updates['primary_contact_name'] = primary_contact_name
    if address is not None:
        updates['address'] = address
    if tax_id is not None:
        updates['tax_id'] = tax_id
    if payment_terms_days is not None:
        updates['payment_terms_days'] = payment_terms_days
    if credit_limit is not None:
        updates['credit_limit'] = credit_limit
    if currency is not None:
        updates['currency'] = currency

    if not updates:
        return "No valid fields provided for update."

    try:
        with get_db_session():
            vendor = db.session.get(Vendor, id)
            if not vendor:
                return f"Vendor with ID {id} not found."

            # The schema the REST route loads, so an e-mail address or a currency
            # is checked the same way through either door (Q-03).
            vendor_schema.load(updates, instance=vendor, partial=True)
            return f"Successfully updated vendor '{vendor.name}' (ID: {id})."
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except Exception as e:
        return f"Error updating vendor: {e!s}"

@mcp.tool()
def delete_vendor(id: int) -> str:
    """
    Delete a vendor record by ID, checking for related transactions.
    """
    from sqlalchemy.exc import IntegrityError
    try:
        with get_db_session():
            vendor = db.session.get(Vendor, id)
            if not vendor:
                return f"Vendor with ID {id} not found."
            
            try:
                db.session.delete(vendor)
                db.session.flush()
                return f"Successfully deleted vendor with ID {id}."
            except IntegrityError:
                db.session.rollback()
                return f"Cannot delete vendor (ID: {id}) because they have related transactions or records."
    except Exception as e:
        return f"Error deleting vendor: {e!s}"
