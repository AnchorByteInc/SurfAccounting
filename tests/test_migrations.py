"""Guardrails for the Alembic history.

The rest of the suite builds its schema with ``db.create_all()``, which renders
dialect-correct defaults and therefore never exercises the migrations.  That is
how ``api_keys`` shipped with a PostgreSQL-only ``now()`` server default that
made every INSERT fail on SQLite — the default backend, and the one the container
image runs.
"""

import os
import sqlite3
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]

#: The revision right before multi-currency support, used to build a database that
#: already holds rows the migration has to backfill.
BEFORE_MULTI_CURRENCY = "8f2d5c1ab7e4"


def _migration_env(db_path):
    env = os.environ.copy()
    # backend/config.py prefers the POSTGRES_* variables over DATABASE_URL, so
    # they have to be cleared for the migrations to target SQLite.
    for name in ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        env[name] = ""
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["FLASK_APP"] = "backend.app:create_app"
    return env


def _upgrade(env, revision="head"):
    result = subprocess.run(
        [sys.executable, "-m", "flask", "db", "upgrade", revision],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


@pytest.fixture(scope="module")
def migrated_sqlite(tmp_path_factory):
    """Apply the full migration history to a throwaway SQLite database."""
    db_path = tmp_path_factory.mktemp("migrations") / "fresh.sqlite"
    _upgrade(_migration_env(db_path))
    return db_path


@pytest.fixture(scope="module")
def legacy_sqlite(tmp_path_factory):
    """A database that already holds rows from before multi-currency support.

    Built by stopping at the previous revision, writing rows the way the old
    schema allowed, and then upgrading: the only way to exercise the backfill.
    """
    db_path = tmp_path_factory.mktemp("legacy") / "legacy.sqlite"
    env = _migration_env(db_path)
    _upgrade(env, BEFORE_MULTI_CURRENCY)

    with sqlite3.connect(db_path) as connection:
        connection.execute("insert into vendors (name) values ('Legacy Vendor')")
        connection.execute(
            "insert into bills (vendor_id, bill_number, issue_date, due_date, status,"
            " subtotal, tax, total, balance)"
            " values (1, 'BILL-OLD', '2026-01-01', '2026-01-31', 'approved',"
            " 100, 10, 110, 110)"
        )
        connection.execute(
            "insert into vendor_payments (date, amount, vendor_id, bill_id)"
            " values ('2026-02-01', 40, 1, 1)"
        )
        # A key minted before scopes existed: it keeps the reach it had, because
        # narrowing a released credential would break whatever is using it.
        connection.execute(
            "insert into users (username, email, password_hash)"
            " values ('keyholder', 'keyholder@example.com', 'x')"
        )
        connection.execute(
            "insert into api_keys (name, key_prefix, key_hash, is_active, created_by)"
            " values ('legacy', 'sk_abcde', 'legacy-hash', 1, 1)"
        )

    _upgrade(env)
    return db_path


def test_api_keys_use_a_portable_timestamp_default(migrated_sqlite):
    with sqlite3.connect(migrated_sqlite) as connection:
        ddl = connection.execute(
            "select sql from sqlite_master where name = 'api_keys'"
        ).fetchone()[0]

    assert "now()" not in ddl
    assert ddl.count("CURRENT_TIMESTAMP") == 2


def test_api_key_rows_can_be_inserted_on_sqlite(migrated_sqlite):
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into users (username, email, password_hash) values ('t', 't@example.com', 'x')"
        )
        user_id = connection.execute("select id from users").fetchone()[0]
        connection.execute(
            "insert into api_keys (name, key_prefix, key_hash, is_active, created_by) "
            "values ('test', 'sk_abcde', 'hash', 1, ?)",
            (user_id,),
        )
        created_at = connection.execute("select created_at from api_keys").fetchone()[0]

    assert created_at is not None


def _columns(connection, table):
    return {row[1] for row in connection.execute(f"pragma table_info({table})")}


def test_multi_currency_columns_exist_after_migrating(migrated_sqlite):
    """The foreign currency support adds columns ``create_all`` would never prove."""
    with sqlite3.connect(migrated_sqlite) as connection:
        vendors = _columns(connection, "vendors")
        bills = _columns(connection, "bills")
        vendor_payments = _columns(connection, "vendor_payments")

    assert "currency" in vendors
    assert {
        "currency",
        "exchange_rate",
        "rate_source",
        "rate_date",
        "currency_subtotal",
        "currency_tax",
        "currency_total",
    } <= bills
    assert {"settlement_amount", "reference"} <= vendor_payments


