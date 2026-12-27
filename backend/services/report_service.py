"""The financial statements, and the ledger detail behind them.

Every figure here is derived from journal lines, never from the documents. A
document is a promise; the ledger is what was posted. That is what lets the
dashboard, the statements and the integrity check agree, and it is why the cash
flow statement can be made to reconcile exactly (F-15).

Two conventions hold throughout:

* **Money leaves as a string.** An amount is a `Decimal` internally and a string
  with the ledger currency's own precision in the payload (`money_json`), so a
  total cannot be rounded on its way through JSON (F-18).
* **Inactive accounts are labelled, not hidden.** An account with a balance has to
  appear or the statement stops adding up, so a retired account is reported with
  `is_active: false` rather than dropped. An account with no balance in the period
  is simply not a row.

Accounts are reported as a tree: a parent shows the sum of its own postings and
its children's, and the children follow at the next level, so a heading such as
"Current Assets" totals correctly instead of showing only its own (usually nil)
postings.
"""

from collections import defaultdict
from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import func

from ..extensions import db
from ..models.account import CASH_FLOW_CATEGORIES, Account
from ..models.bill import Bill
from ..models.customer import Customer
from ..models.document import LEDGER_STATUSES
from ..models.invoice import Invoice
from ..models.journal import JournalEntry, JournalEntryLine
from ..models.payment import Payment, VendorPayment
from ..models.tax import Tax
from ..models.vendor import Vendor
from ..utils.calendar import (
    fiscal_year_bounds,
    fiscal_year_of,
    month_end,
    month_start,
    trailing_months,
)
from ..utils.currency import get_base_currency, money_json
from ..utils.ledger import get_account_balance, orphaned_journal_entries
from ..utils.money import to_decimal

ZERO = Decimal('0.00')

#: The account types whose balance is a period's profit and loss.
PROFIT_AND_LOSS_TYPES = ('Revenue', 'Expense')


# ---------------------------------------------------------------------------
# Ledger primitives
# ---------------------------------------------------------------------------

def _balances(start_date=None, end_date=None):
    """`account_id -> Decimal` of `sum(debit - credit)` inside the date range.

    One grouped query rather than one per account: a statement touches every
    account it reports, and a chart of accounts is not small.
    """
    query = (
        db.session.query(
            JournalEntryLine.account_id,
            func.sum(JournalEntryLine.debit - JournalEntryLine.credit),
        )
        .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
    )
    if start_date is not None:
        query = query.filter(JournalEntry.date >= start_date)
    if end_date is not None:
        query = query.filter(JournalEntry.date <= end_date)

    return {
        account_id: Decimal(str(total or 0))
        for account_id, total in query.group_by(JournalEntryLine.account_id).all()
    }


def _natural_sign(accounts):
    """`account_id -> 1 or -1`: debit-normal types read as they are, credit-normal flip."""
    return {
        account.id: (Decimal('1') if account.type in ('Asset', 'Expense') else Decimal('-1'))
        for account in accounts
    }


def _account_tree(accounts, balances):
    """Report rows for `accounts`, rolling children up into their parent.

    `balances` maps account id to the amount that account itself posted. An
    account that has children reports the sum of its own amount and its
    descendants', and the descendants follow at `level` + 1, so a parent is a
    subtotal rather than a second copy of its children.
    """
    by_id = {account.id: account for account in accounts}
    children = defaultdict(list)
    roots = []
    for account in sorted(accounts, key=lambda row: row.code):
        parent = by_id.get(account.parent_id)
        if parent is None:
            roots.append(account)
        else:
            children[parent.id].append(account)

    def rolled_up(account):
        return balances.get(account.id, ZERO) + sum(
            (rolled_up(child) for child in children[account.id]), ZERO
        )

    rows = []

    def emit(account, level):
        amount = rolled_up(account)
        if amount == 0 and not children[account.id]:
            return
        rows.append({
            'account_id': account.id,
            'account_code': account.code,
            'account_name': account.name,
            'account_type': account.type,
            'subtype': account.subtype,
            'is_active': bool(account.is_active),
            'level': level,
            'has_children': bool(children[account.id]),
            'balance': money_json(amount),
        })
        for child in children[account.id]:
            emit(child, level + 1)

    for root in roots:
        emit(root, 0)

    return rows


