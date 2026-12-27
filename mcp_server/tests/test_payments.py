from datetime import date

from backend.extensions import db
from backend.models import Account, Customer, Vendor
from mcp_server.schemas import (
    BillCreateSchema,
    BillLineSchema,
    InvoiceCreateSchema,
    InvoiceLineSchema,
    PaymentCreateSchema,
    PaymentDetailsSchema,
    VendorPaymentCreateSchema,
)
from mcp_server.tools.bills import approve_bill, create_bill, get_bill
from mcp_server.tools.invoices import approve_invoice, create_invoice, get_invoice
from mcp_server.tools.payments import (
    apply_payment_to_invoice,
    apply_vendor_payment_to_bill,
    create_customer_payment,
    create_vendor_payment,
    get_payment,
    get_payments,
    get_vendor_payment,
    get_vendor_payments,
    mark_bill_as_paid,
    mark_invoice_as_paid,
)


def test_create_customer_payment():
    customer = Customer(name="Pay Customer")
    account = Account(name="Sales", code="4000", type="Revenue")
    ar_account = Account(name="A/R", code="1200", type="Asset", subtype="Accounts Receivable")
    bank_account = Account(name="Bank", code="1000", type="Asset")
    db.session.add_all([customer, account, ar_account, bank_account])
    db.session.commit()
    
    schema = InvoiceCreateSchema(
        customer_id=customer.id,
        issue_date=date.today(),
        due_date=date.today(),
        invoice_number="INV-P1",
        lines=[InvoiceLineSchema(description="X", quantity=1, unit_price=100, account_id=account.id)]
    )
    create_invoice(schema)
    approve_invoice(1)
    
    payment_schema = PaymentCreateSchema(
        customer_id=customer.id,
        amount=50.0,
        date=date.today(),
        invoice_id=1,
        account_id=bank_account.id
    )
    result = create_customer_payment(payment_schema)
    assert "Successfully created customer payment" in result
    
    inv_details = get_invoice(1)
    assert "Balance: 50.00" in inv_details

def test_mark_invoice_as_paid():
    customer = Customer(name="Paid Customer")
    account = Account(name="Sales", code="4000", type="Revenue")
    ar_account = Account(name="A/R", code="1200", type="Asset", subtype="Accounts Receivable")
    bank_account = Account(name="Bank", code="1000", type="Asset")
    db.session.add_all([customer, account, ar_account, bank_account])
    db.session.commit()
    
    schema = InvoiceCreateSchema(
        customer_id=customer.id,
        issue_date=date.today(),
        due_date=date.today(),
        invoice_number="INV-P2",
        lines=[InvoiceLineSchema(description="X", quantity=1, unit_price=200, account_id=account.id)]
    )
    create_invoice(schema)
    approve_invoice(1)
    
    details = PaymentDetailsSchema(date=date.today(), account_id=bank_account.id)
    result = mark_invoice_as_paid(1, details)
    assert "Successfully marked invoice INV-P2 as paid" in result
    
    inv_details = get_invoice(1)
    assert "Balance: 0.00" in inv_details
    assert "Status: paid" in inv_details

def test_create_vendor_payment():
    vendor = Vendor(name="Pay Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    bank_account = Account(name="Bank", code="1000", type="Asset")
    db.session.add_all([vendor, account, ap_account, bank_account])
    db.session.commit()
    
    schema = BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-P1",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(description="X", quantity=1, unit_price=300, account_id=account.id)]
    )
    create_bill(schema)
    approve_bill(1)
    
    payment_schema = VendorPaymentCreateSchema(
        vendor_id=vendor.id,
        amount=100.0,
        date=date.today(),
        bill_id=1,
        account_id=bank_account.id
    )
    result = create_vendor_payment(payment_schema)
    assert "Successfully created vendor payment" in result
    
    bill_details = get_bill(1)
    assert "Balance: 200.00" in bill_details

def test_mark_bill_as_paid():
    vendor = Vendor(name="Paid Vendor")
    account = Account(name="Expense", code="5000", type="Expense")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    bank_account = Account(name="Bank", code="1000", type="Asset")
    db.session.add_all([vendor, account, ap_account, bank_account])
    db.session.commit()
    
    schema = BillCreateSchema(
        vendor_id=vendor.id,
        bill_number="BILL-P2",
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(description="X", quantity=1, unit_price=400, account_id=account.id)]
    )
    create_bill(schema)
    approve_bill(1)
    
    details = PaymentDetailsSchema(date=date.today(), account_id=bank_account.id)
    result = mark_bill_as_paid(1, details)
    assert "Successfully marked bill BILL-P2 as paid" in result
    
    bill_details = get_bill(1)
    assert "Balance: 0.00" in bill_details
    assert "Status: paid" in bill_details


# --- reading the registers, and applying a deposit (item 2 of the gap) ---

def _books():
    """The parties and accounts a receipt and a payment both need."""
    customer = Customer(name="Register Customer")
    vendor = Vendor(name="Register Vendor")
    sales = Account(name="Sales", code="4000", type="Revenue")
    expense = Account(name="Expense", code="5000", type="Expense")
    ar_account = Account(name="A/R", code="1200", type="Asset", subtype="Accounts Receivable")
    ap_account = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    bank_account = Account(name="Bank", code="1000", type="Asset")
    db.session.add_all([customer, vendor, sales, expense, ar_account, ap_account, bank_account])
    db.session.commit()
    return customer, vendor, sales, expense, bank_account


