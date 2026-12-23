from marshmallow import EXCLUDE, ValidationError, fields, validate, validates, validates_schema

from ..extensions import db, ma
from ..models.account import CASH_FLOW_CATEGORIES, Account
from ..utils.guards import account_usage

ALLOWED_ACCOUNT_TYPES = [
    "Asset",
    "Liability",
    "Equity",
    "Revenue",
    "Expense",
]


class AccountSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    code = fields.String(required=True, validate=validate.Length(min=1, max=20))
    type = fields.String(required=True, validate=validate.OneOf(ALLOWED_ACCOUNT_TYPES))
    subtype = fields.String(allow_none=True, validate=validate.Length(max=50))
    parent_id = fields.Integer(allow_none=True)
    is_active = fields.Boolean(load_default=True)
    cash_flow_category = fields.String(
        allow_none=True,
        validate=validate.OneOf(CASH_FLOW_CATEGORIES),
    )
    # `is_system` protects the accounts the application itself posts to (A/R,
    # A/P, the FX accounts) from deletion. Letting a caller write it would let
    # them flip the flag off and then delete the account the ledger depends on
    # (Q-06), so it is set by the code that creates those accounts and by nothing
    # else.
    is_system = fields.Boolean(dump_only=True)

    class Meta:
        model = Account
        load_instance = True
        sqla_session = db.session
        unknown = EXCLUDE

    @validates("parent_id")
    def validate_parent(self, value, **kwargs):
        if value is None:
            return
        if value == getattr(self.instance, "id", None):
            raise ValidationError("parent_id cannot be the same as the account id")
        if not db.session.get(Account, value):
            raise ValidationError("parent_id does not reference an existing account")

    @validates_schema
    def validate_type_is_fixed_once_used(self, data, **kwargs):
        """Refuse a `type` change once the account carries postings (F-17).

        An account's type decides which statement its balance lands on, so moving
        "Sales" from Revenue to Asset moves its whole history from the P&L to the
        balance sheet — restating every report that was ever produced from it, with
        no reversal and no record. A reclassification is a new account plus a
        journal entry that moves the balance, which leaves both statements
        explainable.
        """
        account = self.instance
        if account is None or "type" not in data or data["type"] == account.type:
            return

        journal_lines, document_lines = account_usage(account)
        if journal_lines or document_lines:
            raise ValidationError(
                f"Account {account.code} {account.name} is {account.type} and has "
                f"{journal_lines} journal line(s) and {document_lines} document "
                f"line(s) posted to it, so its type cannot be changed to "
                f"{data['type']}: that would move its whole history onto a "
                "different statement. Create the account with the right type and "
                "post a reclassification entry."
            )


account_schema = AccountSchema()
accounts_schema = AccountSchema(many=True)
