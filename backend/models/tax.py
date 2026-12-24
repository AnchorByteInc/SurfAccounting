from ..extensions import db
from .base import BaseModel

# Association table for InvoiceLine and Tax
invoice_line_taxes = db.Table('invoice_line_taxes',
    db.Column('invoice_line_id', db.Integer, db.ForeignKey('invoice_lines.id'), primary_key=True),
    db.Column('tax_id', db.Integer, db.ForeignKey('taxes.id'), primary_key=True)
)

# Association table for BillLine and Tax
bill_line_taxes = db.Table('bill_line_taxes',
    db.Column('bill_line_id', db.Integer, db.ForeignKey('bill_lines.id'), primary_key=True),
    db.Column('tax_id', db.Integer, db.ForeignKey('taxes.id'), primary_key=True)
)

# Association table for CreditNoteLine and Tax. A credit note credits the same
# tax the invoice it corrects charged, so its lines carry taxes exactly like an
# invoice's do.
credit_note_line_taxes = db.Table('credit_note_line_taxes',
    db.Column('credit_note_line_id', db.Integer, db.ForeignKey('credit_note_lines.id'), primary_key=True),
    db.Column('tax_id', db.Integer, db.ForeignKey('taxes.id'), primary_key=True)
)

# Association tables for the documents that price lines without posting them
# (M-14): a quote, a purchase order and a recurring template charge or incur the
# same tax an invoice or a bill does, so their lines carry taxes the same way.
quote_line_taxes = db.Table('quote_line_taxes',
    db.Column('quote_line_id', db.Integer, db.ForeignKey('quote_lines.id'), primary_key=True),
    db.Column('tax_id', db.Integer, db.ForeignKey('taxes.id'), primary_key=True)
)

purchase_order_line_taxes = db.Table('purchase_order_line_taxes',
    db.Column('purchase_order_line_id', db.Integer, db.ForeignKey('purchase_order_lines.id'), primary_key=True),
    db.Column('tax_id', db.Integer, db.ForeignKey('taxes.id'), primary_key=True)
)

recurring_document_line_taxes = db.Table('recurring_document_line_taxes',
    db.Column('recurring_document_line_id', db.Integer, db.ForeignKey('recurring_document_lines.id'), primary_key=True),
    db.Column('tax_id', db.Integer, db.ForeignKey('taxes.id'), primary_key=True)
)

class Tax(db.Model, BaseModel):
    __tablename__ = 'taxes'
    
    name = db.Column(db.String(100), nullable=False)
    # Six decimal places: a rate such as 8.875% is 0.08875, which the previous
    # four-decimal column could not hold — it stored 0.0888 and every document
    # that used it was under-taxed by a hundredth of a percent (F-16).
    rate = db.Column(db.Numeric(precision=10, scale=6), nullable=False)
    description = db.Column(db.String(255))
    is_active = db.Column(db.Boolean, default=True)
    # When this rate started to apply. A rate change is a *new* row with a later
    # effective date rather than an edit to this one, so a document posted under
    # the old rate keeps it (F-16).
    effective_date = db.Column(db.Date, nullable=True)

    # Accounts for GL transactions
    asset_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True) # Used for billing
    liability_account_id = db.Column(db.Integer, db.ForeignKey('accounts.id'), nullable=True) # Used for invoicing

    # Relationships
    asset_account = db.relationship('Account', foreign_keys=[asset_account_id], backref='tax_assets')
    liability_account = db.relationship('Account', foreign_keys=[liability_account_id], backref='tax_liabilities')

    def __repr__(self):
        return f'<Tax {self.name} ({self.rate * 100}%)>'
