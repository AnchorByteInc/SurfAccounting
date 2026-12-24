import hashlib

from flask import Blueprint, current_app, g, jsonify, request
from marshmallow import ValidationError
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models.logo import LOGO_KINDS, Logo
from ..models.settings import Settings
from ..models.user import User
from ..utils.passwords import validate_password
from .schemas import settings_list_schema, settings_schema, user_list_schema, user_schema

settings_bp = Blueprint('settings', __name__)

# Content types we are willing to store and serve back. Derived from the file
# extension instead of the client supplied Content-Type so an upload can never
# be replayed to a browser as something other than the image it claims to be.
#
# SVG is deliberately absent (S-09). An SVG is a scriptable document: opened
# directly it runs on the application's own origin, where the session token
# lives, and the only thing standing in its way was a CSP in one deployment
# file. A raster image cannot do that, so only raster formats are accepted, and
# the bytes have to match the format the extension claims.
ALLOWED_IMAGE_TYPES = {
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'gif': 'image/gif',
}

#: What the first bytes of each accepted format look like. Trusting the
#: extension alone lets a script (or anything else) be stored and served back
#: under an image content type.
IMAGE_SIGNATURES = {
    'png': (b'\x89PNG\r\n\x1a\n',),
    'jpg': (b'\xff\xd8\xff',),
    'jpeg': (b'\xff\xd8\xff',),
    'gif': (b'GIF87a', b'GIF89a'),
}

# Logos are kept in the database, so cap them well below MAX_CONTENT_LENGTH.
MAX_LOGO_BYTES = 2 * 1024 * 1024

@settings_bp.route('/users', methods=['GET'])
def get_users():
    users = User.query.all()
    return jsonify(user_list_schema.dump(users)), 200


@settings_bp.route('/permissions', methods=['GET'])
def get_permissions():
    """The modules an account can be granted write rights on (M-11).

    Served rather than hard-coded in the SPA so the settings screen cannot offer a
    module the API does not enforce, and so a member can see what their own
    account may do without guessing from the buttons that disappear.
    """
    from ..utils.authz import WRITE_MODULES

    user = getattr(g, 'current_user', None)
    return jsonify({
        "modules": [
            {
                "key": key,
                "label": label,
                "granted": True if user is None else user.can_write(key),
            }
            for key, label in WRITE_MODULES.items()
        ],
        "approval_limit": (
            None if user is None or user.approval_limit_value() is None
            else str(user.approval_limit_value())
        ),
    }), 200

@settings_bp.route('/users', methods=['POST'])
def create_user():
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"message": "No input data provided"}), 400

    password = data.pop('password', None)
    if not password:
        return jsonify({"message": "Password is required"}), 400

    username = data.get('username')
    try:
        # One policy, applied wherever a password is set (S-14). Without it the
        # API accepted any string at all, including the empty one.
        validate_password(password, username=username, email=data.get('email'))
    except ValueError as error:
        return jsonify({"message": str(error)}), 400

    try:
        new_user = user_schema.load(data)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()
        return user_schema.jsonify(new_user), 201
    except ValidationError as err:
        db.session.rollback()
        return jsonify(err.messages), 400
    except Exception:
        db.session.rollback()
        # The database's own message stays in the log; the caller gets a
        # sentence, not a schema (S-14).
        current_app.logger.exception("Could not create user %r", username)
        return jsonify({"message": "The user could not be created."}), 400

