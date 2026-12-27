"""The reporting gaps F-18 closed.

A trial balance, the activity behind an account's balance, a tax return, the two
statements, the year-end close, inactive and hierarchical accounts, and the two
cash-flow properties that matter: it reconciles, and its ending cash is the same
number the dashboard shows.
"""

from datetime import date, timedelta
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.accounting_period import AccountingPeriod
from backend.models.bill import Bill, BillLine
from backend.models.customer import Customer
from backend.models.invoice import Invoice, InvoiceLine
from backend.models.tax import Tax
from backend.models.vendor import Vendor
from backend.services import report_service
from backend.services.bill_service import post_bill
from backend.services.invoice_service import post_invoice
from tests.auth_helpers import admin_headers


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


THIS_YEAR = date.today().year
LAST_YEAR = THIS_YEAR - 1


@pytest.fixture
def app():
    app = create_app(TestConfig)
    with app.app_context():
        db.create_all()
        db.session.add_all([
            Account(name="Bank", code="1000", type="Asset", subtype="Bank"),
            Account(name="Accounts Receivable", code="1200", type="Asset",
                    subtype="Accounts Receivable"),
            Account(name="Accounts Payable", code="2000", type="Liability",
                    subtype="Accounts Payable"),
            Account(name="Sales Tax Payable", code="2200", type="Liability",
                    subtype="Current Liability"),
            Account(name="Retained Earnings", code="3100", type="Equity"),
            Account(name="Sales", code="4000", type="Revenue", subtype="Revenue"),
            Account(name="Rent", code="5300", type="Expense", subtype="Operating Expense"),
        ])
        db.session.add_all([
            Customer(name="Acme", email="acme@example.com"),
            Vendor(name="Supplier", email="supplier@example.com"),
        ])
        db.session.commit()
        yield app
        db.session.rollback()
        db.drop_all()
        db.session.remove()


@pytest.fixture
def client(app):
    return app.test_client()


@pytest.fixture
def auth_headers(client):
    return admin_headers(client)


def _account(code):
    return Account.query.filter_by(code=code).first()


def _invoice(amount='100.00', day=None, number='INV-0001', tax=None):
    invoice = Invoice(
        customer_id=Customer.query.first().id,
        invoice_number=number,
        issue_date=day or date.today(),
        due_date=day or date.today(),
    )
    line = InvoiceLine(
        account_id=_account('4000').id,
        description="Sale",
        quantity=Decimal('1.00'),
        unit_price=Decimal(amount),
    )
    if tax is not None:
        line.taxes = [tax]
    invoice.lines.append(line)
    db.session.add(invoice)
    db.session.commit()
    post_invoice(invoice.id)
    db.session.commit()
    return invoice


def _bill(amount='40.00', day=None, number='BILL-0001', tax=None):
    bill = Bill(
        vendor_id=Vendor.query.first().id,
        bill_number=number,
        issue_date=day or date.today(),
        due_date=day or date.today(),
    )
    line = BillLine(
        account_id=_account('5300').id,
        description="Rent",
        quantity=Decimal('1.00'),
        unit_cost=Decimal(amount),
    )
    if tax is not None:
        line.taxes = [tax]
    bill.lines.append(line)
    db.session.add(bill)
    db.session.commit()
    post_bill(bill.id)
    db.session.commit()
    return bill


def _pay_invoice(invoice, amount='40.00'):
    from backend.services.payment_service import apply_payment

    apply_payment(
        amount=Decimal(amount), date_paid=date.today(),
        customer_id=invoice.customer_id, invoice_id=invoice.id,
    )
    db.session.commit()


# --- trial balance and general ledger ---

def test_the_trial_balance_adds_up_on_both_sides(app):
    with app.app_context():
        _invoice('100.00')
        _bill('40.00')

        report = report_service.get_trial_balance(
            date.today().replace(day=1), date.today()
        )

    assert report['balanced'] is True
    assert report['total_debit'] == report['total_credit']
    assert report['difference'] == '0.00'

    codes = {row['account_code'] for row in report['rows']}
    assert {'1200', '4000', '2000', '5300'} <= codes

    receivable = next(row for row in report['rows'] if row['account_code'] == '1200')
    assert receivable['debit'] == '100.00'
    assert receivable['balance'] == '100.00'


