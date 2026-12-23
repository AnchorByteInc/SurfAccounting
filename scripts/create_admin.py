#!/usr/bin/env python3
"""Create the first administrator without a browser.

The application has no seeded account: the person who opens it claims it through
the setup screen (S-01). A deployment that cannot show a browser — a container
rolled out by a pipeline, a database being re-created in a test environment —
uses this script instead, and it enforces exactly the same rules: one password
policy, and only into a database that has no users yet.

    python3 scripts/create_admin.py --username admin --email you@example.com
    python3 scripts/create_admin.py --username admin --email you@example.com \
        --password-stdin

The password is read from a prompt (or stdin) rather than from the command line,
because an argument ends up in the shell history and in `ps`.
"""

import argparse
import getpass
import os
import sys

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), '..')))

from backend.app import create_app
from backend.extensions import db
from backend.models.user import User
from backend.utils.passwords import validate_password


def read_password(from_stdin):
    if from_stdin:
        return sys.stdin.readline().rstrip('\n')

    first = getpass.getpass("Password: ")
    second = getpass.getpass("Repeat password: ")
    if first != second:
        raise SystemExit("The two passwords do not match.")
    return first


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--username', default='admin')
    parser.add_argument('--email', required=True)
    parser.add_argument(
        '--password-stdin',
        action='store_true',
        help="Read the password from stdin instead of prompting.",
    )
    parser.add_argument(
        '--force',
        action='store_true',
        help="Add the administrator even when other users already exist.",
    )
    args = parser.parse_args(argv)

    app = create_app()
    with app.app_context():
        if User.query.count() and not args.force:
            raise SystemExit(
                "This database already has users, so it has been set up. Pass --force "
                "to add another administrator."
            )
        if User.query.filter_by(username=args.username).first():
            raise SystemExit(f"The username {args.username!r} is already taken.")
        if User.query.filter_by(email=args.email).first():
            raise SystemExit(f"The e-mail address {args.email!r} is already taken.")

        password = read_password(args.password_stdin)
        try:
            validate_password(password, username=args.username, email=args.email)
        except ValueError as error:
            raise SystemExit(str(error)) from error

        admin = User(
            username=args.username,
            email=args.email,
            is_admin=True,
            is_active=True,
        )
        admin.set_password(password)
        db.session.add(admin)
        db.session.commit()

    print(f"Created administrator {args.username!r}.")
    return 0


if __name__ == '__main__':
    sys.exit(main())
