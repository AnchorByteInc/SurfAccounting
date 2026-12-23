from ..extensions import db
from ..utils.audit import AuthoredMixin
from ..utils.money import to_decimal
from .base import BaseModel


class Payment(AuthoredMixin, db.Model, BaseModel):
    __tablename__ = 'payments'
    __table_args__ = (
        db.CheckConstraint('amount > 0', name='check_payment_amount_positive'),
    )
    
    date = db.Column(db.Date, nullable=False, index=True)
    # How much of the invoice's receivable this payment clears, in the ledger's
    # functional currency — the same unit `Invoice.balance` is kept in.
    amount = db.Column(db.Numeric(precision=20, scale=4), nullable=False)
    # What actually arrived in the bank or cash account, also in the functional
    # currency. It differs from `amount` only when the invoice was in a foreign
    # currency and the bank converted the receipt at a different rate; the
    # difference is a realised exchange gain or loss (F-25).
    settlement_amount = db.Column(db.Numeric(precision=20, scale=4), nullable=True)
    customer_id = db.Column(db.Integer, db.ForeignKey('customers.id'), nullable=False, index=True)
    invoice_id = db.Column(db.Integer, db.ForeignKey('invoices.id'), nullable=True, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True, index=True)
    method = db.Column(db.String(50)) # e.g. Cash, Bank Transfer, Credit Card, Check
    
    # Relationships
    customer = db.relationship('Customer', backref='payments')
    invoice = db.relationship('Invoice', backref='payments')
    account = db.relationship('Account', backref='payments')

    @property
    def settled_amount(self):
        """What arrived in the account, defaulting to the amount the payment clears."""
        if self.settlement_amount is None:
            return to_decimal(self.amount or 0)
        return to_decimal(self.settlement_amount)

    @property
    def fx_gain_loss(self):
        """Realised exchange difference: positive is a gain, negative a loss."""
        return to_decimal(self.settled_amount - to_decimal(self.amount or 0))

    def __repr__(self):
        return f'<Payment {self.id} - {self.amount}>'

class VendorPayment(AuthoredMixin, db.Model, BaseModel):
    __tablename__ = 'vendor_payments'
    __table_args__ = (
        db.CheckConstraint('amount > 0', name='check_vendor_payment_amount_positive'),
        db.CheckConstraint('settlement_amount > 0', name='check_vendor_payment_settlement_positive'),
    )
    
    date = db.Column(db.Date, nullable=False, index=True)
    # How much of the bill's liability this payment clears, in the ledger's
    # functional currency — the same unit `Bill.balance` is kept in.
    amount = db.Column(db.Numeric(precision=20, scale=4), nullable=False)
    # What actually left the bank or credit card account, also in the functional
    # currency. It differs from `amount` only when the bill was in a foreign
    # currency and the bank or card converted it at a different rate; the
    # difference is a realised exchange gain or loss.
    settlement_amount = db.Column(db.Numeric(precision=20, scale=4), nullable=True)
    vendor_id = db.Column(db.Integer, db.ForeignKey('vendors.id'), nullable=False, index=True)
    bill_id = db.Column(db.Integer, db.ForeignKey('bills.id'), nullable=True, index=True)
    account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True, index=True)
    method = db.Column(db.String(50))
    # Bank or card transaction this payment settles, so a foreign bill can be
    # traced back to the statement line that revealed its exchange rate.
    reference = db.Column(db.String(100))
    
    # Relationships
    vendor = db.relationship('Vendor', backref='vendor_payments')
    bill = db.relationship('Bill', backref='vendor_payments')
    account = db.relationship('Account', backref='vendor_payments')

    @property
    def settled_amount(self):
        """What left the account, defaulting to the amount the payment clears."""
        if self.settlement_amount is None:
            return to_decimal(self.amount or 0)
        return to_decimal(self.settlement_amount)

    @property
    def fx_gain_loss(self):
        """Realised exchange difference: positive is a loss, negative a gain."""
        return to_decimal(self.settled_amount - to_decimal(self.amount or 0))

    def __repr__(self):
        return f'<VendorPayment {self.id} - {self.amount}>'