def test_the_general_ledger_shows_the_activity_behind_a_balance(app):
    with app.app_context():
        invoice = _invoice('100.00')
        _pay_invoice(invoice, '40.00')

        report = report_service.get_general_ledger(
            _account('1200').id, date.today().replace(day=1), date.today()
        )

    assert report['opening_balance'] == '0.00'
    assert report['total_debit'] == '100.00'
    assert report['total_credit'] == '40.00'
    assert report['closing_balance'] == '60.00'

    balances = [line['balance'] for line in report['lines']]
    assert balances == ['100.00', '60.00']
    assert all(line['entry_id'] for line in report['lines'])


def test_a_range_opening_from_the_first_day_does_not_count_the_ledger_twice(app):
    """A report with no start date opens from the beginning, so it has no opening balance.

    `GET /api/reports/trial-balance` and `/general-ledger` default to the whole
    calendar. That range has nothing before it, so the closing balance is the
    postings themselves. Asking `_balances` for "the day before `date.min`"
    answered "everything up to now", and the report then added the period's
    movements to a balance that already contained them — reporting twice what was
    posted.
    """
    with app.app_context():
        _invoice('100.00')

        trial = report_service.get_trial_balance()
        ledger = report_service.get_general_ledger(_account('1200').id)

    receivable = next(row for row in trial['rows'] if row['account_code'] == '1200')
    assert receivable['opening_balance'] == '0.00'
    assert receivable['balance'] == '100.00'
    assert trial['total_debit'] == '100.00'

    assert ledger['opening_balance'] == '0.00'
    assert ledger['total_debit'] == '100.00'
    assert ledger['closing_balance'] == '100.00'


def test_the_general_ledger_refuses_an_unknown_account(client, auth_headers):
    response = client.get('/api/reports/general-ledger?account_id=999999', headers=auth_headers)
    assert response.status_code == 400


# --- tax return ---

def test_the_tax_return_nets_collected_against_paid(app):
    with app.app_context():
        tax = Tax(
            name="VAT",
            rate=Decimal('0.200000'),
            liability_account_id=_account('2200').id,
            asset_account_id=_account('2200').id,
            effective_date=date(THIS_YEAR, 1, 1),
        )
        db.session.add(tax)
        db.session.commit()

        _invoice('100.00', tax=tax)
        _bill('50.00', tax=tax)

        report = report_service.get_tax_return(
            date.today().replace(day=1), date.today()
        )

    assert len(report['rows']) == 1
    row = report['rows'][0]
    assert row['collected'] == '20.00'
    assert row['paid'] == '10.00'
    assert row['net_due'] == '10.00'
    assert row['effective_date'] == f'{THIS_YEAR}-01-01'
    assert report['total_due'] == '10.00'


# --- statements ---

def test_a_customer_statement_runs_from_charges_to_payments(app):
    with app.app_context():
        invoice = _invoice('100.00')
        _pay_invoice(invoice, '40.00')

        report = report_service.get_customer_statement(
            invoice.customer_id, date.today().replace(day=1), date.today()
        )

    assert report['counterparty']['name'] == 'Acme'
    assert report['opening_balance'] == '0.00'
    assert report['total_debit'] == '100.00'
    assert report['total_credit'] == '40.00'
    assert report['closing_balance'] == '60.00'
    assert [line['balance'] for line in report['lines']] == ['100.00', '60.00']


def test_a_vendor_statement_runs_from_bills_to_payments(app):
    with app.app_context():
        from backend.services.payment_service import apply_vendor_payment

        bill = _bill('100.00')
        apply_vendor_payment(
            amount=Decimal('40.00'), date_paid=date.today(),
            vendor_id=bill.vendor_id, bill_id=bill.id,
        )
        db.session.commit()

        report = report_service.get_vendor_statement(
            bill.vendor_id, date.today().replace(day=1), date.today()
        )

    # A bill is a credit against the vendor, a payment a debit.
    assert report['total_debit'] == '40.00'
    assert report['total_credit'] == '100.00'
    assert report['closing_balance'] == '-60.00'


def test_the_statements_are_reachable_over_the_api(client, auth_headers, app):
    with app.app_context():
        invoice = _invoice('100.00')
        customer_id = invoice.customer_id
        vendor_id = Vendor.query.first().id

    for url in (
        f'/api/reports/customer-statement?customer_id={customer_id}',
        f'/api/reports/vendor-statement?vendor_id={vendor_id}',
        '/api/reports/trial-balance',
        f'/api/reports/tax-return?start_date={date.today()}&end_date={date.today()}',
    ):
        assert client.get(url, headers=auth_headers).status_code == 200, url


# --- year-end close ---

