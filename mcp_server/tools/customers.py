from marshmallow import ValidationError

from backend.customers.schemas import customer_schema
from backend.extensions import db
from backend.models import Customer
from mcp_server.instance import mcp
from mcp_server.schemas import CustomerCreateSchema, payload_from
from mcp_server.utils.db import get_db_session
from mcp_server.utils.refusals import flatten_messages

# --- Section 2.1: Customer Management Tools ---

@mcp.tool()
def get_customers(name_filter: str | None = None) -> str:
    """
    List customers with an optional name filter for lookup and listing.
    """
    with get_db_session():
        query = Customer.query
        if name_filter:
            query = query.filter(Customer.name.ilike(f'%{name_filter}%'))
        
        customers = query.all()
        if not customers:
            return "No customers found."
        
        result = "Customers:\n"
        for c in customers:
            result += f"- ID: {c.id}, Name: {c.name}, Email: {c.email or 'N/A'}, Balance: {c.balance}\n"
        return result

@mcp.tool()
def get_customer(id: int) -> str:
    """
    Get detailed view of a customer by ID.
    """
    with get_db_session():
        customer = db.session.get(Customer, id)
        if not customer:
            return f"Customer with ID {id} not found."
        
        result = f"Customer Details (ID: {customer.id}):\n"
        result += f"- Name: {customer.name}\n"
        result += f"- Contact: {customer.primary_contact_name or 'N/A'}\n"
        result += f"- Email: {customer.email or 'N/A'}\n"
        result += f"- Phone: {customer.phone or 'N/A'}\n"
        result += f"- Website: {customer.website or 'N/A'}\n"
        result += f"- Billing Address: {customer.billing_address or 'N/A'}\n"
        result += f"- Shipping Address: {customer.shipping_address or 'N/A'}\n"
        result += f"- Tax ID: {customer.tax_id or 'N/A'}\n"
        result += f"- Payment Terms: {customer.payment_terms_days if customer.payment_terms_days is not None else 'N/A'} days\n"
        result += f"- Credit Limit: {customer.credit_limit if customer.credit_limit is not None else 'not set'}\n"
        result += f"- Currency: {customer.currency or 'not set'}\n"
        result += f"- Balance: {customer.balance}\n"
        return result

@mcp.tool()
def create_customer(customer: CustomerCreateSchema) -> str:
    """
    Create a new customer record.

    The payload is loaded through the same schema `POST /api/customers` uses, so a
    customer an e-mail address or a length rule refuses here is refused there too
    (Q-03).
    """
    try:
        with get_db_session():
            new_customer = customer_schema.load(payload_from(customer))
            db.session.add(new_customer)
            db.session.flush() # To get the ID
            return f"Successfully created customer '{new_customer.name}' with ID {new_customer.id}."
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except Exception as e:
        return f"Error creating customer: {e!s}"

@mcp.tool()
def update_customer(id: int, name: str | None = None, email: str | None = None, phone: str | None = None, primary_contact_name: str | None = None, website: str | None = None, billing_address: str | None = None, shipping_address: str | None = None, tax_id: str | None = None, payment_terms_days: int | None = None, credit_limit: float | None = None, currency: str | None = None) -> str:
    """
    Update an existing customer record by ID.

    `payment_terms_days` is what an invoice left without a due date falls due on,
    and `credit_limit` is the ceiling they may owe before an invoice needs someone
    else's approval — a customer left without one is never checked against it.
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
    if website is not None:
        updates['website'] = website
    if billing_address is not None:
        updates['billing_address'] = billing_address
    if shipping_address is not None:
        updates['shipping_address'] = shipping_address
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
            customer = db.session.get(Customer, id)
            if not customer:
                return f"Customer with ID {id} not found."

            # The schema the REST route loads, so an update means the same thing
            # through either door (Q-03).
            customer_schema.load(updates, instance=customer, partial=True)
            return f"Successfully updated customer '{customer.name}' (ID: {id})."
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except Exception as e:
        return f"Error updating customer: {e!s}"

@mcp.tool()
def delete_customer(id: int) -> str:
    """
    Delete a customer record by ID, checking for related transactions.
    """
    from sqlalchemy.exc import IntegrityError
    try:
        with get_db_session():
            customer = db.session.get(Customer, id)
            if not customer:
                return f"Customer with ID {id} not found."
            
            try:
                db.session.delete(customer)
                db.session.flush()
                return f"Successfully deleted customer with ID {id}."
            except IntegrityError:
                db.session.rollback()
                return f"Cannot delete customer (ID: {id}) because they have related transactions or invoices."
    except Exception as e:
        return f"Error deleting customer: {e!s}"
