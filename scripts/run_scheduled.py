#!/usr/bin/env python3
"""Do everything that is due today: mark, generate, chase.

Three jobs in this application are driven by the calendar, and none of them needs
a scheduler inside the application — gunicorn runs several workers, so a timer in
the app would do each job once per worker. A run is something a person — or a cron
entry — asks for, and this script is that one ask:

    # in the deployment's crontab, shortly after midnight
    5 0 * * * cd /app && python3 scripts/run_scheduled.py

It does the three things a day owes, in the order they depend on each other:

1. **the overdue sweep** — every posted invoice or bill whose due date has passed
   and which still owes something is marked `overdue`. Nothing is posted: the
   ledger entry was written when the document was approved, and a due date passing
   changes none of its amounts.
2. **the recurring drafts** — every template that owes a document for a period
   that has started produces one, dated the period it belongs to. What it
   generates are **drafts**: a draft posts nothing, so a run that fires on the
   wrong day costs an edit or a delete rather than an unwound ledger entry, and
   the person who reviews them posts them through the ordinary lifecycle.
3. **the dunning letters** — every invoice that is late, still owes something and
   is not inside the cooling-off period since the last reminder gets the next one.

`scripts/run_recurring.py` remains the narrower run — the drafts on their own — for
a deployment that wants to drive one job and not the others.

Every part of this is repeatable: a template advances its own next date, the sweep
only moves documents that are not already overdue, and a reminder cannot be sent
twice inside the interval between letters. Running this twice in a day does
nothing the second time.

`--dry-run` prints what the run would do and writes nothing at all — no status
change, no draft, no letter — which is the first thing to run after adding a
template or turning dunning on. `--database-url` mirrors `scripts/transfer.py`, so
one machine can drive two databases without editing `.env`. The exit status is 0
when the run completed — including a day with nothing due — and non-zero when it
failed, which is what lets cron's mail-on-error do its job.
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
from backend.services.scheduler_service import run_due  # noqa: E402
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
            # `run_due` rolls the session back itself when this is a dry run, so
            # the only thing left to decide here is whether to keep the work.
            result = run_due(as_of, args.dry_run)
            if not args.dry_run:
                db.session.commit()
            _report(result)
    except Exception as error:
        print(f"Failed: {error}", file=sys.stderr)
        return 1

    return 0


def _parser():
    parser = argparse.ArgumentParser(
        description="Mark what is overdue, raise the recurring drafts and chase them.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        '--as-of', metavar='YYYY-MM-DD',
        help="Run for this date instead of today (a catch-up run).",
    )
    parser.add_argument(
        '--dry-run', action='store_true',
        help="Report what the run would do and write nothing.",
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
    dry_run = result['dry_run']
    print(f"Scheduled work as at {result['as_of']}:")
    _report_overdue(result['overdue'], dry_run)
    _report_recurring(result['recurring'], dry_run)
    _report_dunning(result['dunning'], dry_run)

    if dry_run:
        print("\nDry run: nothing was written and no letter was sent.")


def _report_overdue(moved, dry_run):
    """The documents the sweep moved, one per line."""
    print(f"\n{'Would mark' if dry_run else 'Marked'} {len(moved)} document(s) overdue:")
    if not moved:
        print("  (nothing was past its due date)")
        return

    width = max(len(entry['document_number']) for entry in moved)
    for entry in moved:
        print(
            f"  {entry['document_number'].ljust(width)}  {entry['document_type'].ljust(7)}  "
            f"{entry['days_overdue']} day(s) late  "
            f"{entry['balance']} {entry['currency']}"
        )


def _report_recurring(result, dry_run):
    """The drafts the templates produced, and the ones that produced nothing."""
    generated = result['generated']
    print(f"\n{'Would generate' if dry_run else 'Generated'} {len(generated)} draft(s):")
    if generated:
        width = max(len(entry['name']) for entry in generated)
        for entry in generated:
            print(
                f"  {entry['name'].ljust(width)}  {entry['document_type'].ljust(7)}  "
                f"{entry['document_number']}"
            )
    else:
        print("  (nothing was due)")

    _report_skipped(result['skipped'], 'template')


def _report_dunning(result, dry_run):
    """The reminders that went out, and the invoices that could not be chased."""
    sent = result['sent']
    print(f"\n{'Would send' if dry_run else 'Sent'} {len(sent)} reminder(s):")
    if not sent:
        print("  (nothing was ready to be chased)")

    for entry in sent:
        print(
            f"  {entry['invoice_number']}  reminder {entry['level']}  "
            f"{entry['amount']}  {entry['days_overdue']} day(s) late"
            + (f"  to {entry['recipient']}" if entry['recipient'] else '')
        )

    _report_skipped(result['skipped'], 'invoice')


def _report_skipped(skipped, noun):
    """Why something a run looked at was left alone, in the service's own words."""
    if not skipped:
        return

    print(f"\nSkipped {len(skipped)} {noun}(s):")
    for entry in skipped:
        print(f"  {entry['reason']}")


if __name__ == '__main__':
    sys.exit(main())
