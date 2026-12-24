from sqlalchemy.orm import validates

from ..extensions import db
from .base import BaseModel


class Vendor(db.Model, BaseModel):
    __tablename__ = 'vendors'
    
    name = db.Column(db.String(100), nullable=False)
    primary_contact_name = db.Column(db.String(100), nullable=True)
    email = db.Column(db.String(100), unique=True, nullable=True)
    phone = db.Column(db.String(20), nullable=True)
    address = db.Column(db.Text, nullable=True)
    balance = db.Column(db.Numeric(precision=20, scale=4), default=0.0)
    # Currency this vendor bills in. Bills default to it, so a vendor that
    # invoices in euros does not have to be set on every bill by hand. Unset
    # means the ledger's own currency (see `Customer.currency`).
    currency = db.Column(db.String(3), nullable=True)

    #: The vendor's own tax registration number, kept with the record so the
    #: purchase side of a VAT return can be checked against it (M-15).
    tax_id = db.Column(db.String(60), nullable=True)
    #: How many days this vendor gives us to pay, overriding the installation's
    #: default (M-16).
    payment_terms_days = db.Column(db.Integer, nullable=True)
    #: The most this vendor may be owed at once (M-16). Unset means no limit; a
    #: bill that would take them past it is refused unless an administrator says
    #: otherwise, which is what stops a supplier's credit line being exceeded by
    #: accident.
    credit_limit = db.Column(db.Numeric(precision=20, scale=4), nullable=True)

    @validates('currency')
    def normalize_currency_code(self, key, value):
        """Store the code in the upper case form the rest of the app compares against."""
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
        return value

    def __repr__(self):
        return f'<Vendor {self.name}>'