def _rows_total(rows):
    """Sum a tree's top-level rows: a child's balance is already inside its parent."""
    return sum(
        (to_decimal(row['balance']) for row in rows if row['level'] == 0), ZERO
    )


def _day_before(day):
    """The day before `day`, or None when there is nothing before it.

    `date.min - 1 day` raises, and "everything up to now" is the honest answer for
    a range that starts at the beginning of the calendar anyway.
    """
    return None if day == date.min else day - timedelta(days=1)


def _opening_balances(start_date):
    """What was carried into `start_date`: nothing when that is the first possible day.

    `_balances(end_date=None)` means "up to now", so asking it for the day before
    the beginning of the calendar answered with the *whole* ledger — and every
    report that opens from the first day then added the period's movements to a
    balance that already contained them, reporting twice what was posted. A range
    that starts at `date.min` has no opening balance, which is what this says.
    """
    day_before = _day_before(start_date)
    if day_before is None:
        return {}
    return _balances(end_date=day_before)


def _accounts_of_type(*types):
    return Account.query.filter(Account.type.in_(types)).order_by(Account.code).all()


# ---------------------------------------------------------------------------
# Income statement
# ---------------------------------------------------------------------------

def get_income_statement(start_date, end_date):
    """Revenue less expenses for a period, account by account (7.1.1)."""
    accounts = _accounts_of_type(*PROFIT_AND_LOSS_TYPES)
    raw = _balances(start_date, end_date)
    sign = _natural_sign(accounts)

    # Revenue reads credit-positive and expenses debit-positive, which is how a
    # P&L is printed; `_balances` is debit-minus-credit for both.
    revenue_accounts = [account for account in accounts if account.type == 'Revenue']
    expense_accounts = [account for account in accounts if account.type == 'Expense']

    revenue_rows = _account_tree(
        revenue_accounts,
        {account.id: sign[account.id] * raw.get(account.id, ZERO) for account in revenue_accounts},
    )
    expense_rows = _account_tree(
        expense_accounts,
        {account.id: sign[account.id] * raw.get(account.id, ZERO) for account in expense_accounts},
    )

    total_revenue = _rows_total(revenue_rows)
    total_expenses = _rows_total(expense_rows)
    net_income = total_revenue - total_expenses

    def flat(rows):
        """The report's own row list, with the code folded into the name."""
        return [
            {
                'account_name': f"{row['account_code']} {row['account_name']}",
                'account_code': row['account_code'],
                'balance': row['balance'],
                'level': row['level'],
                'is_active': row['is_active'],
            }
            for row in rows
        ]

    return {
        'currency': get_base_currency(),
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'revenue': flat(revenue_rows),
        'expenses': flat(expense_rows),
        'total_revenue': money_json(total_revenue),
        'total_expenses': money_json(total_expenses),
        'net_income': money_json(net_income),
    }

def get_profit_loss(start_date, end_date):
    """7.1.2 Implement Profit & Loss calculation — an alias for the income statement."""
    return get_income_statement(start_date, end_date)


# ---------------------------------------------------------------------------
# Balance sheet
# ---------------------------------------------------------------------------

def _net_income(start_date, end_date):
    """Revenue less expenses over a range, from the ledger.

    `_balances` is debit-minus-credit for every account, so a revenue account
    arrives negative (it is a credit) and an expense account positive — which
    means the negated total over both is exactly revenue less expenses.
    """
    raw = _balances(start_date, end_date)
    total = ZERO
    for account in _accounts_of_type(*PROFIT_AND_LOSS_TYPES):
        total -= raw.get(account.id, ZERO)
    return total


