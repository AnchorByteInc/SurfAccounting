"""add multi-currency support to vendors, bills and vendor payments

A bill can now be denominated in a currency other than the ledger's functional
currency. The document keeps its own-currency totals alongside the converted ones
that are posted, and the vendor payment records what actually left the bank or
card account so the difference can be booked as a realised exchange gain or loss.

Existing rows are backfilled in the ledger's own currency, which leaves them
exactly as they behaved before: rate 1, and the own-currency totals equal to the
functional ones.

Revision ID: b7f3c2d81a94
Revises: 8f2d5c1ab7e4
Create Date: 2026-05-19 09:12:04.118203

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b7f3c2d81a94'
down_revision = '8f2d5c1ab7e4'
branch_labels = None
depends_on = None


def _base_currency(connection):
    """The currency the existing books are kept in, if the settings row exists."""
    try:
        currency = connection.execute(
            sa.text('select default_currency from settings limit 1')
        ).scalar()
    except sa.exc.SQLAlchemyError:
        currency = None
    return (currency or 'USD').upper()


def upgrade():
    connection = op.get_bind()
    base_currency = _base_currency(connection)

    # --- vendors: the currency a vendor bills in ---
    with op.batch_alter_table('vendors', schema=None) as batch_op:
        batch_op.add_column(sa.Column('currency', sa.String(length=3), nullable=True))

    connection.execute(
        sa.text('update vendors set currency = :currency'),
        {'currency': base_currency},
    )

    with op.batch_alter_table('vendors', schema=None) as batch_op:
        batch_op.alter_column('currency', existing_type=sa.String(length=3), nullable=False)

    # --- bills: own-currency amounts, the rate, and how it was obtained ---
    with op.batch_alter_table('bills', schema=None) as batch_op:
        batch_op.add_column(sa.Column('currency', sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column('exchange_rate', sa.Numeric(precision=20, scale=10), nullable=True))
        batch_op.add_column(sa.Column('rate_source', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('rate_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('currency_subtotal', sa.Numeric(precision=20, scale=2), nullable=True))
        batch_op.add_column(sa.Column('currency_tax', sa.Numeric(precision=20, scale=2), nullable=True))
        batch_op.add_column(sa.Column('currency_total', sa.Numeric(precision=20, scale=2), nullable=True))

    # Every existing bill is in the ledger's currency, at a rate of one, with the
    # own-currency totals it already had.
    connection.execute(
        sa.text(
            'update bills set'
            ' currency = :currency,'
            ' exchange_rate = 1,'
            ' rate_source = :rate_source,'
            ' rate_date = issue_date,'
            ' currency_subtotal = coalesce(subtotal, 0),'
            ' currency_tax = coalesce(tax, 0),'
            ' currency_total = coalesce(total, 0)'
        ),
        {'currency': base_currency, 'rate_source': 'manual'},
    )

    with op.batch_alter_table('bills', schema=None) as batch_op:
        batch_op.alter_column('currency', existing_type=sa.String(length=3), nullable=False)
        batch_op.create_check_constraint(
            'check_bill_exchange_rate_positive', 'exchange_rate > 0'
        )

    # --- vendor payments: what actually left the account ---
    with op.batch_alter_table('vendor_payments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('settlement_amount', sa.Numeric(precision=20, scale=2), nullable=True))
        batch_op.add_column(sa.Column('reference', sa.String(length=100), nullable=True))

    # Payments recorded before this migration settled the liability and the bank
    # for the same amount, so there is no exchange difference to reconstruct.
    connection.execute(
        sa.text('update vendor_payments set settlement_amount = amount')
    )

    with op.batch_alter_table('vendor_payments', schema=None) as batch_op:
        batch_op.create_check_constraint(
            'check_vendor_payment_settlement_positive', 'settlement_amount > 0'
        )


def downgrade():
    with op.batch_alter_table('vendor_payments', schema=None) as batch_op:
        batch_op.drop_constraint('check_vendor_payment_settlement_positive', type_='check')
        batch_op.drop_column('reference')
        batch_op.drop_column('settlement_amount')

    with op.batch_alter_table('bills', schema=None) as batch_op:
        batch_op.drop_constraint('check_bill_exchange_rate_positive', type_='check')
        batch_op.drop_column('currency_total')
        batch_op.drop_column('currency_tax')
        batch_op.drop_column('currency_subtotal')
        batch_op.drop_column('rate_date')
        batch_op.drop_column('rate_source')
        batch_op.drop_column('exchange_rate')
        batch_op.drop_column('currency')

    with op.batch_alter_table('vendors', schema=None) as batch_op:
        batch_op.drop_column('currency')
