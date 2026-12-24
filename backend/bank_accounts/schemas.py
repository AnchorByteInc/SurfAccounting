from marshmallow import EXCLUDE, ValidationError, fields, validate, validates

from ..extensions import db, ma
from ..models.account import Account
from ..models.bank import BankAccount, BankReconciliation
from ..utils.currency import money_json
from ..utils.ledger import get_account_balance


class BankAccountSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    account_number = fields.String(allow_none=True, validate=validate.Length(max=50))
    account_id = fields.Integer(required=True)
    # Derived from the ledger account rather than stored, so the screen can show
    # what the bank's money sits in and what the ledger says is there without a
    # second request per row.
    account_code = fields.Method("get_account_code", dump_only=True)
    account_name = fields.Method("get_account_name", dump_only=True)
    balance = fields.Method("get_balance", dump_only=True)
    #: The reconciliation in progress on this account, so the screen knows whether
    #: to offer "reconcile" or "continue reconciling".
    reconciliation_id = fields.Method("get_reconciliation_id", dump_only=True)

    class Meta:
        model = BankAccount
        load_instance = True
        sqla_session = db.session
        include_fk = True
        unknown = EXCLUDE

    def get_account_code(self, obj):
        return obj.account.code if obj.account else None

    def get_account_name(self, obj):
        return obj.account.name if obj.account else None

    def get_balance(self, obj):
        """The ledger balance of the account the bank's money sits in."""
        return money_json(get_account_balance(obj.account_id))

    def get_reconciliation_id(self, obj):
        """The draft reconciliation on this account, or None when there is none."""
        if obj.id is None:
            return None
        draft = BankReconciliation.query.filter_by(
            bank_account_id=obj.id, status='draft'
        ).first()
        return draft.id if draft else None

    @validates("account_id")
    def validate_account_id(self, value, **kwargs):
        if value is None:
            return

        account = db.session.get(Account, value)
        if not account:
            raise ValidationError("Account does not exist")

        # A bank account is a view of one ledger account. Pointing it at a
        # liability or a revenue account would compare the statement with a
        # balance that is not money, and every figure the reconciliation shows
        # would be nonsense (M-01).
        if (account.type or '').strip().lower() != 'asset':
            raise ValidationError(
                f"Account {account.code} - {account.name} is "
                f"{account.type or 'untyped'}, not an asset. A bank account has to point "
                "at an asset account: the reconciliation compares the statement with "
                "that account's ledger balance."
            )

        # One ledger account holds one bank account: two would offer the same
        # journal lines to two statements and double-count the cash.
        query = BankAccount.query.filter(BankAccount.account_id == value)
        if self.instance is not None and self.instance.id is not None:
            query = query.filter(BankAccount.id != self.instance.id)
        existing = query.first()
        if existing is not None:
            raise ValidationError(
                f"Account {account.code} - {account.name} already belongs to bank "
                f"account '{existing.name}'. One ledger account holds one bank account, "
                "so the statement and the balance cannot be confused."
            )


bank_account_schema = BankAccountSchema()
bank_accounts_schema = BankAccountSchema(many=True)