def _balance_sheet(as_of_date):
    """The balance sheet as Decimals, so callers can compare it exactly."""
    accounts = _accounts_of_type('Asset', 'Liability', 'Equity')
    raw = _balances(end_date=as_of_date)
    sign = _natural_sign(accounts)

    by_type = {
        account_type: [account for account in accounts if account.type == account_type]
        for account_type in ('Asset', 'Liability', 'Equity')
    }
    balances = {account.id: sign[account.id] * raw.get(account.id, ZERO) for account in accounts}

    # Earnings are split by fiscal year so the equity section distinguishes what
    # this year has earned from what earlier years left behind. A year-end close
    # empties the earlier years into Retained Earnings, after which the prior-year
    # figure is nil and the equity accounts carry it (F-18).
    year_start, _ = fiscal_year_bounds(fiscal_year_of(as_of_date))
    before_year = _day_before(year_start)
    prior_year_earnings = ZERO if before_year is None else _net_income(date.min, before_year)
    current_year_earnings = _net_income(year_start, as_of_date)

    sections = {}
    for account_type, key in (('Asset', 'assets'), ('Liability', 'liabilities'), ('Equity', 'equity')):
        sections[key] = _account_tree(by_type[account_type], balances)

    total_assets = _rows_total(sections['assets'])
    total_liabilities = _rows_total(sections['liabilities'])
    equity_accounts_total = _rows_total(sections['equity'])
    total_equity = equity_accounts_total + prior_year_earnings + current_year_earnings

    return {
        'sections': sections,
        'accounts': by_type,
        'total_assets': total_assets,
        'total_liabilities': total_liabilities,
        'equity_accounts_total': equity_accounts_total,
        'prior_year_earnings': prior_year_earnings,
        'current_year_earnings': current_year_earnings,
        'total_equity': total_equity,
    }


def get_balance_sheet(as_of_date):
    """Assets = Liabilities + Equity at a point in time (7.1.3)."""
    sheet = _balance_sheet(as_of_date)

    equity_rows = list(sheet['sections']['equity'])
    if sheet['prior_year_earnings'] != 0:
        equity_rows.append({
            'account_id': None,
            'account_code': 'PY',
            'account_name': 'Retained earnings — prior years',
            'account_type': 'Equity',
            'subtype': None,
            'is_active': True,
            'level': 0,
            'has_children': False,
            'balance': money_json(sheet['prior_year_earnings']),
        })
    if sheet['current_year_earnings'] != 0:
        equity_rows.append({
            'account_id': None,
            'account_code': 'CY',
            'account_name': 'Net income — current year',
            'account_type': 'Equity',
            'subtype': None,
            'is_active': True,
            'level': 0,
            'has_children': False,
            'balance': money_json(sheet['current_year_earnings']),
        })

    return {
        'currency': get_base_currency(),
        'as_of_date': as_of_date.isoformat(),
        'assets': sheet['sections']['assets'],
        'liabilities': sheet['sections']['liabilities'],
        'equity': equity_rows,
        'total_assets': money_json(sheet['total_assets']),
        'total_liabilities': money_json(sheet['total_liabilities']),
        'total_equity': money_json(sheet['total_equity']),
        'balanced': sheet['total_assets'] == sheet['total_liabilities'] + sheet['total_equity'],
    }


# ---------------------------------------------------------------------------
# Statement of cash flows
# ---------------------------------------------------------------------------

def get_cash_flow(start_date, end_date):
    """Where the period's cash came from and went, by section (7.1.4).

    The statement is built from the movement on *every* account rather than from
    a list of subtype patterns: cash accounts are the ones marked (or recognised)
    as cash, and every other account's movement is the mirror image of a cash
    movement, so `-(end balance - start balance)` is exactly what it did to cash.
    Summing that over all the non-cash accounts therefore reproduces the change in
    cash by construction, which is what the old statement could not do (F-15).

    Revenue and expense accounts make up the operating section's "net income"
    line; the other operating accounts are the working-capital changes below it.
    """
    accounts = Account.query.order_by(Account.code).all()
    opening = _opening_balances(start_date)
    closing = _balances(end_date=end_date)

    cash_accounts = [account for account in accounts if account.is_cash()]
    starting_cash = sum((opening.get(account.id, ZERO) for account in cash_accounts), ZERO)
    ending_cash = sum((closing.get(account.id, ZERO) for account in cash_accounts), ZERO)

    sections = {'operating': [], 'investing': [], 'financing': []}
    net_income = ZERO
    uncategorised = []

    for account in accounts:
        section = account.cash_flow_section()
        if section == 'cash':
            continue

        change = closing.get(account.id, ZERO) - opening.get(account.id, ZERO)
        if change == 0:
            continue

        # A debit is cash out, a credit is cash in, so the impact on cash is the
        # negative of the account's own debit-minus-credit movement.
        impact = -change
        sections[section].append({
            'id': account.id,
            'code': account.code,
            'name': f"{account.code} {account.name}",
            'change': money_json(impact),
        })

        if account.type in PROFIT_AND_LOSS_TYPES:
            net_income += impact
        elif account.cash_flow_category and account.cash_flow_category not in CASH_FLOW_CATEGORIES:
            uncategorised.append(account.code)

    def total(section):
        return sum((to_decimal(row['change']) for row in sections[section]), ZERO)

    net_operating = total('operating')
    net_investing = total('investing')
    net_financing = total('financing')
    net_change = net_operating + net_investing + net_financing
    actual_change = ending_cash - starting_cash

    working_capital = net_operating - net_income
    change_in_ar = _subtotal_change(sections['operating'], accounts, 'Accounts Receivable')
    change_in_ap = _subtotal_change(sections['operating'], accounts, 'Accounts Payable')

    return {
        'currency': get_base_currency(),
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'starting_cash': money_json(starting_cash),
        'net_income': money_json(net_income),
        'change_in_working_capital': money_json(working_capital),
        'change_in_ar': money_json(change_in_ar),
        'change_in_ap': money_json(change_in_ap),
        'operating_breakdown': sections['operating'],
        'net_operating_cash': money_json(net_operating),
        'investing_breakdown': sections['investing'],
        'net_investing_cash': money_json(net_investing),
        'financing_breakdown': sections['financing'],
        'net_financing_cash': money_json(net_financing),
        'ending_cash': money_json(ending_cash),
        'net_change_in_cash': money_json(net_change),
        # The control the old statement had no way to pass: the three sections
        # must add up to the movement the cash accounts actually show.
        'reconciles': net_change == actual_change,
        'difference': money_json(net_change - actual_change),
        'uncategorised_accounts': uncategorised,
    }


