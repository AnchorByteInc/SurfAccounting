"""ledger controls, reporting detail and foreign-currency invoices

The schema work behind the A.3, A.4 and A.5 findings:

* `accounts.cash_flow_category` — the statement of cash flows is built from an
  explicit section per account instead of a list of subtype patterns, which is
  what lets it reconcile (F-15).
* `taxes.rate` widens to six decimals so a rate such as 8.875% can be
  represented, and `taxes.effective_date` records when a rate started to apply.
  A rate change is a new row, not an edit, so a posted document keeps the rate it
  was posted with (F-16).
* `accounting_periods` records who closed it and when, and who reopened it and
  when — the audit trail a period lock needs, and what makes reopening the
  supported way to undo a mistaken close (F-24).
* `invoices` gain the currency, rate and own-currency totals that bills already
  had, so a foreign-currency sale can be recorded and revalued (F-25);
  `customers.currency` is what an invoice defaults from, and `payments`
  `settlement_amount` is what actually arrived, so a realised exchange
  difference can be booked.
* Every monetary column widens to four decimals, because amounts are now
  rounded to their own currency's minor unit and a three-decimal currency needs
  the room (F-20).

Existing rows are backfilled in the ledger's own currency at a rate of one, which
leaves them behaving exactly as they did before.

Revision ID: d41c8e7f0a52
Revises: c3a1f7b20d84
Create Date: 2026-08-11 10:04:37.215884

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd41c8e7f0a52'
down_revision = 'c3a1f7b20d84'
branch_labels = None
depends_on = None


#: `(table, column)` of every monetary column that widens to four decimals.
#: Amounts are rounded to the currency's own minor unit now, and a three-decimal
#: currency (BHD, KWD) has nowhere to go in a two-decimal column (F-20).
_MONEY_COLUMNS = (
    ('invoices', 'subtotal'),
    ('invoices', 'tax'),
    ('invoices', 'total'),
    ('invoices', 'balance'),
    ('invoice_lines', 'unit_price'),
    ('invoice_lines', 'line_total'),
    ('bills', 'subtotal'),
    ('bills', 'tax'),
    ('bills', 'total'),
    ('bills', 'balance'),
    ('bill_lines', 'unit_cost'),
    ('bill_lines', 'line_total'),
    ('payments', 'amount'),
    ('vendor_payments', 'amount'),
    ('journal_entry_lines', 'debit'),
    ('journal_entry_lines', 'credit'),
    ('customers', 'balance'),
    ('vendors', 'balance'),
)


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

    # --- accounts: which cash-flow section the movement belongs in (F-15) ---
    with op.batch_alter_table('accounts', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cash_flow_category', sa.String(length=20), nullable=True))

    # --- taxes: an exact rate and the date it started to apply (F-16) ---
    with op.batch_alter_table('taxes', schema=None) as batch_op:
        batch_op.alter_column(
            'rate',
            existing_type=sa.Numeric(precision=10, scale=4),
            type_=sa.Numeric(precision=10, scale=6),
            existing_nullable=False,
        )
        batch_op.add_column(sa.Column('effective_date', sa.Date(), nullable=True))

    # --- accounting periods: who closed it, and who reopened it (F-24) ---
    with op.batch_alter_table('accounting_periods', schema=None) as batch_op:
        batch_op.add_column(sa.Column('closed_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('closed_by', sa.String(length=100), nullable=True))
        batch_op.add_column(sa.Column('reopened_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('reopened_by', sa.String(length=100), nullable=True))

    # --- customers: the currency an invoice defaults from (F-25) ---
    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.add_column(sa.Column('currency', sa.String(length=3), nullable=True))

    # An unset currency means "the ledger's currency", so nothing is backfilled:
    # writing the base currency here would pin every existing customer to it.

    # --- vendors: unset now means the ledger's currency too ---
    with op.batch_alter_table('vendors', schema=None) as batch_op:
        batch_op.alter_column(
            'currency',
            existing_type=sa.String(length=3),
            nullable=True,
        )

    # --- invoices: currency, rate and own-currency totals (F-25) ---
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('currency', sa.String(length=3), nullable=True))
        batch_op.add_column(sa.Column('exchange_rate', sa.Numeric(precision=20, scale=10), nullable=True))
        batch_op.add_column(sa.Column('rate_source', sa.String(length=20), nullable=True))
        batch_op.add_column(sa.Column('rate_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('currency_subtotal', sa.Numeric(precision=20, scale=2), nullable=True))
        batch_op.add_column(sa.Column('currency_tax', sa.Numeric(precision=20, scale=2), nullable=True))
        batch_op.add_column(sa.Column('currency_total', sa.Numeric(precision=20, scale=2), nullable=True))

    # Every existing invoice is in the ledger's currency, at a rate of one, with
    # the own-currency totals it already had.
    connection.execute(
        sa.text(
            'update invoices set'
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

    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.alter_column('currency', existing_type=sa.String(length=3), nullable=False)
        batch_op.create_check_constraint(
            'check_invoice_exchange_rate_positive', 'exchange_rate > 0'
        )

    # --- customer payments: what actually arrived (F-25) ---
    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('settlement_amount', sa.Numeric(precision=20, scale=2), nullable=True))

    # Payments recorded before this migration settled the receivable and the
    # account for the same amount, so there is no exchange difference to rebuild.
    connection.execute(sa.text('update payments set settlement_amount = amount'))

    # --- the own-currency totals of a bill widen with everything else ---
    with op.batch_alter_table('bills', schema=None) as batch_op:
        batch_op.alter_column(
            'currency_subtotal',
            existing_type=sa.Numeric(precision=20, scale=2),
            type_=sa.Numeric(precision=20, scale=4),
            existing_nullable=True,
        )
        batch_op.alter_column(
            'currency_tax',
            existing_type=sa.Numeric(precision=20, scale=2),
            type_=sa.Numeric(precision=20, scale=4),
            existing_nullable=True,
        )
        batch_op.alter_column(
            'currency_total',
            existing_type=sa.Numeric(precision=20, scale=2),
            type_=sa.Numeric(precision=20, scale=4),
            existing_nullable=True,
        )
        batch_op.alter_column(
            'exchange_rate',
            existing_type=sa.Numeric(precision=20, scale=10),
            type_=sa.Numeric(precision=20, scale=10),
            existing_nullable=True,
        )

    # --- every monetary column widens to four decimals (F-20) ---
    for table, column in _MONEY_COLUMNS:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.Numeric(precision=20, scale=2),
                type_=sa.Numeric(precision=20, scale=4),
                existing_nullable=True,
            )

    # The own-currency invoice totals were added above at two decimals; they
    # widen with the rest.
    for column in ('currency_subtotal', 'currency_tax', 'currency_total'):
        with op.batch_alter_table('invoices', schema=None) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.Numeric(precision=20, scale=2),
                type_=sa.Numeric(precision=20, scale=4),
                existing_nullable=True,
            )


def downgrade():
    for column in ('currency_total', 'currency_tax', 'currency_subtotal'):
        with op.batch_alter_table('invoices', schema=None) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.Numeric(precision=20, scale=4),
                type_=sa.Numeric(precision=20, scale=2),
                existing_nullable=True,
            )

    for table, column in reversed(_MONEY_COLUMNS):
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.alter_column(
                column,
                existing_type=sa.Numeric(precision=20, scale=4),
                type_=sa.Numeric(precision=20, scale=2),
                existing_nullable=True,
            )

    with op.batch_alter_table('bills', schema=None) as batch_op:
        batch_op.alter_column(
            'currency_subtotal',
            existing_type=sa.Numeric(precision=20, scale=4),
            type_=sa.Numeric(precision=20, scale=2),
            existing_nullable=True,
        )
        batch_op.alter_column(
            'currency_tax',
            existing_type=sa.Numeric(precision=20, scale=4),
            type_=sa.Numeric(precision=20, scale=2),
            existing_nullable=True,
        )
        batch_op.alter_column(
            'currency_total',
            existing_type=sa.Numeric(precision=20, scale=4),
            type_=sa.Numeric(precision=20, scale=2),
            existing_nullable=True,
        )

    with op.batch_alter_table('payments', schema=None) as batch_op:
        batch_op.drop_column('settlement_amount')

    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.drop_constraint('check_invoice_exchange_rate_positive', type_='check')
        batch_op.drop_column('currency_total')
        batch_op.drop_column('currency_tax')
        batch_op.drop_column('currency_subtotal')
        batch_op.drop_column('rate_date')
        batch_op.drop_column('rate_source')
        batch_op.drop_column('exchange_rate')
        batch_op.drop_column('currency')

    connection = op.get_bind()
    connection.execute(sa.text("update vendors set currency = 'USD' where currency is null"))

    with op.batch_alter_table('vendors', schema=None) as batch_op:
        batch_op.alter_column(
            'currency',
            existing_type=sa.String(length=3),
            nullable=False,
        )

    with op.batch_alter_table('customers', schema=None) as batch_op:
        batch_op.drop_column('currency')

    with op.batch_alter_table('accounting_periods', schema=None) as batch_op:
        batch_op.drop_column('reopened_by')
        batch_op.drop_column('reopened_at')
        batch_op.drop_column('closed_by')
        batch_op.drop_column('closed_at')

    with op.batch_alter_table('taxes', schema=None) as batch_op:
        batch_op.drop_column('effective_date')
        batch_op.alter_column(
            'rate',
            existing_type=sa.Numeric(precision=10, scale=6),
            type_=sa.Numeric(precision=10, scale=4),
            existing_nullable=False,
        )

    with op.batch_alter_table('accounts', schema=None) as batch_op:
        batch_op.drop_column('cash_flow_category')
