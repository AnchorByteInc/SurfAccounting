"""Payload shapes for the reconciliation API (M-01).

Only loading lives here. A reconciliation is *returned* as the summary
`services.reconciliation_service` builds, because the figures in it are derived
from the ledger and the statement rather than read off the row — a schema would
have to re-implement that arithmetic to dump it.

Money arrives as a string or a number and leaves as a string (`money_json`), so
`ending_balance` is a `Decimal` here and never a float.
"""

from marshmallow import EXCLUDE, Schema, fields, validate


class PayloadSchema(Schema):
    """A load-only payload: unknown fields are ignored rather than refused.

    The SPA echoes back the object it was given, which carries the server's own
    fields (`id`, `status`, `difference`). Refusing those would make every form
    that saves what it loaded fail for a reason nobody can act on.
    """

    class Meta:
        unknown = EXCLUDE


class ReconciliationCreateSchema(PayloadSchema):
    """Opening a reconciliation: the account, the period and the closing balance."""

    bank_account_id = fields.Integer(required=True)
    start_date = fields.Date(required=True)
    end_date = fields.Date(required=True)
    ending_balance = fields.Decimal(allow_none=True, as_string=True)
    notes = fields.String(allow_none=True)


class ReconciliationUpdateSchema(PayloadSchema):
    """What a draft still accepts: the statement balance and the note."""

    ending_balance = fields.Decimal(allow_none=True, as_string=True)
    notes = fields.String(allow_none=True)


class ClearedLinesSchema(PayloadSchema):
    """The complete set of ledger lines the person has ticked."""

    journal_entry_line_ids = fields.List(fields.Integer(), required=True)


class StatementLineSchema(PayloadSchema):
    """One row of a statement a caller has already parsed."""

    date = fields.Date(required=True)
    description = fields.String(
        allow_none=True, validate=validate.Length(max=255)
    )
    reference = fields.String(allow_none=True, validate=validate.Length(max=100))
    amount = fields.Decimal(required=True, as_string=True)


class StatementImportSchema(PayloadSchema):
    """A statement posted as JSON instead of as the bank's CSV file."""

    lines = fields.List(fields.Nested(StatementLineSchema), required=True)


class CompleteSchema(PayloadSchema):
    """The date the reconciliation was agreed with the bank."""

    date = fields.Date(allow_none=True)


reconciliation_create_schema = ReconciliationCreateSchema()
reconciliation_update_schema = ReconciliationUpdateSchema()
cleared_lines_schema = ClearedLinesSchema()
statement_line_schema = StatementLineSchema()
statement_lines_schema = StatementLineSchema(many=True)
statement_import_schema = StatementImportSchema()
complete_schema = CompleteSchema()
