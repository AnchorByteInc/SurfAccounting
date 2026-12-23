from datetime import date
from decimal import Decimal

import pytest

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models.account import Account
from backend.models.journal import JournalEntry, JournalEntryLine
from backend.services.report_service import get_cash_flow


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True

@pytest.fixture
def app():
    app = create_app(TestConfig)
    
    with app.app_context():
        db.create_all()
        # Seed necessary accounts
        bank = Account(name='Bank', code='1000', type='Asset', subtype='Bank')
        savings = Account(name='Savings', code='1058', type='Asset', subtype='Savings')
        ar = Account(name='Accounts Receivable (A/R)', code='1200', type='Asset', subtype='Accounts Receivable (A/R)')
        ap = Account(name='Accounts Payable (A/P)', code='2000', type='Liability', subtype='Accounts Payable (A/P)')
        revenue = Account(name='Sales', code='4000', type='Revenue', subtype='Revenue')
        
        db.session.add_all([bank, savings, ar, ap, revenue])
        db.session.commit()
        
        yield app
        db.session.remove()
        db.drop_all()


def post(day, memo, *lines):
    """Record one balanced journal entry, the way the ledger always does.

    A posting is written as a complete set of lines: adding them one at a time
    would leave the entry momentarily unbalanced, which the ledger now refuses
    (F-03).
    """
    entry = JournalEntry(date=day, memo=memo)
    entry.lines = [
        JournalEntryLine(account_id=account.id, debit=debit, credit=credit)
        for account, debit, credit in lines
    ]
    db.session.add(entry)
    return entry


def test_cash_flow_ar_change(app):
    with app.app_context():
        bank = Account.query.filter_by(code='1000').first()
        ar = Account.query.filter_by(code='1200').first()
        revenue = Account.query.filter_by(code='4000').first()
        
        # Transaction 1: Invoice (Debit AR, Credit Revenue) - Jan 15 2025
        post(date(2025, 1, 15), 'Invoice 1',
             (ar, Decimal('100.00'), Decimal('0')),
             (revenue, Decimal('0'), Decimal('100.00')))

        # Transaction 2: Payment (Debit Bank, Credit AR) - Feb 15 2025
        post(date(2025, 2, 15), 'Payment 1',
             (bank, Decimal('40.00'), Decimal('0')),
             (ar, Decimal('0'), Decimal('40.00')))

        db.session.commit()
        
        # Cash Flow for 2025
        report = get_cash_flow(date(2025, 1, 1), date(2025, 12, 31))
        
        # AR balance as of Jan 1 is 0
        # AR balance as of Dec 31 is 100 - 40 = 60
        # Change in AR is 60. Impact on cash flow is -60.
        assert report['change_in_ar'] == '-60.00'
        assert report['net_income'] == '100.00'
        assert report['ending_cash'] == '40.00'
        assert report['net_operating_cash'] == '40.00' # 100 - 60 = 40

def test_cash_flow_ap_change(app):
    with app.app_context():
        bank = Account.query.filter_by(code='1000').first()
        ap = Account.query.filter_by(code='2000').first()
        expense = Account(name='Supplies', code='5000', type='Expense', subtype='Operating Expense')
        db.session.add(expense)
        db.session.commit()
        
        # Transaction 1: Bill (Debit Expense, Credit AP) - Jan 15 2025
        post(date(2025, 1, 15), 'Bill 1',
             (expense, Decimal('50.00'), Decimal('0')),
             (ap, Decimal('0'), Decimal('50.00')))

        # Transaction 2: Payment (Debit AP, Credit Bank) - Feb 15 2025
        post(date(2025, 2, 15), 'Vendor Payment 1',
             (ap, Decimal('20.00'), Decimal('0')),
             (bank, Decimal('0'), Decimal('20.00')))

        db.session.commit()
        
        # Cash Flow for 2025
        report = get_cash_flow(date(2025, 1, 1), date(2025, 12, 31))
        
        # AP balance as of Jan 1 is 0
        # AP balance as of Dec 31 is 50 - 20 = 30
        # Change in AP is 30. Impact on cash flow is +30.
        assert report['change_in_ap'] == '30.00'
        assert report['net_income'] == '-50.00'
        assert report['ending_cash'] == '-20.00'
        assert report['net_operating_cash'] == '-20.00' # -50 + 30 = -20

def test_cash_flow_with_non_bank_subtype(app):
    with app.app_context():
        savings = Account.query.filter_by(code='1058').first()
        revenue = Account.query.filter_by(code='4000').first()
        
        # Transaction: Direct Cash Sale to Savings account
        post(date(2025, 3, 1), 'Cash Sale',
             (savings, Decimal('50.00'), Decimal('0')),
             (revenue, Decimal('0'), Decimal('50.00')))

        db.session.commit()
        
        report = get_cash_flow(date(2025, 1, 1), date(2025, 12, 31))
        
        # Savings account (subtype 'Savings') should be counted as cash
        assert report['ending_cash'] == '50.00'
        assert report['net_change_in_cash'] == '50.00'

def test_cash_flow_financing(app):
    with app.app_context():
        bank = Account.query.filter_by(code='1000').first()
        loan = Account(name='Bank Loan', code='2010', type='Liability', subtype='Bank Loans')
        equity = Account(name='Owner Contribution', code='3000', type='Equity', subtype='Partner Contributions')
        db.session.add_all([loan, equity])
        db.session.commit()
        
        # Transaction 1: Owner Contribution (Debit Bank, Credit Equity)
        post(date(2025, 1, 1), 'Owner invest',
             (bank, Decimal('1000.00'), Decimal('0')),
             (equity, Decimal('0'), Decimal('1000.00')))

        # Transaction 2: Take Loan (Debit Bank, Credit Loan)
        post(date(2025, 2, 1), 'Get loan',
             (bank, Decimal('500.00'), Decimal('0')),
             (loan, Decimal('0'), Decimal('500.00')))

        db.session.commit()
        
        report = get_cash_flow(date(2025, 1, 1), date(2025, 12, 31))
        
        assert report['net_financing_cash'] == '1500.00'
        assert report['net_change_in_cash'] == '1500.00'
