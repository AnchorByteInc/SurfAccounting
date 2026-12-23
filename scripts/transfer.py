#!/usr/bin/env python3
"""Move this application's data between environments.

The usual job is "take a copy of production and put it in development":

    # on the production machine
    DATABASE_URL=... python3 scripts/transfer.py export -o prod-2026-03-19.json

    # on the development machine
    python3 scripts/transfer.py import prod-2026-03-19.json --dry-run
    python3 scripts/transfer.py import prod-2026-03-19.json

`export` reads every table into one JSON file; `import` writes such a file into
the database the configuration points at. Both take `--database-url` so a single
machine can drive two databases without editing `.env`, and `inspect` reads a
file without touching any database at all.

An import refuses to run against a database configured as production unless
`--allow-production` is passed, asks for the mode to be typed back before it
writes anything, and snapshots the target first — so the destructive step is
reversible. `--dry-run` performs the whole import and rolls it back, which is the
only way to know the file's rows satisfy the constraints before committing to
them.
"""

import argparse
import os
import sys
from datetime import UTC, datetime

# Ensure project root is in sys.path so the script runs as `python3 scripts/...`
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from backend.app import create_app  # noqa: E402
from backend.config import Config  # noqa: E402
from backend.transfer.bundle import BundleError  # noqa: E402
from backend.transfer.database import describe_target  # noqa: E402
from backend.transfer.exporter import (  # noqa: E402
    export_bundle,
    load_snapshot,
    save_snapshot,
    snapshot_filename,
)
from backend.transfer.importer import MODES, apply_import, plan_import  # noqa: E402


def main(argv=None):
    parser = _parser()
    args = parser.parse_args(argv)

    try:
        return args.handler(args)
    except BundleError as exc:
        print(f"\nRefused: {exc}", file=sys.stderr)
        return 1


