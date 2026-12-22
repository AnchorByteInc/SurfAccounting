"""Foreign exchange differences and the accounts they are booked to.

A bill in a foreign currency is posted at the rate on the day it is recorded, so
the liability it creates is a fixed amount of functional currency. The card
statement then shows what actually left the account, and the difference between
the two is a realised exchange gain or loss. Both sides of that difference live
here so bills and payments agree on where it goes.
"""

from ..extensions import db
from ..models.account import Account

#: Chart of accounts entries an exchange difference is booked to. They are
#: created on first use so an existing installation picks them up without a data
#: migration, and `backend/seed.py` seeds them for a fresh one.
FX_GAIN_ACCOUNT = {
    'name': 'Foreign Exchange Gain',
    'code': '4900',
    'type': 'Revenue',
    'subtype': 'Other Income',
}
FX_LOSS_ACCOUNT = {
    'name': 'Foreign Exchange Loss',
    'code': '5900',
    'type': 'Expense',
    'subtype': 'Operating Expense',
}


def get_fx_account(gain):
    """The account an exchange gain (`gain=True`) or an exchange loss is booked to."""
    spec = FX_GAIN_ACCOUNT if gain else FX_LOSS_ACCOUNT

    account = Account.query.filter_by(code=spec['code']).first()
    if account is None:
        account = Account.query.filter_by(name=spec['name']).first()
    if account is None:
        account = Account(is_system=True, **spec)
        db.session.add(account)
        db.session.flush()
    return account