def _posted_invoice(customer, sales_account, amount=100.0, number="INV-REG1"):
    create_invoice(InvoiceCreateSchema(
        customer_id=customer.id,
        issue_date=date.today(),
        due_date=date.today(),
        invoice_number=number,
        lines=[InvoiceLineSchema(
            description="Work", quantity=1, unit_price=amount, account_id=sales_account.id,
        )],
    ))
    approve_invoice(1)


def _posted_bill(vendor, expense_account, amount=100.0, number="BILL-REG1"):
    create_bill(BillCreateSchema(
        vendor_id=vendor.id,
        bill_number=number,
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(
            description="Rent", quantity=1, unit_price=amount, account_id=expense_account.id,
        )],
    ))
    approve_bill(1)


def test_get_payments_lists_a_receipt_and_what_it_settles():
    customer, _, sales, _, bank = _books()
    _posted_invoice(customer, sales)

    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=40.0, date=date.today(),
        invoice_id=1, account_id=bank.id,
    ))

    result = get_payments()

    assert "Payments:" in result
    assert "Register Customer" in result
    assert "Settles: INV-REG1 (ID: 1)" in result
    assert "Amount: 40" in result


def test_get_payments_filters_to_the_deposits_that_settle_nothing():
    customer, _, sales, _, bank = _books()
    _posted_invoice(customer, sales)
    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=40.0, date=date.today(),
        invoice_id=1, account_id=bank.id,
    ))
    # A receipt that names no invoice is a deposit: the money is in the account,
    # nothing is settled, and this is the list that finds it again.
    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=25.0, date=date.today(), account_id=bank.id,
    ))

    deposits = get_payments(unapplied_only=True)

    assert "Amount: 25" in deposits
    assert "Amount: 40" not in deposits
    assert deposits.count("Settles: unapplied") == 1


def test_get_payments_filters_by_date_range():
    customer, _, sales, _, bank = _books()
    _posted_invoice(customer, sales)
    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=40.0, date=date.today(),
        invoice_id=1, account_id=bank.id,
    ))

    assert "Amount: 40" in get_payments(start_date=date.today().isoformat())
    assert get_payments(end_date="2000-01-01") == "No payments found."
    assert get_payments(start_date='not-a-date').startswith("Error: start_date")


def test_get_payment_names_the_account_the_money_went_through():
    customer, _, sales, _, bank = _books()
    _posted_invoice(customer, sales)
    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=40.0, date=date.today(),
        invoice_id=1, account_id=bank.id,
    ))

    result = get_payment(1)

    assert "Payment (ID: 1):" in result
    assert "- Account: Bank" in result
    assert "- Settles: INV-REG1 (ID: 1)" in result
    assert get_payment(99) == "Payment with ID 99 not found."


def test_apply_payment_to_invoice_settles_the_deposit():
    customer, _, sales, _, bank = _books()
    _posted_invoice(customer, sales)
    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=100.0, date=date.today(), account_id=bank.id,
    ))

    result = apply_payment_to_invoice(1, 1)

    assert "Successfully applied payment 1" in result
    assert "invoice INV-REG1" in result
    assert "Balance: 0.00" in get_invoice(1)


def test_apply_payment_to_invoice_refuses_a_receipt_already_applied():
    customer, _, sales, _, bank = _books()
    _posted_invoice(customer, sales)
    create_customer_payment(PaymentCreateSchema(
        customer_id=customer.id, amount=40.0, date=date.today(),
        invoice_id=1, account_id=bank.id,
    ))

    result = apply_payment_to_invoice(1, 1)

    assert result.startswith("Error: Payment 1 is already applied to invoice INV-REG1")


def test_get_vendor_payments_lists_a_payment_and_what_it_settles():
    _, vendor, _, expense, bank = _books()
    _posted_bill(vendor, expense)

    create_vendor_payment(VendorPaymentCreateSchema(
        vendor_id=vendor.id, amount=30.0, date=date.today(),
        bill_id=1, account_id=bank.id,
    ))

    result = get_vendor_payments()

    assert "Vendor payments:" in result
    assert "Register Vendor" in result
    assert "Settles: BILL-REG1 (ID: 1)" in result
    assert "Settles: BILL-REG1 (ID: 1)" in get_vendor_payment(1)
    assert get_vendor_payment(99) == "Vendor payment with ID 99 not found."


def test_apply_vendor_payment_to_bill_settles_the_prepayment():
    _, vendor, _, expense, bank = _books()
    _posted_bill(vendor, expense)
    create_vendor_payment(VendorPaymentCreateSchema(
        vendor_id=vendor.id, amount=100.0, date=date.today(), account_id=bank.id,
    ))

    result = apply_vendor_payment_to_bill(1, 1)

    assert "Successfully applied vendor payment 1" in result
    assert "bill BILL-REG1" in result
    assert "Balance: 0.00" in get_bill(1)