def _subtotal_change(rows, accounts, subtype_prefix):
    """The cash impact of the operating accounts whose subtype starts with `prefix`."""
    codes = {
        account.code for account in accounts
        if (account.subtype or '').lower().startswith(subtype_prefix.lower())
    }
    return sum(
        (to_decimal(row['change']) for row in rows if row['code'] in codes), ZERO
    )


# ---------------------------------------------------------------------------
# Aging
# ---------------------------------------------------------------------------

def get_ar_aging(as_of_date):
    """
    7.1.5 Implement A/R Aging report
    Unpaid invoices grouped by age.

    Only posted invoices count: a draft is not a receivable yet, and including
    it would overstate what is owed while the A/R control account shows nothing
    for it (F-07).
    """
    invoices = Invoice.query.filter(
        Invoice.balance > 0,
        Invoice.issue_date <= as_of_date,
        Invoice.status.in_(LEDGER_STATUSES)
    ).all()

    return _aging(
        invoices, as_of_date,
        counterparty_id=lambda invoice: invoice.customer_id,
        counterparty_name=lambda invoice: invoice.customer.name,
        name_key='customer_name',
    )

def get_ap_aging(as_of_date):
    """
    7.1.6 Implement A/P Aging report
    Unpaid bills grouped by age.

    Only posted bills count, for the same reason as the A/R report (F-07).
    """
    bills = Bill.query.filter(
        Bill.balance > 0,
        Bill.issue_date <= as_of_date,
        Bill.status.in_(LEDGER_STATUSES)
    ).all()

    return _aging(
        bills, as_of_date,
        counterparty_id=lambda bill: bill.vendor_id,
        counterparty_name=lambda bill: bill.vendor.name,
        name_key='vendor_name',
    )


def _aging(documents, as_of_date, counterparty_id, counterparty_name, name_key):
    buckets = ('current', '1-30', '31-60', '61-90', '90+')
    summary = dict.fromkeys(buckets, ZERO)
    summary['total'] = ZERO

    by_counterparty = {}

    for document in documents:
        days_overdue = (as_of_date - document.due_date).days
        amount = to_decimal(document.balance)

        party = counterparty_id(document)
        if party not in by_counterparty:
            by_counterparty[party] = {name_key: counterparty_name(document)}
            by_counterparty[party].update(dict.fromkeys(buckets, ZERO))
            by_counterparty[party]['total'] = ZERO

        if days_overdue <= 0:
            bucket = 'current'
        elif days_overdue <= 30:
            bucket = '1-30'
        elif days_overdue <= 60:
            bucket = '31-60'
        elif days_overdue <= 90:
            bucket = '61-90'
        else:
            bucket = '90+'

        summary[bucket] += amount
        summary['total'] += amount
        by_counterparty[party][bucket] += amount
        by_counterparty[party]['total'] += amount

    formatted = [
        {
            key: (money_json(value) if isinstance(value, Decimal) else value)
            for key, value in row.items()
        }
        for row in by_counterparty.values()
    ]

    result = {
        'currency': get_base_currency(),
        'as_of_date': as_of_date.isoformat(),
        'summary': {key: money_json(value) for key, value in summary.items()},
        'by_counterparty': formatted,
    }
    # The original per-party key, kept so existing callers keep working.
    result['by_customer' if name_key == 'customer_name' else 'by_vendor'] = formatted
    return result