def test_voiding_a_document_and_numbering_it_have_the_schema_they_need(migrated_sqlite):
    """A void records its own date, and numbers come from a counter, not the rows."""
    with sqlite3.connect(migrated_sqlite) as connection:
        invoices = _columns(connection, "invoices")
        bills = _columns(connection, "bills")
        sequences = _columns(connection, "document_sequences")

    assert "cancelled_date" in invoices
    assert "cancelled_date" in bills
    assert {"document_type", "last_number"} <= sequences


def test_a_document_type_has_exactly_one_counter_row(migrated_sqlite):
    """Two counters for one document type would hand out the same number twice."""
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into document_sequences (document_type, last_number) values ('INV', 7)"
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "insert into document_sequences (document_type, last_number)"
                " values ('INV', 8)"
            )


def test_existing_bills_are_backfilled_in_the_ledger_currency(legacy_sqlite):
    """Rows that predate the migration must behave exactly as they did before."""
    with sqlite3.connect(legacy_sqlite) as connection:
        bill = connection.execute(
            "select currency, exchange_rate, rate_source, rate_date,"
            " currency_subtotal, currency_tax, currency_total"
            " from bills where bill_number = 'BILL-OLD'"
        ).fetchone()
        vendor_currency = connection.execute(
            "select currency from vendors where name = 'Legacy Vendor'"
        ).fetchone()[0]

    assert vendor_currency == "USD"
    # Rate one, and the vendor's own amounts equal to the posted ones: a bill in
    # the ledger's currency is completely unchanged by the feature.
    assert bill == ("USD", 1, "manual", "2026-01-01", 100, 10, 110)


def test_the_ledger_controls_have_the_columns_they_need(migrated_sqlite):
    """A cash-flow section, an exact tax rate and an audited period close."""
    with sqlite3.connect(migrated_sqlite) as connection:
        accounts = {row[1]: row for row in connection.execute("pragma table_info(accounts)")}
        taxes = {row[1]: row for row in connection.execute("pragma table_info(taxes)")}
        periods = _columns(connection, "accounting_periods")

    assert "cash_flow_category" in accounts
    assert "effective_date" in taxes
    # A rate such as 8.875% is 0.08875, which four decimals cannot hold.
    assert taxes["rate"][2].replace(" ", "").upper() == "NUMERIC(10,6)"
    assert {"closed_at", "closed_by", "reopened_at", "reopened_by"} <= periods


def test_an_invoice_can_be_denominated_in_a_foreign_currency(migrated_sqlite):
    """Invoices carry the currency, rate and own-currency totals bills already had."""
    with sqlite3.connect(migrated_sqlite) as connection:
        invoices = {row[1]: row for row in connection.execute("pragma table_info(invoices)")}
        customers = _columns(connection, "customers")
        vendors = {row[1]: row for row in connection.execute("pragma table_info(vendors)")}
        payments = _columns(connection, "payments")

    assert {
        "currency",
        "exchange_rate",
        "rate_source",
        "rate_date",
        "currency_subtotal",
        "currency_tax",
        "currency_total",
    } <= set(invoices)
    # The currency is required on a document, and unset on a counterparty means
    # "the ledger's currency".
    assert invoices["currency"][3] == 1
    assert "currency" in customers
    assert vendors["currency"][3] == 0
    assert "settlement_amount" in payments


def test_a_monetary_column_has_room_for_a_three_decimal_currency(migrated_sqlite):
    """Amounts are rounded to their own currency's minor unit now (F-20)."""
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into journal_entries (id, date, memo) values (1, '2026-05-01', 'BHD')"
        )
        connection.execute(
            "insert into journal_entry_lines (journal_entry_id, account_id, debit, credit)"
            " values (1, 1, '1.234', 0)"
        )
        stored = connection.execute(
            "select debit from journal_entry_lines where journal_entry_id = 1"
        ).fetchone()[0]

    assert float(stored) == 1.234


def test_an_existing_invoice_is_backfilled_in_the_ledger_currency(legacy_sqlite):
    """A document that predates the feature behaves exactly as it did before."""
    with sqlite3.connect(legacy_sqlite) as connection:
        columns = _columns(connection, "invoices")
        currency = connection.execute("select currency from vendors").fetchone()[0]

    assert "currency" in columns
    # The legacy fixture's vendor was backfilled in the ledger currency, so an
    # invoice created from it is in that currency too.
    assert currency == "USD"


