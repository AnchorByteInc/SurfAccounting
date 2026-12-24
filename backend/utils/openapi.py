"""The API reference, generated from the routes instead of written beside them (M-19).

`docs/API.md` was a hand-written list that had already drifted: it documented a
`409` no endpoint returned, and it omitted whole areas of the API — bank accounts,
vendor payments, journals, API keys, accounting periods, cash flow, A/R and A/P
aging, the integrity check, credit notes, quotes, purchase orders, recurring
documents, dunning, the audit trail, attachments and the reconciliations. Nothing
could notice, because the document and the code were two lists kept by hand and
only one of them was read.

So the reference is now **derived**, and there is nothing to keep in step:

* `build_document(app)` walks the application's own `url_map` and answers an
  OpenAPI 3.1 document — every route, its path parameters, the credential it
  needs, the role and module that may write it, and the view's own docstring as
  the description;
* `operations(app)` is the same walk as a flat list, which is what the markdown
  reference and the test that holds both of them are built from;
* `scripts/api_docs.py` writes `docs/openapi.json` and the endpoint index inside
  `docs/API.md`, and `tests/test_api_docs.py` fails when either is stale.

**What is derived and what is not.** A path, a method, a path parameter, whether
a credential is needed, which role or module may write, and the list parameters a
handler actually reads are all facts about the code, so they are read from it. A
*summary* is the first line of the view function's docstring — the sentence the
person who wrote the route already wrote — and a route with no docstring falls
back to a sentence generated from its method and its path (`GET /api/customers` →
"List customers"), so the document never has a blank row. Request and response
*bodies* are not derived: this application validates a payload with a marshmallow
schema inside a handler, and guessing which schema a route loads from outside it
would be exactly the hand-maintained guess this module exists to remove. The
document therefore describes the contract's structure and its controls, and the
handler's docstring — which lives next to the validation it describes — carries
the payload.

Two extensions describe the parts of a route that are not in OpenAPI:
`x-admin-only` (an administrator's own session, never an API key) and
`x-module` (the write module a member needs, M-11). A client that only wants to
know whether a token will do can read `security`; a client that wants to explain a
`403` can read those.
"""

import ast
import inspect
import re

from flask import jsonify

from .authz import WRITE_MODULES, is_admin_only, module_for

#: The markers the generated endpoint index sits between in `docs/API.md`.
INDEX_BEGIN = '<!-- endpoints:begin -->'
INDEX_END = '<!-- endpoints:end -->'

#: A werkzeug route converter: `<int:id>`, `<path:filename>`, `<kind>`.
_CONVERTER = re.compile(r'<(?:(?P<converter>\w+):)?(?P<name>\w+)>')

#: The order methods are listed in, so a path with several of them always comes
#: out the same way round.
_METHOD_ORDER = ('get', 'post', 'put', 'patch', 'delete')

#: What a route parameter's type is in OpenAPI, by werkzeug converter.
_PARAMETER_TYPES = {
    'int': 'integer',
    'float': 'number',
    'path': 'string',
    'string': 'string',
    'uuid': 'string',
}

#: The error envelope every handler answers with (`app.register_error_handlers`).
_ERROR_SCHEMA = {
    'type': 'object',
    'properties': {
        'msg': {'type': 'string'},
        'message': {'type': 'string'},
        'error': {'type': 'string'},
        'request_id': {'type': 'string'},
    },
}

#: The sentence a client author needs before reading any operation.
_API_DESCRIPTION = (
    "A single-organisation bookkeeping API. Every amount is a decimal string in the "
    "currency the document is denominated in, every write is authorised against the "
    "caller's role and write modules, and every change is recorded in the audit trail. "
    "A list answers `{items, total, pages, current_page, per_page}` (or a bare array, "
    "where the route says so); `?page` and `?per_page` are bounded, and `?format=csv` "
    "on a list answers with the file instead, built from the same filter. Errors are "
    "`{msg, message, error}` with the HTTP status that describes them."
)

