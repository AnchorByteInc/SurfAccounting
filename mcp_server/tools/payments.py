from backend.extensions import db
from backend.models.bill import Bill
from backend.models.invoice import Invoice
from backend.models.payment import Payment, VendorPayment
from backend.services.payment_service import (
    apply_payment,
    apply_unapplied_payment,
    apply_unapplied_vendor_payment,
    apply_vendor_payment,
)
from mcp_server.instance import mcp
from mcp_server.schemas import PaymentCreateSchema, PaymentDetailsSchema, VendorPaymentCreateSchema
from mcp_server.utils.dates import iso_date
from mcp_server.utils.db import get_db_session

# --- Section 6.1: Financial Operations & Payments ---

#: What a receipt says about the document it settles. A payment recorded without
#: an invoice or a bill is a deposit or a prepayment: the money has moved and the
#: control account is credited, but nothing has been settled yet (M-05).
UNAPPLIED = 'unapplied'


def _settled_document(payment):
    """The invoice or bill a receipt names, as one field of a listing."""
    if isinstance(payment, VendorPayment):
        if payment.bill_id is None:
            return UNAPPLIED
        number = payment.bill.bill_number if payment.bill else 'unknown'
        return f"{number} (ID: {payment.bill_id})"

    if payment.invoice_id is None:
        return UNAPPLIED
    number = payment.invoice.invoice_number if payment.invoice else 'unknown'
    return f"{number} (ID: {payment.invoice_id})"


def _counterparty(payment):
    """The customer or vendor the money came from or went to."""
    party = payment.vendor if isinstance(payment, VendorPayment) else payment.customer
    if party is None:
        return 'Unknown'
    return f"{party.name} (ID: {party.id})"


def _fx_note(payment):
    """The realised exchange difference, when the settlement was in another currency."""
    if not payment.fx_gain_loss:
        return ''
    kind = 'gain' if payment.fx_gain_loss < 0 else 'loss'
    return f", FX {kind}: {abs(payment.fx_gain_loss)}"


def _payment_line(payment):
    """One receipt as a single line, the shape both listings answer with."""
    return (
        f"- ID: {payment.id}, Date: {payment.date}, "
        f"{'Vendor' if isinstance(payment, VendorPayment) else 'Customer'}: "
        f"{_counterparty(payment)}, Amount: {payment.amount}, "
        f"Method: {payment.method or 'N/A'}, Settles: {_settled_document(payment)}"
        f"{_fx_note(payment)}"
    )


def _payment_detail(payment):
    """One receipt in full, including the account the money moved through."""
    lines = [
        f"{'Vendor payment' if isinstance(payment, VendorPayment) else 'Payment'} "
        f"(ID: {payment.id}):",
        f"- Date: {payment.date}",
        f"- Amount: {payment.amount}",
        f"- Settles: {_settled_document(payment)}",
        f"- {'Vendor' if isinstance(payment, VendorPayment) else 'Customer'}: "
        f"{_counterparty(payment)}",
        f"- Method: {payment.method or 'N/A'}",
        f"- Account: {payment.account.name if payment.account else 'N/A'}",
        f"- Settled into the account: {payment.settled_amount}",
    ]
    reference = getattr(payment, 'reference', None)
    if reference:
        lines.append(f"- Reference: {reference}")
    if payment.fx_gain_loss:
        kind = 'gain' if payment.fx_gain_loss < 0 else 'loss'
        lines.append(f"- Realised FX {kind}: {abs(payment.fx_gain_loss)}")
    return "\n".join(lines)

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

# --- Section 6.2: Reading the Payment Registers ---

@mcp.tool()
def get_payments(customer_id: int | None = None, invoice_id: int | None = None,
                 unapplied_only: bool = False, start_date: str | None = None,
                 end_date: str | None = None) -> str:
    """
    List customer receipts, newest first, optionally filtered by customer, by the
    invoice they settle, by date range, or to only those that settle nothing yet.

    A receipt recorded without an invoice is a deposit: the money is in the
    account and the customer's balance is credited, but no document is settled.
    `apply_payment_to_invoice` names the invoice such a receipt settles.
    """
    try:
        start = iso_date(start_date, 'start_date')
        end = iso_date(end_date, 'end_date')
    except ValueError as error:
        return f"Error: {error}"

    with get_db_session():
        query = Payment.query
        if customer_id:
            query = query.filter(Payment.customer_id == customer_id)
        if invoice_id:
            query = query.filter(Payment.invoice_id == invoice_id)
        if unapplied_only:
            query = query.filter(Payment.invoice_id.is_(None))
        if start:
            query = query.filter(Payment.date >= start)
        if end:
            query = query.filter(Payment.date <= end)

        payments = query.order_by(Payment.date.desc(), Payment.id.desc()).all()
        if not payments:
            return "No payments found."

        return "Payments:\n" + "\n".join(_payment_line(p) for p in payments)

