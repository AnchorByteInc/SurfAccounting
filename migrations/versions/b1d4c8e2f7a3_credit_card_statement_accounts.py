"""credit cards as statement accounts

Revision ID: b1d4c8e2f7a3
Revises: 8100024c825b
Create Date: 2026-12-27 01:59:02.000000

**M-24** -- a `bank_accounts` row may now point at the credit-card liability a
card statement belongs to, not only at an asset account, and carries the limit
the issuer states so a charge can be refused before it exceeds it.

One column, nullable, so an existing database upgrades in place and keeps the
behaviour it had: a bank account has no credit limit, and every row that existed
before this revision still points at an asset account and is still reconciled
exactly as it was. The `kind` of an account is deliberately *not* a column — it
is read from the ledger account it points at (`BankAccount.kind`), so the sign
every figure is translated by cannot disagree with the account itself.

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b1d4c8e2f7a3'
down_revision = '8100024c825b'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('bank_accounts', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('credit_limit', sa.Numeric(precision=20, scale=4), nullable=True)
        )
        batch_op.create_check_constraint(
            'check_bank_account_credit_limit_positive',
            'credit_limit IS NULL OR credit_limit >= 0',
        )


def downgrade():
    with op.batch_alter_table('bank_accounts', schema=None) as batch_op:
        batch_op.drop_constraint(
            'check_bank_account_credit_limit_positive', type_='check'
        )
        batch_op.drop_column('credit_limit')
