from marshmallow import EXCLUDE, ValidationError, fields, validate, validates

from ..extensions import db, ma
from ..models.account import Account
from ..models.bill import Bill
from ..models.customer import Customer
from ..models.invoice import Invoice
from ..models.payment import Payment, VendorPayment
from ..models.vendor import Vendor


class PaymentSchema(ma.SQLAlchemyAutoSchema):
    date = fields.Date(required=True)
    amount = fields.Decimal(required=True, as_string=True)
    # What actually arrived in the account. Only differs from `amount` when a
    # foreign invoice was received at a different rate than it was posted at.
    settlement_amount = fields.Decimal(allow_none=True, as_string=True)
    fx_gain_loss = fields.Method("get_fx_gain_loss", dump_only=True)
    method = fields.String(validate=validate.Length(max=50))
    customer_id = fields.Integer(required=True)
    invoice_id = fields.Integer(allow_none=True)
    account_id = fields.Integer(allow_none=True)
    # A receipt that settles no document yet: a deposit or a prepayment, waiting
    # to be applied to an invoice (M-05). Derived, so a register can show it
    # without reading `invoice_id` itself.
    is_unapplied = fields.Method("get_is_unapplied", dump_only=True)

    class Meta:
        model = Payment
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    def get_fx_gain_loss(self, obj):
        """The realised exchange difference: positive is a gain, negative a loss."""
        return str(obj.fx_gain_loss)

    def get_is_unapplied(self, obj):
        """True while the receipt names no invoice, i.e. it settles nothing yet."""
        return obj.invoice_id is None

    @validates("amount")
    def validate_amount(self, value, **kwargs):
        try:
            if value is None:
                raise ValidationError("Amount is required")
            # Ensure positive amount
            if value <= 0:
                raise ValidationError("Amount must be greater than 0")
        except TypeError:
            raise ValidationError("Invalid amount") from None

    @validates("settlement_amount")
    def validate_settlement_amount(self, value, **kwargs):
        if value is not None and value <= 0:
            raise ValidationError("Amount received into the account must be greater than 0")

    @validates("customer_id")
    def validate_customer_id(self, value, **kwargs):
        if not db.session.get(Customer, value):
            raise ValidationError("Customer does not exist")

    @validates("invoice_id")
    def validate_invoice_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Invoice, value):
            raise ValidationError("Invoice does not exist")

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Account, value):
            raise ValidationError("Account does not exist")


class VendorPaymentSchema(ma.SQLAlchemyAutoSchema):
    date = fields.Date(required=True)
    amount = fields.Decimal(required=True, as_string=True)
    # What actually left the bank or credit card account. Only differs from
    # `amount` when a foreign bill was converted at a different rate.
    settlement_amount = fields.Decimal(allow_none=True, as_string=True)
    fx_gain_loss = fields.Method("get_fx_gain_loss", dump_only=True)
    method = fields.String(validate=validate.Length(max=50))
    reference = fields.String(allow_none=True, validate=validate.Length(max=100))
    vendor_id = fields.Integer(required=True)
    bill_id = fields.Integer(allow_none=True)
    account_id = fields.Integer(allow_none=True)
    # A payment that settles no bill yet: a prepayment to a vendor, waiting to be
    # applied (M-05).
    is_unapplied = fields.Method("get_is_unapplied", dump_only=True)

    class Meta:
        model = VendorPayment
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    def get_fx_gain_loss(self, obj):
        """The realised exchange difference: positive is a loss, negative a gain."""
        return str(obj.fx_gain_loss)

    def get_is_unapplied(self, obj):
        """True while the payment names no bill, i.e. it settles nothing yet."""
        return obj.bill_id is None

    @validates("amount")
    def validate_amount(self, value, **kwargs):
        try:
            if value is None:
                raise ValidationError("Amount is required")
            if value <= 0:
                raise ValidationError("Amount must be greater than 0")
        except TypeError:
            raise ValidationError("Invalid amount") from None

    @validates("settlement_amount")
    def validate_settlement_amount(self, value, **kwargs):
        if value is not None and value <= 0:
            raise ValidationError("Amount charged to the account must be greater than 0")

    @validates("vendor_id")
    def validate_vendor_id(self, value, **kwargs):
        if not db.session.get(Vendor, value):
            raise ValidationError("Vendor does not exist")

    @validates("bill_id")
    def validate_bill_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Bill, value):
            raise ValidationError("Bill does not exist")

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return
        if not db.session.get(Account, value):
            raise ValidationError("Account does not exist")


payment_schema = PaymentSchema()
payments_schema = PaymentSchema(many=True)
vendor_payment_schema = VendorPaymentSchema()
vendor_payments_schema = VendorPaymentSchema(many=True)
