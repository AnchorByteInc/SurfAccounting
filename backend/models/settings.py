from ..extensions import db
from .base import BaseModel


class Settings(db.Model, BaseModel):
    __tablename__ = 'settings'
    
    business_name = db.Column(db.String(100), nullable=False)
    address = db.Column(db.Text)
    city = db.Column(db.String(100))
    state = db.Column(db.String(100))
    zip = db.Column(db.String(20))
    email = db.Column(db.String(100))
    default_currency = db.Column(db.String(3), default='USD')
    app_logo_url = db.Column(db.String(255))
    invoice_logo_url = db.Column(db.String(255))

    # What the documents have to carry to be a valid invoice where the business
    # trades (M-15). A VAT invoice in the EU or the UK names the seller's
    # registration number, the terms it was issued on and the tax the customer was
    # charged; without them the document is a delivery note with numbers on it.
    tax_registration_number = db.Column(db.String(60), nullable=True)
    #: The terms printed on an invoice and used to default a due date, in days.
    payment_terms_days = db.Column(
        db.Integer, nullable=False, default=30, server_default='30'
    )
    #: The terms and conditions block printed under the lines.
    invoice_terms = db.Column(db.Text, nullable=True)
    #: A closing line printed at the foot of every document — how to pay, a
    #: thank-you, a legal note.
    invoice_footer = db.Column(db.Text, nullable=True)

    #: The month the fiscal year starts in. The year-end close, the opening
    #: balances and the "this year" column of the reports are all cut on it.
    fiscal_year_start_month = db.Column(
        db.Integer, nullable=False, default=1, server_default='1'
    )

    #: The series each kind of document is numbered in. An installation has to be
    #: able to keep the series its tax office or its previous system used.
    invoice_number_prefix = db.Column(
        db.String(10), nullable=False, default='INV', server_default='INV'
    )
    credit_note_number_prefix = db.Column(
        db.String(10), nullable=False, default='CN', server_default='CN'
    )
    quote_number_prefix = db.Column(
        db.String(10), nullable=False, default='QUO', server_default='QUO'
    )
    purchase_order_number_prefix = db.Column(
        db.String(10), nullable=False, default='PO', server_default='PO'
    )

    def __repr__(self):
        return f'<Settings {self.business_name}>'
