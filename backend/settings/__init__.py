import hashlib

from flask import Blueprint, current_app, jsonify, request
from marshmallow import ValidationError
from werkzeug.utils import secure_filename

from ..extensions import db
from ..models.logo import LOGO_KINDS, Logo
from ..models.settings import Settings
from ..models.user import User
from .schemas import settings_list_schema, settings_schema, user_list_schema, user_schema

settings_bp = Blueprint('settings', __name__)

# Content types we are willing to store and serve back. Derived from the file
# extension instead of the client supplied Content-Type so an upload can never
# be replayed to a browser as something other than the image it claims to be.
ALLOWED_IMAGE_TYPES = {
    'png': 'image/png',
    'jpg': 'image/jpeg',
    'jpeg': 'image/jpeg',
    'gif': 'image/gif',
    'svg': 'image/svg+xml',
}

# Logos are kept in the database, so cap them well below MAX_CONTENT_LENGTH.
MAX_LOGO_BYTES = 2 * 1024 * 1024

@settings_bp.route('/users', methods=['GET'])
def get_users():
    users = User.query.all()
    return jsonify(user_list_schema.dump(users)), 200

@settings_bp.route('/users', methods=['POST'])
def create_user():
    data = request.get_json()
    if not data:
        return jsonify({"message": "No input data provided"}), 400
    
    password = data.pop('password', None)
    if not password:
        return jsonify({"message": "Password is required"}), 400
        
    try:
        new_user = user_schema.load(data)
        new_user.set_password(password)
        db.session.add(new_user)
        db.session.commit()
        return user_schema.jsonify(new_user), 201
    except ValidationError as err:
        return jsonify(err.messages), 400
    except Exception as e:
        db.session.rollback()
        return jsonify({"message": str(e)}), 400

@settings_bp.route('/users/<int:id>', methods=['DELETE'])
def delete_user(id):
    user = User.query.get_or_404(id)
    # Don't allow deleting the last admin or yourself? 
    # For now, just allow deleting.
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
    settings = Settings.query.get_or_404(id)
    return settings_schema.jsonify(settings), 200

@settings_bp.route('/settings/<int:id>', methods=['PUT'])
def update_settings(id):
    settings = Settings.query.get_or_404(id)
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
    settings = Settings.query.get_or_404(id)
    db.session.delete(settings)
    db.session.commit()
    return jsonify({"message": "Settings deleted"}), 200

@settings_bp.route('/settings/status', methods=['GET'])
def status():
    return jsonify({"status": "settings blueprint active"}), 200

def image_mimetype(filename):
    """Return the mimetype for an allowed image filename, or None."""
    if not filename or '.' not in filename:
        return None
    return ALLOWED_IMAGE_TYPES.get(filename.rsplit('.', 1)[1].lower())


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

    mimetype = image_mimetype(file.filename)
    if mimetype is None:
        return jsonify({"message": "File type not allowed"}), 400

    data = file.read()
    if not data:
        return jsonify({"message": "The uploaded file is empty"}), 400
    if len(data) > MAX_LOGO_BYTES:
        return jsonify({
            "message": f"Logo must be {MAX_LOGO_BYTES // (1024 * 1024)}MB or smaller"
        }), 413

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
    response.set_etag(logo.checksum)
    response.make_conditional(request)
    return response
