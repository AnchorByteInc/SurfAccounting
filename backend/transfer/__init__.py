"""The Data Transfer endpoints: dump this database, restore one into it.

The CLI (`scripts/transfer.py`) is the way to move data between machines; these
routes exist so the same thing can be done from the Data Transfer screen, which
is the difference between "someone with a shell" and "anyone who can log in".

Two guards are deliberately stricter than the rest of the API:

* **An administrator's own session, never an API key.** These endpoints read out
  every row of the database — password hashes included — and overwrite all of it.
  An API key authenticates elsewhere, but a credential minted for an integration
  or an AI assistant is not a person taking responsibility for replacing the books.
* **Importing is refused in production** unless `DATA_TRANSFER_ALLOW_IMPORT` is
  set. Exporting from production is the whole point of the feature; importing
  *into* it is a mistake waiting to happen, so it has to be switched on
  deliberately.

A refused request answers with a sentence, because the person reading it is about
to decide whether to overwrite a database.
"""

import json

from flask import Blueprint, current_app, g, jsonify, request
from flask_jwt_extended import get_jwt_identity

from ..models.user import User
from .bundle import BundleError, describe_bundle
from .database import describe_target
from .exporter import export_bundle, load_snapshot, snapshot_filename
from .importer import MODES, apply_import, plan_import

transfer_bp = Blueprint('transfer', __name__)


def _admin_denial():
    """A refusal unless the request comes from an administrator's own session."""
    if getattr(g, 'api_key_auth', False):
        return jsonify({
            "message": "Data transfer needs a signed-in administrator, not an API key."
        }), 403

    username = get_jwt_identity()
    user = User.query.filter_by(username=username).first() if username else None

    if user is None:
        # The bootstrap credential of a database that has no users yet: there is
        # nobody for it to be a non-administrator of, and importing into a fresh
        # development database is exactly what this feature is for.
        if User.query.count() == 0:
            return None
        return jsonify({"message": "User not found"}), 403

    if not user.is_admin:
        return jsonify({"message": "Only an administrator can export or import data."}), 403

    return None


def _import_denial():
    """A refusal when this deployment does not accept an import."""
    if current_app.config.get('ENV') != 'production':
        return None
    if current_app.config.get('DATA_TRANSFER_ALLOW_IMPORT'):
        return None
    return jsonify({
        "message": (
            "Importing is disabled in this environment. Run scripts/transfer.py on the "
            "server instead, or set DATA_TRANSFER_ALLOW_IMPORT=true to allow it."
        )
    }), 403


def _excluded_tables():
    """Table names from `?exclude=a,b`, `?exclude=a&exclude=b`, or both."""
    names = []
    for value in request.args.getlist('exclude'):
        names.extend(part for part in value.split(',') if part.strip())
    return names


def _uploaded_bundle():
    """The snapshot in the request's `file` field, validated."""
    upload = request.files.get('file')
    if upload is None or not upload.filename:
        raise BundleError("Attach a snapshot file in the 'file' field.")
    return load_snapshot(upload.stream)


def _requested_mode():
    mode = (request.form.get('mode') or 'replace').strip().lower()
    if mode not in MODES:
        raise BundleError(f"Unknown mode '{mode}'. Expected one of: {', '.join(MODES)}.")
    return mode


@transfer_bp.route('/transfer/summary', methods=['GET'])
def get_summary():
    """What the Data Transfer screen shows about the database it is attached to."""
    denial = _admin_denial()
    if denial:
        return denial

    target = describe_target()
    return jsonify({
        'environment': current_app.config.get('ENV'),
        'dialect': target['dialect'],
        'database': target['database'],
        'imports_allowed': _import_denial() is None,
        'alembic_revision': target['alembic_revision'],
        'total_rows': target['total_rows'],
        'counts': target['counts'],
    }), 200


@transfer_bp.route('/transfer/export', methods=['GET'])
def export_data():
    """Download every application table as a snapshot file."""
    denial = _admin_denial()
    if denial:
        return denial

    try:
        bundle = export_bundle(
            exclude=_excluded_tables(), environment=current_app.config.get('ENV')
        )
    except BundleError as exc:
        return jsonify({"message": str(exc)}), 400

    response = current_app.response_class(
        json.dumps(bundle, indent=2, ensure_ascii=False), mimetype='application/json'
    )
    response.headers['Content-Disposition'] = (
        f'attachment; filename="{snapshot_filename(bundle)}"'
    )
    # The file is a copy of the books; no cache anywhere may keep it.
    response.headers['Cache-Control'] = 'no-store'
    return response


@transfer_bp.route('/transfer/preview', methods=['POST'])
def preview_import():
    """Report what applying the uploaded snapshot would do, without writing."""
    denial = _admin_denial()
    if denial:
        return denial

    try:
        mode = _requested_mode()
        bundle = _uploaded_bundle()
    except BundleError as exc:
        return jsonify({"message": str(exc)}), 400

    plan = plan_import(bundle, mode)
    return jsonify({
        'mode': plan['mode'],
        'importable': plan['importable'],
        'errors': plan['errors'],
        'warnings': plan['warnings'],
        'changes': plan['changes'],
        'untouched_tables': plan['untouched_tables'],
        'bundle': describe_bundle(bundle),
        'target': describe_target(),
    }), 200


@transfer_bp.route('/transfer/import', methods=['POST'])
def import_data():
    """Apply the uploaded snapshot to this database."""
    denial = _admin_denial() or _import_denial()
    if denial:
        return denial

    try:
        mode = _requested_mode()
        bundle = _uploaded_bundle()
    except BundleError as exc:
        return jsonify({"message": str(exc)}), 400

    # Repeating the mode is how the caller says it meant the destructive one:
    # 'replace' empties every table the snapshot covers.
    if request.form.get('confirm') != mode:
        return jsonify({
            "message": (
                f"Confirm the import by sending 'confirm={mode}': the mode is what the "
                "database is about to have done to it."
            )
        }), 400

    try:
        result = apply_import(bundle, mode=mode)
    except BundleError as exc:
        return jsonify({"message": str(exc)}), 409

    return jsonify(result), 200
