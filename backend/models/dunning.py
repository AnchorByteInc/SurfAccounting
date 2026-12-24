"""Reminder letters for invoices nobody has paid (M-14).

Being overdue used to be a judgement somebody made by reading an aging report, and
a reminder was written by hand. A dunning letter is the record of one reminder:
which invoice, which level, when, to whom, how much was outstanding and how far
past due it was. Which invoices are late is answered from the due date
(`services.dunning_service`), and the `overdue` status a document carries is kept
in step by `services.ageing_service`.

The letters are deliberately *not* ledger entries. A reminder is a request, not a
transaction: nothing about the receivable changes, so nothing is posted. What the
table buys is that a second reminder is a second reminder rather than the same one
sent again, and that "we chased this three times" is a query.

The levels are derived from the invoice itself rather than from a schedule nothing
runs: level 1 is the first reminder, level 2 the second, and a letter may only be
raised once the previous one is at least `dunning_interval_days` old. Sending is a
person's decision (or an explicit `POST /api/dunning/run`), which is what an
installation without a scheduler can honestly offer.
"""

from datetime import date

from ..extensions import db
from .base import BaseModel

#: How many reminders an invoice may be sent before the next step is a person's.
MAX_DUNNING_LEVEL = 3

#: Days between one reminder and the next.
DUNNING_INTERVAL_DAYS = 7


class DunningLetter(db.Model, BaseModel):
    """One reminder sent about one invoice."""

    __tablename__ = 'dunning_letters'
    __table_args__ = (
        db.CheckConstraint('level >= 1', name='check_dunning_letter_level_positive'),
        db.UniqueConstraint('invoice_id', 'level', name='uq_dunning_letter_invoice_level'),
    )

    invoice_id = db.Column(
        db.Integer, db.ForeignKey('invoices.id'), nullable=False, index=True
    )
    #: 1 for the first reminder, 2 for the second, and so on.
    level = db.Column(db.Integer, nullable=False, default=1)
    #: A letter is dated when it is written, not when the caller remembered to.
    sent_date = db.Column(db.Date, nullable=False, index=True, default=date.today)
    #: How many days past its due date the invoice was when the letter went out.
    days_overdue = db.Column(db.Integer, nullable=False, default=0)
    #: What was still outstanding, in the ledger's currency.
    amount = db.Column(db.Numeric(precision=20, scale=4), nullable=False, default=0)
    recipient = db.Column(db.String(120), nullable=True)
    subject = db.Column(db.String(200), nullable=True)
    message = db.Column(db.Text, nullable=True)
    #: False when the e-mail could not be sent (no address on the customer, or the
    #: mailer refused): the letter is still recorded, so the next attempt knows
    #: this level was used.
    delivered = db.Column(db.Boolean, nullable=False, default=False, server_default='0')

    # Relationships
    invoice = db.relationship('Invoice', backref='dunning_letters')

    def __repr__(self):
        return f'<DunningLetter {self.level} for invoice {self.invoice_id}>'
