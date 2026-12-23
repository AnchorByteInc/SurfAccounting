import sqlite3

from flask_cors import CORS
from flask_jwt_extended import JWTManager
from flask_marshmallow import Marshmallow
from flask_migrate import Migrate
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy import event
from sqlalchemy.engine import Engine

db = SQLAlchemy()
migrate = Migrate()
jwt = JWTManager()
cors = CORS()
ma = Marshmallow()


@event.listens_for(Engine, 'connect')
def enforce_sqlite_foreign_keys(dbapi_connection, connection_record):
    """Make SQLite enforce the foreign keys the models declare (F-09).

    SQLite has foreign-key support compiled in but leaves it off for every
    connection, so the constraints in the models were decorative on the default
    backend: deleting a `Tax` left dangling rows in the line/tax association
    tables, and any nullable foreign key could be orphaned silently. Turning the
    pragma on per connection makes the database refuse what the ORM would
    otherwise have to remember to check.

    Migrations run with it off — see `migrations/env.py` — because Alembic's
    SQLite batch mode recreates tables by dropping and renaming them, which no
    dependent row could survive while the constraints are enforced.
    """
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return

    cursor = dbapi_connection.cursor()
    try:
        cursor.execute('PRAGMA foreign_keys=ON')
    finally:
        cursor.close()