#: What each error status means here, in the words a client needs.
_ERROR_RESPONSES = {
    '400': "The payload or the query string was refused. `error` is `validation_error`.",
    '401': "No credential, an expired one, or a session that has ended.",
    '403': "The credential is valid but may not do this: `admin_required`, `module_required` or `scope_required`.",
    '404': "No such record on this installation.",
    '409': "The change conflicts with the data — a duplicate, a record in use, or a snapshot that cannot be applied.",
    '413': "The upload is larger than the request limit.",
}


def register_api_docs(app):
    """Serve the generated document at `/api/openapi.json` (public).

    Public because it describes the API's shape and nothing else: no record, no
    setting and no credential appears in it, and a client author cannot be asked
    to sign in before reading which header to sign in with. It is listed in
    `app.PUBLIC_ENDPOINTS` for the same reason `/health` is.
    """

    @app.get('/api/openapi.json')
    def openapi_document():
        """The OpenAPI 3.1 description of this API, generated from its own routes."""
        return jsonify(build_document(app))


def build_document(app):
    """The whole API as one OpenAPI 3.1 document, in a stable order."""
    paths = {}
    for operation in operations(app):
        paths.setdefault(operation['path'], {})[operation['method']] = operation['openapi']

    return {
        'openapi': '3.1.0',
        'info': {
            'title': 'Surf Accounting API',
            'version': app.config.get('APP_VERSION') or 'unknown',
            'description': _API_DESCRIPTION,
        },
        'servers': [{'url': '/', 'description': 'The origin the SPA is served from.'}],
        'tags': _tags(app),
        'paths': paths,
        'components': {
            'securitySchemes': _security_schemes(),
            'schemas': {'Error': _ERROR_SCHEMA},
        },
    }


def operations(app):
    """Every route as a flat row: path, method, what it does and what it needs.

    One row per method rather than per rule, because that is the unit the
    reference lists and the unit a client calls. Sorted by path and then by
    method, so two runs of the generator over the same code agree byte for byte —
    which is what lets `docs/openapi.json` be committed and checked.
    """
    rows = []
    for rule in app.url_map.iter_rules():
        if rule.endpoint in _IGNORED_ENDPOINTS:
            continue

        view = app.view_functions.get(rule.endpoint)
        if view is None:
            continue

        path = _path(rule)
        access = _access(rule.endpoint, rule.methods, app)
        description = _description(view)
        parameters = _parameters(rule, view)

        for method in _methods(rule):
            # Per method, not per rule: one rule can answer several, and "List
            # customers" is only true of one of them.
            summary = _summary(view, rule, method)
            rows.append({
                'path': path,
                'method': method,
                'endpoint': rule.endpoint,
                'blueprint': rule.endpoint.rsplit('.', 1)[0],
                'summary': summary,
                'description': description,
                'parameters': parameters,
                'access': access,
                'openapi': _operation(method, rule, access, summary, description, parameters),
            })

    return sorted(rows, key=lambda row: (row['path'], _method_rank(row['method'])))


#: Flask's own static route is not part of the API.
_IGNORED_ENDPOINTS = frozenset({'static'})


def _methods(rule):
    """The methods a rule answers, in a stable order."""
    return sorted(
        (method.lower() for method in rule.methods if method not in ('HEAD', 'OPTIONS')),
        key=_method_rank,
    )


def _method_rank(method):
    return _METHOD_ORDER.index(method) if method in _METHOD_ORDER else len(_METHOD_ORDER)


def _path(rule):
    """The route as an OpenAPI path: `<int:id>` becomes `{id}`."""
    return _CONVERTER.sub(lambda match: f"{{{match.group('name')}}}", rule.rule)


