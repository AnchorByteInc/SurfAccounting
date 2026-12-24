"""Bank reconciliations: agreeing the ledger with the bank statement (M-01).

The routes live in their own blueprint rather than in `bank_accounts` because a
reconciliation is a record of its own — it is opened, imported into, cleared and
completed — while a bank account is configuration.

Every rule about what may change lives in `services.reconciliation_service`: this
module parses the payload, turns a refusal into a `400` and commits. Two of the
endpoints accept a file, because a statement is something a person downloads from
their bank and uploads here; the same rows may also arrive as JSON, for a client
that has already parsed them.

Nothing is answered with the row: a reconciliation is returned as the summary the
service builds, because the figures in it (the cleared total, the cleared
balance, the difference) are derived from the ledger and the statement, not read
off the record.
"""

from flask import Blueprint, jsonify, request
from marshmallow import ValidationError
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..models.bank import BankReconciliation
from ..services import reconciliation_service
from ..utils.errors import describe_integrity_error
from ..utils.query import parse_status_filter
from .schemas import (
    cleared_lines_schema,
    complete_schema,
    reconciliation_create_schema,
    reconciliation_update_schema,
    statement_import_schema,
)

reconciliations_bp = Blueprint('reconciliations', __name__)


def _validation_error(error):
    """A refusal from the reconciliation service, in the shape the API uses."""
    return jsonify({"message": str(error)}), 400


def _integrity_error(error):
    return jsonify({"message": "Integrity error", "details": describe_integrity_error(error)}), 400


@reconciliations_bp.route('/reconciliations', methods=['GET'])
def get_reconciliations():
    """Every reconciliation, newest period first, with its figures but no lines.

    A list is a work queue: which periods are still open and which are out. The
    per-line arrays are left out because they are the detail of one period, and a
    caller that wants them asks for that reconciliation on its own.
    """
    bank_account_id = request.args.get('bank_account_id', type=int)
    statuses = parse_status_filter(request.args.get('status'))

    query = BankReconciliation.query
    if bank_account_id:
        query = query.filter(BankReconciliation.bank_account_id == bank_account_id)
    if statuses:
        query = query.filter(BankReconciliation.status.in_(statuses))
    query = query.order_by(
        BankReconciliation.end_date.desc(), BankReconciliation.id.desc()
    )

    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        items = query.all()
        return jsonify({
            "reconciliations": [
                reconciliation_service.summary(item, include_lines=False) for item in items
            ],
            "total": len(items),
            "pages": 1,
            "current_page": 1,
            "per_page": len(items),
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return jsonify({
        "reconciliations": [
            reconciliation_service.summary(item, include_lines=False)
            for item in pagination.items
        ],
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page,
    }), 200


@reconciliations_bp.route('/reconciliations', methods=['POST'])
def create_reconciliation():
    json_data = request.get_json(silent=True)
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        data = reconciliation_create_schema.load(json_data)
    except ValidationError as err:
        return jsonify(err.messages), 400

    try:
        reconciliation = reconciliation_service.open_reconciliation(
            bank_account_id=data['bank_account_id'],
            start_date=data['start_date'],
            end_date=data['end_date'],
            ending_balance=data.get('ending_balance'),
            notes=data.get('notes'),
        )
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify(reconciliation_service.summary(reconciliation)), 201


@reconciliations_bp.route('/reconciliations/<int:id>', methods=['GET'])
def get_reconciliation(id):
    reconciliation = db.get_or_404(BankReconciliation, id)
    return jsonify(reconciliation_service.summary(reconciliation)), 200


@reconciliations_bp.route('/reconciliations/<int:id>', methods=['PUT'])
def update_reconciliation(id):
    reconciliation = db.get_or_404(BankReconciliation, id)
    json_data = request.get_json(silent=True)
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        data = reconciliation_update_schema.load(json_data)
    except ValidationError as err:
        return jsonify(err.messages), 400

    # Only the fields the caller actually sent are applied: an omitted
    # `ending_balance` is "leave the statement balance alone", not "zero it".
    changes = {
        field: data[field]
        for field in ('ending_balance', 'notes')
        if field in data
    }

    try:
        reconciliation_service.update_reconciliation(reconciliation, **changes)
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify(reconciliation_service.summary(reconciliation)), 200


@reconciliations_bp.route('/reconciliations/<int:id>/statement', methods=['POST'])
def import_statement(id):
    """Take the bank's statement, as a CSV upload or as a `lines` list.

    The upload is read as text and parsed from its own header, so the file the
    bank sent can be used unchanged; the JSON form is for a client that has
    already done that work. Both end in the same service, so a row is validated
    identically however it arrived.
    """
    reconciliation = db.get_or_404(BankReconciliation, id)

    upload = request.files.get('file')
    try:
        if upload is not None:
            rows = reconciliation_service.parse_statement_csv(upload.stream)
        else:
            json_data = request.get_json(silent=True) or {}
            if 'lines' not in json_data:
                return jsonify({
                    "message": (
                        "Provide the statement as a CSV file in 'file' or as a 'lines' list."
                    )
                }), 400
            try:
                rows = statement_import_schema.load(json_data)['lines']
            except ValidationError as err:
                return jsonify(err.messages), 400

        reconciliation_service.import_statement(reconciliation, rows)
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify(reconciliation_service.summary(reconciliation)), 200


@reconciliations_bp.route('/reconciliations/<int:id>/cleared-lines', methods=['PUT'])
def set_cleared_lines(id):
    """Replace the set of ledger lines the person has ticked off.

    A `PUT` rather than a `POST` because the ids are the whole set: sending a
    subset un-ticks the rest, which is what the screen shows.
    """
    reconciliation = db.get_or_404(BankReconciliation, id)
    json_data = request.get_json(silent=True)
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        data = cleared_lines_schema.load(json_data)
    except ValidationError as err:
        return jsonify(err.messages), 400

    try:
        reconciliation_service.set_cleared_lines(
            reconciliation, data['journal_entry_line_ids']
        )
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify(reconciliation_service.summary(reconciliation)), 200


@reconciliations_bp.route('/reconciliations/<int:id>/complete', methods=['POST'])
def complete_reconciliation(id):
    """Agree the period. The date defaults to today."""
    reconciliation = db.get_or_404(BankReconciliation, id)

    try:
        data = complete_schema.load(request.get_json(silent=True) or {})
    except ValidationError as err:
        return jsonify(err.messages), 400

    try:
        reconciliation_service.complete_reconciliation(reconciliation, data.get('date'))
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify(reconciliation_service.summary(reconciliation)), 200


@reconciliations_bp.route('/reconciliations/<int:id>', methods=['DELETE'])
def delete_reconciliation(id):
    reconciliation = db.get_or_404(BankReconciliation, id)

    try:
        reconciliation_service.delete_reconciliation(reconciliation)
        db.session.commit()
    except ValueError as err:
        db.session.rollback()
        return _validation_error(err)
    except IntegrityError as err:
        db.session.rollback()
        return _integrity_error(err)

    return jsonify({"message": "Reconciliation deleted"}), 200


@reconciliations_bp.route('/reconciliations/status', methods=['GET'])
def status():
    return jsonify({"status": "reconciliations blueprint active"}), 200
