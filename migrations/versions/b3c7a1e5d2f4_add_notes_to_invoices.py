"""add notes to invoices

Revision ID: b3c7a1e5d2f4
Revises: 91280c1a3719
Create Date: 2026-07-27 21:10:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b3c7a1e5d2f4'
down_revision = '91280c1a3719'
branch_labels = None
depends_on = None


def upgrade():
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.add_column(sa.Column('notes', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('invoices', schema=None) as batch_op:
        batch_op.drop_column('notes')
