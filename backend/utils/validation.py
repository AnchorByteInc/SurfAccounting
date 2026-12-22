from datetime import date

from ..models.accounting_period import AccountingPeriod


def validate_date_is_open(check_date):
    """10.1.6 Lock closed accounting periods"""
    if AccountingPeriod.is_date_locked(check_date):
        raise ValueError(f"Transaction date {check_date} falls within a closed accounting period.")


def parse_date(value, field_name="date"):
    """A `date` from an ISO-8601 string, or `value` itself when it already is one.

    Returns None for None, so an optional date in a payload can be parsed and
    defaulted further up.
    """
    if value is None or isinstance(value, date):
        return value

    try:
        return date.fromisoformat(str(value))
    except ValueError as error:
        raise ValueError(f"{field_name} must be an ISO date (YYYY-MM-DD).") from error

def validate_positive_amount(amount, field_name="Amount"):
    """10.1.1 Fix validation edge cases"""
    if amount is None or amount <= 0:
        raise ValueError(f"{field_name} must be greater than zero.")

def validate_non_negative_amount(amount, field_name="Amount"):
    """10.1.1 Fix validation edge cases"""
    if amount is None or amount < 0:
        raise ValueError(f"{field_name} cannot be negative.")

def validate_date_order(start_date, end_date, start_field="Issue date", end_field="Due date"):
    """10.1.1 Fix validation edge cases"""
    if start_date and end_date and start_date > end_date:
        raise ValueError(f"{end_field} cannot be before {start_field}.")


def validate_document_is_editable(document, label):
    """Refuse a change to a document the ledger has already posted (F-08).

    Once a document is approved its lines and amounts are in the ledger, so
    rewriting them would silently restate a period that has already been
    reported on — with no re-approval, no reversal and no record of what
    changed. A correction is a void plus a corrected document.
    """
    if document is None or document.is_editable():
        return

    raise ValueError(
        f"{label} {document.document_number()} cannot be edited because it is "
        f"{document.status}. A posted document is fixed: void it and enter a "
        "corrected one instead."
    )


def validate_field_is_unchanged(document, payload, field, field_label, guidance):
    """Refuse a change to a field that is owned by something other than an update.

    A form that loads a document and saves it back echoes the value it was given;
    that is not a change and is accepted. An actual change is refused, because
    the field is written by a validated path elsewhere and accepting it here
    would bypass that path.
    """
    if field in payload and payload[field] != getattr(document, field):
        raise ValueError(
            f"{field_label} of {document.document_number()} cannot be changed. {guidance}"
        )