# ---------------------------------------------------------------------------
# Trial balance and general-ledger detail
# ---------------------------------------------------------------------------

def get_trial_balance(start_date=None, end_date=None):
    """Every account's debits, credits and net balance for a period (F-18, M-02).

    `debit` and `credit` are the period's movements, which must add up to the same
    total on both sides — that is the check the integrity view only ever showed as
    one net figure. `balance` is the account's closing balance, so the report reads
    as a trial balance rather than as a list of movements.
    """
    if end_date is None:
        end_date = date.today()
    if start_date is None:
        start_date = date.min

    accounts = Account.query.order_by(Account.code).all()

    movements = (
        db.session.query(
            JournalEntryLine.account_id,
            func.sum(JournalEntryLine.debit),
            func.sum(JournalEntryLine.credit),
        )
        .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
        .filter(JournalEntry.date >= start_date, JournalEntry.date <= end_date)
        .group_by(JournalEntryLine.account_id)
        .all()
    )
    opening = _opening_balances(start_date)

    by_account = {
        account_id: (Decimal(str(debit or 0)), Decimal(str(credit or 0)))
        for account_id, debit, credit in movements
    }

    rows = []
    total_debit = ZERO
    total_credit = ZERO
    for account in accounts:
        debit, credit = by_account.get(account.id, (ZERO, ZERO))
        if debit == 0 and credit == 0:
            continue

        opening_balance = opening.get(account.id, ZERO)
        rows.append({
            'account_id': account.id,
            'account_code': account.code,
            'account_name': account.name,
            'account_type': account.type,
            'is_active': bool(account.is_active),
            'opening_balance': money_json(opening_balance),
            'debit': money_json(debit),
            'credit': money_json(credit),
            'balance': money_json(opening_balance + debit - credit),
        })
        total_debit += debit
        total_credit += credit

    return {
        'currency': get_base_currency(),
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'rows': rows,
        'total_debit': money_json(total_debit),
        'total_credit': money_json(total_credit),
        'balanced': total_debit == total_credit,
        'difference': money_json(total_debit - total_credit),
    }


def get_general_ledger(account_id, start_date=None, end_date=None):
    """The activity behind one account's balance (F-18, M-02).

    Without this the product could show an account balance and nothing else — no
    way to answer "what is in this number?". Each line carries the running balance
    so a discrepancy can be traced to the posting that caused it.
    """
    account = db.session.get(Account, account_id)
    if account is None:
        raise ValueError(f"Account with id {account_id} not found")

    if end_date is None:
        end_date = date.today()
    if start_date is None:
        start_date = date.min

    opening = _opening_balances(start_date).get(account.id, ZERO)

    query = (
        JournalEntryLine.query
        .join(JournalEntry, JournalEntry.id == JournalEntryLine.journal_entry_id)
        .filter(
            JournalEntryLine.account_id == account.id,
            JournalEntry.date >= start_date,
            JournalEntry.date <= end_date,
        )
        .order_by(JournalEntry.date, JournalEntry.id, JournalEntryLine.id)
    )

    running = opening
    total_debit = ZERO
    total_credit = ZERO
    lines = []
    for line in query.all():
        debit = to_decimal(line.debit or 0)
        credit = to_decimal(line.credit or 0)
        running += debit - credit
        total_debit += debit
        total_credit += credit

        entry = line.journal_entry
        lines.append({
            'line_id': line.id,
            'entry_id': entry.id,
            'date': entry.date.isoformat(),
            'reference': entry.reference,
            'memo': entry.memo,
            'description': line.description,
            'source_module': entry.source_module,
            'debit': money_json(debit),
            'credit': money_json(credit),
            'balance': money_json(running),
        })

    return {
        'currency': get_base_currency(),
        'account': {
            'id': account.id,
            'code': account.code,
            'name': account.name,
            'type': account.type,
            'subtype': account.subtype,
            'is_active': bool(account.is_active),
        },
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'opening_balance': money_json(opening),
        'lines': lines,
        'total_debit': money_json(total_debit),
        'total_credit': money_json(total_credit),
        'closing_balance': money_json(running),
    }


