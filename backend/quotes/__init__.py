"""Estimates and quotes: what an invoice is before the customer agrees (M-14).

The routes are deliberately thin: every status change goes through
`services.quote_service`, which validates the transition, so a caller cannot reach a
status this module would not have allowed. What is here is the HTTP shape of the
resource — the filters a list takes, the pagination every list in this API uses, and
the mapping of a refusal to a 400 with a sentence a person can act on.

A quote is not money: it posts nothing and it is not in the customer's balance, so
there is no ledger to keep in step and no approval limit to check. The only
transition that produces a document is `/convert`, and it produces a *draft* invoice
that the ordinary invoice endpoints then post.
"""

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..invoices.schemas import invoice_schema
from ..models.customer import Customer
from ..models.quote import Quote
from ..services.document_pdf_service import pdf_response, quote_pdf
from ..services.quote_service import (
    accept_quote,
    cancel_quote,
    convert_quote,
    decline_quote,
    send_quote,
    validate_quote_update,
)
from ..services.quote_service import (
    delete_quote as delete_quote_service,
)
from ..utils.errors import describe_integrity_error
from ..utils.query import document_number_order, parse_status_filter
from .schemas import quote_schema, quotes_schema

quotes_bp = Blueprint('quotes', __name__)

#: The page size a list falls back to, and the largest it will serve.
DEFAULT_PER_PAGE = 10
MAX_PER_PAGE = 200


def _per_page():
    """The page size asked for, clamped to a range a response can carry.

    Every list in this API defaults to ten rows. A quote list is read on a screen
    that can ask for more, and the clamp is what stops `?per_page=1000000` from
    turning one request into a dump of the table.
    """
    requested = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    if not requested or requested < 1:
        return DEFAULT_PER_PAGE
    return min(requested, MAX_PER_PAGE)


def _lifecycle(quote_id, step):
    """Run one lifecycle step and answer with the quote, or with the refusal.

    The five transitions differ only in which function they call, so the error
    mapping lives here once: a `ValueError` from the service is a transition that is
    not allowed, and the sentence it carries is the answer the caller needs.
    """
    try:
        quote = step(quote_id)
        db.session.commit()
        return quote_schema.jsonify(quote), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Integrity error",
            "details": describe_integrity_error(e),
        }), 400


@quotes_bp.route('/quotes', methods=['POST'])
def create_quote():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_quote = quote_schema.load(json_data)
        db.session.add(new_quote)
        db.session.commit()
        return quote_schema.jsonify(new_quote), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Quote number already exists or integrity error",
            "details": describe_integrity_error(e),
        }), 400


@quotes_bp.route('/quotes', methods=['GET'])
def get_quotes():
    # Filtering
    customer_id = request.args.get('customer_id', type=int)
    statuses = parse_status_filter(request.args.get('status'))
    search = (request.args.get('q') or '').strip()

    query = Quote.query
    if customer_id:
        query = query.filter(Quote.customer_id == customer_id)
    if statuses:
        query = query.filter(Quote.status.in_(statuses))
    if search:
        # One box, two things a person types into it: the number off the document
        # in front of them, or the name of the customer it was for.
        pattern = f'%{search}%'
        query = query.filter(or_(
            Quote.quote_number.ilike(pattern),
            Quote.customer.has(Customer.name.ilike(pattern)),
        ))

    # Newest first: a quote list is a work queue of the offers still in play, so the
    # one just written belongs at the top. The natural document order is reversed
    # rather than replaced, so "QUO-9" still sorts ahead of "QUO-10" either way.
    query = query.order_by(
        *[expression.desc() for expression in document_number_order(Quote.quote_number)]
    )

    # Pagination
    page = request.args.get('page', 1, type=int)
    pagination = query.paginate(page=max(page or 1, 1), per_page=_per_page(), error_out=False)

    return jsonify({
        "quotes": quotes_schema.dump(pagination.items),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200


@quotes_bp.route('/quotes/<int:id>', methods=['GET'])
def get_quote(id):
    quote = db.get_or_404(Quote, id)
    return quote_schema.jsonify(quote), 200


@quotes_bp.route('/quotes/<int:id>', methods=['PUT'])
def update_quote(id):
    quote = db.get_or_404(Quote, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        # The status and the number belong to the lifecycle endpoints and to the
        # numbering series, and a quote that has been sent is a record rather than a
        # draft.
        validate_quote_update(quote, json_data)
        updated_quote = quote_schema.load(json_data, instance=quote, partial=True)
        db.session.commit()
        return quote_schema.jsonify(updated_quote), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Quote number already exists",
            "details": describe_integrity_error(e),
        }), 400


@quotes_bp.route('/quotes/<int:id>', methods=['DELETE'])
def delete_quote(id):
    """Delete a draft quote. Anything further along is cancelled instead."""
    quote = db.get_or_404(Quote, id)
    try:
        delete_quote_service(quote)
        db.session.commit()
        return jsonify({"message": "Quote deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400


@quotes_bp.route('/quotes/<int:id>/send', methods=['POST'])
def send_quote_endpoint(id):
    """Send a draft quote, which turns it into what the customer was offered."""
    return _lifecycle(id, send_quote)


@quotes_bp.route('/quotes/<int:id>/accept', methods=['POST'])
def accept_quote_endpoint(id):
    """Record that the customer accepted the offer."""
    return _lifecycle(id, accept_quote)


@quotes_bp.route('/quotes/<int:id>/decline', methods=['POST'])
def decline_quote_endpoint(id):
    """Record that the customer turned the offer down."""
    return _lifecycle(id, decline_quote)


@quotes_bp.route('/quotes/<int:id>/cancel', methods=['POST'])
def cancel_quote_endpoint(id):
    """Withdraw an open quote, keeping it and its number on record."""
    return _lifecycle(id, cancel_quote)


@quotes_bp.route('/quotes/<int:id>/convert', methods=['POST'])
def convert_quote_endpoint(id):
    """Raise the draft invoice an accepted quote becomes, and link the two.

    Nothing is posted: the answer carries both documents so the caller can go
    straight to the invoice and post it through the ordinary invoice lifecycle.
    """
    try:
        quote, invoice = convert_quote(id)
        db.session.commit()
        return jsonify({
            "quote": quote_schema.dump(quote),
            "invoice": invoice_schema.dump(invoice),
        }), 201
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Integrity error",
            "details": describe_integrity_error(e),
        }), 400


@quotes_bp.route('/quotes/<int:id>/pdf', methods=['GET'])
def quote_pdf_endpoint(id):
    """The quote as a PDF: the offer as the customer is sent it (M-07)."""
    quote = db.get_or_404(Quote, id)
    return pdf_response(quote_pdf(quote), f"{quote.quote_number}.pdf")
