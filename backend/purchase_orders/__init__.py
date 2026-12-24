"""Purchase orders: what a bill is before the vendor delivers (M-14).

The routes are deliberately thin: every status change goes through
`services.purchase_order_service`, which validates the transition, so a caller
cannot reach a status this module would not have allowed. What is here is the HTTP
shape of the resource — the filters a list takes, the pagination every list in this
API uses, and the mapping of a refusal to a 400 with a sentence a person can act on.

An order is not money: it posts nothing and it is not in the vendor's balance, so
there is no ledger to keep in step and no approval limit to check. The only
transition that produces a document is `/convert`, and it produces a *draft* bill
that the ordinary bill endpoints then post.
"""

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy import or_
from sqlalchemy.exc import IntegrityError

from ..bills.schemas import bill_schema
from ..extensions import db
from ..models.purchase_order import PurchaseOrder
from ..models.vendor import Vendor
from ..services.document_pdf_service import pdf_response, purchase_order_pdf
from ..services.purchase_order_service import (
    cancel_purchase_order,
    convert_purchase_order,
    receive_purchase_order,
    send_purchase_order,
    validate_purchase_order_update,
)
from ..services.purchase_order_service import (
    delete_purchase_order as delete_purchase_order_service,
)
from ..utils.errors import describe_integrity_error
from ..utils.query import document_number_order, parse_status_filter
from .schemas import purchase_order_schema, purchase_orders_schema

purchase_orders_bp = Blueprint('purchase_orders', __name__)

#: The page size a list falls back to, and the largest it will serve.
DEFAULT_PER_PAGE = 10
MAX_PER_PAGE = 200


def _per_page():
    """The page size asked for, clamped to a range a response can carry.

    Every list in this API defaults to ten rows. An order list is read on a screen
    that can ask for more, and the clamp is what stops `?per_page=1000000` from
    turning one request into a dump of the table.
    """
    requested = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)
    if not requested or requested < 1:
        return DEFAULT_PER_PAGE
    return min(requested, MAX_PER_PAGE)


def _lifecycle(order_id, step):
    """Run one lifecycle step and answer with the order, or with the refusal.

    The three transitions differ only in which function they call, so the error
    mapping lives here once: a `ValueError` from the service is a transition that is
    not allowed, and the sentence it carries is the answer the caller needs.
    """
    try:
        order = step(order_id)
        db.session.commit()
        return purchase_order_schema.jsonify(order), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Integrity error",
            "details": describe_integrity_error(e),
        }), 400


@purchase_orders_bp.route('/purchase_orders', methods=['POST'])
def create_purchase_order():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_order = purchase_order_schema.load(json_data)
        db.session.add(new_order)
        db.session.commit()
        return purchase_order_schema.jsonify(new_order), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Purchase order number already exists or integrity error",
            "details": describe_integrity_error(e),
        }), 400


@purchase_orders_bp.route('/purchase_orders', methods=['GET'])
def get_purchase_orders():
    # Filtering
    vendor_id = request.args.get('vendor_id', type=int)
    statuses = parse_status_filter(request.args.get('status'))
    search = (request.args.get('q') or '').strip()

    query = PurchaseOrder.query
    if vendor_id:
        query = query.filter(PurchaseOrder.vendor_id == vendor_id)
    if statuses:
        query = query.filter(PurchaseOrder.status.in_(statuses))
    if search:
        # One box, two things a person types into it: the number off the document
        # in front of them, or the name of the vendor it was placed with.
        pattern = f'%{search}%'
        query = query.filter(or_(
            PurchaseOrder.order_number.ilike(pattern),
            PurchaseOrder.vendor.has(Vendor.name.ilike(pattern)),
        ))

    # Newest first: an order list is a work queue of what is still outstanding, so
    # the one just written belongs at the top. The natural document order is
    # reversed rather than replaced, so "PO-9" still sorts ahead of "PO-10".
    query = query.order_by(
        *[expression.desc()
          for expression in document_number_order(PurchaseOrder.order_number)]
    )

    # Pagination
    page = request.args.get('page', 1, type=int)
    pagination = query.paginate(page=max(page or 1, 1), per_page=_per_page(), error_out=False)

    return jsonify({
        "purchase_orders": purchase_orders_schema.dump(pagination.items),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200


@purchase_orders_bp.route('/purchase_orders/<int:id>', methods=['GET'])
def get_purchase_order(id):
    order = db.get_or_404(PurchaseOrder, id)
    return purchase_order_schema.jsonify(order), 200


@purchase_orders_bp.route('/purchase_orders/<int:id>', methods=['PUT'])
def update_purchase_order(id):
    order = db.get_or_404(PurchaseOrder, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        # The status and the number belong to the lifecycle endpoints and to the
        # numbering series, and an order that has been sent is a record rather than a
        # draft.
        validate_purchase_order_update(order, json_data)
        updated_order = purchase_order_schema.load(json_data, instance=order, partial=True)
        db.session.commit()
        return purchase_order_schema.jsonify(updated_order), 200
    except ValidationError as err:
        return jsonify(err.messages), 400
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400
    except IntegrityError as e:
        db.session.rollback()
        return jsonify({
            "message": "Purchase order number already exists",
            "details": describe_integrity_error(e),
        }), 400


@purchase_orders_bp.route('/purchase_orders/<int:id>', methods=['DELETE'])
def delete_purchase_order(id):
    """Delete a draft purchase order. Anything further along is cancelled instead."""
    order = db.get_or_404(PurchaseOrder, id)
    try:
        delete_purchase_order_service(order)
        db.session.commit()
        return jsonify({"message": "Purchase order deleted"}), 200
    except ValueError as err:
        db.session.rollback()
        return jsonify({"message": str(err)}), 400


@purchase_orders_bp.route('/purchase_orders/<int:id>/send', methods=['POST'])
def send_purchase_order_endpoint(id):
    """Send a draft order, which turns it into what the vendor was asked to supply."""
    return _lifecycle(id, send_purchase_order)


@purchase_orders_bp.route('/purchase_orders/<int:id>/receive', methods=['POST'])
def receive_purchase_order_endpoint(id):
    """Record that the goods or services arrived, which is what may be billed."""
    return _lifecycle(id, receive_purchase_order)


@purchase_orders_bp.route('/purchase_orders/<int:id>/cancel', methods=['POST'])
def cancel_purchase_order_endpoint(id):
    """Withdraw an open order, keeping it and its number on record."""
    return _lifecycle(id, cancel_purchase_order)


@purchase_orders_bp.route('/purchase_orders/<int:id>/convert', methods=['POST'])
def convert_purchase_order_endpoint(id):
    """Raise the draft bill a received order becomes, and link the two.

    Nothing is posted: the answer carries both documents so the caller can go
    straight to the bill and post it through the ordinary bill lifecycle.
    """
    try:
        order, bill = convert_purchase_order(id)
        db.session.commit()
        return jsonify({
            "purchase_order": purchase_order_schema.dump(order),
            "bill": bill_schema.dump(bill),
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


@purchase_orders_bp.route('/purchase_orders/<int:id>/pdf', methods=['GET'])
def purchase_order_pdf_endpoint(id):
    """The order as a PDF: the commitment as the vendor is sent it (M-07)."""
    order = db.get_or_404(PurchaseOrder, id)
    return pdf_response(purchase_order_pdf(order), f"{order.order_number}.pdf")
