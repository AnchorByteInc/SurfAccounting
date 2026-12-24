#!/usr/bin/env python3
"""Write the API reference from the routes, or check that it is still true (M-19).

`docs/API.md` and `docs/openapi.json` are both generated from the application's
own `url_map` — see `backend/utils/openapi.py` for why the reference is derived
rather than written beside the code. This script is the only thing that writes
them:

    python3 scripts/api_docs.py            # regenerate both files
    python3 scripts/api_docs.py --check    # exit 1 when either is out of date

`--check` is what CI runs, so a route added, renamed, re-documented or re-gated
without regenerating the reference fails the build instead of leaving a document
that describes an API the application no longer has. The fix it prints is this
script without `--check`.

The prose at the top of `docs/API.md` — authentication, the conventions, the
document lifecycle — is hand-written and is not touched: only the endpoint index
between the two markers is generated, so the parts a person has to think about and
the parts a machine can know stay in the one file a reader looks at.
"""

import argparse
import json
import os
import sys

# Ensure project root is in sys.path so the script runs as `python3 scripts/...`
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from backend.app import create_app  # noqa: E402
from backend.config import Config  # noqa: E402
from backend.utils.openapi import (  # noqa: E402
    INDEX_BEGIN,
    INDEX_END,
    build_document,
    markdown_index,
    operations,
)

DOCS_DIR = os.path.join(root_dir, 'docs')
OPENAPI_PATH = os.path.join(DOCS_DIR, 'openapi.json')
MARKDOWN_PATH = os.path.join(DOCS_DIR, 'API.md')


def main(argv=None):
    args = _parser().parse_args(argv)

    app = create_app(Config)
    openapi_text = _openapi_text(build_document(app))
    index_text = markdown_index(app)

    if args.check:
        return _check(openapi_text, index_text)

    _write(OPENAPI_PATH, openapi_text)
    _write(MARKDOWN_PATH, _with_generated_index(_read(MARKDOWN_PATH), index_text))
    print(
        f"Wrote {_relative(OPENAPI_PATH)} "
        f"({len(operations(app))} operations) and the index in {_relative(MARKDOWN_PATH)}."
    )
    return 0


def _parser():
    parser = argparse.ArgumentParser(
        description="Generate the API reference from the application's routes.",
        epilog=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument(
        '--check', action='store_true',
        help="Fail instead of writing, when a generated file is out of date.",
    )
    return parser


def _openapi_text(document):
    """The OpenAPI document as it is committed: one key per line, stable order."""
    return json.dumps(document, indent=2, ensure_ascii=False) + '\n'


def _with_generated_index(markdown, index_text):
    """`markdown` with everything between the markers replaced by `index_text`."""
    start = markdown.find(INDEX_BEGIN)
    end = markdown.find(INDEX_END)

    if start == -1 or end == -1 or end < start:
        raise ValueError(
            f"{_relative(MARKDOWN_PATH)} has no generated endpoint index: "
            f"add {INDEX_BEGIN} where the index belongs and {INDEX_END} after it."
        )

    return markdown[:start] + index_text + markdown[end + len(INDEX_END):]


def _check(openapi_text, index_text):
    """Report every generated file that no longer matches the code."""
    stale = []

    if _read(OPENAPI_PATH) != openapi_text:
        stale.append(_relative(OPENAPI_PATH))

    try:
        current = _with_generated_index(_read(MARKDOWN_PATH), index_text)
    except ValueError as error:
        print(error, file=sys.stderr)
        return 1

    if _read(MARKDOWN_PATH) != current:
        stale.append(_relative(MARKDOWN_PATH))

    if stale:
        print(
            "The API reference is out of date with the routes: "
            + ', '.join(stale)
            + "\nRun `python3 scripts/api_docs.py` and commit the result.",
            file=sys.stderr,
        )
        return 1

    print("The API reference matches the routes.")
    return 0


def _relative(path):
    return os.path.relpath(path, root_dir)


def _read(path):
    with open(path, encoding='utf-8') as handle:
        return handle.read()


def _write(path, text):
    with open(path, 'w', encoding='utf-8') as handle:
        handle.write(text)


if __name__ == '__main__':
    sys.exit(main())
