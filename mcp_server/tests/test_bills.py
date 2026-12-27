from datetime import date

from backend.extensions import db
from backend.models import Account, Vendor
from mcp_server.schemas import BillCreateSchema, BillLineSchema
from mcp_server.tools.bills import (
    approve_bill,
    create_bill,
    get_bill,
    get_unpaid_bills,
    update_bill,
    void_bill,
)


def test_create_bill():
    vendor = Vendor(name="Bill Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    db.session.add_all([vendor, account])
    db.session.commit()
    
    schema = BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-001",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[
            BillLineSchema(
                description="Purchase 1",
                quantity=1.0,
                unit_price=150.0,
                account_id=account.id
            )
        ]
    )
    result = create_bill(schema)
    assert "Successfully created draft bill 'BILL-001'" in result
    assert "Total: 150" in result

def test_approve_bill():
    vendor = Vendor(name="Approve Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    db.session.add_all([vendor, account, ap_account])
    db.session.commit()
    
    schema = BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-002",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[
            BillLineSchema(
                description="Purchase 2",
                quantity=1.0,
                unit_price=200.0,
                account_id=account.id
            )
        ]
    )
    create_bill(schema)
    
    result = approve_bill(1)
    assert "Successfully approved and posted" in result
    
    bill_details = get_bill(1)
    assert "Status: approved" in bill_details

def test_void_bill():
    vendor = Vendor(name="Void Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    db.session.add_all([vendor, account, ap_account])
    db.session.commit()
    
    schema = BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-003",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(description="X", quantity=1, unit_price=10, account_id=account.id)]
    )
    create_bill(schema)
    approve_bill(1)
    
    result = void_bill(1)
    assert "Successfully voided" in result
    
    bill_details = get_bill(1)
    assert "Status: cancelled" in bill_details

def test_get_unpaid_bills():
    vendor = Vendor(name="Unpaid Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    db.session.add_all([vendor, account, ap_account])
    db.session.commit()
    
    schema = BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-004",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(description="X", quantity=1, unit_price=75, account_id=account.id)]
    )
    create_bill(schema)
    approve_bill(1)
    
    result = get_unpaid_bills(vendor.id)
    assert "BILL-004" in result
    assert "Balance: 75" in result


# --- editing a draft's lines (item 4 of the gap) ---

def _draft_bill(quantity=2.0, unit_price=50.0):
    """A draft bill, and the account a replacement line should post to."""
    vendor = Vendor(name="Edit Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    db.session.add_all([vendor, account, ap_account])
    db.session.commit()

    create_bill(BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-EDIT",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(
            description="Original", quantity=quantity, unit_price=unit_price,
            account_id=account.id,
        )],
    ))
    return account


def test_update_bill_replaces_the_draft_lines_and_re_derives_the_total():
    account = _draft_bill()

    result = update_bill(1, lines=[BillLineSchema(
        description="Corrected", quantity=3.0, unit_price=10.0, account_id=account.id,
    )])

    assert "Successfully updated draft bill BILL-EDIT" in result
    assert "Total: 30.00" in result
    details = get_bill(1)
    assert "Corrected" in details
    assert "Original" not in details
    assert "Total: 30.00" in details


def test_update_bill_takes_the_unit_price_as_a_sale_does():
    account = _draft_bill()

    # `unit_price` is the tool's name for the purchase line's `unit_cost`; a
    # silently dropped price would be a silently zero-priced line.
    update_bill(1, lines=[BillLineSchema(
        description="Priced", quantity=1.0, unit_price=12.5, account_id=account.id,
    )])

    assert "12.50" in get_bill(1)


def test_update_bill_refuses_a_posted_bill():
    _draft_bill()
    approve_bill(1)

    result = update_bill(1, notes="Too late")

    assert result.startswith("Validation Error: Bill BILL-EDIT cannot be edited")
