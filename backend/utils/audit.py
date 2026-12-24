"""The append-only audit trail (S-17).

The application could not answer "who created this invoice, who changed it and
when" for any record, and with unscoped API keys and MCP write tools in the
picture a write was not attributable at all. Two things fix that:

* **`AuditLog`** — one row per changed record, per flush, written from a single
  choke point (the SQLAlchemy `before_flush` hook below) so the REST API, the MCP
  tools, the services and the seed all produce the same record without any of
  them remembering to. Each row names the actor, the kind of credential, the API
  key when there was one, the entity and its id, the action, and the field-level
  before/after of what changed.
* **`AuthoredMixin`** — `created_by` / `updated_by` on the records a person
  actually edits (documents, payments, journal entries), so the answer is on the
  row itself for the common question and not only in the trail.

The trail is append-only in the strong sense: a flush that tries to change or
delete an `AuditLog` row is refused, and a data snapshot never replaces it (see
`transfer.bundle.SYSTEM_TABLES`). A record that an administrator can edit is not
evidence.

Nothing here may break a request. The hook runs inside the caller's transaction,
so an audit row lands exactly when the change does and disappears exactly when it
does, but a failure to *describe* a change is logged and skipped rather than
turning a good write into a 500.
"""

import contextvars
import json
import logging
import uuid
from decimal import Decimal

from flask import g, has_app_context, has_request_context, request
from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from ..extensions import db

logger = logging.getLogger(__name__)

#: Who is doing the work, for paths that have no Flask request of their own.
#: An MCP tool call runs inside its own app context (see
#: `mcp_server/utils/db.py`), so `g` is empty by the time the tool writes; a
#: context variable is inherited by the tool's context and by any worker thread
#: it is handed to, which is what makes an MCP write attributable.
_actor_context = contextvars.ContextVar('audit_actor_context', default=None)


def set_context(actor_name, credential='api-key', key_id=None, source=None):
    """Attribute the work of the current context to `actor_name`.

    Returns the token `reset_context` needs. Used by the MCP middleware, which
    authenticates a call before the tool that makes the change runs, and which
    is the only place that knows *which* tool is running.
    """
    return _actor_context.set({
        'actor': actor_name,
        'credential': credential,
        'api_key_id': key_id,
        'source': source,
    })


def reset_context(token):
    """Undo `set_context`."""
    if token is not None:
        _actor_context.reset(token)


#: Fields whose value is never written to the trail, even as a hash.
REDACTED_FIELDS = frozenset({
    'password_hash',
    'reset_token_hash',
    'reset_token',
    'key_hash',
    'token_version',
    # A working second factor is a credential: a TOTP secret in the trail is a
    # second factor an administrator reading the trail could use, and the recovery
    # codes are passwords by another name (M-17).
    'mfa_secret',
    'mfa_recovery_codes',
})

#: Bookkeeping columns that are not a change worth a row of their own.
IGNORED_FIELDS = frozenset({'updated_at', 'last_used_at', 'last_login_at'})

#: Redaction marker, so the trail shows *that* a secret changed.
REDACTED = '[redacted]'


class AuthoredMixin:
    """`created_by` / `updated_by` for the records a person edits.

    Plain strings rather than foreign keys: an audit column has to survive the
    user being deleted, and an actor is a username or `api-key:<id>` depending on
    which credential made the request.
    """

    created_by = db.Column(db.String(120), nullable=True)
    updated_by = db.Column(db.String(120), nullable=True)


def actor():
    """Who is making this request, as a string.

    Understands both credentials the API accepts: a JWT (the username) and an
    API key (`api-key:<user id>`). Falls back to `system` for work that no
    request is behind — a seed, a CLI script, a migration.
    """
    scoped = _actor_context.get()
    if scoped and scoped.get('actor'):
        return scoped['actor']

    if not has_app_context():
        return 'system'

    if getattr(g, 'audit_actor', None):
        return g.audit_actor

    try:
        from .identity import current_actor

        return current_actor()
    except Exception:  # pragma: no cover - defensive, an actor is never worth a failure
        return 'system'


def credential_type():
    """`jwt`, `api-key` or `system`, matching `actor()`."""
    scoped = _actor_context.get()
    if scoped and scoped.get('credential'):
        return scoped['credential']

    if getattr(g, 'credential_type', None):
        return g.credential_type
    return 'system'


def api_key_id():
    """The id of the API key that made this request, when there was one."""
    scoped = _actor_context.get()
    if scoped and scoped.get('api_key_id') is not None:
        return scoped['api_key_id']

    return getattr(g, 'api_key_id', None)


def request_metadata():
    """The request context a trail row records, when there is a request.

    A path that runs outside a request — an MCP tool call, a CLI script — gets
    the surface from the audit context instead, which is the only thing that
    knows which tool made the change.
    """
    scoped = _actor_context.get()
    source = scoped.get('source') if scoped else None

    if not has_request_context():
        return {'source': source or 'system'}

    return {
        'request_id': getattr(g, 'request_id', None),
        'source': source or 'api',
        'method': request.method,
        'path': request.path,
        'ip': request.headers.get('X-Real-IP') or request.remote_addr,
    }


def _json_default(value):
    if isinstance(value, Decimal):
        return str(value)
    if hasattr(value, 'isoformat'):
        return value.isoformat()
    return str(value)


