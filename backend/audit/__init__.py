"""Reading the audit trail (M-12).

`audit_log` has been written since S-17 — every change, with the actor, the
credential, the API key and the field-level before/after — but nothing read it:
it was a table an operator queried with `sqlite3`. This blueprint is the read
side, and it is administrator-only, because the trail names who changed what and
that is not something every member needs to browse.

Three routes, and the shape of each follows from what the screen has to answer:

* ``GET /audit-log`` — one page of entries, newest first. "Who changed this
  invoice, when, and from what to what" is a question about a *record*, so the
  filters that identify one (`entity` + `entity_id`) are as important as the
  actor and the date range.
* ``GET /audit-log/<id>`` — a single entry, for a detail panel or a permalink.
* ``GET /audit-log/facets`` — the distinct actors, entities, actions and sources
  that are actually in the table, so a filter dropdown offers what exists. A
  hard-coded list of entity names would be a second copy of the model layer, and
  it would go stale the first time a blueprint was added; asking the table
  cannot.

Two decisions are worth stating because they look like details:

* **The identifier filters match exactly; only ``q`` searches loosely.** The
  facets endpoint hands the screen the exact value to filter on, so a dropdown
  selection that arrived back as a substring match would return rows the person
  did not pick — and "the entity ``bill``" must not also return ``bills``.
  Free-text search is what ``q`` is for, and it covers ``changes`` as well as
  ``path``, so a value can be found by something that appears nowhere else: not
  in the actor, not in the entity, only inside the before/after JSON.
* **``per_page`` is clamped rather than trusted (Q-01).** The other list routes
  treat ``per_page=0`` as "no pagination" and hand back the whole table, which
  on the audit trail is the entire history of the installation in one response.
  Here the page size is bounded at both ends, so the endpoint cannot be made to
  serialise a database, and ``pages`` reports the page size that was used rather
  than the one that was asked for.
"""

from datetime import datetime, time, timedelta

from flask import Blueprint, jsonify, request

from ..extensions import db
from ..models.audit import AuditLog
from ..utils.validation import parse_date

audit_bp = Blueprint('audit', __name__)

#: How many entries a page holds when the caller does not say.
DEFAULT_PER_PAGE = 25
#: The largest page this endpoint will serve, whatever was asked for (Q-01).
MAX_PER_PAGE = 200
#: How many distinct values a facet lists. A dropdown that offered more would not
#: be a dropdown; 200 is far beyond the number of tables or actors an installation
#: of this size has, so the cap only bites on a pathologically large trail.
FACET_LIMIT = 200


def _exact_filter(query, column, parameter):
    """Apply ``?parameter=value`` as an exact match, when it was supplied."""
    value = (request.args.get(parameter) or '').strip()
    if value:
        query = query.filter(column == value)
    return query


def _text_search(query, term):
    """Narrow to entries whose recorded change or request path contains `term`.

    ``changes`` is the JSON of the before/after and ``path`` is the route the
    change came through; between them they hold the values a person would search
    for. This is the one filter that is deliberately loose, so it is ``ilike``
    on both rather than an equality test on either.
    """
    pattern = f'%{term}%'
    return query.filter(AuditLog.changes.ilike(pattern) | AuditLog.path.ilike(pattern))


def _date_bounds():
    """The half-open datetime range the `start_date`/`end_date` arguments mean.

    `created_at` is a datetime and the arguments are dates, so an inclusive
    ``end_date`` has to run to the *end* of that day: comparing ``created_at <=
    end_date`` would compare against midnight and silently drop everything
    recorded after 00:00 on the last day of the range — the day a person most
    likely asked about. The range is therefore half-open (``>= start``, ``<
    end + 1 day``), which is inclusive of both dates as asked and needs no
    end-of-day arithmetic that a sub-second timestamp could slip through.

    Raises `ValueError` for a value that is not an ISO date, which the route
    answers as a 400 rather than ignoring: a filter that was silently dropped
    would answer with more than was asked for and look like a correct result.
    """
    start_date = parse_date(request.args.get('start_date'), 'start_date')
    end_date = parse_date(request.args.get('end_date'), 'end_date')

    lower = datetime.combine(start_date, time.min) if start_date else None
    upper = datetime.combine(end_date + timedelta(days=1), time.min) if end_date else None
    return lower, upper


def _page_arguments():
    """The page and the page size, both bounded so neither can be absurd.

    `per_page=0` is clamped *up* to one rather than read as "no pagination", which
    is what the other list routes do with it: there, zero means "give me the whole
    table", and on this table that is every change ever recorded.
    """
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', DEFAULT_PER_PAGE, type=int)

    if page is None:
        page = 1
    if per_page is None:
        per_page = DEFAULT_PER_PAGE

    return max(page, 1), min(max(per_page, 1), MAX_PER_PAGE)


@audit_bp.route('/audit-log', methods=['GET'])
def list_audit_log():
    """One page of the trail, newest first.

    Ordered by ``created_at`` descending with the id as the tie-break. The
    tie-break is not cosmetic: several rows of one request are written in the
    same second, so without it the database is free to order them differently
    between two requests, and page 2 would repeat a row page 1 had already
    shown.
    """
    try:
        lower, upper = _date_bounds()
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    query = AuditLog.query
    query = _exact_filter(query, AuditLog.actor, 'actor')
    query = _exact_filter(query, AuditLog.entity, 'entity')
    query = _exact_filter(query, AuditLog.entity_id, 'entity_id')
    query = _exact_filter(query, AuditLog.action, 'action')
    query = _exact_filter(query, AuditLog.request_id, 'request_id')
    query = _exact_filter(query, AuditLog.source, 'source')

    if lower is not None:
        query = query.filter(AuditLog.created_at >= lower)
    if upper is not None:
        query = query.filter(AuditLog.created_at < upper)

    term = (request.args.get('q') or '').strip()
    if term:
        query = _text_search(query, term)

    query = query.order_by(AuditLog.created_at.desc(), AuditLog.id.desc())

    page, per_page = _page_arguments()
    pagination = query.paginate(page=page, per_page=per_page, error_out=False)

    return jsonify({
        "entries": [entry.to_dict() for entry in pagination.items],
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page,
    }), 200


@audit_bp.route('/audit-log/facets', methods=['GET'])
def audit_log_facets():
    """The filter values the trail actually contains, sorted and capped.

    Read from the table rather than from a list in the code: a new blueprint, a
    new MCP tool or a renamed action shows up in the screen's dropdowns without
    anyone remembering to update them, and a value that no longer occurs stops
    being offered. NULL is skipped — a row with no source is not a filter choice.
    """
    return jsonify({
        "actors": _facet_values(AuditLog.actor),
        "entities": _facet_values(AuditLog.entity),
        "actions": _facet_values(AuditLog.action),
        "sources": _facet_values(AuditLog.source),
    }), 200


@audit_bp.route('/audit-log/<int:id>', methods=['GET'])
def get_audit_entry(id):
    """One entry. The trail is append-only, so an id that resolved once always does."""
    entry = db.get_or_404(AuditLog, id)
    return jsonify(entry.to_dict()), 200


def _facet_values(column):
    """The distinct non-null values of `column`, sorted, at most `FACET_LIMIT`."""
    rows = (
        db.session.query(column)
        .filter(column.isnot(None))
        .distinct()
        .order_by(column)
        .limit(FACET_LIMIT)
        .all()
    )
    return [value for (value,) in rows]