def _parser():
    parser = argparse.ArgumentParser(
        description="Export this database to a snapshot file, or import one into it.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    subparsers = parser.add_subparsers(dest='command', required=True)

    export = subparsers.add_parser(
        'export', help='Write every table to a snapshot file.'
    )
    export.add_argument(
        '-o', '--output',
        help="Where to write the snapshot (default: a timestamped file in this directory).",
    )
    export.add_argument(
        '--gzip', action='store_true',
        help="Compress the snapshot (implied by an output name ending in .gz).",
    )
    export.add_argument(
        '--exclude', action='append', default=[], metavar='TABLE',
        help="Leave a table out. Repeatable; a partial snapshot imports as a partial restore.",
    )
    _add_database_option(export)
    export.set_defaults(handler=command_export)

    import_ = subparsers.add_parser(
        'import', help='Apply a snapshot file to this database.'
    )
    import_.add_argument('snapshot', help='The snapshot file to apply.')
    import_.add_argument(
        '--mode', choices=MODES, default='replace',
        help="'replace' makes this database equal to the snapshot (default); 'merge' "
             "upserts its rows and keeps rows it does not mention.",
    )
    import_.add_argument(
        '--yes', action='store_true', help='Skip the confirmation prompt.'
    )
    import_.add_argument(
        '--dry-run', action='store_true',
        help='Apply and roll back, reporting what would have happened.',
    )
    import_.add_argument(
        '--allow-production', action='store_true',
        help='Allow importing into a database configured as production.',
    )
    import_.add_argument(
        '--no-backup', action='store_true',
        help='Do not snapshot the target before overwriting it.',
    )
    import_.add_argument(
        '--backup-dir', default='.', metavar='DIR',
        help='Where to write the pre-import backup (default: current directory).',
    )
    _add_database_option(import_)
    import_.set_defaults(handler=command_import)

    inspect = subparsers.add_parser(
        'inspect', help='Show what a snapshot file contains, without a database.'
    )
    inspect.add_argument('snapshot', help='The snapshot file to read.')
    inspect.set_defaults(handler=command_inspect)

    return parser


def _add_database_option(parser):
    parser.add_argument(
        '--database-url', metavar='URL',
        help='Database to use instead of the configured one, e.g. sqlite:///dev.sqlite.',
    )


def _config(database_url):
    """The app configuration, optionally pointed at another database."""
    if not database_url:
        return Config

    class OverrideConfig(Config):
        SQLALCHEMY_DATABASE_URI = database_url

    return OverrideConfig


def _app(args):
    return create_app(_config(getattr(args, 'database_url', None)))


def _load(path):
    with open(path, 'rb') as handle:
        return load_snapshot(handle)


def _print_counts(counts):
    width = max((len(name) for name in counts), default=4)
    for name, count in sorted(counts.items()):
        print(f"  {name.ljust(width)}  {count:>8}")


def command_export(args):
    app = _app(args)
    with app.app_context():
        bundle = export_bundle(exclude=args.exclude, environment=app.config.get('ENV'))
        path = args.output or snapshot_filename(bundle)
        compress = args.gzip or str(path).endswith('.gz')
        save_snapshot(bundle, path, compress=compress)

        source = bundle['source']
        print(f"Exported {bundle['total_rows']} row(s) from {len(bundle['tables'])} table(s)")
        print(f"  from {source['dialect']} {source['database']}"
              f" ({app.config.get('ENV')}, revision {source['alembic_revision'] or 'unknown'})")
        if bundle['excluded_tables']:
            print(f"  excluding: {', '.join(bundle['excluded_tables'])}")
        print()
        _print_counts(bundle['counts'])
        print(f"\nWrote {path} ({os.path.getsize(path)} bytes)")
    return 0


def command_inspect(args):
    bundle = _load(args.snapshot)
    source = bundle['source']
    generator = bundle['generator']
    print(f"Snapshot {args.snapshot}")
    print(f"  format        {bundle['format']} v{bundle['format_version']}")
    print(f"  taken         {bundle['generated_at']}")
    print(f"  by            surf-accounting {generator.get('version')}"
          f" ({generator.get('environment')})")
    print(f"  from          {source['dialect']} {source['database']}"
          f" (revision {source.get('alembic_revision') or 'unknown'})")
    print(f"  rows          {bundle['total_rows']} across {len(bundle['tables'])} table(s)")
    if bundle['excluded_tables']:
        print(f"  excluding     {', '.join(bundle['excluded_tables'])}")
    print(f"  checksum      {bundle['checksum']}")
    print("\nRows per table:")
    _print_counts(bundle['counts'])
    print("\nThe file is intact: its checksum matches its contents.")
    return 0


def command_import(args):
    bundle = _load(args.snapshot)
    app = _app(args)

    with app.app_context():
        target = describe_target()
        print(f"Snapshot: {args.snapshot} "
              f"({bundle['total_rows']} row(s), taken {bundle['generated_at']})")
        print(f"Target:   {target['dialect']} {target['database']} "
              f"({app.config.get('ENV')}, revision {target['alembic_revision'] or 'unknown'}, "
              f"{target['total_rows']} row(s))")

        if app.config.get('ENV') == 'production' and not args.allow_production:
            print(
                "\nRefused: this database is configured as production. Importing would "
                "overwrite the books. Re-run with --allow-production if that is really "
                "what you want.",
                file=sys.stderr,
            )
            return 1

        plan = plan_import(bundle, args.mode)
        _print_plan(plan)

        if not plan['importable']:
            print("\nRefused: the snapshot cannot be applied to this database.", file=sys.stderr)
            return 1

        if not args.dry_run and not args.yes and not _confirm(args.mode, target):
            print("Import cancelled.")
            return 1

        if not args.dry_run and not args.no_backup and target['total_rows']:
            _backup(args)

        result = apply_import(bundle, mode=args.mode, dry_run=args.dry_run)
        _print_result(result, dry_run=args.dry_run)

        verification = result['verification']
        if not verification['counts_match'] or not verification['journal_balanced']:
            return 2
    return 0


def _print_plan(plan):
    print(f"\nPlan ({plan['mode']}):")
    width = max((change['table'] for change in plan['changes']), key=len, default='table')
    print(f"  {'table'.ljust(len(width))}  {'in snapshot':>11}  {'here now':>8}  action")
    for change in plan['changes']:
        print(
            f"  {change['table'].ljust(len(width))}  {change['bundle_rows']:>11}  "
            f"{change['current_rows']:>8}  {change['action']}"
        )
    if plan['untouched_tables']:
        print(f"\n  left alone (not in the snapshot): {', '.join(plan['untouched_tables'])}")
    for warning in plan['warnings']:
        print(f"\n  warning: {warning}")
    for error in plan['errors']:
        print(f"\n  error: {error}")


def _confirm(mode, target):
    """Ask for the mode to be typed back, the way the API asks for it."""
    if mode == 'replace':
        print(
            f"\nThis will empty every table the snapshot covers in "
            f"{target['dialect']} {target['database']} and replace its rows."
        )
    else:
        print(f"\nThis will update and insert rows in {target['dialect']} {target['database']}.")
    try:
        answer = input(f"Type '{mode}' to continue: ").strip().lower()
    except (EOFError, KeyboardInterrupt):
        print()
        return False
    return answer == mode


def _backup(args):
    """Snapshot the target before it is overwritten, so the step is reversible."""
    bundle = export_bundle(environment='pre-import-backup')
    compress = getattr(args, 'gzip', False)
    directory = args.backup_dir
    os.makedirs(directory, exist_ok=True)
    path = os.path.join(
        directory, snapshot_filename(bundle, compress=compress, prefix='pre-import-backup')
    )
    save_snapshot(bundle, path, compress=compress)
    print(f"\nBacked up {bundle['total_rows']} row(s) to {path}")
    return path


def _print_result(result, dry_run):
    verb = 'Would write' if dry_run else 'Wrote'
    print(f"\n{verb} ({result['duration_ms']}ms):")
    width = max((row['table'] for row in result['tables']), key=len, default='table')
    print(f"  {'table'.ljust(len(width))}  {'deleted':>7}  {'inserted':>8}  {'updated':>7}")
    for row in result['tables']:
        print(
            f"  {row['table'].ljust(len(width))}  {row['deleted']:>7}  "
            f"{row['inserted']:>8}  {row['updated']:>7}"
        )

    verification = result['verification']
    print("\nVerification:")
    print(f"  row counts match      {'yes' if verification['counts_match'] else 'NO'}")
    print(f"  foreign key breaches  {verification['foreign_key_violations']}")
    print(f"  trial balance         "
          f"{'balanced' if verification['journal_balanced'] else 'NOT BALANCED'} "
          f"(difference {verification['journal_difference']})")
    for warning in result['warnings']:
        print(f"\n  warning: {warning}")

    if dry_run:
        print("\nDry run: everything above was rolled back. The database is unchanged.")
    elif result['applied']:
        stamp = datetime.now(UTC).strftime('%Y-%m-%d %H:%M:%SZ')
        print(f"\nImport complete at {stamp}.")


if __name__ == '__main__':
    sys.exit(main())
