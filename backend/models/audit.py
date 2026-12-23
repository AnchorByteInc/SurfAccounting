import contextlib
import json

from backend.extensions import db

from .base import BaseModel


class AuditLog(db.Model, BaseModel):
    """One changed record: who, what, and the before/after of each field (S-17).

    Rows are written by `utils.audit`, which hooks the session's `before_flush`
    so every write path — the REST API, the MCP tools, the services, the seed —
    produces the same record. The table is append-only: `utils.audit` refuses a
    flush that edits or deletes a row, and a data snapshot never replaces it.
    """

    __tablename__ = 'audit_log'

    #: The username, or `api-key:<user id>` for an API-key write, or `system`.
    actor = db.Column(db.String(120), nullable=False, index=True)
    #: `jwt`, `api-key`, `system`, or `none` for a request that carried no
    #: credential at all — the setup screen and the sign-in form.
    credential = db.Column(db.String(20), nullable=False, default='system')
    #: The key that made the request, when an API key did.
    api_key_id = db.Column(db.Integer, nullable=True, index=True)

    #: `insert`, `update`, `delete` or a named action such as `import`.
    action = db.Column(db.String(20), nullable=False, index=True)
    #: The table the change was in, and the primary key of the row.
    entity = db.Column(db.String(60), nullable=False, index=True)
    entity_id = db.Column(db.String(40), nullable=True)

    #: JSON `{field: [old, new]}`. Secrets are recorded as `[redacted]`.
    changes = db.Column(db.Text, nullable=True)

    #: Request correlation, so the rows of one request can be read together.
    request_id = db.Column(db.String(40), nullable=True, index=True)
    #: The surface the change came through: `api` for a REST request,
    #: `mcp:<tool>` for an MCP tool call, `cli` for a script. A tool name is the
    #: answer to "which of the forty tools did this?", and no request path gives
    #: it (S-08).
    source = db.Column(db.String(60), nullable=True)
    method = db.Column(db.String(10), nullable=True)
    path = db.Column(db.String(255), nullable=True)
    ip = db.Column(db.String(64), nullable=True)

    def to_dict(self):
        data = super().to_dict()
        if data.get('changes'):
            with contextlib.suppress(TypeError, ValueError):
                data['changes'] = json.loads(data['changes'])
        return data

    def __repr__(self):
        return f'<AuditLog {self.action} {self.entity}#{self.entity_id} by {self.actor}>'