# ---------------------------------------------------------------------------
# Tax return
# ---------------------------------------------------------------------------

def get_tax_return(start_date, end_date):
    """Tax collected on sales and tax paid on purchases, per tax (F-18, M-09).

    Derived from the documents rather than from the tax accounts, so it works
    whether or not a tax has been given a liability and an asset account — a tax
    with no account still has to be reported. Only posted documents count, and a
    voided one is out of `LEDGER_STATUSES`, so a reversed sale leaves no tax
    behind.
    """
    taxes = Tax.query.order_by(Tax.name).all()
    collected = defaultdict(lambda: ZERO)
    paid = defaultdict(lambda: ZERO)

    for invoice in Invoice.query.filter(
        Invoice.status.in_(LEDGER_STATUSES),
        Invoice.issue_date >= start_date,
        Invoice.issue_date <= end_date,
    ).all():
        for item in invoice.tax_breakdown:
            collected[item['id']] += to_decimal(item['amount'])

    for bill in Bill.query.filter(
        Bill.status.in_(LEDGER_STATUSES),
        Bill.issue_date >= start_date,
        Bill.issue_date <= end_date,
    ).all():
        for item in bill.tax_breakdown:
            paid[item['id']] += to_decimal(item['amount'])

    rows = []
    total_collected = ZERO
    total_paid = ZERO
    total_due = ZERO
    for tax in taxes:
        tax_collected = collected[tax.id]
        tax_paid = paid[tax.id]
        if tax_collected == 0 and tax_paid == 0:
            continue

        due = tax_collected - tax_paid
        rows.append({
            'tax_id': tax.id,
            'name': tax.name,
            'rate': str(tax.rate),
            'effective_date': tax.effective_date.isoformat() if tax.effective_date else None,
            'collected': money_json(tax_collected),
            'paid': money_json(tax_paid),
            'net_due': money_json(due),
            'liability_account_id': tax.liability_account_id,
            'asset_account_id': tax.asset_account_id,
        })
        total_collected += tax_collected
        total_paid += tax_paid
        total_due += due

    return {
        'currency': get_base_currency(),
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'rows': rows,
        'total_collected': money_json(total_collected),
        'total_paid': money_json(total_paid),
        'total_due': money_json(total_due),
    }


# ---------------------------------------------------------------------------
# Customer and vendor statements
# ---------------------------------------------------------------------------

def _statement(counterparty, documents, payments, start_date, end_date,
               document_label, payment_label, amount_of_document, amount_of_payment,
               reference_of, document_is_debit=True):
    """A running-balance statement of one party's documents and payments.

    `document_is_debit` decides which side of the statement the documents sit on:
    an invoice debits the customer, a bill credits the vendor. A payment always
    moves the balance the other way, and the running balance is simply the
    debits and credits in date order.
    """
    def movement(amount, is_debit):
        amount = abs(amount)
        return (amount, ZERO) if is_debit else (ZERO, amount)

    opening = ZERO
    movements = []

    for document in documents:
        amount = amount_of_document(document)
        signed = abs(amount) if document_is_debit else -abs(amount)
        if document.issue_date < start_date:
            opening += signed
        elif document.issue_date <= end_date:
            debit, credit = movement(amount, document_is_debit)
            movements.append((document.issue_date, document_label(document),
                              debit, credit, reference_of(document)))
    for payment in payments:
        amount = amount_of_payment(payment)
        signed = -abs(amount) if document_is_debit else abs(amount)
        if payment.date < start_date:
            opening += signed
        elif payment.date <= end_date:
            debit, credit = movement(amount, not document_is_debit)
            movements.append((payment.date, payment_label(payment),
                              debit, credit, reference_of(payment)))

    movements.sort(key=lambda row: (row[0], row[1]))

    running = opening
    total_debit = ZERO
    total_credit = ZERO
    lines = []
    for movement_date, description, debit, credit, reference in movements:
        running += debit - credit
        total_debit += debit
        total_credit += credit
        lines.append({
            'date': movement_date.isoformat(),
            'description': description,
            'reference': reference,
            'debit': money_json(debit),
            'credit': money_json(credit),
            'balance': money_json(running),
        })

    return {
        'currency': get_base_currency(),
        'counterparty': {
            'id': counterparty.id,
            'name': counterparty.name,
            'email': getattr(counterparty, 'email', None),
        },
        'start_date': start_date.isoformat(),
        'end_date': end_date.isoformat(),
        'opening_balance': money_json(opening),
        'lines': lines,
        'total_debit': money_json(total_debit),
        'total_credit': money_json(total_credit),
        'closing_balance': money_json(running),
    }