@settings_bp.route('/users/<int:id>', methods=['PUT'])
def update_user(id):
    """Change who a user is, what they may write and what they may approve (M-11).

    Before this, an account was created once and could only be deleted: a member
    could not be made an administrator, a new colleague could not be restricted to
    the modules they actually work in, and nobody could set an approval limit. The
    rules that already existed for deletion are applied here too — the installation
    always keeps an administrator — and a password sent here goes through the same
    policy as everywhere else.
    """
    user = db.get_or_404(User, id)
    data = request.get_json(silent=True)
    if not data:
        return jsonify({"message": "No input data provided"}), 400

    password = data.pop('password', None)
    if password:
        try:
            validate_password(password, username=data.get('username', user.username),
                              email=data.get('email', user.email))
        except ValueError as error:
            return jsonify({"message": str(error)}), 400

    # Demoting or disabling the only administrator locks the installation out of
    # its own administration, exactly as deleting them would (S-02).
    if (
        data.get('is_admin') is False
        and user.is_admin
        and User.query.filter_by(is_admin=True).count() <= 1
    ):
        return jsonify({
            "message": "This is the only administrator, so it cannot stop being one. "
                       "Make another user an administrator first."
        }), 400

    try:
        updated = user_schema.load(data, instance=user, partial=True)
        if password:
            updated.set_password(password)
        db.session.commit()
        return user_schema.jsonify(updated), 200
    except ValidationError as err:
        db.session.rollback()
        return jsonify(err.messages), 400
    except Exception:
        db.session.rollback()
        current_app.logger.exception("Could not update user %r", id)
        return jsonify({"message": "The user could not be updated."}), 400


@settings_bp.route('/users/<int:id>', methods=['DELETE'])
def delete_user(id):
    user = db.get_or_404(User, id)

    # Deleting the last administrator, or yourself, locks the installation out
    # of its own administration (S-02).
    if user.is_admin and User.query.filter_by(is_admin=True).count() <= 1:
        return jsonify({
            "message": "This is the only administrator, so it cannot be deleted. "
                       "Make another user an administrator first."
        }), 400

    if getattr(g, 'current_user', None) is not None and g.current_user.id == user.id:
        return jsonify({"message": "You cannot delete the account you are signed in with."}), 400

    db.session.delete(user)
    db.session.commit()
    return jsonify({"message": "User deleted"}), 200

@settings_bp.route('/settings', methods=['POST'])
def create_settings():
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        new_settings = settings_schema.load(json_data)
        db.session.add(new_settings)
        db.session.commit()
        return settings_schema.jsonify(new_settings), 201
    except ValidationError as err:
        return jsonify(err.messages), 400

@settings_bp.route('/settings', methods=['GET'])
def get_all_settings():
    # Filtering
    business_name_filter = request.args.get('business_name')
    currency_filter = request.args.get('default_currency')

    query = Settings.query
    if business_name_filter:
        query = query.filter(Settings.business_name.ilike(f'%{business_name_filter}%'))
    if currency_filter:
        query = query.filter(Settings.default_currency.ilike(f'%{currency_filter}%'))

    # Pagination
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)

    if per_page <= 0:
        settings_items = query.all()
        return jsonify({
            "settings": settings_list_schema.dump(settings_items),
            "total": len(settings_items),
            "pages": 1,
            "current_page": 1,
            "per_page": len(settings_items)
        }), 200

    pagination = query.paginate(page=page, per_page=per_page, error_out=False)
    settings_items = pagination.items

    return jsonify({
        "settings": settings_list_schema.dump(settings_items),
        "total": pagination.total,
        "pages": pagination.pages,
        "current_page": pagination.page,
        "per_page": pagination.per_page
    }), 200

@settings_bp.route('/settings/<int:id>', methods=['GET'])
def get_settings(id):
    settings = db.get_or_404(Settings, id)
    return settings_schema.jsonify(settings), 200

@settings_bp.route('/settings/<int:id>', methods=['PUT'])
def update_settings(id):
    settings = db.get_or_404(Settings, id)
    json_data = request.get_json()
    if not json_data:
        return jsonify({"message": "No input data provided"}), 400

    try:
        updated_settings = settings_schema.load(json_data, instance=settings, partial=True)
        db.session.commit()
        return settings_schema.jsonify(updated_settings), 200
    except ValidationError as err:
        return jsonify(err.messages), 400

