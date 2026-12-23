"""Money conversion and rounding, in the currency's own minor unit.

Every amount the application stores is a `Decimal` quantised to the smallest unit
of the currency it is denominated in — cents for a dollar, whole yen for a yen,
thousandths for a dinar. `minor_units` is the one table that answers "how many
decimals does this currency have?", so rounding is never hard-coded to two places
(F-20): a JPY ledger keeps whole amounts and a BHD ledger keeps three decimals,
and a document in a foreign currency is rounded the way the party that printed it
rounds.

`to_decimal` stays the plain two-decimal conversion for values that are already
known to be in the ledger's functional currency; `to_money` is the currency-aware
one, and `money_str` is how an amount leaves the API — as a string with exactly
the currency's decimals, so a total never loses precision crossing into JSON.
"""

from decimal import ROUND_HALF_UP, Decimal, getcontext

# Set a sane default context for financial calculations
getcontext().prec = 28  # high precision to avoid intermediate rounding errors

TWOPLACES = Decimal('0.01')

#: ISO-4217 currencies whose minor unit is not two decimal places. Anything not
#: listed here has cents, which is the overwhelming majority and the reason two
#: decimals used to be baked into every conversion.
_MINOR_UNITS = {
    # No minor unit at all.
    'BIF': 0,
    'CLP': 0,
    'DJF': 0,
    'GNF': 0,
    'ISK': 0,
    'JPY': 0,
    'KMF': 0,
    'KRW': 0,
    'PYG': 0,
    'RWF': 0,
    'UGX': 0,
    'UYI': 0,
    'VND': 0,
    'VUV': 0,
    'XAF': 0,
    'XOF': 0,
    'XPF': 0,
    # Three decimals.
    'BHD': 3,
    'IQD': 3,
    'JOD': 3,
    'KWD': 3,
    'LYD': 3,
    'OMR': 3,
    'TND': 3,
}

#: Decimals assumed for a currency nobody asked about.
DEFAULT_MINOR_UNITS = 2


def minor_units(currency=None):
    """How many decimal places `currency` is divided into."""
    if not currency:
        return DEFAULT_MINOR_UNITS
    return _MINOR_UNITS.get(str(currency).strip().upper(), DEFAULT_MINOR_UNITS)


def quantum(currency=None):
    """The smallest representable amount in `currency`, as a Decimal."""
    return Decimal(1).scaleb(-minor_units(currency))


def to_decimal(value, quant=TWOPLACES):
    """
    Convert a numeric value to Decimal and quantize to 2 decimal places using ROUND_HALF_UP.
    Accepts Decimal, int, float, or str.

    For an amount in a currency that does not have cents, use `to_money`.
    """
    d = value if isinstance(value, Decimal) else Decimal(str(value))
    return d.quantize(quant, rounding=ROUND_HALF_UP)


def to_money(value, currency=None):
    """Convert `value` to Decimal, rounded to the minor unit of `currency`.

    This is the conversion for amounts a document or an account is denominated
    in: 12.345 in a two-decimal currency becomes 12.35, and 12.345 in a
    zero-decimal one becomes 12.
    """
    return to_decimal(value, quantum(currency))


def money_str(value, currency=None):
    """`value` as a canonical string with exactly the currency's decimals.

    Money leaves the API as a string rather than a float so that no total can be
    rounded on the way through JSON (F-18). The string always carries the full
    minor unit — "100.00", not "100" — so a report column lines up.
    """
    return format(to_money(value, currency), 'f')


def zero():
    return TWOPLACES * 0


def quantize_money(value):
    """Alias to explicitly quantize a Decimal monetary amount to 2dp."""
    return to_decimal(value, TWOPLACES)