def get_customer_statement(customer_id, start_date, end_date):
    """What a customer was charged and what they paid, with a running balance (F-18, M-08)."""
    customer = db.session.get(Customer, customer_id)
    if customer is None:
        raise ValueError(f"Customer with id {customer_id} not found")

    documents = Invoice.query.filter(
        Invoice.customer_id == customer.id,
        Invoice.status.in_(LEDGER_STATUSES),
        Invoice.issue_date <= end_date,
    ).all()
    payments = Payment.query.filter(
        Payment.customer_id == customer.id,
        Payment.date <= end_date,
    ).all()

    statement = _statement(
        customer, documents, payments, start_date, end_date,
        document_label=lambda invoice: f"Invoice {invoice.invoice_number}",
        payment_label=lambda payment: f"Payment {payment.id}" + (
            f" ({payment.method})" if payment.method else ''
        ),
        amount_of_document=lambda invoice: to_decimal(invoice.total or 0),
        amount_of_payment=lambda payment: to_decimal(payment.amount or 0),
        reference_of=lambda row: getattr(row, 'invoice_number', None) or str(row.id),
    )
    return statement


def get_vendor_statement(vendor_id, start_date, end_date):
    """What a vendor billed and what they were paid, with a running balance (F-18, M-08)."""
    vendor = db.session.get(Vendor, vendor_id)
    if vendor is None:
        raise ValueError(f"Vendor with id {vendor_id} not found")

    documents = Bill.query.filter(
        Bill.vendor_id == vendor.id,
        Bill.status.in_(LEDGER_STATUSES),
        Bill.issue_date <= end_date,
    ).all()
    payments = VendorPayment.query.filter(
        VendorPayment.vendor_id == vendor.id,
        VendorPayment.date <= end_date,
    ).all()

    # A bill is a credit (the vendor is owed), a payment is a debit.
    statement = _statement(
        vendor, documents, payments, start_date, end_date,
        document_label=lambda bill: f"Bill {bill.bill_number}",
        payment_label=lambda payment: f"Payment {payment.id}" + (
            f" ({payment.method})" if payment.method else ''
        ),
        amount_of_document=lambda bill: to_decimal(bill.total or 0),
        amount_of_payment=lambda payment: to_decimal(payment.amount or 0),
        reference_of=lambda row: getattr(row, 'bill_number', None) or str(row.id),
        document_is_debit=False,
    )
    return statement


# ---------------------------------------------------------------------------
# Period summary for the dashboard
# ---------------------------------------------------------------------------

def get_period_summary(as_of_date=None):
    """The figures the dashboard shows, taken from the statements (F-14).

    Every number here is the one the corresponding report would produce for the
    same date: revenue and expenses from the ledger rather than from invoice
    totals (which counted drafts and sales tax), outstanding A/R and A/P from the
    aging reports, and cash from the same accounts the cash flow statement uses.
    """
    as_of_date = as_of_date or date.today()
    month_start_date = month_start(as_of_date)
    month_end_date = month_end(as_of_date)

    statement = get_income_statement(month_start_date, month_end_date)
    cash_accounts = [account for account in Account.query.all() if account.is_cash()]
    cash_balance = sum(
        (get_account_balance(account.id) for account in cash_accounts), ZERO
    )

    return {
        'currency': get_base_currency(),
        'revenue': statement['total_revenue'],
        'expenses': statement['total_expenses'],
        'net_income': statement['net_income'],
        'outstanding_ar': get_ar_aging(as_of_date)['summary']['total'],
        'outstanding_ap': get_ap_aging(as_of_date)['summary']['total'],
        'cash_balance': money_json(cash_balance),
    }


