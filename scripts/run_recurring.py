#!/usr/bin/env python3
"""Raise the recurring invoices and bills that are due, from a scheduler.

There is no scheduler in this application (M-21): nothing wakes up on the first of
the month. A run is something a person — or a cron entry — asks for. The SPA has a
"generate what is due" button, and this script is that same button for a deployment
that would rather not have somebody press it:

    # in the deployment's crontab, shortly after midnight
    5 0 * * * cd /app && python3 scripts/run_recurring.py

What it generates are **drafts**. A draft posts nothing, is not a receivable and is
not in the customer's balance, so a run that fires on the wrong day costs an edit
or a delete and nothing has to be unwound in the ledger — the person who reviews
the invoices posts them through the ordinary lifecycle. Each template advances its
own next date as it generates, so running this twice in a day is harmless: the
second run has nothing left to do.

A run catches up. A template that was missed for two months produces the two
documents those months were owed, one per period, each dated the period it belongs
to rather than the day the cron job finally ran.

`--dry-run` prints what would be generated and writes nothing, which is the first
thing to run after adding a template. `--database-url` mirrors
`scripts/transfer.py`, so one machine can drive two databases without editing
`.env`. The exit status is 0 when the run completed — including templates that were
skipped because they are paused or not due — and non-zero when it failed, which is
what lets cron's mail-on-error do its job.
"""

import argparse
import os
import sys
from datetime import date

# Ensure project root is in sys.path so the script runs as `python3 scripts/...`
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from backend.app import create_app  # noqa: E402
from backend.config import Config  # noqa: E402
from backend.extensions import db  # noqa: E402
from backend.services.recurring_service import run_due  # noqa: E402
from backend.utils.validation import parse_date  # noqa: E402


def main(argv=None):
    args = _parser().parse_args(argv)

    try:
        as_of = parse_date(args.as_of, "--as-of") or date.today()
    except ValueError as error:
        print(f"Refused: {error}", file=sys.stderr)
        return 2

    app = create_app(_config(args.database_url))
    try:
        with app.app_context():
            result = run_due(as_of, args.dry_run)
            if args.dry_run:
                db.session.rollback()
            else:
                db.session.commit()
            _report(result)
    except Exception as error:
        print(f"Failed: {error}", file=sys.stderr)
        return 1

    return 0


def _parser():
    parser = argparse.ArgumentParser(
        description="Generate the recurring invoices and bills that are due.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        '--as-of', metavar='YYYY-MM-DD',
        help="Generate what is due on this date instead of today (a catch-up run).",
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help="Report what would be generated and write nothing.",
    )
    parser.add_argument(
        '--database-url', metavar='URL',
        help='Database to use instead of the configured one, e.g. sqlite:///dev.sqlite.',
    )
    return parser


def _config(database_url):
    """The app configuration, optionally pointed at another database."""
    if not database_url:
        return Config

    class OverrideConfig(Config):
        SQLALCHEMY_DATABASE_URI = database_url

    return OverrideConfig


def _report(result):
    """Print what the run did, in the order it did it."""
    as_of = result['as_of']
    verb = 'Would generate' if result['dry_run'] else 'Generated'
    generated = result['generated']
    skipped = result['skipped']

    print(f"{verb} {len(generated)} document(s) as at {as_of}:")
    if generated:
        width = max(len(entry['name']) for entry in generated)
        for entry in generated:
            print(
                f"  {entry['name'].ljust(width)}  {entry['document_type'].ljust(7)}  "
                f"{entry['document_number']}"
            )
    else:
        print("  (nothing was due)")

    if skipped:
        print(f"\nSkipped {len(skipped)} template(s):")
        width = max(len(entry['name']) for entry in skipped)
        for entry in skipped:
            print(f"  {entry['name'].ljust(width)}  {entry['reason']}")

    if result['dry_run']:
        print("\nDry run: nothing was written. The templates are unchanged.")


if __name__ == '__main__':
    sys.exit(main())
