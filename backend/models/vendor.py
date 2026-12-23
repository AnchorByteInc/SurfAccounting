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

    @validates('currency')
    def normalize_currency_code(self, key, value):
        """Store the code in the upper case form the rest of the app compares against."""
        if isinstance(value, str) and value.strip():
            return value.strip().upper()
        return value

    def __repr__(self):
        return f'<Vendor {self.name}>'
