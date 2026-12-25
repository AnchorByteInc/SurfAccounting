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


#: The refusals a person can actually do something about, as
#: `(a fragment of the driver's message, the sentence the caller reads)`.
#:
#: Matched case-insensitively, because the same refusal is worded differently by
#: each backend: SQLite says `UNIQUE constraint failed: customers.email`, while
#: PostgreSQL says `duplicate key value violates unique constraint
#: "customers_email_key"`. Matching only the SQLite wording was why the
#: PostgreSQL case fell through to the driver's own message.
_INTEGRITY_REFUSALS = (
    (
        # SQLite: `UNIQUE constraint failed: customers.email`. PostgreSQL:
        # `duplicate key value violates unique constraint "customers_email_key"`.
        ('unique constraint', 'duplicate key'),
        "This record already exists. Check for a duplicate entry.",
    ),
    (
        # The two children whose `NOT NULL` foreign key is what SQLite reports
        # when a counterparty with documents is deleted: SQLAlchemy nullifies the
        # child rows, and the column refuses it.
        ('not null constraint failed: invoices.customer_id',),
        "Cannot delete customer because they have associated invoices.",
    ),
    (
        ('not null constraint failed: bills.vendor_id',),
        "Cannot delete vendor because they have associated bills.",
    ),
    (
        ('foreign key constraint', 'foreign key violation'),
        "This record is being used by another record, so the change was refused.",
    ),
    (
        ('not null constraint failed', 'null value in column'),
        "A required field is missing.",
    ),
    (
        ('check constraint failed', 'violates check constraint'),
        "A value in this record is not allowed.",
    ),
)


def describe_integrity_error(error):
    """A user-facing sentence for an `IntegrityError`, logging the detail.

    The mapping is deliberately small: the cases a person can actually do
    something about, and a general sentence for everything else. It is the *only*
    mapping — the `IntegrityError` handler in `app.py` and every route that
    catches the error itself both come through here — because a second copy of
    this rule is a copy that drifts, and the one that drifted would be the one
    that answered with the driver's message (S-14, Q-02).
    """
    detail = str(getattr(error, 'orig', error))
    lowered = detail.lower()

    if current_app:
        current_app.logger.warning("Integrity error: %s", detail)
    else:  # pragma: no cover - a script outside an app context
        logger.warning("Integrity error: %s", detail)

    for fragments, sentence in _INTEGRITY_REFUSALS:
        if any(fragment in lowered for fragment in fragments):
            return sentence

    return "The database refused the change. The details are in the server log."
