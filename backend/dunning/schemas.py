"""The shape of a dunning letter over the wire (M-14).

A letter is only ever read back: it is written by `services.dunning_service` when a
reminder is sent, never loaded from a request. The schema therefore exists to dump
one record, and the money it carries leaves as a string so the amount the customer
was told about is the amount the record shows.
"""

from marshmallow import fields

from ..extensions import ma
from ..models.dunning import DunningLetter
from ..utils.currency import get_base_currency
from ..utils.money import money_str


class DunningLetterSchema(ma.SQLAlchemyAutoSchema):
    """One recorded reminder: which level, when, to whom, how much, delivered or not."""

    #: Rendered through `money_str`, so it leaves as "100.00" rather than the
    #: four-decimal string the numeric column happens to hold.
    amount = fields.Method('get_amount', dump_only=True)
    sent_date = fields.Date(dump_only=True)

    class Meta:
        model = DunningLetter
        include_fk = True
        load_instance = False

    def get_amount(self, letter):
        """The amount the letter asked for, in the ledger's currency."""
        return money_str(letter.amount or 0, get_base_currency())


dunning_letter_schema = DunningLetterSchema()
dunning_letters_schema = DunningLetterSchema(many=True)