@settings_bp.route('/settings/<int:id>', methods=['DELETE'])
def delete_settings(id):
    settings = db.get_or_404(Settings, id)
    db.session.delete(settings)
    db.session.commit()
    return jsonify({"message": "Settings deleted"}), 200

@settings_bp.route('/settings/status', methods=['GET'])
def status():
    return jsonify({"status": "settings blueprint active"}), 200

def image_mimetype(filename, data=None):
    """Return the mimetype for an allowed image filename, or None.

    When `data` is given, the bytes also have to look like the format the
    extension claims (S-09): an extension is a claim by the client, and this is
    the check that makes it one the application verified.
    """
    if not filename or '.' not in filename:
        return None

    extension = filename.rsplit('.', 1)[1].lower()
    mimetype = ALLOWED_IMAGE_TYPES.get(extension)
    if mimetype is None:
        return None

    if data is not None:
        signatures = IMAGE_SIGNATURES.get(extension, ())
        if not any(data.startswith(signature) for signature in signatures):
            return None

    return mimetype


@settings_bp.route('/settings/upload-logo', methods=['POST'])
def upload_logo():
    """
    Store a branding image in the database and return the URL that serves it.

    The upload is not tied to a settings row: the caller saves the returned URL
    in ``app_logo_url`` or ``invoice_logo_url``. Uploading a new image for the
    same ``kind`` replaces the previous one, and the returned URL carries a
    content hash so clients refresh the image instead of using a cached copy.
    """
    kind = (request.form.get('kind') or 'app').lower()
    if kind not in LOGO_KINDS:
        return jsonify({
            "message": f"Unknown logo kind '{kind}'. Expected one of: {', '.join(LOGO_KINDS)}."
        }), 400

    if 'file' not in request.files:
        return jsonify({"message": "No file part"}), 400
    file = request.files['file']
    if file.filename == '':
        return jsonify({"message": "No selected file"}), 400

    if image_mimetype(file.filename) is None:
        return jsonify({"message": "File type not allowed"}), 400

    data = file.read()
    if not data:
        return jsonify({"message": "The uploaded file is empty"}), 400
    if len(data) > MAX_LOGO_BYTES:
        return jsonify({
            "message": f"Logo must be {MAX_LOGO_BYTES // (1024 * 1024)}MB or smaller"
        }), 413

    mimetype = image_mimetype(file.filename, data)
    if mimetype is None:
        return jsonify({
            "message": "That file is not the image its name says it is."
        }), 400

    logo = Logo.query.filter_by(kind=kind).first()
    if logo is None:
        logo = Logo(kind=kind)
        db.session.add(logo)

    logo.filename = secure_filename(file.filename)
    logo.mimetype = mimetype
    logo.checksum = hashlib.sha256(data).hexdigest()
    logo.data = data
    db.session.commit()

    return jsonify({
        "url": logo.url,
        "kind": logo.kind,
        "filename": logo.filename,
        "mimetype": logo.mimetype,
    }), 201


@settings_bp.route('/settings/logo/<kind>', methods=['GET'])
def get_logo(kind):
    """
    Serve a branding image straight from the database.

    This endpoint is public (see the allow-list in ``create_app``) because the
    SPA renders the logo in an ``<img>`` tag, which cannot send a bearer token.
    """
    logo = Logo.query.filter_by(kind=kind).first()
    if logo is None:
        return jsonify({"message": "No logo uploaded"}), 404

    response = current_app.response_class(logo.data, mimetype=logo.mimetype)
    # The URL carries the content hash, so a given URL never changes content
    # and can be cached indefinitely.
    response.headers['Cache-Control'] = 'public, max-age=31536000, immutable'
    response.headers['Content-Disposition'] = 'inline'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    # Defence in depth for a format that turns out to be scriptable after all:
    # nothing in the response may load or run anything (S-09).
    response.headers['Content-Security-Policy'] = "default-src 'none'; sandbox"
    response.set_etag(logo.checksum)
    response.make_conditional(request)
    return response
