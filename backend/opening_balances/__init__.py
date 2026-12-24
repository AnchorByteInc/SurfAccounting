"""Opening balances, entered rather than imported (M-13).

A new set of books starts from what the business already had: cash in the bank,
what customers owe, what the bank is owed, the value of the equipment. Until now
the only way in was a CSV journal import, which asks the person opening the books
to know the internal shape of a journal entry.

This blueprint is the guided version: it lists the balance-sheet accounts with the
amount each one is being opened at, refuses a set that does not balance, and posts
the whole thing as one dated journal entry — the same entry the import would have
produced, visible in the general journal and reversible like any other.

The rules live in `services.opening_balance_service`, not here, so the screen, an
import and an MCP tool all obey the same ones; these routes parse the body, turn a
refusal into the `400` every other posting path answers with, and commit. Nothing
is deleted when the figures are wrong: the correction is a reversal plus a
corrected set, which is why `POST /api/opening_balances/reverse` exists rather
than a `DELETE`.
"""

from flask import Blueprint, jsonify, request
from sqlalchemy.exc import IntegrityError

from ..extensions import db
from ..services import opening_balance_service
from ..utils.errors import describe_integrity_error

opening_balances_bp = Blueprint('opening_balances', __name__)


def _integrity_error(error):
    return jsonify({
        "message": "Integrity error",
        "details": describe_integrity_error(error),
    }), 400


@opening_balances_bp.route('/opening_balances', methods=['GET'])
def get_opening_balances():
    """The guided table: the opening entry and every balance-sheet account.

    One request is the whole screen — the entry the books were opened with (or
    `null`), each Asset/Liability/Equity account with the amount that entry puts on
    it and the balance it carries today, and whether the set balances.

    Deliberately not paginated (Q-01): the rows are the balance-sheet accounts,
    so the response is bounded by the chart of accounts rather than by the
    ledger, and a page of it would be a form that could not be filled in. The
    route takes no query parameters, so there is nothing to make it return more.
    """
    return jsonify(opening_balance_service.get_opening_balances()), 200


@opening_balances_bp.route('/opening_balances', methods=['POST'])
def post_opening_balances():
    """Post a set of opening figures as one dated journal entry.

    Body: `{"date": "YYYY-MM-DD", "memo": "…", "lines": [{"account_id": 1,
    "debit": "5000.00"}, {"account_id": 7, "credit": "5000.00"}]}`. Answers `201`
    with the posted entry and the refreshed table, or `400` with the reason — an
    unbalanced set, a Revenue or Expense account, an empty set, a closed period, or
    books that have already been opened.
    """
    payload = request.get_json(silent=True) or {}

    try:
        entry = opening_balance_service.post_opening_balances(
            payload.get('date'), payload.get('lines'), payload.get('memo')
        )
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        return jsonify({"message": str(error)}), 400
    except IntegrityError as error:
        db.session.rollback()
        return _integrity_error(error)

    return jsonify({
        **opening_balance_service.get_opening_balances(),
        "message": f"Opening balances posted as journal entry {entry.id}.",
    }), 201


@opening_balances_bp.route('/opening_balances/reverse', methods=['POST'])
def reverse_opening_balances():
    """Reverse the opening entry, leaving it in place, so a corrected set can follow.

    Body: `{"date": "YYYY-MM-DD"}`, optional and defaulting to today. Answers `201`
    with the reversal and the table as it now stands — `entry` is `null` again,
    because a reversed set is history and the books are open to be opened once more.
    """
    payload = request.get_json(silent=True) or {}

    try:
        reversal = opening_balance_service.reverse_opening_balances(payload.get('date'))
        db.session.commit()
    except ValueError as error:
        db.session.rollback()
        return jsonify({"message": str(error)}), 400
    except IntegrityError as error:
        db.session.rollback()
        return _integrity_error(error)

    return jsonify({
        **opening_balance_service.get_opening_balances(),
        "reversal": opening_balance_service.entry_payload(reversal),
        "message": f"Opening balances reversed by journal entry {reversal.id}.",
    }), 201
