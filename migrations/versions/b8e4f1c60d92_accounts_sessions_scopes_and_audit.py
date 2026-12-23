"""accounts and sessions, API key scopes, and the audit trail

The schema behind Part B of the security review:

* `users.token_version` — bumped whenever the password changes, and compared on
  every request, so a password change or a reset ends every session at once
  (S-06). `users.failed_login_attempts` / `locked_until` / `last_login_at` are
  the account half of sign-in throttling (S-04).
* `users.reset_token` becomes `users.reset_token_hash`. Only the hash is kept
  now, so reading the table no longer lets anyone reset an account (S-05); the
  plaintext column is dropped, which invalidates any reset link in flight.
* `api_keys.scopes` — a key is `read` unless `write` was asked for, and a request
  that changes something is refused for a read-only key (S-07). Existing keys
  keep the power they had, so they are backfilled with both scopes; the operator
  decides which of them should still be able to write.
* `revoked_tokens` — the `jti` denylist sign-out writes to (S-06).
* `audit_log` — one row per changed record, with the actor, the credential, the
  API key and the field-level before/after (S-17). It is append-only and is
  never replaced by a data snapshot (see `transfer.bundle.SYSTEM_TABLES`).
* `created_by` / `updated_by` on the records a person edits: invoices, bills,
  payments, vendor payments and journal entries.

Revision ID: b8e4f1c60d92
Revises: d41c8e7f0a52
Create Date: 2026-08-14 09:12:03.114522

"""
import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision = 'b8e4f1c60d92'
down_revision = 'd41c8e7f0a52'
branch_labels = None
depends_on = None


#: The tables that gain the two authorship columns.
_AUTHORED_TABLES = (
    'invoices',
    'bills',
    'payments',
    'vendor_payments',
    'journal_entries',
)


def upgrade():
    connection = op.get_bind()

    # --- users: session generation, throttling state, hashed reset token ---
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('token_version', sa.Integer(), nullable=False, server_default='0')
        )
        batch_op.add_column(
            sa.Column('failed_login_attempts', sa.Integer(), nullable=False, server_default='0')
        )
        batch_op.add_column(sa.Column('locked_until', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('last_login_at', sa.DateTime(), nullable=True))
        batch_op.add_column(sa.Column('reset_token_hash', sa.String(length=64), nullable=True))

    # A reset token stored in the clear is the defect, not the data: dropping the
    # column invalidates every outstanding link rather than migrating it.
    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.drop_column('reset_token')

    # --- api keys: scopes ---
    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.add_column(
            sa.Column('scopes', sa.String(length=100), nullable=False, server_default='read')
        )

    # Existing keys keep the reach they already had. Narrowing them here would
    # silently break whatever integration is using them; the new default applies
    # to keys created from now on.
    connection.execute(sa.text("update api_keys set scopes = 'read,write'"))

    # --- the jti denylist ---
    op.create_table(
        'revoked_tokens',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('jti', sa.String(length=36), nullable=False),
        sa.Column('expires_at', sa.DateTime(), nullable=False),
        sa.Column('identity', sa.String(length=120), nullable=True),
        sa.Column('token_type', sa.String(length=20), nullable=False, server_default='access'),
        sa.PrimaryKeyConstraint('id'),
        sa.UniqueConstraint('jti'),
    )
    op.create_index('ix_revoked_tokens_jti', 'revoked_tokens', ['jti'])
    op.create_index('ix_revoked_tokens_expires_at', 'revoked_tokens', ['expires_at'])

    # --- the audit trail ---
    op.create_table(
        'audit_log',
        sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
        sa.Column('created_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('updated_at', sa.DateTime(), server_default=sa.func.now(), nullable=True),
        sa.Column('actor', sa.String(length=120), nullable=False),
        sa.Column('credential', sa.String(length=20), nullable=False, server_default='system'),
        sa.Column('api_key_id', sa.Integer(), nullable=True),
        sa.Column('action', sa.String(length=20), nullable=False),
        sa.Column('entity', sa.String(length=60), nullable=False),
        sa.Column('entity_id', sa.String(length=40), nullable=True),
        sa.Column('changes', sa.Text(), nullable=True),
        sa.Column('request_id', sa.String(length=40), nullable=True),
        sa.Column('source', sa.String(length=60), nullable=True),
        sa.Column('method', sa.String(length=10), nullable=True),
        sa.Column('path', sa.String(length=255), nullable=True),
        sa.Column('ip', sa.String(length=64), nullable=True),
        sa.PrimaryKeyConstraint('id'),
    )
    op.create_index('ix_audit_log_actor', 'audit_log', ['actor'])
    op.create_index('ix_audit_log_action', 'audit_log', ['action'])
    op.create_index('ix_audit_log_entity', 'audit_log', ['entity'])
    op.create_index('ix_audit_log_api_key_id', 'audit_log', ['api_key_id'])
    op.create_index('ix_audit_log_request_id', 'audit_log', ['request_id'])

    # --- who wrote a record a person edits (S-17) ---
    for table in _AUTHORED_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('created_by', sa.String(length=120), nullable=True))
            batch_op.add_column(sa.Column('updated_by', sa.String(length=120), nullable=True))


def downgrade():
    for table in _AUTHORED_TABLES:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('updated_by')
            batch_op.drop_column('created_by')

    op.drop_index('ix_audit_log_request_id', table_name='audit_log')
    op.drop_index('ix_audit_log_api_key_id', table_name='audit_log')
    op.drop_index('ix_audit_log_entity', table_name='audit_log')
    op.drop_index('ix_audit_log_action', table_name='audit_log')
    op.drop_index('ix_audit_log_actor', table_name='audit_log')
    op.drop_table('audit_log')

    op.drop_index('ix_revoked_tokens_expires_at', table_name='revoked_tokens')
    op.drop_index('ix_revoked_tokens_jti', table_name='revoked_tokens')
    op.drop_table('revoked_tokens')

    with op.batch_alter_table('api_keys', schema=None) as batch_op:
        batch_op.drop_column('scopes')

    with op.batch_alter_table('users', schema=None) as batch_op:
        batch_op.add_column(sa.Column('reset_token', sa.String(length=100), nullable=True))
        batch_op.drop_column('reset_token_hash')
        batch_op.drop_column('last_login_at')
        batch_op.drop_column('locked_until')
        batch_op.drop_column('failed_login_attempts')
        batch_op.drop_column('token_version')
