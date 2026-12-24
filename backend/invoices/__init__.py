from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.invoice import Invoice, InvoiceLine
from ..models.settings import Settings
from ..services.credit_service import CreditLimitExceeded
from ..services.document_pdf_service import (
    document_total,
    format_money,
    invoice_pdf,
    pdf_response,
)
from ..services.invoice_service import (
    delete_invoice as delete_invoice_service,
)
from ..services.invoice_service import (
    mark_invoice_paid,
    post_invoice,
    send_invoice,
    validate_invoice_update,
    void_invoice,
)
from ..utils.audit import record
from ..utils.errors import credit_limit_refusal, describe_integrity_error
from ..utils.mailer import is_configured, send_email
from ..utils.query import document_number_order, parse_flag, parse_status_filter
from ..utils.validation import parse_date, validate_document_is_editable
from .schemas import invoice_line_schema, invoice_lines_schema, invoice_schema, invoices_schema

invoices_bp = Blueprint('invoices', __name__)

#: Statuses in which an invoice may be e-mailed. A draft is not in the ledger yet,
#: so the page it would print is not the one the books hold.
EMAILABLE_STATUSES = ('approved', 'sent', 'overdue')

@invoices_bp.route('/invoices', methods=['POST'])
def create_invoice():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        new_invoice = invoice_schema.load(json_data)
        db.session.add(new_invoice)
        db.session.commit()
        return invoice_schema.jsonify(new_invoice), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Invoice number already exists or integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices', methods=['GET'])
