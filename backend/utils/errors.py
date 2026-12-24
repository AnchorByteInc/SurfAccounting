"""One answer for the failures that must not describe themselves.

A database error message is a schema: it names the table, the column and the
constraint that refused the write. That is exactly what a developer needs and
exactly what a caller must not be given (S-14, Q-02), so the detail goes to the
log and the response says something a person can act on.

`describe_integrity_error` is the whole mechanism. The `IntegrityError` handler in
`app.py` covers a request that lets the error escape; this covers the routes that
catch it themselves to answer with a better status.
"""

import logging

from flask import current_app, jsonify

logger = logging.getLogger(__name__)


def credit_limit_refusal(error):
    """The `400` for a posting refused by a credit limit (M-16).

    The sentence alone would be enough to read, but not enough to act on: the
    screen has to know *which* refusal this is to offer an administrator the
    override, and it should show the limit and the projected balance rather than
    a number a person has to retype out of the prose. So the code and the figures
    travel with the message.

    Kept here, next to the other response shapes, because the invoice and the
    bill endpoints have to answer identically — the same refusal through two
    doors.
    """
    return jsonify({
        "message": str(error),
        "error": "credit_limit_exceeded",
        "credit_limit": error.figures(),
    }), 400


def describe_integrity_error(error):
    """A user-facing sentence for an `IntegrityError`, logging the detail.

    The mapping is deliberately small: the three cases a person can actually do
    something about, and a general sentence for everything else.
    """
    detail = str(getattr(error, 'orig', error))

    if current_app:
        current_app.logger.warning("Integrity error: %s", detail)
    else:  # pragma: no cover - a script outside an app context
        logger.warning("Integrity error: %s", detail)

    if 'UNIQUE constraint failed' in detail or 'duplicate key' in detail.lower():
        return "This record already exists. Check for a duplicate entry."
    if 'FOREIGN KEY constraint failed' in detail:
        return "This record is being used by another record, so the change was refused."
    if 'NOT NULL constraint failed' in detail:
        return "A required field is missing."
    if 'CHECK constraint failed' in detail:
        return "A value in this record is not allowed."
    return "The database refused the change. The details are in the server log."
