"""bank reconciliation, credit notes, and supporting documents

The schema behind the four day-to-day gaps in Part C.1 of the review:

* **Bank reconciliation (M-01).** `bank_reconciliations` existed as a dead model —
  a table with no route, no service and no way to say which ledger line a
  statement row corresponds to. It gains the balances the arithmetic needs
  (`starting_balance`, a `completed_date`, `notes` and who completed it), and
  `bank_statement_lines` holds the imported statement itself. A journal line is
  *cleared* by pointing `journal_entry_lines.reconciliation_id` at the
  reconciliation that matched it, which is the flag the review noted was missing.
* **Credit notes (M-03).** A posted invoice is frozen, so correcting one used to
  mean voiding it. `credit_notes` is a document of its own — numbered from the
  same counter as invoices (`CN-0001`), posted to the ledger in the mirror image
  of an invoice, and optionally linked to the invoice it corrects.
* **Supporting documents (M-06).** `document_attachments` keeps the receipt or
  contract behind an invoice or a bill. The bytes live in the database, like the
  branding logos, so a deployment still has exactly one file to back up.

The columns follow the types the models declare: money is `Numeric(20, 4)`
everywhere so a three-decimal currency fits (F-20), and `exchange_rate` is
nullable on a foreign draft that is waiting for the rate its statement reveals.

Revision ID: d9b3f7a1c2e4
Revises: b8e4f1c60d92
Create Date: 2026-09-02 10:04:11.883715

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'd9b3f7a1c2e4'
down_revision = 'b8e4f1c60d92'
branch_labels = None
depends_on = None

#: The columns every table inherits from `BaseModel`.
_TIMESTAMPS = (
    sa.Column(
        'created_at', sa.DateTime(),
        server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True,
    ),
    sa.Column(
        'updated_at', sa.DateTime(),
        server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True,
    ),
)


def upgrade():
    # --- Bank reconciliation (M-01) -------------------------------------
    # The table was never written to, so the rows it may hold are hypothetical;
    # the balances are still defaulted rather than assumed away, because a
    # reconciliation with no statement balance would divide by an unknown.
    op.execute(
        sa.text('UPDATE bank_reconciliations SET ending_balance = 0'
                ' WHERE ending_balance IS NULL')
    )

    with op.batch_alter_table('bank_reconciliations') as batch_op:
        batch_op.add_column(sa.Column(
            'starting_balance', sa.Numeric(precision=20, scale=4),
            server_default='0', nullable=False,
        ))
        batch_op.alter_column(
            'ending_balance',
            existing_type=sa.Numeric(precision=20, scale=2),
            type_=sa.Numeric(precision=20, scale=4),
            nullable=False,
            existing_server_default=None,
        )
        batch_op.add_column(sa.Column('completed_date', sa.Date(), nullable=True))
        batch_op.add_column(sa.Column('notes', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('created_by', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('updated_by', sa.String(length=120), nullable=True))
        batch_op.create_index(
            batch_op.f('ix_bank_reconciliations_bank_account_id'),
            ['bank_account_id'],
        )
        batch_op.create_index(
            batch_op.f('ix_bank_reconciliations_status'),
            ['status'],
        )

    op.create_table(
        'bank_statement_lines',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('reconciliation_id', sa.Integer(), nullable=False),
        sa.Column('date', sa.Date(), nullable=False),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.Column('reference', sa.String(length=100), nullable=True),
        sa.Column('amount', sa.Numeric(precision=20, scale=4), nullable=False),
        sa.Column('journal_entry_line_id', sa.Integer(), nullable=True),
        *_TIMESTAMPS,
        sa.ForeignKeyConstraint(['reconciliation_id'], ['bank_reconciliations.id']),
        sa.ForeignKeyConstraint(['journal_entry_line_id'], ['journal_entry_lines.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('bank_statement_lines') as batch_op:
        batch_op.create_index(
            batch_op.f('ix_bank_statement_lines_reconciliation_id'), ['reconciliation_id']
        )
        batch_op.create_index(batch_op.f('ix_bank_statement_lines_date'), ['date'])
        batch_op.create_index(
            batch_op.f('ix_bank_statement_lines_journal_entry_line_id'),
            ['journal_entry_line_id'],
        )

    with op.batch_alter_table('journal_entry_lines') as batch_op:
        batch_op.add_column(sa.Column('reconciliation_id', sa.Integer(), nullable=True))
        batch_op.create_index(
            batch_op.f('ix_journal_entry_lines_reconciliation_id'), ['reconciliation_id']
        )

    # --- Credit notes (M-03) --------------------------------------------
    op.create_table(
        'credit_notes',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('customer_id', sa.Integer(), nullable=False),
        sa.Column('invoice_id', sa.Integer(), nullable=True),
        sa.Column('credit_note_number', sa.String(length=50), nullable=False),
        sa.Column('issue_date', sa.Date(), nullable=False),
        sa.Column('status', sa.String(length=20), nullable=True),
        sa.Column('reason', sa.Text(), nullable=True),
        sa.Column('subtotal', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('tax', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('total', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('balance', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('cancelled_date', sa.Date(), nullable=True),
        sa.Column('currency', sa.String(length=3), nullable=False),
        sa.Column('exchange_rate', sa.Numeric(precision=20, scale=10), nullable=True),
        sa.Column('rate_source', sa.String(length=20), nullable=True),
        sa.Column('rate_date', sa.Date(), nullable=True),
        sa.Column('currency_subtotal', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('currency_tax', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('currency_total', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('created_by', sa.String(length=120), nullable=True),
        sa.Column('updated_by', sa.String(length=120), nullable=True),
        *_TIMESTAMPS,
        sa.CheckConstraint('total >= 0', name='check_credit_note_total_positive'),
        sa.CheckConstraint('balance >= 0', name='check_credit_note_balance_positive'),
        sa.CheckConstraint(
            'exchange_rate > 0', name='check_credit_note_exchange_rate_positive'
        ),
        sa.ForeignKeyConstraint(['customer_id'], ['customers.id']),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id']),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('credit_note_number'),
    )
    with op.batch_alter_table('credit_notes') as batch_op:
        batch_op.create_index(batch_op.f('ix_credit_notes_customer_id'), ['customer_id'])
        batch_op.create_index(batch_op.f('ix_credit_notes_invoice_id'), ['invoice_id'])
        batch_op.create_index(batch_op.f('ix_credit_notes_issue_date'), ['issue_date'])
        batch_op.create_index(batch_op.f('ix_credit_notes_status'), ['status'])

    op.create_table(
        'credit_note_lines',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('credit_note_id', sa.Integer(), nullable=False),
        sa.Column('item_id', sa.Integer(), nullable=True),
        sa.Column('description', sa.String(length=255), nullable=True),
        sa.Column('quantity', sa.Numeric(precision=20, scale=2), nullable=True),
        sa.Column('unit_price', sa.Numeric(precision=20, scale=4), nullable=True),
        sa.Column('account_id', sa.Integer(), nullable=False),
        sa.Column('line_total', sa.Numeric(precision=20, scale=4), nullable=True),
        *_TIMESTAMPS,
        sa.CheckConstraint(
            'quantity > 0', name='check_credit_note_line_quantity_positive'
        ),
        sa.CheckConstraint(
            'unit_price >= 0', name='check_credit_note_line_unit_price_positive'
        ),
        sa.ForeignKeyConstraint(['account_id'], ['accounts.id']),
        sa.ForeignKeyConstraint(['credit_note_id'], ['credit_notes.id']),
        sa.ForeignKeyConstraint(['item_id'], ['items.id']),
        sa.PrimaryKeyConstraint('id'),
    )

    op.create_table(
        'credit_note_line_taxes',
        sa.Column('credit_note_line_id', sa.Integer(), nullable=False),
        sa.Column('tax_id', sa.Integer(), nullable=False),
        sa.ForeignKeyConstraint(['credit_note_line_id'], ['credit_note_lines.id']),
        sa.ForeignKeyConstraint(['tax_id'], ['taxes.id']),
        sa.PrimaryKeyConstraint('credit_note_line_id', 'tax_id'),
    )

    # --- Supporting documents (M-06) ------------------------------------
    op.create_table(
        'document_attachments',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('invoice_id', sa.Integer(), nullable=True),
        sa.Column('bill_id', sa.Integer(), nullable=True),
        sa.Column('filename', sa.String(length=255), nullable=False),
        sa.Column('mimetype', sa.String(length=100), nullable=False),
        sa.Column('size', sa.Integer(), nullable=False),
        sa.Column('checksum', sa.String(length=64), nullable=False),
        sa.Column('data', sa.LargeBinary(), nullable=False),
        sa.Column('created_by', sa.String(length=120), nullable=True),
        sa.Column('updated_by', sa.String(length=120), nullable=True),
        *_TIMESTAMPS,
        sa.CheckConstraint(
            '(invoice_id IS NOT NULL AND bill_id IS NULL)'
            ' OR (invoice_id IS NULL AND bill_id IS NOT NULL)',
            name='check_attachment_has_one_parent',
        ),
        sa.ForeignKeyConstraint(['bill_id'], ['bills.id']),
        sa.ForeignKeyConstraint(['invoice_id'], ['invoices.id']),
        sa.PrimaryKeyConstraint('id'),
    )
    with op.batch_alter_table('document_attachments') as batch_op:
        batch_op.create_index(
            batch_op.f('ix_document_attachments_invoice_id'), ['invoice_id']
        )
        batch_op.create_index(batch_op.f('ix_document_attachments_bill_id'), ['bill_id'])


def downgrade():
    with op.batch_alter_table('document_attachments') as batch_op:
        batch_op.drop_index(batch_op.f('ix_document_attachments_bill_id'))
        batch_op.drop_index(batch_op.f('ix_document_attachments_invoice_id'))
    op.drop_table('document_attachments')

    op.drop_table('credit_note_line_taxes')
    op.drop_table('credit_note_lines')
    with op.batch_alter_table('credit_notes') as batch_op:
        batch_op.drop_index(batch_op.f('ix_credit_notes_status'))
        batch_op.drop_index(batch_op.f('ix_credit_notes_issue_date'))
        batch_op.drop_index(batch_op.f('ix_credit_notes_invoice_id'))
        batch_op.drop_index(batch_op.f('ix_credit_notes_customer_id'))
    op.drop_table('credit_notes')

    with op.batch_alter_table('journal_entry_lines') as batch_op:
        batch_op.drop_index(batch_op.f('ix_journal_entry_lines_reconciliation_id'))
        batch_op.drop_column('reconciliation_id')

    with op.batch_alter_table('bank_statement_lines') as batch_op:
        batch_op.drop_index(batch_op.f('ix_bank_statement_lines_journal_entry_line_id'))
        batch_op.drop_index(batch_op.f('ix_bank_statement_lines_date'))
        batch_op.drop_index(batch_op.f('ix_bank_statement_lines_reconciliation_id'))
    op.drop_table('bank_statement_lines')

    with op.batch_alter_table('bank_reconciliations') as batch_op:
        batch_op.drop_index(batch_op.f('ix_bank_reconciliations_status'))
        batch_op.drop_index(batch_op.f('ix_bank_reconciliations_bank_account_id'))
        batch_op.drop_column('updated_by')
        batch_op.drop_column('created_by')
        batch_op.drop_column('notes')
        batch_op.drop_column('completed_date')
        batch_op.alter_column(
            'ending_balance',
            existing_type=sa.Numeric(precision=20, scale=4),
            type_=sa.Numeric(precision=20, scale=2),
            nullable=True,
        )
        batch_op.drop_column('starting_balance')
