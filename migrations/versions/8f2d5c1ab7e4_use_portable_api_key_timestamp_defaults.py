"""use a portable default for the api_keys timestamps

The table was created with a ``now()`` server default, which only exists in
PostgreSQL.  On SQLite — the default backend, and the one the container image
ships — every INSERT into ``api_keys`` therefore failed with
``unknown function: now()``, so no API key could be created.  That also made the
MCP server unusable: its middleware authenticates every tool call against this
table.

``CURRENT_TIMESTAMP`` is valid in both backends and matches the default the rest
of the schema already uses.

Revision ID: 8f2d5c1ab7e4
Revises: c4b8f1a6d273
Create Date: 2026-12-13 03:05:00.000000

"""
import sqlalchemy as sa

from alembic import op

# revision identifiers, used by Alembic.
revision = '8f2d5c1ab7e4'
down_revision = 'c4b8f1a6d273'
branch_labels = None
depends_on = None

# Both timestamp columns of the affected table.
COLUMNS = ('created_at', 'updated_at')


def _set_default(default):
    # batch_alter_table because SQLite cannot change a column default in place;
    # Alembic recreates the table for it.  On PostgreSQL it degrades to a plain
    # ALTER TABLE.
    with op.batch_alter_table('api_keys') as batch_op:
        for column in COLUMNS:
            batch_op.alter_column(
                column,
                existing_type=sa.DateTime(),
                existing_nullable=True,
                server_default=sa.text(default),
            )


def upgrade():
    _set_default('CURRENT_TIMESTAMP')


def downgrade():
    _set_default('now()')
