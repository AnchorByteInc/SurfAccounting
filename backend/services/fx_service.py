"""Foreign exchange differences and the accounts they are booked to.

A document in a foreign currency is posted at the rate on the day it is recorded,
so the receivable or liability it creates is a fixed amount of functional
currency. Two things then happen to that amount:

* When the document is settled at a different rate, the difference is *realised*,
  and `payment_service` books it against one of the two accounts below.
* When a period ends with the document still open, the difference is *unrealised*
  — nothing has been paid, but the balance is worth a different amount of
  functional currency at the closing rate. `revalue_foreign_balances` posts that
  difference so the balance sheet is not stating a receivable or a payable at a
  rate the market left behind (F-25).

Both sides of both differences live here so documents, payments and the period-end
routine agree on where they go.
"""

from datetime import date
from decimal import Decimal

from ..extensions import db
from ..models.account import Account
from ..models.bill import Bill
from ..models.document import LEDGER_STATUSES
from ..models.invoice import Invoice
from ..models.journal import JournalEntry, JournalEntryLine
from ..utils.currency import get_base_currency, normalize_currency
from ..utils.ledger import get_account_balance
from ..utils.money import to_money
from ..utils.validation import validate_date_is_open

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

#: `JournalEntry.source_module` of the entry a period-end revaluation posts.
#: Deliberately absent from `utils.ledger.SOURCE_MODELS`: a revaluation has no
#: source record, so it must not be reported as an orphan.
REVALUATION_MODULE = 'FXRV'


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


def _control_account(subtype, code, label):
    account = Account.query.filter_by(subtype=subtype).first()
    if account is None:
        account = Account.query.filter_by(code=code).first()
    if account is None:
        raise ValueError(f"{label} account not found")
    return account


def _open_foreign_documents(as_of_date, base_currency):
    """The posted foreign documents still owed at `as_of_date`, grouped by currency."""
    invoices = Invoice.query.filter(
        Invoice.status.in_(LEDGER_STATUSES),
        Invoice.balance > 0,
        Invoice.currency != base_currency,
        Invoice.issue_date <= as_of_date,
    ).all()
    bills = Bill.query.filter(
        Bill.status.in_(LEDGER_STATUSES),
        Bill.balance > 0,
        Bill.currency != base_currency,
        Bill.issue_date <= as_of_date,
    ).all()

    grouped = {}
    for document in invoices:
        grouped.setdefault(document.document_currency(), {'invoices': [], 'bills': []})[
            'invoices'
        ].append(document)
    for document in bills:
        grouped.setdefault(document.document_currency(), {'invoices': [], 'bills': []})[
            'bills'
        ].append(document)
    return grouped


def _revalued(document, rate):
    """What `document`'s open balance is worth at `rate`.

    The outstanding amount is worked back into the document's own currency from
    the rate it was posted at, then converted again at the closing rate. Nothing
    else is needed: the stored balance already excludes the payments made.
    """
    posted_at = document.currency_factor()
    if posted_at == 0:
        return to_money(document.balance)
    foreign_outstanding = Decimal(str(document.balance)) / posted_at
    return to_money(foreign_outstanding * rate)


def open_foreign_balances(as_of_date=None):
    """The foreign balances still open at `as_of_date`, per currency.

    Reported before anything is posted, so a revaluation can be reviewed — and so
    the caller knows which currencies need a closing rate.
    """
    as_of_date = as_of_date or date.today()
    base_currency = get_base_currency()

    rows = []
    for currency, groups in sorted(_open_foreign_documents(as_of_date, base_currency).items()):
        receivable = sum((to_money(d.balance) for d in groups['invoices']), Decimal('0.00'))
        payable = sum((to_money(d.balance) for d in groups['bills']), Decimal('0.00'))
        rows.append({
            'currency': currency,
            'base_currency': base_currency,
            'receivable': str(receivable),
            'payable': str(payable),
            'invoices': [d.document_number() for d in groups['invoices']],
            'bills': [d.document_number() for d in groups['bills']],
        })
    return rows


def _revaluation_entry(currency, as_of_date):
    """The revaluation entry for `currency` on `as_of_date`, created if missing."""
    reference = f"{REVALUATION_MODULE}-{currency}-{as_of_date.isoformat()}"
    entry = JournalEntry.query.filter_by(
        source_module=REVALUATION_MODULE, reference=reference
    ).first()
    if entry is None:
        entry = JournalEntry(
            source_module=REVALUATION_MODULE,
            source_id=None,
            transaction_type='Revaluation',
            reference=reference,
        )
        db.session.add(entry)
    return entry


