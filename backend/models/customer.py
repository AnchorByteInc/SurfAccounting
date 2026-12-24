from sqlalchemy.orm import validates

from ..extensions import db
from .base import BaseModel


class Customer(db.Model, BaseModel):
    __tablename__ = 'customers'
    
    name = db.Column(db.String(100), nullable=False)
    primary_contact_name = db.Column(db.String(100), nullable=True)
    email = db.Column(db.String(100), unique=True, nullable=True) # 2.2.5 Validation: unique email
    phone = db.Column(db.String(20), nullable=True)
    website = db.Column(db.String(255), nullable=True)
    billing_address = db.Column(db.Text, nullable=True)
    shipping_address = db.Column(db.Text, nullable=True)
    balance = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    # Currency this customer is invoiced in. Invoices default to it, so a customer
    # billed in euros does not have to be set on every invoice by hand (F-25).
    # Unset means the ledger's own currency, which is what a customer in the same
    # currency as the books should carry — a hard-coded 'USD' would put a yen
    # ledger's invoices in dollars.
    currency = db.Column(db.String(3), nullable=True)

    #: The customer's own tax registration number, printed on their invoices
    #: (M-15). A B2B invoice in the EU has to carry it.
    tax_id = db.Column(db.String(60), nullable=True)
    #: How many days this customer is given to pay, overriding the installation's
    #: default (M-16). Unset means "use the default on the settings row".
    payment_terms_days = db.Column(db.Integer, nullable=True)
    #: The most this customer may owe at once (M-16). Unset means no limit. A
    #: posting that would take them past it is refused unless an administrator
    #: says otherwise, so the limit is a control rather than a hint.
    credit_limit = db.Column(db.Numeric(precision=20, scale=4), nullable=True)

    @validates('currency')
    def normalize_currency_code(self, key, value):
        """Store the code in the upper case form the rest of the app compares against."""
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
        return value

    def __repr__(self):
        return f'<Customer {self.name}>'