def _parameters(rule, view):
    """The path parameters a rule declares, then the query parameters it reads.

    Path parameters are structural. Query parameters are not: this application
    reads them one at a time with `request.args`, so the only honest way to know
    which ones a handler takes is to look at the handler — a call to
    `utils.query.pagination_args` means the list takes `page` and `per_page`, and
    a call to `utils.export.export_requested` means it takes `?format=csv`. The
    scan is best effort: a handler built at run time simply gets no query
    parameters listed, and its docstring still describes them.
    """
    parameters = []
    for match in _CONVERTER.finditer(rule.rule):
        converter = match.group('converter') or 'string'
        parameters.append({
            'name': match.group('name'),
            'in': 'path',
            'required': True,
            'schema': {'type': _PARAMETER_TYPES.get(converter, 'string')},
        })

    called = _called_names(view)
    if called & _PAGING_CALLS:
        parameters.append({
            'name': 'page',
            'in': 'query',
            'required': False,
            'schema': {'type': 'integer', 'minimum': 1, 'default': 1},
            'description': 'Which page of the list to answer, 1-based.',
        })
        parameters.append({
            'name': 'per_page',
            'in': 'query',
            'required': False,
            'schema': {'type': 'integer', 'minimum': 1, 'maximum': 200, 'default': 10},
            'description': (
                'How many rows a page holds. A missing, unparsable or non-positive '
                'value is the default page, and anything above the ceiling is the '
                'ceiling (Q-01).'
            ),
        })
    if called & _EXPORT_CALLS:
        parameters.append({
            'name': 'format',
            'in': 'query',
            'required': False,
            'schema': {'type': 'string', 'enum': ['json', 'csv']},
            'description': (
                '`csv` answers with the whole filtered list as a file instead of a '
                'page, bounded by the export row cap (M-22).'
            ),
        })

    return parameters


#: The helpers in `utils.query` that mean a list takes `?page`/`?per_page`.
_PAGING_CALLS = frozenset({'pagination_args', 'pagination_body', 'paginated'})

#: The helpers that mean a list takes `?format=csv`. `paginated` is one of them:
#: it is the helper that answers the export itself.
_EXPORT_CALLS = frozenset({'export_requested', 'paginated'})


def _called_names(view):
    """The names a handler calls, read from its source.

    `inspect.getsource` is only available for a function defined in a file, which
    every handler here is; a handler it cannot read is documented without the
    query parameters it reads, rather than with a guess.
    """
    try:
        tree = ast.parse(inspect.getsource(view))
    except (OSError, TypeError, SyntaxError, IndentationError):
        return set()

    return {
        node.func.id
        for node in ast.walk(tree)
        if isinstance(node, ast.Call) and isinstance(node.func, ast.Name)
    }


def _access(endpoint, methods, app):
    """Who may call a route: public, administrator, or a signed-in member.

    The rules come from `utils.authz`, which is the same data the request gate
    applies, so the document cannot describe an authorisation the application does
    not enforce.
    """
    # Imported here because `backend/app.py` imports this module and defines both
    # sets: reading them at call time keeps the import one-way.
    from ..app import PUBLIC_ENDPOINTS, REFRESH_TOKEN_ENDPOINTS

    blueprint = endpoint.rsplit('.', 1)[0]
    if endpoint in PUBLIC_ENDPOINTS:
        return {'kind': 'public'}

    if endpoint in REFRESH_TOKEN_ENDPOINTS:
        return {'kind': 'refresh-token'}

    if is_admin_only(endpoint, blueprint):
        return {'kind': 'admin'}

    module = module_for(blueprint)
    return {
        'kind': 'member',
        'module': module,
        # A module only gates *writes*: everyone signed in reads the whole ledger.
        'module_label': WRITE_MODULES.get(module),
        'writes': bool(methods - {'GET', 'HEAD', 'OPTIONS'}),
    }


def access_label(method, access):
    """One phrase saying who may call an operation, for the markdown index."""
    if access['kind'] == 'public':
        return 'public'
    if access['kind'] == 'refresh-token':
        return 'refresh token'
    if access['kind'] == 'admin':
        return 'administrator session'

    if access.get('module') and method in ('post', 'put', 'patch', 'delete'):
        return (
            f"member with the `{access['module']}` module, "
            "or a key with `write`"
        )
    if method in ('post', 'put', 'patch', 'delete'):
        return 'signed in, or a key with `write`'
    return 'signed in'