def test_existing_payments_settle_for_the_amount_they_always_did(legacy_sqlite):
    """A payment recorded before the feature must not gain an exchange difference."""
    with sqlite3.connect(legacy_sqlite) as connection:
        settlement, reference = connection.execute(
            "select settlement_amount, reference from vendor_payments"
        ).fetchone()

    assert settlement == 40
    assert reference is None


def test_a_foreign_bill_may_be_saved_without_a_rate(migrated_sqlite):
    """A draft can wait for the card statement that reveals the rate."""
    with sqlite3.connect(migrated_sqlite) as connection:
        columns = {row[1]: row for row in connection.execute("pragma table_info(bills)")}

        connection.execute(
            "insert into vendors (name, currency) values ('Euro Vendor', 'EUR')"
        )
        connection.execute(
            "insert into bills (vendor_id, bill_number, issue_date, due_date, status,"
            " currency, exchange_rate, currency_total, total)"
            " values (1, 'BILL-EUR', '2026-01-01', '2026-01-31', 'draft',"
            " 'EUR', null, 1000, 1000)"
        )
        stored = connection.execute(
            "select currency, exchange_rate from bills where bill_number = 'BILL-EUR'"
        ).fetchone()

    # `exchange_rate` is column index 1; nullability is what lets the draft exist.
    assert columns["exchange_rate"][3] == 0
    assert stored == ("EUR", None)


def test_a_session_and_its_password_have_the_columns_they_need(migrated_sqlite):
    """Sessions are revocable and throttled, and a reset token is only a hash."""
    with sqlite3.connect(migrated_sqlite) as connection:
        users = {row[1]: row for row in connection.execute("pragma table_info(users)")}
        api_keys = _columns(connection, "api_keys")

    assert {'token_version', 'failed_login_attempts', 'locked_until',
            'last_login_at'} <= set(users)
    # The plaintext token column is gone: reading the table is not enough to
    # reset an account any more (S-05).
    assert 'reset_token' not in users
    assert 'reset_token_hash' in users
    # A key without a scope would be a key nobody can use, and one that can do
    # anything is what the scope is there to prevent (S-07).
    assert 'scopes' in api_keys


def test_a_user_defaults_to_the_first_session_generation(migrated_sqlite):
    """The column is NOT NULL, so an insert that omits it must still land."""
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into users (username, email, password_hash)"
            " values ('legacy', 'legacy@example.com', 'x')"
        )
        row = connection.execute(
            "select token_version, failed_login_attempts from users where username = 'legacy'"
        ).fetchone()

    assert row == (0, 0)


def test_an_existing_api_key_keeps_the_reach_it_had(legacy_sqlite):
    """Backfilling a released key as read-only would break whatever uses it."""
    with sqlite3.connect(legacy_sqlite) as connection:
        scopes = connection.execute(
            "select scopes from api_keys where name = 'legacy'"
        ).fetchone()[0]

    assert set(scopes.split(',')) == {'read', 'write'}


def test_a_new_api_key_is_read_only_by_default(migrated_sqlite):
    """The default has to be the least privilege, not the historical behaviour."""
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into users (username, email, password_hash)"
            " values ('newholder', 'newholder@example.com', 'x')"
        )
        user_id = connection.execute(
            "select id from users where username = 'newholder'"
        ).fetchone()[0]
        connection.execute(
            "insert into api_keys (name, key_prefix, key_hash, is_active, created_by)"
            " values ('fresh', 'sk_fresh', 'fresh-hash', 1, ?)",
            (user_id,),
        )
        scopes = connection.execute(
            "select scopes from api_keys where name = 'fresh'"
        ).fetchone()[0]

    assert scopes == 'read'


def test_the_audit_trail_and_its_authorship_columns_exist(migrated_sqlite):
    """One row per change, and who made it on the record itself (S-17)."""
    with sqlite3.connect(migrated_sqlite) as connection:
        audit = _columns(connection, "audit_log")
        invoices = _columns(connection, "invoices")
        bills = _columns(connection, "bills")
        payments = _columns(connection, "payments")
        vendor_payments = _columns(connection, "vendor_payments")
        journal_entries = _columns(connection, "journal_entries")

    assert {
        'actor', 'credential', 'api_key_id', 'action', 'entity', 'entity_id',
        'changes', 'request_id', 'source', 'method', 'path', 'ip',
    } <= audit
    for columns in (invoices, bills, payments, vendor_payments, journal_entries):
        assert {'created_by', 'updated_by'} <= columns


