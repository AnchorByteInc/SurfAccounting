"""The ledger's functional currency.

The books are kept in a single currency — `Settings.default_currency`. Documents
such as bills may be denominated in another one, but everything they post to the
General Ledger is converted first, so account balances, reports and the vendor
balance never add different currencies together.

`get_base_currency` is the one place that answers "which currency is the ledger
in?", so the conversion points in `models.document` and the services do not each
have to reach for the settings row.
"""

from flask import g

from .money import to_decimal

#: Currency assumed while the settings row does not exist yet, e.g. during the
#: first migration of a fresh database.
DEFAULT_CURRENCY = 'USD'


def _lookup_base_currency():
    """Read the functional currency from the settings row, if there is one."""
    # Imported here: the models import this module indirectly through the
    # document mixin, so a module level import would close the cycle.
    from ..models.settings import Settings

    try:
        settings = Settings.query.first()
    except Exception:
        # No schema yet, or no application context to query in.
        return DEFAULT_CURRENCY

    if settings and settings.default_currency:
        return settings.default_currency.upper()
    return DEFAULT_CURRENCY


def get_base_currency():
    """The ledger's functional currency, cached for the current request."""
    try:
        cached = g.get('_base_currency')
    except RuntimeError:
        # Outside an application context there is nowhere to cache to.
        return _lookup_base_currency()

    if cached:
        return cached

    g._base_currency = currency = _lookup_base_currency()
    return currency


def normalize_currency(code, default=None):
    """A validated three letter currency code.

    A missing code falls back to `default`, then to the ledger's own currency, so
    callers that only care about "is this a foreign currency?" do not have to
    handle the empty case themselves.
    """
    if code is None or (isinstance(code, str) and not code.strip()):
        return default or get_base_currency()

    code = str(code).strip().upper()
    if len(code) != 3 or not code.isalpha():
        raise ValueError(f"'{code}' is not a three letter currency code")
    return code


def to_base_amount(amount, rate):
    """Convert `amount` at `rate`, rounded to the ledger's two decimal places."""
    return to_decimal(to_decimal(amount) * to_decimal(rate))
