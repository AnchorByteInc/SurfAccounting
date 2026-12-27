from marshmallow import EXCLUDE, ValidationError, fields, validate, validates, validates_schema

from ..extensions import db, ma
from ..models.account import Account
from ..models.bank import BankAccount, BankReconciliation, to_statement_amount
from ..utils.currency import money_json
from ..utils.ledger import get_account_balance


class BankAccountSchema(ma.SQLAlchemyAutoSchema):
    name = fields.String(required=True, validate=validate.Length(min=1, max=100))
    account_number = fields.String(allow_none=True, validate=validate.Length(max=50))
    account_id = fields.Integer(required=True)
    #: The most the card may owe, as the issuer states it (M-24). Only a card has
    #: one; on a bank account it is refused rather than stored and ignored.
    credit_limit = fields.Decimal(
        allow_none=True, places=4, validate=validate.Range(min=0)
    )
    # Derived from the ledger account rather than stored, so the screen can show
    # what the money sits in and what the ledger says is there without a second
    # request per row.
    account_code = fields.Method("get_account_code", dump_only=True)
    account_name = fields.Method("get_account_name", dump_only=True)
    #: The ledger balance in the account's own terms: what a bank holds, or what a
    #: card owes. A card's balance is negative in the ledger, so it is reported the
    #: way the statement prints it (M-24).
    balance = fields.Method("get_balance", dump_only=True)
    #: `bank` or `credit_card`, so a screen knows which wording and which fields
    #: apply before it has looked at the chart of accounts (M-24).
    kind = fields.Method("get_kind", dump_only=True)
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
        """The ledger balance of the account the money moves through."""
        return money_json(to_statement_amount(obj, get_account_balance(obj.account_id)))

    def get_kind(self, obj):
        return obj.kind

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

        # A bank account is a view of one ledger account, and two kinds of ledger
        # account can be one: the asset the money sits in, and the credit card
        # liability a card statement arrives for (M-24). Pointing it at anything
        # else would compare a statement with a balance that is not money, and
        # every figure the reconciliation shows would be nonsense (M-01).
        if (account.type or '').strip().lower() != 'asset' and not account.is_credit_card():
            raise ValidationError(
                f"Account {account.code} - {account.name} is "
                f"{account.type or 'untyped'}, not an asset or a credit card. A bank "
                "account points at an asset account the money sits in, or at the "
                "credit card liability the card statement belongs to: the "
                "reconciliation compares the statement with that account's ledger "
                "balance."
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

        # A reconciliation is the record of a period agreed against *this* account's
        # balance, and a card's figures are the mirror image of a bank's (M-24), so
        # moving the link would silently restate what has already been agreed —
        # and change the sign every stored figure is read in.
        if (
            self.instance is not None
            and self.instance.id is not None
            and self.instance.account_id != value
            and self.instance.reconciliations
        ):
            raise ValidationError(
                f"'{self.instance.name}' has reconciliations, so it cannot be moved to "
                f"{account.code} - {account.name}: a reconciliation is the record of a "
                "period agreed against this account's balance. Delete the drafts and "
                "add a bank account for the other ledger account instead."
            )

    @validates_schema
    def validate_credit_limit(self, data, **kwargs):
        """A credit limit belongs to a card, and only to a card (M-24).

        Storing one on a bank account would be data nothing reads, and it would
        survive the account being re-pointed at a bank — so it is refused with the
        sentence that says what to do instead.
        """
        limit = data.get('credit_limit', getattr(self.instance, 'credit_limit', None))
        if limit is None:
            return

        account_id = data.get('account_id', getattr(self.instance, 'account_id', None))
        account = db.session.get(Account, account_id) if account_id else None
        if account is None or account.is_credit_card():
            return

        raise ValidationError(
            {
                "credit_limit": [
                    f"Account {account.code} - {account.name} is not a credit card, "
                    "so it has no credit limit. Clear the field, or point this bank "
                    "account at the card the limit belongs to."
                ]
            }
        )


bank_account_schema = BankAccountSchema()
bank_accounts_schema = BankAccountSchema(many=True)