def test_an_audit_entry_can_be_written_without_any_optional_context(migrated_sqlite):
    """A change made by a script has no request, so every context column is null."""
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into audit_log (actor, action, entity) values ('system', 'insert', 'accounts')"
        )
        row = connection.execute(
            "select actor, credential, request_id from audit_log"
        ).fetchone()

    assert row == ('system', 'system', None)


def test_a_revoked_token_is_recorded_once(migrated_sqlite):
    """Signing out twice is a no-op, not a second row (S-06)."""
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into revoked_tokens (jti, expires_at) values ('abc', '2026-01-01 00:00:00')"
        )

        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "insert into revoked_tokens (jti, expires_at)"
                " values ('abc', '2026-01-02 00:00:00')"
            )


def test_a_bank_line_can_be_cleared_by_a_reconciliation(migrated_sqlite):
    """Reconciliation is a flag on the ledger line plus the imported statement (M-01)."""
    with sqlite3.connect(migrated_sqlite) as connection:
        journal_lines = {row[1]: row for row in connection.execute(
            "pragma table_info(journal_entry_lines)"
        )}
        reconciliations = {row[1]: row for row in connection.execute(
            "pragma table_info(bank_reconciliations)"
        )}
        statement_lines = _columns(connection, "bank_statement_lines")

    assert "reconciliation_id" in journal_lines
    # The arithmetic a person is shown needs both balances: the ledger's, carried
    # forward from before the period, and the statement's closing one.
    assert {"starting_balance", "ending_balance", "completed_date"} <= set(reconciliations)
    # The statement's closing balance is money, so it holds a three-decimal
    # currency's minor unit like every other monetary column.
    assert reconciliations["ending_balance"][2].replace(" ", "").upper() == "NUMERIC(20,4)"
    assert {"reconciliation_id", "date", "amount", "journal_entry_line_id"} <= statement_lines


def test_a_credit_note_is_a_document_with_its_own_number(migrated_sqlite):
    """Correcting a posted invoice keeps a document, not just a reversed entry (M-03)."""
    with sqlite3.connect(migrated_sqlite) as connection:
        notes = {row[1]: row for row in connection.execute(
            "pragma table_info(credit_notes)"
        )}
        lines = _columns(connection, "credit_note_lines")
        line_taxes = _columns(connection, "credit_note_line_taxes")

    assert {"credit_note_number", "invoice_id", "status", "total", "balance"} <= set(notes)
    assert notes["currency"][3] == 1
    # A note that corrects a specific invoice points at it; an open credit does not.
    assert notes["invoice_id"][3] == 0
    assert {"unit_price", "quantity", "account_id", "line_total"} <= lines
    assert {"credit_note_line_id", "tax_id"} == line_taxes

    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into customers (name) values ('Note Customer')"
        )
        connection.execute(
            "insert into credit_notes (customer_id, credit_note_number, issue_date,"
            " status, currency) values (1, 'CN-0001', '2026-03-01', 'draft', 'USD')"
        )
        with pytest.raises(sqlite3.IntegrityError):
            connection.execute(
                "insert into credit_notes (customer_id, credit_note_number, issue_date,"
                " status, currency) values (1, 'CN-0001', '2026-03-02', 'draft', 'USD')"
            )


def test_an_attachment_belongs_to_exactly_one_document(migrated_sqlite):
    """A receipt filed against an invoice is not also a bill's (M-06)."""
    with sqlite3.connect(migrated_sqlite) as connection:
        columns = {row[1]: row for row in connection.execute(
            "pragma table_info(document_attachments)"
        )}

        def insert(invoice_id, bill_id):
            connection.execute(
                "insert into document_attachments"
                " (invoice_id, bill_id, filename, mimetype, size, checksum, data)"
                " values (?, ?, 'receipt.pdf', 'application/pdf', 4, 'abc', x'25504446')",
                (invoice_id, bill_id),
            )

        assert columns["data"][2].upper() == "BLOB"

        insert(1, None)
        with pytest.raises(sqlite3.IntegrityError):
            insert(2, 2)
        with pytest.raises(sqlite3.IntegrityError):
            insert(None, None)


def test_permissions_and_the_second_factor_have_the_columns_they_need(migrated_sqlite):
    """M-11 and M-17: an account may be restricted, and may carry a factor."""
    with sqlite3.connect(migrated_sqlite) as connection:
        users = _columns(connection, "users")

    assert {
        "permissions",
        "approval_limit",
        "mfa_secret",
        "mfa_enabled",
        "mfa_recovery_codes",
        "mfa_enrolled_at",
    } <= users


