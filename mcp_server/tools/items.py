from marshmallow import ValidationError

from backend.extensions import db
from backend.items.schemas import item_schema
from backend.models import Item
from backend.services import item_service
from backend.utils.guards import ensure_item_is_unused
from mcp_server.instance import mcp
from mcp_server.schemas import ItemCreateSchema
from mcp_server.utils.db import get_db_session
from mcp_server.utils.refusals import flatten_messages

# --- Section 3.1: Products & Services (Items) ---

@mcp.tool()
def get_items(name_filter: str | None = None) -> str:
    """
    List products and services with an optional name filter.
    """
    with get_db_session():
        items = item_service.get_items(name_filter)
        if not items:
            return "No items found."
        
        result = "Items:\n"
        for item in items:
            result += f"- ID: {item.id}, Name: {item.name}, Price: {item.price}, Sellable: {item.sellable}, Purchaseable: {item.purchaseable}\n"
        return result

@mcp.tool()
def get_item(id: int) -> str:
    """
    Get detailed view of a product or service by ID.
    """
    with get_db_session():
        item = item_service.get_item_by_id(id)
        if not item:
            return f"Item with ID {id} not found."
        
        result = f"Item Details (ID: {item.id}):\n"
        result += f"- Name: {item.name}\n"
        result += f"- Description: {item.description or 'N/A'}\n"
        result += f"- Price: {item.price}\n"
        result += f"- Sellable: {item.sellable}\n"
        result += f"- Income Account ID: {item.income_account_id or 'N/A'}\n"
        result += f"- Purchaseable: {item.purchaseable}\n"
        result += f"- Expense Account ID: {item.expense_account_id or 'N/A'}\n"
        # The taxes an invoice line inherits when it names this item and leaves
        # `tax_ids` off, so they belong in what an assistant reads back.
        taxes = ', '.join(
            f"{tax.name} ({tax.rate})" for tax in item.sales_taxes
        ) or 'none'
        result += f"- Sales Taxes: {taxes}\n"
        return result

@mcp.tool()
def create_item(item: ItemCreateSchema) -> str:
    """
    Create a new product or service.
    """
    try:
        with get_db_session():
            new_item = item_service.create_item(
                name=item.name,
                description=item.description,
                price=item.price,
                sellable=item.sellable,
                income_account_id=item.income_account_id,
                purchaseable=item.purchaseable,
                expense_account_id=item.expense_account_id,
                tax_ids=item.tax_ids
            )
            return f"Successfully created item '{new_item.name}' with ID {new_item.id}."
    except Exception as e:
        return f"Error creating item: {e!s}"

@mcp.tool()
def update_item(id: int, name: str | None = None, description: str | None = None, price: float | None = None, sellable: bool | None = None, income_account_id: int | None = None, purchaseable: bool | None = None, expense_account_id: int | None = None, tax_ids: list[int] | None = None) -> str:
    """
    Update an existing product or service.

    `tax_ids` replaces the sales taxes the item carries, and an empty list removes
    them. Those are the taxes an invoice line inherits when it names the item and
    leaves `tax_ids` off, so an item whose taxes are wrong taxes every sale it is
    picked for.
    """
    updates = {}
    if name is not None:
        updates['name'] = name
    if description is not None:
        updates['description'] = description
    if price is not None:
        updates['price'] = price
    if sellable is not None:
        updates['sellable'] = sellable
    if income_account_id is not None:
        updates['income_account_id'] = income_account_id
    if purchaseable is not None:
        updates['purchaseable'] = purchaseable
    if expense_account_id is not None:
        updates['expense_account_id'] = expense_account_id
    if tax_ids is not None:
        # The API's own load field for the item's sales taxes (Q-03).
        updates['sales_tax_ids'] = tax_ids

    if not updates:
        return "No valid fields provided for update."

    try:
        with get_db_session():
            item = db.session.get(Item, id)
            if not item:
                return f"Item with ID {id} not found."

            # The schema PUT /api/items/<id> loads, so the price, the accounts and
            # the taxes are checked the same way through either door.
            item_schema.load(updates, instance=item, partial=True)
            return f"Successfully updated item '{item.name}' (ID: {id})."
    except ValidationError as e:
        return f"Error: {flatten_messages(e)}"
    except Exception as e:
        return f"Error updating item: {e!s}"

@mcp.tool()
def delete_item(id: int) -> str:
    """
    Delete a product or service. One that a posted document bills cannot be
    erased: its lines are part of the record.
    """
    try:
        with get_db_session():
            item = db.session.get(Item, id)
            if not item:
                return f"Item with ID {id} not found."

            # The same guard DELETE /api/items/<id> applies (F-09).
            ensure_item_is_unused(item)
            name = item.name
            db.session.delete(item)
            return f"Successfully deleted item '{name}' (ID: {id})."
    except ValueError as e:
        return f"Validation Error: {e!s}"
    except Exception as e:
        return f"Error deleting item: {e!s}"