@mcp.tool()
def get_payment(id: int) -> str:
    """
    One customer receipt in full: what it settles, how it was paid, the account the
    money went into, and the exchange difference when the invoice was in another
    currency.
    """
    with get_db_session():
        payment = db.session.get(Payment, id)
        if not payment:
            return f"Payment with ID {id} not found."
        return _payment_detail(payment)

@mcp.tool()
def get_vendor_payments(vendor_id: int | None = None, bill_id: int | None = None,
                        unapplied_only: bool = False, start_date: str | None = None,
                        end_date: str | None = None) -> str:
    """
    List payments made to vendors, newest first, optionally filtered by vendor, by
    the bill they settle, by date range, or to only the prepayments that settle
    nothing yet.
    """
    try:
        start = iso_date(start_date, 'start_date')
        end = iso_date(end_date, 'end_date')
    except ValueError as error:
        return f"Error: {error}"

    with get_db_session():
        query = VendorPayment.query
        if vendor_id:
            query = query.filter(VendorPayment.vendor_id == vendor_id)
        if bill_id:
            query = query.filter(VendorPayment.bill_id == bill_id)
        if unapplied_only:
            query = query.filter(VendorPayment.bill_id.is_(None))
        if start:
            query = query.filter(VendorPayment.date >= start)
        if end:
            query = query.filter(VendorPayment.date <= end)

        payments = query.order_by(
            VendorPayment.date.desc(), VendorPayment.id.desc()
        ).all()
        if not payments:
            return "No vendor payments found."

        return "Vendor payments:\n" + "\n".join(_payment_line(p) for p in payments)

@mcp.tool()
def get_vendor_payment(id: int) -> str:
    """
    One vendor payment in full, including the reference of the bank or card
    transaction that revealed a foreign bill's exchange rate.
    """
    with get_db_session():
        payment = db.session.get(VendorPayment, id)
        if not payment:
            return f"Vendor payment with ID {id} not found."
        return _payment_detail(payment)

# --- Section 6.3: Applying a Deposit to the Document it Settles ---

@mcp.tool()
def apply_payment_to_invoice(payment_id: int, invoice_id: int) -> str:
    """
    Apply a deposit — a receipt that named no invoice — to the invoice it settles.

    The entry the receipt posted is not restated: the money is already in the
    account, and naming the invoice settles it against that receipt. Refused for a
    receipt that already settles an invoice, and for an invoice of another
    customer.
    """
    try:
        with get_db_session():
            payment = db.session.get(Payment, payment_id)
            if not payment:
                return f"Payment with ID {payment_id} not found."

            applied = apply_unapplied_payment(payment, invoice_id)
            invoice = applied.invoice
            label = f"{invoice.invoice_number} (ID: {invoice.id})" if invoice else invoice_id
            message = (
                f"Successfully applied payment {applied.id} of {applied.amount} "
                f"to invoice {label}."
            )
            if invoice is not None:
                message += f" Its balance is now {invoice.balance}."
            return message
    except ValueError as e:
        return f"Error: {e!s}"
    except Exception as e:
        return f"Error applying payment: {e!s}"

@mcp.tool()
def apply_vendor_payment_to_bill(payment_id: int, bill_id: int) -> str:
    """
    Apply a prepayment — a payment to a vendor that named no bill — to the bill it
    settles.

    The mirror of `apply_payment_to_invoice`, for the purchase side.
    """
    try:
        with get_db_session():
            payment = db.session.get(VendorPayment, payment_id)
            if not payment:
                return f"Vendor payment with ID {payment_id} not found."

            applied = apply_unapplied_vendor_payment(payment, bill_id)
            bill = applied.bill
            label = f"{bill.bill_number} (ID: {bill.id})" if bill else bill_id
            message = (
                f"Successfully applied vendor payment {applied.id} of "
                f"{applied.amount} to bill {label}."
            )
            if bill is not None:
                message += f" Its balance is now {bill.balance}."
            return message
    except ValueError as e:
        return f"Error: {e!s}"
    except Exception as e:
        return f"Error applying vendor payment: {e!s}"