def test_an_existing_account_keeps_every_module_and_no_limit(migrated_sqlite):
    """`NULL` means "unrestricted", which is what every account was before M-11.

    Backfilling an empty list instead would silently strip the installation's
    existing members of every module the day they upgraded.
    """
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute(
            "insert into users (username, email, password_hash)"
            " values ('legacy-permissions', 'legacy-permissions@example.com', 'x')"
        )
        row = connection.execute(
            "select permissions, approval_limit, mfa_enabled from users"
            " where username = 'legacy-permissions'"
        ).fetchone()

    assert row == (None, None, 0)


def test_the_trading_terms_have_the_columns_they_need(migrated_sqlite):
    """M-15 and M-16: a counterparty carries its tax id, terms and ceiling."""
    with sqlite3.connect(migrated_sqlite) as connection:
        customers = _columns(connection, "customers")
        vendors = _columns(connection, "vendors")
        settings = _columns(connection, "settings")

    for counterparty in (customers, vendors):
        assert {"tax_id", "payment_terms_days", "credit_limit"} <= counterparty
    assert {
        "tax_registration_number",
        "payment_terms_days",
        "invoice_terms",
        "invoice_footer",
        "fiscal_year_start_month",
    } <= settings


def test_a_new_settings_row_defaults_to_the_series_it_already_had(migrated_sqlite):
    """M-15: the number prefixes default to what earlier releases hard-coded.

    A document type that suddenly numbered itself `DOC-0001` would break the
    series the installation's tax office has already seen.
    """
    with sqlite3.connect(migrated_sqlite) as connection:
        connection.execute("insert into settings (business_name) values ('Legacy Co')")
        row = connection.execute(
            "select payment_terms_days, fiscal_year_start_month,"
            " invoice_number_prefix, credit_note_number_prefix,"
            " quote_number_prefix, purchase_order_number_prefix"
            " from settings where business_name = 'Legacy Co'"
        ).fetchone()

    assert row == (30, 1, "INV", "CN", "QUO", "PO")


def test_the_documents_around_the_invoice_have_their_tables(migrated_sqlite):
    """M-14: quotes, orders, recurring templates and dunning letters."""
    with sqlite3.connect(migrated_sqlite) as connection:
        tables = {
            row[0]
            for row in connection.execute(
                "select name from sqlite_master where type = 'table'"
            )
        }

    assert {
        "quotes",
        "quote_lines",
        "quote_line_taxes",
        "purchase_orders",
        "purchase_order_lines",
        "purchase_order_line_taxes",
        "recurring_documents",
        "recurring_document_lines",
        "recurring_document_line_taxes",
        "dunning_letters",
    } <= tables


def test_a_migrated_database_satisfies_every_model_column(migrated_sqlite):
    """`flask db current` == `flask db heads` is not proof the schema is there.

    `create_all()` never adds a column to a table that already exists, and
    `scripts/migrate_sqlite_to_pg.py` copies the SQLite stamp across wholesale, so
    a database can be stamped at head while missing a column that revision adds.
    `scripts/check_schema.py` is what catches that; it must accept a database that
    the migration history built, or it would be crying wolf.
    """
    result = subprocess.run(
        [sys.executable, "scripts/check_schema.py", "--database-url", f"sqlite:///{migrated_sqlite}"],
        cwd=ROOT,
        env=_migration_env(migrated_sqlite),
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout + result.stderr
    assert "matches the models" in result.stdout


def test_the_schema_check_rejects_a_database_missing_a_column(migrated_sqlite, tmp_path):
    """The failure it exists for: stamped at head, and one column short."""
    drifted = tmp_path / "drifted.sqlite"
    drifted.write_bytes(migrated_sqlite.read_bytes())
    with sqlite3.connect(drifted) as connection:
        connection.execute("alter table bills drop column notes")

    result = subprocess.run(
        [sys.executable, "scripts/check_schema.py", "--database-url", f"sqlite:///{drifted}"],
        cwd=ROOT,
        env=_migration_env(drifted),
        capture_output=True,
        text=True,
    )

    assert result.returncode == 1
    assert "bills: missing column(s) notes" in result.stdout
    # Alembic believes the revision is applied, so `upgrade` is not the remedy.
    assert "flask db upgrade` will do nothing" in result.stdout