def get_invoices():
    # Filtering
    customer_id = request.args.get('customer_id', type=int)
    status_filter = request.args.get('status')
    invoice_number = request.args.get('invoice_number')
    start_date = request.args.get('start_date')
    end_date = request.args.get('end_date')
    
    query = Invoice.query
    if customer_id:
        query = query.filter(Invoice.customer_id == customer_id)
    statuses = parse_status_filter(status_filter)
    if statuses:
        query = query.filter(Invoice.status.in_(statuses))
    if invoice_number:
        query = query.filter(Invoice.invoice_number.ilike(f'%{invoice_number}%'))
    if start_date:
        query = query.filter(Invoice.issue_date >= start_date)
    if end_date:
        query = query.filter(Invoice.issue_date <= end_date)

    # Always list by document number: without an explicit order the database is
    # free to return rows in any order, so the list reshuffled on every update.
    query = query.order_by(*document_number_order(Invoice.invoice_number))

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    
    if per_page <= 0:
        invoices = query.all()
        return jsonify({
            "invoices": invoices_schema.dump(invoices),
            "total": len(invoices),
            "pages": 1,
            "current_page": 1,
            "per_page": len(invoices)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    invoices = pagination.items
    
    return jsonify({
        "invoices": invoices_schema.dump(invoices),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@invoices_bp.route('/invoices/<int:id>', methods=['GET'])
def get_invoice(id):
    invoice = db.get_or_404(Invoice, id)
    return invoice_schema.jsonify(invoice), 200

@invoices_bp.route('/invoices/<int:id>', methods=['PUT'])
def update_invoice(id):
    invoice = db.get_or_404(Invoice, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        # The status and the number belong to the lifecycle endpoints and to the
        # numbering sequence, and a posted invoice is frozen (F-02, F-08).
        validate_invoice_update(invoice, json_data)
        # load(instance=invoice) will update the existing object
        updated_invoice = invoice_schema.load(json_data, instance=invoice, partial=True)
        db.session.commit()
        return invoice_schema.jsonify(updated_invoice), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Invoice number already exists"}), 400

@invoices_bp.route('/invoices/<int:id>', methods=['DELETE'])
def delete_invoice(id):
    """Delete a draft invoice. A posted one has to be voided instead (F-04)."""
    invoice = db.get_or_404(Invoice, id)
    try:
        delete_invoice_service(invoice)
        db.session.commit()
        return jsonify({"message": "Invoice deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400

@invoices_bp.route('/invoices/<int:id>/void', methods=['POST'])
def void_invoice_endpoint(id):
    """Void a posted invoice, keeping it and reversing its ledger entry (F-04).

    An optional `{"date": "YYYY-MM-DD"}` in the body records when the void was
    decided; it defaults to today and must fall in an open accounting period.
    """
    payload = request.get_json(silent=True) or {}
    try:
        invoice = void_invoice(id, parse_date(payload.get('date'), "Void date"))
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/<int:id>/post', methods=['POST'])
def post_invoice_endpoint(id):
    try:
        # `?override_credit_limit=true` is the administrator's deliberate decision
        # to post past a customer's credit limit; the service checks the role
        # (M-16), so the flag alone grants nothing.
        invoice = post_invoice(
            id,
            override_credit_limit=parse_flag(request.args.get('override_credit_limit')),
        )
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except CreditLimitExceeded as e:
        db.session.rollback()
        return credit_limit_refusal(e)
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/<int:id>/send', methods=['POST'])
def send_invoice_endpoint(id):
    """Mark an approved invoice as sent to the customer."""
    try:
        invoice = send_invoice(id)
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/<int:id>/pdf', methods=['GET'])
def invoice_pdf_endpoint(id):
    """The invoice as a PDF, which is the copy the customer is sent (M-07)."""
    invoice = db.get_or_404(Invoice, id)
    return pdf_response(invoice_pdf(invoice), f"{invoice.invoice_number}.pdf")

@invoices_bp.route('/invoices/<int:id>/email', methods=['POST'])
def email_invoice_endpoint(id):
    """E-mail the invoice to the customer with its PDF attached (M-07).

    `send_invoice()` records that a document reached the customer; this is the
    sending itself. The status only advances once the provider has accepted the
    message, so an invoice cannot read "sent" because somebody tried to send it,
    and a refused delivery leaves the invoice exactly as it was.
    """
    invoice = db.get_or_404(Invoice, id)

    if invoice.status not in EMAILABLE_STATUSES:
        return jsonify({"message": (
            f"Invoice {invoice.invoice_number} is {invoice.status}. Post it before "
            "e-mailing it: a draft is not in the ledger yet, so the document a "
            "customer received would not be the one the books hold."
        )}), 400

    payload = request.get_json(silent=True) or {}
    to = _payload_text(payload, 'to') or (invoice.customer.email or '').strip()
    if not to:
        return jsonify({"message": (
            "There is no address to send the invoice to. Pass 'to' in the request, "
            "or set an e-mail address on the customer."
        )}), 400

    # A deployment without a mail provider cannot deliver anything, and saying so
    # is the whole point of the check: answering 200 here would record a delivery
    # that never happened.
    if not is_configured():
        return jsonify({"message": (
            "E-mail delivery is not configured in this deployment, so the invoice "
            "was not sent. Set MAILGUN_URL, MAILGUN_KEY and "
            "MAILGUN_SEND_FROM_ADDRESS to enable it."
        )}), 400

    subject = _payload_text(payload, 'subject') or _default_subject(invoice)
    message = _payload_text(payload, 'message') or _default_message(invoice)

    sent = send_email(
        to,
        subject,
        message,
        attachments=[
            (f"{invoice.invoice_number}.pdf", 'application/pdf', invoice_pdf(invoice)),
        ],
    )
    if not sent:
        return jsonify({"message": (
            "The e-mail could not be sent and nothing was recorded: the invoice is "
            "unchanged. Check the mail provider's configuration and try again."
        )}), 502

    if invoice.status == 'approved':
        send_invoice(invoice.id)
    record('email', 'invoices', invoice.id, changes={'to': to})
    db.session.commit()

    return jsonify({
        "message": f"Invoice {invoice.invoice_number} was e-mailed to {to}.",
        "to": to,
        "status": invoice.status,
    }), 200

def _payload_text(payload, key):
    """One of the optional strings in the body, or '' when it was not given.

    A caller that sends a number or a nested object where a string belongs gets the
    default rather than a 500 from calling `.strip()` on it.
    """
    value = payload.get(key)
    return value.strip() if isinstance(value, str) else ''

def _business_name():
    """The name the invoice is sent on behalf of, or the product's own when unset."""
    settings = Settings.query.first()
    return (settings.business_name if settings else None) or 'Surf Accounting'

def _default_subject(invoice):
    return f"Invoice {invoice.invoice_number} from {_business_name()}"

def _default_message(invoice):
    """The sentence a customer needs: which invoice, how much, and when it is due."""
    return (
        f"Please find invoice {invoice.invoice_number} attached, for "
        f"{format_money(document_total(invoice), invoice.document_currency())}, "
        f"due on {invoice.due_date.isoformat()}.\n\n"
        "Thank you for your business."
    )

@invoices_bp.route('/invoices/<int:id>/mark-paid', methods=['POST'])
def mark_paid_endpoint(id):
    """Complete a posted invoice that has nothing left to collect."""
    try:
        invoice = mark_invoice_paid(id)
        db.session.commit()
        return invoice_schema.jsonify(invoice), 200
    except ValueError as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoices/status', methods=['GET'])
def status():
    return jsonify({"status": "invoices blueprint active"}), 200

# --- InvoiceLine Routes ---

@invoices_bp.route('/invoice_lines', methods=['POST'])
def create_invoice_line():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        # A line of a posted invoice would change what that invoice already
        # reported, so lines are only added while it is a draft (F-08).
        validate_document_is_editable(
            db.session.get(Invoice, json_data.get('invoice_id')), "Invoice"
        )
        new_line = invoice_line_schema.load(json_data)
        db.session.add(new_line)
        db.session.commit()
        return invoice_line_schema.jsonify(new_line), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({"message": "Integrity error", "details": describe_integrity_error(e)}), 400

@invoices_bp.route('/invoice_lines', methods=['GET'])
def get_invoice_lines():
    # Filtering
    invoice_id = request.args.get('invoice_id', type=int)
    account_id = request.args.get('account_id', type=int)
    description = request.args.get('description')
    
    query = InvoiceLine.query
    if invoice_id:
        query = query.filter(InvoiceLine.invoice_id == invoice_id)
    if account_id:
        query = query.filter(InvoiceLine.account_id == account_id)
    if description:
        query = query.filter(InvoiceLine.description.ilike(f'%{description}%'))
        
    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    
    if per_page <= 0:
        lines = query.all()
        return jsonify({
            "invoice_lines": invoice_lines_schema.dump(lines),
            "total": len(lines),
            "pages": 1,
            "current_page": 1,
            "per_page": len(lines)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    lines = pagination.items
    
    return jsonify({
        "invoice_lines": invoice_lines_schema.dump(lines),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@invoices_bp.route('/invoice_lines/<int:id>', methods=['GET'])
def get_invoice_line(id):
    line = db.get_or_404(InvoiceLine, id)
    return invoice_line_schema.jsonify(line), 200

@invoices_bp.route('/invoice_lines/<int:id>', methods=['PUT'])
def update_invoice_line(id):
    line = db.get_or_404(InvoiceLine, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400
    
    try:
        validate_document_is_editable(line.invoice, "Invoice")
        updated_line = invoice_line_schema.load(json_data, instance=line, partial=True)
        db.session.commit()
        return invoice_line_schema.jsonify(updated_line), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError:
        db.session.rollback()
        return jsonify({"message": "Integrity error"}), 400

@invoices_bp.route('/invoice_lines/<int:id>', methods=['DELETE'])
def delete_invoice_line(id):
    line = db.get_or_404(InvoiceLine, id)
    try:
        validate_document_is_editable(line.invoice, "Invoice")
        db.session.delete(line)
        db.session.commit()
        return jsonify({"message": "Invoice line deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
