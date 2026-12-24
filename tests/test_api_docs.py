"""The API reference describes the API that exists (M-19).

`docs/API.md` was 96 hand-written lines and had already drifted: it documented a
`409` no endpoint returned, and it omitted bank accounts, vendor payments,
journals, API keys, accounting periods, cash flow, A/R and A/P aging, the
integrity check, credit notes, quotes, purchase orders, recurring documents,
dunning, the audit trail, attachments and the reconciliations. Nothing noticed,
because the document and the code were two lists kept by hand.

The reference is now generated from the application's own `url_map`, so these
tests are about the two things a generator still has to be held to:

* **Coverage** — every route the application answers appears, exactly once, with
  a summary and the credential it needs. A route that cannot be described is a
  route the reference would silently omit, which is the failure this item is
  about.
* **Currency** — the committed files are what the current code generates. A route
  added, renamed, re-documented or re-gated without regenerating them fails here
  rather than shipping a document that lies. `scripts/api_docs.py` is the fix, and
  CI runs `--check` for the same reason.
"""

import json
import os

import pytest

from backend.app import PUBLIC_ENDPOINTS, create_app
from backend.config import Config
from backend.utils.authz import ADMIN_BLUEPRINTS, ADMIN_ENDPOINTS, BLUEPRINT_MODULES
from backend.utils.openapi import (
    INDEX_BEGIN,
    INDEX_END,
    build_document,
    markdown_index,
    operations,
)

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DOCS = os.path.join(ROOT, 'docs')
OPENAPI_PATH = os.path.join(DOCS, 'openapi.json')
MARKDOWN_PATH = os.path.join(DOCS, 'API.md')

#: Flask's own static route is not part of the API.
NOT_API = {'static'}


class TestConfig(Config):
    SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    TESTING = True


@pytest.fixture(scope='module')
def app():
    return create_app(TestConfig)


@pytest.fixture(scope='module')
def document(app):
    return build_document(app)


@pytest.fixture(scope='module')
def rows(app):
    return operations(app)


def _endpoints(app):
    return {rule.endpoint for rule in app.url_map.iter_rules()} - NOT_API


# ---------------------------------------------------------------------------
# Coverage: every route the application answers is in the reference
# ---------------------------------------------------------------------------

def test_every_route_is_described(app, rows):
    described = {row['endpoint'] for row in rows}
    missing = _endpoints(app) - described

    assert not missing, f"These routes are not in the API reference: {sorted(missing)}"


def test_the_reference_describes_nothing_the_application_does_not_answer(app, rows):
    """A stale entry is the other half of the drift: a path that no longer exists."""
    assert {row['endpoint'] for row in rows} <= _endpoints(app)


def test_a_rule_with_two_methods_is_two_operations(app, rows):
    """`/api/customers` answers GET and POST, and they are not the same call."""
    customers = [row for row in rows if row['path'] == '/api/customers']

    assert {row['method'] for row in customers} == {'get', 'post'}
    assert len({row['endpoint'] for row in customers}) == 2


def test_every_operation_says_what_it_does(rows):
    """A route with no docstring gets a sentence from its method and path."""
    for row in rows:
        assert row['summary'].strip(), f"{row['method']} {row['path']} has no summary"


def test_every_operation_belongs_to_a_blueprint(rows):
    for row in rows:
        assert row['openapi']['tags'] == [row['blueprint']]


def test_path_parameters_are_described_and_typed(document):
    operation = document['paths']['/api/invoices/{id}']['get']
    parameter = next(item for item in operation['parameters'] if item['in'] == 'path')

    assert parameter['name'] == 'id'
    assert parameter['required'] is True
    assert parameter['schema'] == {'type': 'integer'}


def test_a_list_that_pages_says_so(document):
    """`?page`/`?per_page`/`?format=csv` are read by the handler, so they are listed."""
    operation = document['paths']['/api/invoices']['get']
    names = {item['name'] for item in operation['parameters'] if item['in'] == 'query'}

    assert {'page', 'per_page', 'format'} <= names


def test_a_route_that_does_not_page_does_not_claim_to(document):
    operation = document['paths']['/api/auth/me']['get']

    assert operation['parameters'] == []


# ---------------------------------------------------------------------------
# Who may call what: the reference repeats the rules the gate enforces
# ---------------------------------------------------------------------------

def test_a_public_route_asks_for_no_credential(document):
    operation = document['paths']['/api/setup/status']['get']

    assert operation['security'] == []
    assert '401' not in operation['responses']


