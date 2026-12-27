"""The statements as tools (item 1 of the MCP coverage gap).

Every assertion here is on a figure the ledger produced rather than on the shape
of a string, because that is the point of these tools: an assistant answering
"what did we make last month" quotes the report the application prints, not a
number it derived from raw invoices.
"""

from datetime import date

from backend.extensions import db
from backend.models import Account, Customer, Vendor
from mcp_server.schemas import (
    BillCreateSchema,
    BillLineSchema,
    InvoiceCreateSchema,
    InvoiceLineSchema,
)
from mcp_server.tools.bills import approve_bill, create_bill
from mcp_server.tools.invoices import approve_invoice, create_invoice
from mcp_server.tools.reports import (
    get_ap_aging,
    get_ar_aging,
    get_balance_sheet,
    get_cash_flow,
    get_customer_statement,
    get_dashboard,
    get_general_ledger,
    get_income_statement,
    get_integrity_check,
    get_profit_loss,
    get_tax_return,
    get_trial_balance,
    get_vendor_statement,
)

TODAY = date.today().isoformat()


def _books():
    """A ledger with the accounts a sale and a purchase need, and a party each."""
    customer = Customer(name="Report Customer")
    vendor = Vendor(name="Report Vendor")
    sales = Account(name="Sales", code="4000", type="Revenue")
    expense = Account(name="Rent", code="6000", type="Expense")
    receivable = Account(name="A/R", code="1200", type="Asset", subtype="Accounts Receivable")
    payable = Account(name="A/P", code="2000", type="Liability", subtype="Accounts Payable")
    bank = Account(name="Bank", code="1000", type="Asset")
    db.session.add_all([customer, vendor, sales, expense, receivable, payable, bank])
    db.session.commit()

    return {
        'customer_id': customer.id,
        'vendor_id': vendor.id,
        'sales_id': sales.id,
        'expense_id': expense.id,
        'receivable_id': receivable.id,
        'payable_id': payable.id,
        'bank_id': bank.id,
    }


def _posted_invoice(ids, amount=100.0, number="INV-R1"):
    create_invoice(InvoiceCreateSchema(
        customer_id=ids['customer_id'],
        issue_date=date.today(),
        due_date=date.today(),
        invoice_number=number,
        lines=[InvoiceLineSchema(
            description="Work", quantity=1, unit_price=amount, account_id=ids['sales_id'],
        )],
    ))
    approve_invoice(1)


def _posted_bill(ids, amount=40.0, number="BILL-R1"):
    create_bill(BillCreateSchema(
        vendor_id=ids['vendor_id'],
        bill_number=number,
        issue_date=date.today(),
        due_date=date.today(),
        lines=[BillLineSchema(
            description="Rent", quantity=1, unit_price=amount, account_id=ids['expense_id'],
        )],
    ))
    approve_bill(1)


class TestStatements:
    def test_trial_balance_balances_and_carries_the_posting(self):
        ids = _books()
        _posted_invoice(ids)

        report = get_trial_balance()

        assert report['balanced'] is True
        assert report['total_debit'] == report['total_credit'] == '100.00'
        rows = {row['account_code']: row for row in report['rows']}
        # A receivable is debited and revenue is credited; the report is
        # debit-minus-credit throughout, so the revenue row is negative.
        assert rows['1200']['balance'] == '100.00'
        assert rows['4000']['balance'] == '-100.00'

    def test_income_statement_reports_the_periods_revenue(self):
        ids = _books()
        _posted_invoice(ids)

        report = get_income_statement(TODAY, TODAY)

        assert report['total_revenue'] == '100.00'
        assert report['total_expenses'] == '0.00'
        assert report['net_income'] == '100.00'

    def test_profit_loss_answers_the_same_figures_as_the_income_statement(self):
        ids = _books()
        _posted_invoice(ids)
        _posted_bill(ids)

        assert get_profit_loss(TODAY, TODAY) == get_income_statement(TODAY, TODAY)

    def test_balance_sheet_balances_with_the_receivable(self):
        ids = _books()
        _posted_invoice(ids)

        sheet = get_balance_sheet()

        assert sheet['balanced'] is True
        assert sheet['total_assets'] == '100.00'
        # The period's profit is equity until a year-end close moves it.
        assert sheet['total_equity'] == '100.00'

    def test_balance_sheet_as_of_a_date_in_the_past_ignores_a_later_invoice(self):
        ids = _books()
        _posted_invoice(ids)

        sheet = get_balance_sheet('2000-01-01')

        assert sheet['as_of_date'] == '2000-01-01'
        assert sheet['total_assets'] == '0.00'

    def test_general_ledger_shows_the_posting_behind_the_balance(self):
        ids = _books()
        _posted_invoice(ids)

        ledger = get_general_ledger(ids['receivable_id'])

        assert ledger['account']['code'] == '1200'
        assert ledger['opening_balance'] == '0.00'
        assert ledger['total_debit'] == '100.00'
        assert ledger['closing_balance'] == '100.00'
        assert ledger['lines'][0]['debit'] == '100.00'

    def test_general_ledger_refuses_an_account_that_does_not_exist(self):
        assert get_general_ledger(4242) == {'error': 'Account with id 4242 not found'}

    def test_cash_flow_reconciles_to_the_movement_in_cash(self):
        ids = _books()
        _posted_invoice(ids)

        report = get_cash_flow(TODAY, TODAY)

        # The invoice took no money, so the statement's only claim is that its
        # sections agree with the cash accounts — which is the check the old
        # statement could not pass.
        assert report['reconciles'] is True
        assert report['difference'] == '0.00'


