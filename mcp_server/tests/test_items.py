from backend.extensions import db
from backend.models.account import Account
from mcp_server.schemas import ItemCreateSchema
from mcp_server.tools.items import create_item, delete_item, get_item, get_items, update_item


def test_create_item():
    # Setup accounts
    income_acc = Account(name="Sales", code="4000", type="Revenue")
    db.session.add(income_acc)
    db.session.commit()
    
    schema = ItemCreateSchema(
        name="Test Item",
        price=10.0,
        income_account_id=income_acc.id
    )
    result = create_item(schema)
    assert "Successfully created item 'Test Item'" in result

def test_get_items():
    create_item(ItemCreateSchema(name="Item A"))
    create_item(ItemCreateSchema(name="Item B"))
    
    result = get_items()
    assert "Item A" in result
    assert "Item B" in result
    
    result = get_items(name_filter="Item A")
    assert "Item A" in result
    assert "Item B" not in result

def test_get_item():
    create_item(ItemCreateSchema(name="Single Item"))
    # ID should be 3 because of previous tests in this file (if not for clean_db)
    # But clean_db runs before each test, so it should be 1.
    result = get_item(1)
    assert "Single Item" in result

def test_update_item():
    create_item(ItemCreateSchema(name="Old Item"))
    
    result = update_item(1, name="New Item", price=20.0)
    assert "Successfully updated" in result
    
    details = get_item(1)
    assert "New Item" in details
    assert "20.0" in details

def test_delete_item():
    create_item(ItemCreateSchema(name="To Delete"))
    
    result = delete_item(1)
    assert "Successfully deleted" in result
    
    result = get_item(1)
    assert "not found" in result


def test_update_item_replaces_the_sales_taxes():
    from decimal import Decimal

    from backend.models.tax import Tax

    create_item(ItemCreateSchema(name="Taxed Item", price=10.0))
    tax = Tax(name="VAT", rate=Decimal("0.150000"))
    db.session.add(tax)
    db.session.commit()

    result = update_item(1, tax_ids=[tax.id])

    assert "Successfully updated item 'Taxed Item'" in result
    # An item's taxes are what an invoice line inherits when it leaves tax_ids
    # off, so the tool has to be able to set them.
    assert "VAT" in get_item(1)


def test_delete_item_refuses_one_a_posted_invoice_bills():
    from datetime import date

    from backend.models.customer import Customer
    from mcp_server.schemas import InvoiceCreateSchema, InvoiceLineSchema
    from mcp_server.tools.invoices import approve_invoice, create_invoice

    income_acc = Account(name="Sales", code="4000", type="Revenue")
    ar_account = Account(name="A/R", code="1200", type="Asset", subtype="Accounts Receivable")
    customer = Customer(name="Item Customer")
    db.session.add_all([income_acc, ar_account, customer])
    db.session.commit()

    create_item(ItemCreateSchema(name="Billed Item", price=10.0,
                                 income_account_id=income_acc.id))
    create_invoice(InvoiceCreateSchema(
        customer_id=customer.id,
        issue_date=date.today(),
        due_date=date.today(),
        invoice_number="INV-ITEM",
        lines=[InvoiceLineSchema(
            description="Billed", quantity=1, unit_price=10,
            account_id=income_acc.id, item_id=1,
        )],
    ))
    approve_invoice(1)

    result = delete_item(1)

    # The guard DELETE /api/items/<id> applies: the line is part of the record.
    assert result.startswith("Validation Error: Billed Item is billed on 1 posted invoice line")