def test_a_protected_route_asks_for_one(document):
    operation = document['paths']['/api/invoices']['get']

    assert operation['security'] == [{'bearerAuth': []}, {'apiKeyAuth': []}]
    assert '401' in operation['responses']


def test_the_public_list_is_the_gate_s_own_list(app, rows):
    """The document's `security` is read from `PUBLIC_ENDPOINTS`, not restated."""
    public = {row['endpoint'] for row in rows if not row['openapi']['security']}

    assert public == {endpoint for endpoint in _endpoints(app) if endpoint in PUBLIC_ENDPOINTS}


def test_an_administrator_route_says_it_is_one(document, rows):
    operation = document['paths']['/api/users']['get']

    assert operation['x-admin-only'] is True
    assert '403' in operation['responses']
    assert 'administrator' in operation['responses']['403']['description']

    admin_endpoints = {
        row['endpoint'] for row in rows
        if row['blueprint'] in ADMIN_BLUEPRINTS or row['endpoint'] in ADMIN_ENDPOINTS
    }
    marked = {row['endpoint'] for row in rows if row['openapi'].get('x-admin-only')}
    assert marked == admin_endpoints


def test_a_write_to_a_module_names_the_module(document):
    operation = document['paths']['/api/invoices/{id}/post']['post']

    assert operation['x-module'] == 'invoices'
    assert '403' in operation['responses']


def test_a_read_of_a_module_does_not_need_it(document):
    """Reads are never restricted: everyone signed in sees the whole ledger."""
    operation = document['paths']['/api/invoices']['get']

    assert operation['x-module'] == 'invoices'
    assert '403' not in operation['responses']


def test_every_gated_blueprint_is_marked_in_the_reference(rows):
    gated = {row['blueprint'] for row in rows if row['openapi'].get('x-module')}

    assert gated == set(BLUEPRINT_MODULES)


# ---------------------------------------------------------------------------
# The committed files are what the code generates
# ---------------------------------------------------------------------------

def test_the_committed_openapi_document_is_current(document):
    with open(OPENAPI_PATH, encoding='utf-8') as handle:
        committed = handle.read()

    expected = json.dumps(document, indent=2, ensure_ascii=False) + '\n'
    assert committed == expected, (
        "docs/openapi.json is out of date with the routes: "
        "run `python3 scripts/api_docs.py` and commit the result."
    )


def test_the_committed_index_is_current(app):
    """`docs/API.md`'s endpoint index is generated; the prose around it is not."""
    with open(MARKDOWN_PATH, encoding='utf-8') as handle:
        markdown = handle.read()

    generated = markdown_index(app)
    start = markdown.find(INDEX_BEGIN)
    end = markdown.find(INDEX_END)

    assert start != -1 and end > start, "docs/API.md has no generated endpoint index"
    assert markdown[start:end + len(INDEX_END)] == generated, (
        "the endpoint index in docs/API.md is out of date with the routes: "
        "run `python3 scripts/api_docs.py` and commit the result."
    )


def test_the_index_lists_every_operation(rows):
    with open(MARKDOWN_PATH, encoding='utf-8') as handle:
        markdown = handle.read()

    for row in rows:
        line = f"| `{row['method'].upper()}` | `{row['path']}` |"
        assert line in markdown, f"{row['method']} {row['path']} is missing from docs/API.md"


def test_generating_twice_gives_the_same_document(app):
    """A committed generated file is only checkable if generation is deterministic."""
    assert build_document(app) == build_document(app)


# ---------------------------------------------------------------------------
# The document is served
# ---------------------------------------------------------------------------

def test_the_document_is_served_without_a_credential(app, document):
    response = app.test_client().get('/api/openapi.json')

    assert response.status_code == 200
    assert response.get_json() == document


def test_the_document_names_the_api_it_describes(document):
    assert document['openapi'] == '3.1.0'
    assert document['info']['title'] == 'Surf Accounting API'
    assert document['info']['version'] == Config.APP_VERSION


def test_every_path_starts_with_a_slash(document):
    assert all(path.startswith('/') for path in document['paths'])


def test_no_two_operations_share_an_id(document):
    """`operationId` is the endpoint, so it is unique by construction — hold it."""
    ids = [
        operation['operationId']
        for path in document['paths'].values()
        for operation in path.values()
    ]

    assert len(ids) == len(set(ids))


def test_every_operation_answers_something(document):
    for path, operations_at_path in document['paths'].items():
        for method, operation in operations_at_path.items():
            assert '200' in operation['responses'], f"{method} {path} answers no 200"
