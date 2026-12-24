"""The shapes of a recurring document template over the wire (M-14).

A template is loaded and dumped almost exactly like the invoice or bill it
produces: nested `lines` with `tax_ids`, the same account and item handling, and
the same `explicit_fields` bookkeeping so an item's defaults never overwrite a
value the caller deliberately blanked (an unticked tax, an empty description).

What differs is what a template is *not*: it has no number, no status the caller
may set and no ledger entry, so those fields are `dump_only` here. `status` in
particular is owned by `/pause` and `/resume`, the way a document's status is
owned by its lifecycle endpoints.
"""

from datetime import date

from marshmallow import EXCLUDE, ValidationError, fields, post_load, validate, validates

from ..extensions import db, ma
from ..models.account import Account
from ..models.customer import Customer
from ..models.recurring import (
    RECURRING_FREQUENCIES,
    RECURRING_KINDS,
    RecurringDocument,
    RecurringDocumentLine,
)
from ..models.tax import Tax
from ..models.vendor import Vendor
from ..taxes.schemas import TaxSchema


class RecurringDocumentLineSchema(ma.SQLAlchemyAutoSchema):
    """One line of a template, priced the way the document's line will be."""

    line_total = fields.Decimal(dump_only=True)
    recurring_document_id = fields.Integer(required=False, allow_none=True)
    item_id = fields.Integer(required=False, allow_none=True)
    account_id = fields.Integer(required=True)
    taxes = fields.Nested(TaxSchema, many=True, dump_only=True)
    tax_ids = fields.List(fields.Integer(), load_only=True)

    class Meta:
        model = RecurringDocumentLine
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("recurring_document_id")
    def validate_recurring_document_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(RecurringDocument, value):
            raise ValidationError("Recurring document does not exist")

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Account, value):
            raise ValidationError("Account does not exist")

    @post_load
    def handle_taxes(self, data, **kwargs):
        tax_ids = data.pop('tax_ids', None)
        if tax_ids is not None:
            data['taxes'] = Tax.query.filter(Tax.id.in_(tax_ids)).all()
        # Record which fields the caller actually supplied, so the item-default
        # pre-fill in `models/document.py` can tell "field omitted" apart from
        # "field intentionally emptied".
        data['explicit_fields'] = frozenset(data)
        return data


class RecurringDocumentSchema(ma.SQLAlchemyAutoSchema):
    """A template, with what the list screen needs to show it without a second call."""

    name = fields.String(required=True, validate=validate.Length(min=1, max=120))
    kind = fields.String(validate=validate.OneOf(RECURRING_KINDS))
    frequency = fields.String(validate=validate.OneOf(RECURRING_FREQUENCIES))
    #: Owned by `/pause` and `/resume`, which validate the change.
    status = fields.String(dump_only=True)
    start_date = fields.Date(required=True)
    #: The date the next document is due. Defaults to the start date on creation;
    #: after that only a run moves it, but a caller may correct it.
    next_date = fields.Date(required=False, allow_none=True)
    end_date = fields.Date(required=False, allow_none=True)
    currency = fields.String(validate=validate.Regexp(r'^[A-Za-z]{3}$'))
    payment_terms_days = fields.Integer(
        required=False, allow_none=True, validate=validate.Range(min=0)
    )
    #: Written by a run, never by a caller.
    generated_count = fields.Integer(dump_only=True)
    last_generated_at = fields.DateTime(dump_only=True)

    lines = fields.Nested(RecurringDocumentLineSchema, many=True)
    #: Whose document the template raises, whichever kind it is: a customer for an
    #: invoice template, a vendor for a bill one. Named once so a screen does not
    #: have to know which of `customer_id`/`vendor_id` to read.
    counterparty_id = fields.Method('get_counterparty_id', dump_only=True)
    counterparty_name = fields.Method('get_counterparty_name', dump_only=True)
    #: What one generated document would be worth, read from the lines.
    total = fields.Decimal(as_string=True, dump_only=True)
    #: Whether a run today would generate something.
    is_due = fields.Method('get_is_due', dump_only=True)

    class Meta:
        model = RecurringDocument
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    def get_counterparty_id(self, template):
        return template.customer_id if template.kind == 'invoice' else template.vendor_id

    def get_counterparty_name(self, template):
        counterparty = template.counterparty()
        return counterparty.name if counterparty is not None else None

    def get_is_due(self, template):
        return template.is_due(date.today())

    @validates("customer_id")
    def validate_customer_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Customer, value):
            raise ValidationError("Customer does not exist")

    @validates("vendor_id")
    def validate_vendor_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Vendor, value):
            raise ValidationError("Vendor does not exist")

    @post_load
    def default_next_date(self, data, partial=None, **kwargs):
        """A template created without a next date starts on its start date.

        Only on creation: a partial update that carries a new start date is not
        asking for the series to be re-anchored, and silently moving the next date
        would skip or repeat a period.
        """
        if not partial and data.get('next_date') is None:
            data['next_date'] = data.get('start_date')
        return data


recurring_document_schema = RecurringDocumentSchema()
recurring_documents_schema = RecurringDocumentSchema(many=True)
recurring_document_line_schema = RecurringDocumentLineSchema()
recurring_document_lines_schema = RecurringDocumentLineSchema(many=True)