def record(action, entity, entity_id=None, changes=None, actor_name=None,
           commit=False):
    """Write one audit row directly.

    The ORM hook below covers every change made through a model instance; this
    function exists for the writes that bypass the ORM on purpose — the data
    transfer import inserts rows through Core statements, so it has to say what
    it did itself.
    """
    from ..models.audit import AuditLog

    try:
        entry = AuditLog(
            actor=actor_name or actor(),
            credential=credential_type(),
            api_key_id=api_key_id(),
            action=action,
            entity=entity,
            entity_id=None if entity_id is None else str(entity_id),
            changes=json.dumps(changes, default=_json_default) if changes else None,
            **request_metadata(),
        )
        db.session.add(entry)
        if commit:
            db.session.commit()
        return entry
    except Exception:  # pragma: no cover - an audit failure must not fail the write
        logger.exception("Could not record an audit entry for %s %s", action, entity)
        return None


def describe_changes(instance):
    """Field-level `{field: [old, new]}` for everything that actually changed."""
    changes = {}
    state = inspect(instance)
    for attribute in state.mapper.column_attrs:
        name = attribute.key
        history = state.attrs[name].history
        if not history.has_changes():
            continue
        if name in IGNORED_FIELDS:
            continue

        old = history.deleted[0] if history.deleted else None
        new = history.added[0] if history.added else None
        if old == new:
            continue

        if name in REDACTED_FIELDS:
            changes[name] = [REDACTED, REDACTED] if old is not None else [None, REDACTED]
        else:
            changes[name] = [old, new]
    return changes


def describe_removal(instance):
    """`{field: [value, None]}` for a row that is about to be deleted.

    A delete leaves no attribute history — the row simply stops existing — so
    the trail records what was removed instead. Without it the trail would say
    "somebody deleted customer 7" and nothing about which customer.
    """
    changes = {}
    state = inspect(instance)
    for attribute in state.mapper.column_attrs:
        name = attribute.key
        if name in IGNORED_FIELDS:
            continue
        value = getattr(instance, name, None)
        if name in REDACTED_FIELDS:
            changes[name] = [REDACTED, None]
        else:
            changes[name] = [value, None]
    return changes


def _entity_id(instance):
    return getattr(instance, 'id', None)


def _is_audit_row(instance):
    from ..models.audit import AuditLog

    return isinstance(instance, AuditLog)


def _apply_author_columns(instance, who, action):
    """Stamp `created_by` / `updated_by` on a record that carries them."""
    if not isinstance(instance, AuthoredMixin):
        return
    if action == 'insert' and not instance.created_by:
        instance.created_by = who
    instance.updated_by = who


def new_request_id():
    """A short id that ties every trail row of one request together."""
    return uuid.uuid4().hex[:12]


@event.listens_for(Session, 'before_flush')
def _audit_before_flush(session, flush_context, instances):
    """Record every model change of this flush, from one place.

    Runs before the flush, so the objects still hold their pre-flush values and
    `attribute.history` is complete. The rows are added to the same session and
    therefore land in the same transaction as the change they describe.
    """
    # A previous flush that failed leaves stale pairs behind.
    session.info.pop('audit_pending', None)

    # The trail is append-only: an update or a delete of an existing row is
    # refused here rather than quietly recorded as history of history. Rows this
    # hook created itself are exempt — stamping their id after the flush marks
    # them dirty, and that is the hook's own bookkeeping, not an edit.
    for instance in list(session.dirty) + list(session.deleted):
        if _is_audit_row(instance) and not getattr(instance, '_audit_own', False):
            raise ValueError(
                "The audit trail is append-only. An audit entry cannot be edited "
                "or deleted."
            )

    who = actor()
    stampable = []  # (audit row, instance) whose id is only known after the flush

    try:
        for instance in list(session.new):
            if _is_audit_row(instance):
                continue
            _apply_author_columns(instance, who, 'insert')
            changes = describe_changes(instance)
            row = _build_row('insert', instance, changes)
            if row is not None:
                session.add(row)
                stampable.append((row, instance))

        for instance in list(session.dirty):
            if _is_audit_row(instance):
                continue
            changes = describe_changes(instance)
            if not changes:
                continue
            _apply_author_columns(instance, who, 'update')
            row = _build_row('update', instance, changes)
            if row is not None:
                session.add(row)

        for instance in list(session.deleted):
            changes = describe_removal(instance)
            row = _build_row('delete', instance, changes)
            if row is not None:
                session.add(row)
    except Exception:  # pragma: no cover - see the module docstring
        logger.exception("Could not describe a change for the audit trail")
        stampable = []

    session.info['audit_pending'] = stampable


def _build_row(action, instance, changes):
    from ..models.audit import AuditLog

    try:
        table = instance.__tablename__
    except AttributeError:  # pragma: no cover - not a mapped class
        return None

    metadata = request_metadata()
    row = AuditLog(
        actor=actor(),
        credential=credential_type(),
        api_key_id=api_key_id(),
        action=action,
        entity=table,
        entity_id=None if _entity_id(instance) is None else str(_entity_id(instance)),
        changes=json.dumps(changes, default=_json_default) if changes else None,
        **metadata,
    )
    # Marks the row as this hook's own, so the append-only guard lets the
    # post-flush id stamping through (see `_audit_before_flush`).
    row._audit_own = True
    return row


@event.listens_for(Session, 'after_flush_postexec')
def _audit_after_flush(session, flush_context):
    """Fill in the id of a row that was inserted by the flush we just described."""
    for row, instance in session.info.pop('audit_pending', []):
        if row.entity_id is None:
            identifier = _entity_id(instance)
            if identifier is not None:
                row.entity_id = str(identifier)


@event.listens_for(Session, 'after_rollback')
def _audit_after_rollback(session):
    session.info.pop('audit_pending', None)


@event.listens_for(Session, 'after_soft_rollback')
def _audit_after_soft_rollback(session, previous_transaction):
    session.info.pop('audit_pending', None)
