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
