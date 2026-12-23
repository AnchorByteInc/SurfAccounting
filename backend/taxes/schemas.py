from marshmallow import EXCLUDE, ValidationError, fields, validate, validates_schema

from ..extensions import db, ma
from ..models.tax import Tax
from ..utils.guards import tax_posted_usage


class TaxSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    rate = fields.Decimal(as_string=True, required=True, validate=validate.Range(min=0))
    description = fields.String(allow_none=True)
    is_active = fields.Boolean()
    effective_date = fields.Date(allow_none=True)
    asset_account_id = fields.Integer(allow_none=True)
    liability_account_id = fields.Integer(allow_none=True)

    class Meta:
        model = Tax
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

    @validates_schema
    def validate_rate_is_fixed_once_used(self, data, **kwargs):
        """Refuse a rate change on a tax a posted document already carries (F-16).

        A document's tax is recomputed from `Tax.rate` whenever it is
        recalculated, so editing a rate from 5 % to 7 % used to restate the tax on
        every document that had ever been posted with it — no reversal, no
        re-approval, no record. The rate a posted document used is therefore
        fixed: a new rate is a new row with a later effective date, which leaves
        the old documents on the old rate.
        """
        tax = self.instance
        if tax is None or "rate" not in data or data["rate"] == tax.rate:
            return

        used = tax_posted_usage(tax)
        if used:
            raise ValidationError({
                "rate": (
                    f"{tax.name} is on {used} line(s) of documents that are already "
                    f"posted, so its rate cannot be changed from {tax.rate} to "
                    f"{data['rate']}. Create a new tax with the new rate and a "
                    "later effective date, then deactivate this one."
                )
            })


tax_schema = TaxSchema()
taxes_schema = TaxSchema(many=True)