def test_closing_a_year_moves_the_result_to_retained_earnings(app):
    with app.app_context():
        _invoice('100.00')
        _bill('40.00')

        entry = report_service_and_close(LAST_YEAR)

        assert entry is not None
        # The profit and loss accounts are back to nil for that year.
        statement = report_service.get_income_statement(
            date(LAST_YEAR, 1, 1), date(LAST_YEAR, 12, 31)
        )
        # The closing entry itself is inside the range, so the period now nets to
        # zero rather than to the year's profit.
        assert statement['total_revenue'] == '0.00'
        assert statement['total_expenses'] == '0.00'
        assert statement['net_income'] == '0.00'

        # And retained earnings carries it.
        assert _account('3100').journal_lines
        retained = sum(
            line.credit - line.debit for line in _account('3100').journal_lines
        )
        assert retained == Decimal('60.00')


def report_service_and_close(year):
    """Post a prior-year result and close that year, returning the closing entry."""
    from backend.services.year_end_service import close_fiscal_year

    # Dated in the year being closed, so the close has something to roll up.
    _invoice('100.00', day=date(year, 6, 1), number=f'INV-{year}')
    _bill('40.00', day=date(year, 6, 2), number=f'BILL-{year}')
    db.session.commit()

    entry = close_fiscal_year(year)
    db.session.commit()
    return entry


def test_a_year_cannot_be_closed_twice(app):
    with app.app_context():
        from backend.services.year_end_service import close_fiscal_year

        report_service_and_close(LAST_YEAR)

        with pytest.raises(ValueError, match="already been closed"):
            close_fiscal_year(LAST_YEAR)


def test_closing_a_year_with_no_activity_is_refused(app):
    with app.app_context():
        from backend.services.year_end_service import close_fiscal_year

        with pytest.raises(ValueError, match="no revenue or expense activity"):
            close_fiscal_year(LAST_YEAR)


def test_a_year_cannot_be_closed_into_a_closed_period(app):
    with app.app_context():
        from backend.services.year_end_service import close_fiscal_year

        _invoice('100.00', day=date(LAST_YEAR, 6, 1), number='INV-CLOSED')
        db.session.add(AccountingPeriod(
            name=f"FY {LAST_YEAR}",
            start_date=date(LAST_YEAR, 1, 1),
            end_date=date(LAST_YEAR, 12, 31),
            is_closed=True,
        ))
        db.session.commit()

        with pytest.raises(ValueError, match="closed accounting period"):
            close_fiscal_year(LAST_YEAR)


def test_the_year_end_close_is_reachable_over_the_api(client, auth_headers, app):
    with app.app_context():
        _invoice('100.00', day=date(LAST_YEAR, 6, 1), number='INV-API')

    response = client.post(
        '/api/reports/year-end-close', json={"year": LAST_YEAR}, headers=auth_headers
    )

    assert response.status_code == 201
    payload = response.get_json()
    assert payload['reference'] == f'YEC-{LAST_YEAR}'
    assert len(payload['lines']) >= 2

    # A second attempt is refused rather than double-counted.
    again = client.post(
        '/api/reports/year-end-close', json={"year": LAST_YEAR}, headers=auth_headers
    )
    assert again.status_code == 400


def test_the_balance_sheet_separates_this_years_earnings_from_earlier_ones(app):
    with app.app_context():
        _invoice('100.00', day=date(LAST_YEAR, 6, 1), number='INV-LAST')
        _invoice('30.00', day=date(THIS_YEAR, 6, 1), number='INV-THIS')

        report = report_service.get_balance_sheet(date.today())

        equity = {row['account_code']: row['balance'] for row in report['equity']}

    assert equity['PY'] == '100.00'
    assert equity['CY'] == '30.00'
    assert report['balanced'] is True


# --- inactive accounts and hierarchy ---

def test_an_inactive_account_with_a_balance_is_shown_but_labelled(app):
    with app.app_context():
        _invoice('100.00')
        _account('4000').is_active = False
        db.session.commit()

        report = report_service.get_income_statement(
            date.today().replace(day=1), date.today()
        )

    revenue = {row['account_code']: row for row in report['revenue']}
    # Dropping it would understate revenue, so it is reported and flagged instead.
    assert revenue['4000']['is_active'] is False
    assert revenue['4000']['balance'] == '100.00'


