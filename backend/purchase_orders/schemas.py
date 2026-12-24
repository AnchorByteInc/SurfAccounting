"""Serialisation for purchase orders and their lines (M-14).

A purchase order is a bill seen one step earlier, so this mirrors
`backend/quotes/schemas.py` and `backend/bills/schemas.py`: a header with a number,
dates and a currency, priced lines that carry taxes, and a vendor. What differs is
what the caller may set. The status is owned by the lifecycle endpoints (`/send`,
`/receive`, `/cancel`, `/convert`), so it is dump-only here; the number is assigned
by the model from the installation's purchase order series; the totals are derived
from the lines; and `bill_id` / `converted_at` record what the order became, which
is a fact about the conversion rather than a field.

Both dates are optional: an omitted `order_date` is today, and an omitted
`expected_date` stays empty, because "we do not know when it arrives" is a real
answer for an order and not something to invent a date for.

Money leaves the API as a string, like every other amount in the application, so a
total cannot be rounded on the way through JSON (F-18).
"""

from marshmallow import (
    EXCLUDE,
    ValidationError,
    fields,
    post_load,
    validate,
    validates,
    validates_schema,
)

from ..extensions import db, ma
from ..models.account import Account
from ..models.document import RATE_SOURCES
from ..models.item import Item
from ..models.purchase_order import PurchaseOrder, PurchaseOrderLine
from ..models.tax import Tax
from ..models.vendor import Vendor
from ..taxes.schemas import TaxSchema
from ..vendors.schemas import VendorSchema


class PurchaseOrderLineSchema(ma.SQLAlchemyAutoSchema):
    line_total = fields.Decimal(as_string=True, dump_only=True)
    purchase_order_id = fields.Integer(required=False, allow_none=True)
    item_id = fields.Integer(required=False, allow_none=True)
    account_id = fields.Integer(required=True)
    taxes = fields.Nested(TaxSchema, many=True, dump_only=True)
    #: The taxes on this line as ids, because a caller sends the rates it picked
    #: rather than a list of tax objects it would have to serialize itself.
    tax_ids = fields.List(fields.Integer(), load_only=True)

    class Meta:
        model = PurchaseOrderLine
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates("purchase_order_id")
    def validate_purchase_order_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(PurchaseOrder, value):
            raise ValidationError("Purchase order does not exist")

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Account, value):
            raise ValidationError("Account does not exist")

    @validates("item_id")
    def validate_item_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Item, value):
            raise ValidationError("Item does not exist")

    @post_load
    def handle_taxes(self, data, **kwargs):
        tax_ids = data.pop('tax_ids', None)
        if tax_ids is not None:
            data['taxes'] = Tax.query.filter(Tax.id.in_(tax_ids)).all()
        # Record which fields the caller actually supplied so the item-default
        # pre-fill in models/document.py can tell "field omitted" apart from
        # "field intentionally emptied" (e.g. a user unticking the taxes a line
        # inherited from its item).
        data['explicit_fields'] = frozenset(data)
        return data


class PurchaseOrderSchema(ma.SQLAlchemyAutoSchema):
    #: Optional: `prepare_document` numbers a new order from the order series, and a
    #: number the caller supplies (an imported one) is kept and counted past.
    order_number = fields.String(
        required=False, allow_none=True, validate=validate.Length(max=50)
    )
    #: Owned by the lifecycle endpoints (`/send`, `/receive`, `/cancel`, `/convert`),
    #: which validate the transition. Loadable here, a
    #: `PUT {"status": "received"}` would record goods as arrived without the order
    #: ever having been sent or received through the endpoints that mean it.
    status = fields.String(dump_only=True)
    #: Optional: the model dates an order that does not say when it was placed.
    order_date = fields.Date(required=False, allow_none=True)
    #: Optional, and may stay empty: not every order has a promised delivery date.
    expected_date = fields.Date(required=False, allow_none=True)
    notes = fields.String(required=False, allow_none=True)
    terms = fields.String(required=False, allow_none=True)
    # The currency the order is placed in, and the rate it is converted at. An order
    # follows its vendor's currency by default; the totals below are the same amounts
    # converted to the ledger's currency.
    currency = fields.String(validate=validate.Regexp(r'^[A-Za-z]{3}$'))
    exchange_rate = fields.Decimal(as_string=True, allow_none=True)
    rate_source = fields.String(validate=validate.OneOf(RATE_SOURCES))
    rate_date = fields.Date(allow_none=True)
    currency_subtotal = fields.Decimal(as_string=True, dump_only=True)
    currency_tax = fields.Decimal(as_string=True, dump_only=True)
    currency_total = fields.Decimal(as_string=True, dump_only=True)
    subtotal = fields.Decimal(as_string=True, dump_only=True)
    tax = fields.Decimal(as_string=True, dump_only=True)
    tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    # The same breakdown in the document's own currency, for the printed document: a
    # purchase order has to add up in the vendor's unit.
    currency_tax_breakdown = fields.List(fields.Dict(), dump_only=True)
    total = fields.Decimal(as_string=True, dump_only=True)
    #: The currency the converted totals above are kept in, for display.
    base_currency = fields.String(dump_only=True)
    #: What the order became, written by the convert endpoint and by nothing else.
    bill_id = fields.Integer(dump_only=True)
    converted_at = fields.DateTime(dump_only=True)

    lines = fields.Nested(PurchaseOrderLineSchema, many=True)
    vendor = fields.Nested(VendorSchema, dump_only=True)
    #: The bill this order became, as its number, so a list can show where a bill
    #: came from without fetching every bill separately.
    bill_number = fields.Method('get_bill_number', dump_only=True)

    class Meta:
        model = PurchaseOrder
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    @validates_schema
    def validate_expected_after_order(self, data, **kwargs):
        """Refuse a delivery date that falls before the order was placed.

        The database has the same check, but a constraint violation reaches the
        caller as an integrity error that says nothing about which of the two dates
        is wrong. Only the pair in this payload is compared here; an update that
        moves one date is checked against the stored other one by
        `services.purchase_order_service.validate_purchase_order_update`.
        """
        order_date = data.get('order_date')
        expected_date = data.get('expected_date')
        if order_date and expected_date and expected_date < order_date:
            raise ValidationError(
                {"expected_date": ["Expected date cannot be before the order date."]}
            )

    @post_load
    def attach_vendor(self, data, **kwargs):
        """Resolve the vendor the order is for, so its currency can follow theirs.

        `PurchaseOrder.prepare_document` defaults the order's currency to its
        vendor's through the relationship, which is only populated once an order is
        read back from the database — an order loaded from a bare `vendor_id` would
        otherwise be placed in the ledger's currency even when the vendor bills in
        another one. Resolving it here is what makes an order print in the currency
        the bill will arrive in.
        """
        vendor_id = data.get('vendor_id')
        if vendor_id is not None and 'vendor' not in data:
            vendor = db.session.get(Vendor, vendor_id)
            if vendor is not None:
                data['vendor'] = vendor
        return data

    def get_bill_number(self, order):
        """The number of the bill this order became, or None before that."""
        bill = order.bill
        return bill.bill_number if bill is not None else None


purchase_order_schema = PurchaseOrderSchema()
purchase_orders_schema = PurchaseOrderSchema(many=True)
purchase_order_line_schema = PurchaseOrderLineSchema()
purchase_order_lines_schema = PurchaseOrderLineSchema(many=True)