def markdown_index(app):
    """The endpoint index, grouped by the blueprint each route belongs to.

    Returned between its two markers so the caller can splice it into
    `docs/API.md` without knowing where it goes: the prose above and below it is
    hand-written, and only this section is generated.
    """
    rows = operations(app)
    by_tag = {}
    for row in rows:
        by_tag.setdefault(row['blueprint'], []).append(row)

    lines = [
        INDEX_BEGIN,
        '',
        f'Every route this application answers, generated from its own route table: '
        f'{len(rows)} operations on {len(by_tag)} blueprints. Do not edit this section by '
        'hand — run `python3 scripts/api_docs.py`, which is also what CI checks '
        '(M-19).',
        '',
    ]

    for tag in sorted(by_tag):
        lines.append(f'### `{tag}`')
        lines.append('')
        lines.append('| Method | Path | What it does | Who may call it |')
        lines.append('| --- | --- | --- | --- |')
        for row in by_tag[tag]:
            lines.append(
                f"| `{row['method'].upper()}` | `{row['path']}` | "
                f"{_cell(row['summary'])} | {access_label(row['method'], row['access'])} |"
            )
        lines.append('')

    lines.append(INDEX_END)
    return '\n'.join(lines)


def _cell(text):
    """A table cell: a pipe would end the column, and a newline would end the row."""
    return ' '.join(str(text).split()).replace('|', '\\|')


def _security(access):
    """The security requirement list for an operation.

    A public route has none. Everything else takes either credential: a JWT on
    `Authorization: Bearer`, or an API key, which is accepted on the same header
    (and still on `X-API-Key` for integrations written before it was).
    """
    if access['kind'] == 'public':
        return []
    return [{'bearerAuth': []}, {'apiKeyAuth': []}]


def _security_schemes():
    return {
        'bearerAuth': {
            'type': 'http',
            'scheme': 'bearer',
            'bearerFormat': 'JWT',
            'description': (
                'An access token from `POST /api/auth/login`, or a refresh token on '
                'the one endpoint that takes one. An API key created in the '
                'application (`sk_…`) is also accepted on this header.'
            ),
        },
        'apiKeyAuth': {
            'type': 'apiKey',
            'in': 'header',
            'name': 'X-API-Key',
            'description': (
                'The same API key, on the header integrations used before it moved '
                'to `Authorization`. A key is `read` unless it was created with '
                '`write`, and it always expires.'
            ),
        },
    }


def _operation(method, rule, access, summary, description, parameters):
    """One operation object: what it does, who may call it, what it answers."""
    operation = {
        'operationId': rule.endpoint,
        'summary': summary,
        'tags': [rule.endpoint.rsplit('.', 1)[0]],
        'security': _security(access),
        'parameters': parameters,
        'responses': _responses(method, rule, access),
    }
    if description:
        operation['description'] = description

    if access['kind'] == 'admin':
        operation['x-admin-only'] = True
    if access.get('module'):
        operation['x-module'] = access['module']

    return operation


def _responses(method, rule, access):
    """The statuses a caller has to handle, from what the gate already enforces."""
    responses = {'200': {'description': 'The request succeeded.'}}

    if access['kind'] != 'public':
        responses['401'] = {
            'description': _ERROR_RESPONSES['401'],
            'content': _error_content(),
        }

    if access['kind'] == 'admin':
        responses['403'] = {
            'description': (
                'An administrator signed in with their own session is required: '
                '`403 admin_required`. An API key is refused here even when an '
                'administrator minted it.'
            ),
            'content': _error_content(),
        }
    elif access['kind'] == 'member' and method not in ('get', 'head', 'options'):
        responses['403'] = {
            'description': (
                'A member without write rights on the module this route belongs to, '
                'or a read-only API key: `403 module_required` / `403 scope_required`.'
            ),
            'content': _error_content(),
        }

    if method in ('post', 'put', 'patch'):
        responses['400'] = {
            'description': _ERROR_RESPONSES['400'],
            'content': _error_content(),
        }
    if _CONVERTER.search(rule.rule):
        responses['404'] = {
            'description': _ERROR_RESPONSES['404'],
            'content': _error_content(),
        }
    if method == 'delete' or method in ('post', 'put', 'patch'):
        responses['409'] = {
            'description': _ERROR_RESPONSES['409'],
            'content': _error_content(),
        }
    if method in ('post', 'put'):
        responses['413'] = {
            'description': _ERROR_RESPONSES['413'],
            'content': _error_content(),
        }

    return responses


