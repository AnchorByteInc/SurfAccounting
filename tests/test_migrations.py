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


@pytest.fixture(scope="module")
def migrated_sqlite(tmp_path_factory):
    """Apply the full migration history to a throwaway SQLite database."""
    db_path = tmp_path_factory.mktemp("migrations") / "fresh.sqlite"
    env = os.environ.copy()
    # backend/config.py prefers the POSTGRES_* variables over DATABASE_URL, so
    # they have to be cleared for the migrations to target SQLite.
    for name in ("POSTGRES_HOST", "POSTGRES_DB", "POSTGRES_USER", "POSTGRES_PASSWORD"):
        env[name] = ""
    env["DATABASE_URL"] = f"sqlite:///{db_path}"
    env["FLASK_APP"] = "backend.app:create_app"

    result = subprocess.run(
        [sys.executable, "-m", "flask", "db", "upgrade"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr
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
