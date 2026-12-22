"""record when a document was voided, and give invoice numbers a counter

Voiding a posted document now keeps it and posts a reversal instead of erasing
the document together with its ledger entry. The reversal is dated when the void
was recorded, which is why the document has to remember that date:
`cancelled_date` is the date the reversing entry is posted on, and it is
deliberately not the document's own date — a void lands in the period that is
still open rather than restating the one that was closed.

Invoice numbers are handed out by `document_sequences` from now on. The counter
is a row advanced by a single `UPDATE` rather than `max(number) + 1` read off the
invoices, so two creators cannot be given the same number and a deleted invoice
never hands its number back. Existing installations are not backfilled: the first
invoice numbered after the upgrade seeds the counter from the numbers already in
the table, so nothing collides.

Revision ID: c3a1f7b20d84
Revises: b7f3c2d81a94
Create Date: 2026-07-04 11:38:52.146201

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c3a1f7b20d84'
down_revision = 'b7f3c2d81a94'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('invoices') as batch_op:
        batch_op.add_column(sa.Column('cancelled_date', sa.Date(), nullable=True))

    with op.batch_alter_table('bills') as batch_op:
        batch_op.add_column(sa.Column('cancelled_date', sa.Date(), nullable=True))

    op.create_table('document_sequences',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('document_type', sa.String(length=20), nullable=False),
    sa.Column('last_number', sa.Integer(), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('document_type', name='uq_document_sequence_type')
    )


def downgrade():
    op.drop_table('document_sequences')

    with op.batch_alter_table('bills') as batch_op:
        batch_op.drop_column('cancelled_date')

    with op.batch_alter_table('invoices') as batch_op:
        batch_op.drop_column('cancelled_date')