class TestAgingAndStatements:
    def test_ar_aging_carries_the_unpaid_invoice(self):
        ids = _books()
        _posted_invoice(ids)

        aging = get_ar_aging()

        assert aging['summary']['total'] == '100.00'
        assert aging['by_counterparty'][0]['customer_name'] == 'Report Customer'

    def test_ar_aging_ignores_a_draft(self):
        ids = _books()
        create_invoice(InvoiceCreateSchema(
            customer_id=ids['customer_id'],
            issue_date=date.today(),
            due_date=date.today(),
            invoice_number="INV-DRAFT",
            lines=[InvoiceLineSchema(
                description="Work", quantity=1, unit_price=100, account_id=ids['sales_id'],
            )],
        ))

        # A draft is a document nobody was asked to pay.
        assert get_ar_aging()['summary']['total'] == '0.00'

    def test_ap_aging_carries_the_unpaid_bill(self):
        ids = _books()
        _posted_bill(ids, amount=40.0)

        aging = get_ap_aging()

        assert aging['summary']['total'] == '40.00'
        assert aging['by_counterparty'][0]['vendor_name'] == 'Report Vendor'

    def test_customer_statement_lists_the_charge_and_runs_the_balance(self):
        ids = _books()
        _posted_invoice(ids)

        statement = get_customer_statement(ids['customer_id'])

        assert statement['counterparty']['name'] == 'Report Customer'
        assert statement['closing_balance'] == '100.00'
        assert statement['lines'][0]['description'] == 'Invoice INV-R1'
        assert statement['lines'][0]['balance'] == '100.00'

    def test_vendor_statement_lists_what_was_billed(self):
        ids = _books()
        _posted_bill(ids, amount=40.0)

        statement = get_vendor_statement(ids['vendor_id'])

        assert statement['counterparty']['name'] == 'Report Vendor'
        assert statement['closing_balance'] == '-40.00'

    def test_tax_return_is_empty_without_taxed_lines(self):
        ids = _books()
        _posted_invoice(ids)

        report = get_tax_return(TODAY, TODAY)

        assert report['rows'] == []
        assert report['total_collected'] == '0.00'
        assert report['total_due'] == '0.00'


class TestHealthOfTheBooks:
    def test_integrity_check_passes_on_a_consistent_ledger(self):
        ids = _books()
        _posted_invoice(ids)
        _posted_bill(ids)

        report = get_integrity_check()

        for check in ('trial_balance', 'balance_sheet', 'ar_subsidiary',
                      'ap_subsidiary', 'journal_entries', 'orphaned_entries'):
            assert report[check]['status'] == 'pass', check

    def test_dashboard_agrees_with_the_statements_it_summarises(self):
        ids = _books()
        _posted_invoice(ids)

        dashboard = get_dashboard()

        assert dashboard['metrics']['revenue'] == '100.00'
        assert dashboard['metrics']['net_income'] == '100.00'
        assert dashboard['metrics']['outstanding_ar'] == '100.00'
        assert len(dashboard['monthly_data']) == 6


class TestDateParameters:
    def test_a_date_that_is_not_a_date_is_refused_by_name(self):
        assert get_balance_sheet('19/03/2026') == {
            'error': 'as_of_date must be an ISO date (YYYY-MM-DD), e.g. 2026-03-19.'
        }

    def test_an_omitted_end_date_means_today(self):
        report = get_trial_balance(end_date=None)

        assert report['end_date'] == TODAY