def _error_content():
    return {'application/json': {'schema': {'$ref': '#/components/schemas/Error'}}}


def _summary(view, rule, method):
    """The view's own first line, or a sentence generated from the route.

    The docstring wins because it is written by the person who knows what the
    route is for, and it lives in the same file as the validation it describes, so
    it is updated by whoever changes the route. The fallback exists so that a
    route nobody has written a sentence for still appears in the reference with
    something true about it rather than a blank cell.
    """
    doc = inspect.getdoc(view)
    if doc:
        first = doc.strip().splitlines()[0].strip()
        if first:
            return first
    return _generated_summary(rule, method)


def _description(view):
    """The rest of the docstring, or `None` when the first line is all there is."""
    doc = inspect.getdoc(view)
    if not doc:
        return None

    lines = doc.strip().splitlines()[1:]
    remainder = '\n'.join(lines).strip()
    return remainder or None


def _generated_summary(rule, method):
    """`GET /api/customers` → "List customers", from the method and the path."""
    segments = [
        segment for segment in rule.rule.split('/') if segment and not segment.startswith('<')
    ]
    resource = segments[-1] if segments else 'record'
    ends_with_parameter = bool(_CONVERTER.search(rule.rule.rsplit('/', 1)[-1]))
    action_route = len(segments) > 2 and not ends_with_parameter and segments[0] == 'api'

    if action_route:
        # `/api/invoices/<id>/post` is not a create: the last segment names what
        # the call does, so the sentence is that verb against the resource.
        if resource == 'status':
            # The per-blueprint status stubs answer one sentence each; naming the
            # resource is the only true thing to say about them.
            return f"Whether the {_plural(segments[-2])} routes are answering"
        action = resource.replace('-', ' ').replace('_', ' ')
        return f"{action.capitalize()} {_singular(segments[-2])}"

    if ends_with_parameter:
        return f"{_ITEM_VERBS.get(method, method.upper())} {_singular(resource)}"

    noun = _plural(resource) if method == 'get' else _singular(resource)
    return f"{_COLLECTION_VERBS.get(method, method.upper())} {noun}"


#: What a route on a collection, or on one record, is when nobody wrote it down.
_COLLECTION_VERBS = {'get': 'List', 'post': 'Create', 'put': 'Replace', 'delete': 'Delete'}
_ITEM_VERBS = {'get': 'Get one', 'post': 'Create', 'put': 'Update', 'delete': 'Delete'}


def _singular(resource):
    resource = resource.replace('_', ' ').replace('-', ' ')
    return resource[:-1] if resource.endswith('s') else resource


def _plural(resource):
    resource = resource.replace('_', ' ').replace('-', ' ')
    return resource if resource.endswith('s') else f'{resource}s'


def _tags(app):
    """One tag per blueprint, described by the docstring of the package it is in."""
    tags = {}
    for row in operations(app):
        blueprint = row['blueprint']
        if blueprint in tags:
            continue
        view = app.view_functions.get(row['endpoint'])
        module = inspect.getmodule(view) if view else None
        description = _first_line(module.__doc__) if module else None
        tags[blueprint] = {'name': blueprint}
        if description:
            tags[blueprint]['description'] = description

    return [tags[name] for name in sorted(tags)]


def _first_line(text):
    """The first sentence-ish line of a docstring, whitespace normalised."""
    if not text:
        return None
    first = inspect.cleandoc(text).strip().splitlines()[0].strip()
    return first or None
