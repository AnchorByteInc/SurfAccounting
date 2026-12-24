"""The installation's own settings, read where a default is needed (M-15, M-16).

Several rules are not constants but *this installation's* answer to a question:
what its documents are numbered with, how many days its invoices are due in, and
which month its fiscal year starts in. They all live on the single `Settings` row,
and they all have to be readable from places that run inside a flush — the
document numbering runs in a `before_flush` listener — so they are read here once,
in one place, rather than each caller querying the row itself.

Every reader is defensive on purpose: a configuration lookup must never turn a
good write into a 500, and it must never trigger an autoflush in the middle of the
flush that is asking (which is what a bare `Settings.query.first()` would do, and
would re-enter the very listener that called it).
"""

from flask import has_app_context

from ..extensions import db

#: The prefixes an installation numbers its documents with when it has not said
#: otherwise. `INV` and `CN` are what earlier releases hard-coded, so an existing
#: installation keeps the series it already has.
DEFAULT_PREFIXES = {
    'invoice': 'INV',
    'credit_note': 'CN',
    'quote': 'QUO',
    'purchase_order': 'PO',
}

#: Which `Settings` column holds the prefix for each kind of document.
PREFIX_COLUMNS = {
    'invoice': 'invoice_number_prefix',
    'credit_note': 'credit_note_number_prefix',
    'quote': 'quote_number_prefix',
    'purchase_order': 'purchase_order_number_prefix',
}

#: Days until an invoice or bill falls due when nothing says otherwise.
DEFAULT_PAYMENT_TERMS_DAYS = 30

#: The month a fiscal year starts in when nothing says otherwise.
DEFAULT_FISCAL_YEAR_START_MONTH = 1

#: The longest prefix a document number may carry.
MAX_PREFIX_LENGTH = 10


def settings_row():
    """The installation's `Settings` row, or `None` before it has been created.

    Read without an autoflush: the callers include flush-time listeners, and a
    query that flushed would re-enter them.
    """
    if not has_app_context():
        return None

    # Imported here so importing this module never drags the models in.
    from ..models.settings import Settings

    try:
        with db.session.no_autoflush:
            return db.session.query(Settings).first()
    except Exception:  # pragma: no cover - a configuration read is never worth a failure
        return None


def normalize_prefix(value, default):
    """`value` as a usable document prefix, or `default` when it is not usable.

    Upper case and alphanumeric only: the prefix is printed on the document and
    parsed back off it (`"INV-0001".partition('-')`), so a prefix containing the
    separator — or a space — would make a number unreadable to the code that
    continues the series.
    """
    if not isinstance(value, str):
        return default

    cleaned = ''.join(character for character in value.upper() if character.isalnum())
    if not cleaned:
        return default
    return cleaned[:MAX_PREFIX_LENGTH]


def document_prefix(kind):
    """The prefix this installation numbers `kind` documents with.

    `kind` is one of `DEFAULT_PREFIXES`; anything else falls back to `DOC` so a
    new document type is never numbered with an empty prefix.
    """
    default = DEFAULT_PREFIXES.get(kind, 'DOC')
    settings = settings_row()
    if settings is None:
        return default
    return normalize_prefix(getattr(settings, PREFIX_COLUMNS.get(kind, ''), None), default)


def payment_terms_days():
    """The installation's default payment terms, in days."""
    settings = settings_row()
    days = getattr(settings, 'payment_terms_days', None) if settings is not None else None
    if not isinstance(days, int) or days < 0:
        return DEFAULT_PAYMENT_TERMS_DAYS
    return days


def effective_payment_terms(counterparty):
    """The days `counterparty` is given to pay, in days (M-16).

    Their own `payment_terms_days` wins — a customer who pays in 45 days says so
    once, on their record — and an unset or unusable one falls back to the
    installation's default. One function, because a document, a priced document
    and a recurring template all have to answer this the same way or the due date
    on a generated invoice would differ from the one on a typed invoice.
    """
    days = getattr(counterparty, 'payment_terms_days', None) if counterparty is not None else None
    if isinstance(days, int) and days >= 0:
        return days
    return payment_terms_days()


def fiscal_year_start_month():
    """The month the installation's fiscal year starts in (1-12)."""
    settings = settings_row()
    month = (
        getattr(settings, 'fiscal_year_start_month', None) if settings is not None else None
    )
    if not isinstance(month, int) or not 1 <= month <= 12:
        return DEFAULT_FISCAL_YEAR_START_MONTH
    return month