def get_monthly_activity(as_of_date=None, months=6):
    """Revenue and expenses per calendar month, oldest first (F-14).

    The bounds come from `utils.calendar`, so the window is a real run of months:
    the old fixed thirty-day step repeated December and skipped February.
    """
    as_of_date = as_of_date or date.today()
    rows = []
    for start, end in trailing_months(as_of_date, months):
        statement = get_income_statement(start, end)
        rows.append({
            'month': start.strftime('%b %Y'),
            'start_date': start.isoformat(),
            'end_date': end.isoformat(),
            'revenue': statement['total_revenue'],
            'expenses': statement['total_expenses'],
            'net_income': statement['net_income'],
        })
    return rows


# ---------------------------------------------------------------------------
# Integrity check
# ---------------------------------------------------------------------------

def get_integrity_check():
    """
    12.3.1 Create balance verification dashboard (integrity checks)
    Performs multiple accounting integrity checks.
    """
    # 1. Trial Balance Check: sum(debit - credit) for all JournalEntryLine
    trial_balance_sum = db.session.query(
        func.coalesce(func.sum(JournalEntryLine.debit - JournalEntryLine.credit), 0)
    ).scalar()
    trial_balance_total = Decimal(str(trial_balance_sum))
    trial_balance_balanced = trial_balance_total == ZERO

    # 2. Balance Sheet Integrity: Assets = Liabilities + Equity
    sheet = _balance_sheet(date.today())
    balance_sheet_balanced = (
        sheet['total_assets'] == sheet['total_liabilities'] + sheet['total_equity']
    )

    # 3. AR Subsidiary Ledger Check
    total_customer_balance = Decimal(str(
        db.session.query(func.sum(Customer.balance)).scalar() or ZERO
    ))
    ar_account = Account.query.filter_by(subtype='Accounts Receivable').first()
    if not ar_account:
        ar_account = Account.query.filter_by(code='1200').first()

    ar_gl_balance = ZERO
    if ar_account:
        ar_gl_balance = get_account_balance(ar_account.id)

    ar_subsidiary_ledger_match = total_customer_balance == ar_gl_balance

    # 4. AP Subsidiary Ledger Check
    total_vendor_balance = Decimal(str(
        db.session.query(func.sum(Vendor.balance)).scalar() or ZERO
    ))
    ap_account = Account.query.filter_by(subtype='Accounts Payable').first()
    if not ap_account:
        ap_account = Account.query.filter_by(code='2000').first()

    ap_gl_balance = ZERO
    if ap_account:
        ap_gl_balance = get_account_balance(ap_account.id)

    # AP GL balance is usually credit, so it's negative (debit-credit).
    # Vendor balance is positive (credit).
    ap_subsidiary_ledger_match = total_vendor_balance == -ap_gl_balance

    # 5. Unbalanced Journal Entries
    unbalanced_jes = [
        {
            "id": je.id,
            "date": je.date.isoformat(),
            "reference": je.reference,
            "memo": je.memo
        }
        for je in JournalEntry.query.all()
        if not je.is_balanced()
    ]

    # 6. Entries whose source record is gone. Every delete path removes the entry
    # its record posted, so this reports a path that did not (F-06).
    orphans = orphaned_journal_entries()

    return {
        "trial_balance": {
            "status": "pass" if trial_balance_balanced else "fail",
            "sum": money_json(trial_balance_total)
        },
        "balance_sheet": {
            "status": "pass" if balance_sheet_balanced else "fail",
            "assets": money_json(sheet['total_assets']),
            "liabilities": money_json(sheet['total_liabilities']),
            "equity": money_json(sheet['total_equity']),
            "difference": money_json(
                abs(sheet['total_assets'] - (sheet['total_liabilities'] + sheet['total_equity']))
            )
        },
        "ar_subsidiary": {
            "status": "pass" if ar_subsidiary_ledger_match else "fail",
            "customer_total": money_json(total_customer_balance),
            "gl_balance": money_json(ar_gl_balance)
        },
        "ap_subsidiary": {
            "status": "pass" if ap_subsidiary_ledger_match else "fail",
            "vendor_total": money_json(total_vendor_balance),
            "gl_balance": money_json(ap_gl_balance)
        },
        "journal_entries": {
            "status": "pass" if not unbalanced_jes else "fail",
            "unbalanced_count": len(unbalanced_jes),
            "unbalanced_details": unbalanced_jes
        },
        "orphaned_entries": {
            "status": "pass" if not orphans else "fail",
            "count": len(orphans),
            "details": orphans
        }
    }