def revalue_foreign_balances(as_of_date, rates):
    """Post the unrealised exchange difference on open foreign balances (F-25).

    `rates` maps a currency code to the closing rate — how many units of the
    ledger's currency one unit of it is worth at `as_of_date`. For each currency
    with an open balance, the receivable and the payable are restated at that
    rate and the difference between the restated and the booked amount is posted:
    a receivable that is now worth more is an unrealised gain, a payable that is
    now worth more is an unrealised loss.

    The entry is dated `as_of_date`, which has to fall in an open accounting
    period — a revaluation is a posting, and putting it into a signed-off month
    would restate that month. Re-running it for the same date rewrites the entry
    it posted rather than adding a second one.
    """
    as_of_date = as_of_date or date.today()
    validate_date_is_open(as_of_date)

    base_currency = get_base_currency()
    if not rates:
        raise ValueError("A closing rate is needed for at least one currency.")

    normalised_rates = {}
    for code, rate in rates.items():
        currency = normalize_currency(code)
        if currency == base_currency:
            continue
        try:
            value = Decimal(str(rate))
        except (ArithmeticError, ValueError) as error:
            raise ValueError(f"'{rate}' is not a rate for {currency}.") from error
        if value <= 0:
            raise ValueError(f"The rate for {currency} must be greater than zero.")
        normalised_rates[currency] = value

    if not normalised_rates:
        raise ValueError(
            f"None of the currencies given is a foreign currency; the ledger is in "
            f"{base_currency}."
        )

    ar_account = _control_account('Accounts Receivable', '1200', 'Accounts Receivable')
    ap_account = _control_account('Accounts Payable', '2000', 'Accounts Payable')

    results = []
    posted = []
    for currency, groups in sorted(_open_foreign_documents(as_of_date, base_currency).items()):
        rate = normalised_rates.get(currency)
        if rate is None:
            continue

        receivable_booked = sum(
            (to_money(d.balance) for d in groups['invoices']), Decimal('0.00')
        )
        receivable_revalued = sum(
            (_revalued(d, rate) for d in groups['invoices']), Decimal('0.00')
        )
        payable_booked = sum(
            (to_money(d.balance) for d in groups['bills']), Decimal('0.00')
        )
        payable_revalued = sum(
            (_revalued(d, rate) for d in groups['bills']), Decimal('0.00')
        )

        receivable_difference = receivable_revalued - receivable_booked
        payable_difference = payable_revalued - payable_booked
        if receivable_difference == 0 and payable_difference == 0:
            continue

        entry = _revaluation_entry(currency, as_of_date)
        entry.date = as_of_date
        entry.memo = f"Unrealised exchange difference on {currency} balances"

        lines = []
        if receivable_difference != 0:
            lines.append(JournalEntryLine(
                account_id=ar_account.id,
                debit=max(receivable_difference, Decimal('0.00')),
                credit=max(-receivable_difference, Decimal('0.00')),
                description=f"Revalue {currency} receivable at {rate}",
            ))
        if payable_difference != 0:
            lines.append(JournalEntryLine(
                account_id=ap_account.id,
                debit=max(-payable_difference, Decimal('0.00')),
                credit=max(payable_difference, Decimal('0.00')),
                description=f"Revalue {currency} payable at {rate}",
            ))

        # A rise in the receivable is a gain, a rise in the payable a loss; the
        # net of the two is what goes to the exchange accounts, and is also the
        # amount that makes the entry balance.
        net = receivable_difference - payable_difference
        if net != 0:
            gain = net > 0
            # `get_fx_account` may create the account, and creating it flushes —
            # which would write the entry half-built. The lines are therefore
            # assembled here and attached in one go below.
            fx_account = get_fx_account(gain=gain)
            lines.append(JournalEntryLine(
                account_id=fx_account.id,
                debit=Decimal('0.00') if gain else -net,
                credit=net if gain else Decimal('0.00'),
                description=(
                    f"Unrealised exchange {'gain' if gain else 'loss'} on {currency}"
                ),
            ))

        entry.lines = lines

        posted.append((entry, {
            'currency': currency,
            'rate': str(rate),
            'receivable_booked': str(receivable_booked),
            'receivable_revalued': str(receivable_revalued),
            'payable_booked': str(payable_booked),
            'payable_revalued': str(payable_revalued),
            'net_difference': str(net),
            'reference': entry.reference,
        }))

    if not posted:
        raise ValueError(
            f"There are no open foreign balances to revalue at {as_of_date} in the "
            f"currencies given ({', '.join(sorted(normalised_rates))})."
        )

    # An entry only has an id once it has been flushed.
    db.session.flush()
    for entry, result in posted:
        result['entry_id'] = entry.id
        results.append(result)

    return {
        'as_of_date': as_of_date.isoformat(),
        'base_currency': base_currency,
        'rows': results,
        'total_net_difference': str(
            sum((Decimal(row['net_difference']) for row in results), Decimal('0.00'))
        ),
    }


def fx_account_balances():
    """The balance of the two exchange accounts, for the reports that show them."""
    return {
        'gain': get_account_balance(get_fx_account(gain=True).id),
        'loss': get_account_balance(get_fx_account(gain=False).id),
    }
