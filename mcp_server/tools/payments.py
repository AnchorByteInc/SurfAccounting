from backend.extensions import db
from backend.models.bill import Bill
from backend.models.invoice import Invoice
from backend.services.payment_service import apply_payment, apply_vendor_payment
from mcp_server.instance import mcp
from mcp_server.schemas import PaymentCreateSchema, PaymentDetailsSchema, VendorPaymentCreateSchema
from mcp_server.utils.db import get_db_session

# --- Section 6.1: Financial Operations & Payments ---

@mcp.tool()
def create_customer_payment(payment_data: PaymentCreateSchema) -> str:
    """
    Create a payment from a customer. Optionally apply it to a specific invoice.
    """
    try:
        with get_db_session():
            payment = apply_payment(
                amount=payment_data.amount,
                date_paid=payment_data.date,
                customer_id=payment_data.customer_id,
                invoice_id=payment_data.invoice_id,
                method=payment_data.payment_method,
                account_id=payment_data.account_id
            )
            return f"Successfully created customer payment (ID: {payment.id}) of {payment_data.amount} for customer ID {payment_data.customer_id}."
    except Exception as e:
        return f"Error creating customer payment: {e!s}"

@mcp.tool()
def create_vendor_payment(payment_data: VendorPaymentCreateSchema) -> str:
    """
    Create a payment to a vendor. Optionally apply it to a specific bill.

    For a bill in a foreign currency, set `settlement_amount` to what the bank or
    card statement actually charged; the difference from `amount` is posted as a
    realised exchange gain or loss.
    """
    try:
        with get_db_session():
            payment = apply_vendor_payment(
                amount=payment_data.amount,
                date_paid=payment_data.date,
                vendor_id=payment_data.vendor_id,
                bill_id=payment_data.bill_id,
                method=payment_data.payment_method,
                account_id=payment_data.account_id,
                settlement_amount=payment_data.settlement_amount,
                reference=payment_data.reference,
            )
            result = (
                f"Successfully created vendor payment (ID: {payment.id}) of "
                f"{payment_data.amount} to vendor ID {payment_data.vendor_id}."
            )
            if payment.fx_gain_loss != 0:
                result += (
                    f" Exchange {'loss' if payment.fx_gain_loss > 0 else 'gain'} "
                    f"of {abs(payment.fx_gain_loss)} was posted."
                )
            return result
    except Exception as e:
        return f"Error creating vendor payment: {e!s}"

@mcp.tool()
def mark_invoice_as_paid(invoice_id: int, payment_details: PaymentDetailsSchema) -> str:
    """
    Convenience tool to mark an invoice as paid by creating a payment for its full balance.
    """
    try:
        with get_db_session():
            invoice = db.session.get(Invoice, invoice_id)
            if not invoice:
                return f"Error: Invoice with ID {invoice_id} not found."
            
            # The balance is a Decimal in the ledger's currency: it goes to the
            # service as it is, because a float round trip is how an amount the
            # ledger holds becomes a slightly different amount (Q-08).
            amount = invoice.balance
            if amount <= 0:
                return f"Invoice {invoice.invoice_number} already has a zero or negative balance ({amount})."
            
            payment = apply_payment(
                amount=amount,
                date_paid=payment_details.date,
                customer_id=invoice.customer_id,
                invoice_id=invoice_id,
                method=payment_details.payment_method or 'Cash',
                account_id=payment_details.account_id
            )
            return f"Successfully marked invoice {invoice.invoice_number} as paid with payment (ID: {payment.id}) of {amount}."
    except Exception as e:
        return f"Error marking invoice as paid: {e!s}"

@mcp.tool()
def mark_bill_as_paid(bill_id: int, payment_details: PaymentDetailsSchema) -> str:
    """
    Convenience tool to mark a bill as paid by creating a payment for its full balance.
    """
    try:
        with get_db_session():
            bill = db.session.get(Bill, bill_id)
            if not bill:
                return f"Error: Bill with ID {bill_id} not found."
            
            # See `mark_invoice_as_paid`: the balance is already a Decimal (Q-08).
            amount = bill.balance
            if amount <= 0:
                return f"Bill {bill.bill_number} already has a zero or negative balance ({amount})."
            
            payment = apply_vendor_payment(
                amount=amount,
                date_paid=payment_details.date,
                vendor_id=bill.vendor_id,
                bill_id=bill_id,
                method=payment_details.payment_method or 'Cash',
                account_id=payment_details.account_id
            )
            return f"Successfully marked bill {bill.bill_number} as paid with payment (ID: {payment.id}) of {amount}."
    except Exception as e:
        return f"Error marking bill as paid: {e!s}"
