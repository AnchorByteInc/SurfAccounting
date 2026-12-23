from marshmallow import EXCLUDE, fields

from ..extensions import ma
from ..models.accounting_period import AccountingPeriod


class AccountingPeriodSchema(ma.SQLAlchemyAutoSchema):
    # The audit columns are written by `services.period_service` from the
    # authenticated identity, never by a client: a close that records whatever
    # name the request supplied is not a record at all (F-24).
    closed_at = fields.DateTime(dump_only=True)
    closed_by = fields.String(dump_only=True)
    reopened_at = fields.DateTime(dump_only=True)
    reopened_by = fields.String(dump_only=True)

    class Meta:
        model = AccountingPeriod
        load_instance = True
        include_fk = True
        unknown = EXCLUDE

accounting_period_schema = AccountingPeriodSchema()
accounting_period_list_schema = AccountingPeriodSchema(many=True)