def test_a_parent_account_subtotals_its_children(app):
    with app.app_context():
        parent = Account(name="Current Assets", code="1100", type="Asset",
                         subtype="Current Asset")
        db.session.add(parent)
        db.session.flush()
        child = Account(name="Petty Cash", code="1010", type="Asset",
                        subtype="Petty Cash", parent_id=parent.id)
        db.session.add(child)
        db.session.commit()

        from backend.models.account import Account as AccountModel
        from backend.models.journal import JournalEntry, JournalEntryLine

        entry = JournalEntry(date=date.today(), memo="Float the petty cash")
        entry.lines = [
            JournalEntryLine(account_id=child.id, debit=Decimal('50.00')),
            JournalEntryLine(
                account_id=AccountModel.query.filter_by(code='3100').first().id,
                credit=Decimal('50.00'),
            ),
        ]
        db.session.add(entry)
        db.session.commit()

        report = report_service.get_balance_sheet(date.today())

    rows = {row['account_code']: row for row in report['assets']}
    assert rows['1100']['balance'] == '50.00'
    assert rows['1100']['level'] == 0
    assert rows['1010']['level'] == 1
    # The total counts the subtotal once, not the subtotal plus the child.
    assert report['total_assets'] == '50.00'
    assert report['balanced'] is True


# --- cash flow ---

def test_the_cash_flow_statement_reconciles(app):
    with app.app_context():
        invoice = _invoice('100.00')
        _bill('40.00')
        _pay_invoice(invoice, '25.00')

        report = report_service.get_cash_flow(
            date.today().replace(day=1), date.today()
        )

    assert report['reconciles'] is True
    assert report['difference'] == '0.00'
    assert report['ending_cash'] == '25.00'
    assert (
        float(report['net_operating_cash'])
        + float(report['net_investing_cash'])
        + float(report['net_financing_cash'])
    ) == float(report['net_change_in_cash'])


def test_the_cash_flow_ending_cash_matches_the_dashboard(app):
    with app.app_context():
        invoice = _invoice('100.00')
        _pay_invoice(invoice, '25.00')

        cash_flow = report_service.get_cash_flow(date(2000, 1, 1), date.today())
        dashboard = report_service.get_period_summary(date.today())

    assert cash_flow['ending_cash'] == dashboard['cash_balance']


def test_a_depreciation_charge_does_not_move_cash(app):
    """The balance-change method gets this right without a special case."""
    with app.app_context():
        from backend.models.account import Account as AccountModel
        from backend.models.journal import JournalEntry, JournalEntryLine

        equipment = AccountModel(name="Equipment", code="1500", type="Asset",
                                 subtype="Machinery and Equipment")
        accumulated = AccountModel(name="Accumulated Amortization", code="1510",
                                   type="Asset", subtype="Accumulated Amortization")
        depreciation = AccountModel(name="Depreciation", code="5800", type="Expense",
                                    subtype="Operating Expense")
        db.session.add_all([equipment, accumulated, depreciation])
        db.session.flush()

        entry = JournalEntry(date=date.today(), memo="Depreciation")
        entry.lines = [
            JournalEntryLine(account_id=depreciation.id, debit=Decimal('20.00')),
            JournalEntryLine(account_id=accumulated.id, credit=Decimal('20.00')),
        ]
        db.session.add(entry)
        db.session.commit()

        report = report_service.get_cash_flow(
            date.today().replace(day=1), date.today()
        )

    assert report['reconciles'] is True
    assert report['net_change_in_cash'] == '0.00'
    assert report['ending_cash'] == '0.00'
    # The expense is in operating and the contra-asset movement in investing, so
    # the pair cancels out instead of counting twice.
    assert report['net_operating_cash'] == '-20.00'
    assert report['net_investing_cash'] == '20.00'


def test_the_cash_flow_window_is_a_real_period(app):
    """A movement before the window is opening cash, not a flow inside it."""
    with app.app_context():
        from backend.models.account import Account as AccountModel
        from backend.models.journal import JournalEntry, JournalEntryLine

        opening = JournalEntry(date=date(2000, 1, 1), memo="Opening float")
        opening.lines = [
            JournalEntryLine(account_id=_account('1000').id, debit=Decimal('500.00')),
            JournalEntryLine(
                account_id=AccountModel.query.filter_by(code='3100').first().id,
                credit=Decimal('500.00'),
            ),
        ]
        db.session.add(opening)
        db.session.commit()

        report = report_service.get_cash_flow(date.today() - timedelta(days=1), date.today())

    assert report['starting_cash'] == '500.00'
    assert report['ending_cash'] == '500.00'
    assert report['net_change_in_cash'] == '0.00'
    assert report['reconciles'] is True
