"""Shared setup for the data-transfer tests.

A transfer needs two databases — the one a snapshot is taken from and the one it
is applied to — and `sqlite:///:memory:` gives each Flask app its own, so
`make_app` can be called twice and the two are genuinely separate.

`seed_books` fills a database with the data a transfer has to survive: a posted,
part-paid invoice with a tax on it, the ledger entries the application derived
from it, and a branding image (the only blob column). Reusing the application's
own seeding keeps the tests on the same chart of accounts the product ships with,
which is what a real snapshot contains.
"""

from datetime import date
from decimal import Decimal

from backend.app import create_app
from backend.config import Config
from backend.extensions import db
from backend.models import (
    Account,
    Customer,
    Invoice,
    InvoiceLine,
    Item,
    Logo,
    Tax,
    User,
    Vendor,
)
from backend.services.invoice_service import post_invoice
from backend.services.payment_service import apply_payment
from backend.transfer.exporter import export_bundle
from backend.transfer.importer import apply_import, plan_import
from backend.utils.db_manager import seed_only_logic


class MemoryConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


#: The administrator the seeded database belongs to. A snapshot of a real
#: installation carries its accounts, so the fixture has one, and a test that
#: imports the snapshot can sign in afterwards as the source's administrator.
SOURCE_ADMIN_USERNAME = 'owner'
SOURCE_ADMIN_EMAIL = 'owner@surf.example'
SOURCE_ADMIN_PASSWORD = 'Source-Administrator-Passphrase!'


def make_app(config_class=MemoryConfig):
    """An app with its own in-memory database and the schema in place."""
    app = create_app(config_class)
    with app.app_context():
        db.create_all()
    return app


def seed_books(app, paid=Decimal('50.00')):
    """Fill `app`'s database and return the ids the assertions need."""
    with app.app_context():
        seed_only_logic(app)

        admin = User(
            username=SOURCE_ADMIN_USERNAME,
            email=SOURCE_ADMIN_EMAIL,
            is_admin=True,
        )
        admin.set_password(SOURCE_ADMIN_PASSWORD)
        db.session.add(admin)

        tax = Tax(
            name='HST 13%',
            rate=Decimal('0.13'),
            liability_account_id=Account.query.filter_by(code='2200').one().id,
        )
        customer = Customer(name='Acme Widgets', email='ap@acme.example', currency='USD')
        vendor = Vendor(name='Parts Ltd', email='sales@parts.example')
        item = Item(
            name='Widget',
            description='A widget',
            price=Decimal('25.00'),
            income_account_id=Account.query.filter_by(code='4000').one().id,
            sales_taxes=[tax],
        )
        db.session.add_all([tax, customer, vendor, item])
        db.session.commit()

        invoice = Invoice(
            customer_id=customer.id,
            issue_date=date(2026, 1, 5),
            due_date=date(2026, 2, 4),
            status='draft',
        )
        db.session.add(invoice)
        db.session.flush()
        db.session.add(InvoiceLine(
            invoice_id=invoice.id,
            item_id=item.id,
            description='Widget',
            quantity=Decimal('4'),
            unit_price=Decimal('25.00'),
            account_id=Account.query.filter_by(code='4000').one().id,
            taxes=[tax],
        ))
        db.session.commit()

        post_invoice(invoice.id)
        db.session.commit()

        payment = apply_payment(
            paid, date(2026, 1, 20), customer.id, invoice.id, method='Bank Transfer'
        )
        db.session.commit()

        logo = Logo(
            kind='app', filename='logo.png', mimetype='image/png',
            checksum='0' * 64, data=b'\x89PNG\r\n\x1a\n not really a png',
        )
        db.session.add(logo)
        db.session.commit()

        return {
            'admin_id': admin.id,
            'customer_id': customer.id,
            'vendor_id': vendor.id,
            'item_id': item.id,
            'tax_id': tax.id,
            'invoice_id': invoice.id,
            'invoice_number': invoice.invoice_number,
            'invoice_total': invoice.total,
            'payment_id': payment.id,
        }


def export_from(app, **kwargs):
    """The snapshot of `app`'s database."""
    with app.app_context():
        return export_bundle(**kwargs)


def import_into(app, bundle, **kwargs):
    """Apply `bundle` to `app`'s database and return the result."""
    with app.app_context():
        return apply_import(bundle, **kwargs)


def plan_for(app, bundle, **kwargs):
    """What applying `bundle` to `app`'s database would do."""
    with app.app_context():
        return plan_import(bundle, **kwargs)


def retamper(bundle, mutate):
    """Edit a snapshot the way a damaged or hand-edited file would look.

    The checksum is recomputed afterwards, so a test that is about schema
    validation fails on the schema check rather than on the integrity check.
    """
    from backend.transfer.bundle import checksum_of

    mutate(bundle['tables'])
    bundle['counts'] = {name: len(table['rows']) for name, table in bundle['tables'].items()}
    bundle['total_rows'] = sum(bundle['counts'].values())
    bundle['checksum'] = checksum_of(bundle['tables'])
    return bundle


def table_counts(app):
    """`{table: rows}` for every table a snapshot carries.

    `SYSTEM_TABLES` are left out: `audit_log` is the evidence of what happened in
    *this* deployment and a snapshot never replaces it (S-17), so the source and
    the target are expected to differ there.
    """
    from sqlalchemy import func, select

    from backend.transfer.bundle import SYSTEM_TABLES

    with app.app_context(), db.engine.connect() as connection:
        return {
            table.name: connection.execute(
                select(func.count()).select_from(table)
            ).scalar_one()
            for table in db.metadata.sorted_tables
            if table.name not in SYSTEM_TABLES
        }
