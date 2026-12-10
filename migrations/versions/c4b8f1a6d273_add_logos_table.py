"""add logos table

Revision ID: c4b8f1a6d273
Revises: b3c7a1e5d2f4
Create Date: 2026-06-02 09:14:38.512004

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c4b8f1a6d273'
down_revision = 'b3c7a1e5d2f4'
branch_labels = None
depends_on = None


def upgrade():
    # Branding images are stored in the database so the deployment needs no
    # writable uploads volume beside the SQLite database.
    op.create_table('logos',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('kind', sa.String(length=20), nullable=False),
    sa.Column('filename', sa.String(length=255), nullable=True),
    sa.Column('mimetype', sa.String(length=100), nullable=False),
    sa.Column('checksum', sa.String(length=64), nullable=False),
    sa.Column('data', sa.LargeBinary(), nullable=False),
    sa.Column('created_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.Column('updated_at', sa.DateTime(), server_default=sa.text('(CURRENT_TIMESTAMP)'), nullable=True),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('kind')
    )


def downgrade():
    op.drop_table('logos')
