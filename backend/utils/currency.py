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

from .money import money_str, quantum, to_decimal, to_money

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
    return to_money(to_money(amount, get_base_currency()) * to_decimal(rate), get_base_currency())


def base_quantum():
    """The smallest amount representable in the ledger's own currency."""
    return quantum(get_base_currency())


def to_base_money(amount):
    """Round an amount to the ledger currency's minor unit."""
    return to_money(amount, get_base_currency())


def money_json(amount):
    """An amount in the ledger's currency as the string the API returns.

    Reports and the dashboard hand money over as a string with the currency's
    full precision rather than as a float, so a total cannot be rounded at the
    JSON boundary (F-18). It is the single conversion used on the way out, which
    is also what keeps the API from mixing strings and numbers in one payload.
    """
    return money_str(amount, get_base_currency())
