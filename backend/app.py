import os

import jwt as pyjwt
from flask import Flask, g, jsonify, request
from flask_jwt_extended import get_jwt, get_jwt_identity, verify_jwt_in_request
from flask_jwt_extended.exceptions import JWTExtendedException
from sqlalchemy.exc import IntegrityError
from werkzeug.exceptions import HTTPException

from .config import Config
from .extensions import cors, db, jwt, ma, migrate
from .utils.observability import register_observability, report_error
from .utils.openapi import register_api_docs

#: Routes that answer without a credential.
PUBLIC_ENDPOINTS = frozenset({
    'auth.login',
    'auth.forgot_password',
    'auth.reset_password',
    # The API reference describes the API's shape and carries no record, no
    # setting and no credential, so a client author can read which header to sign
    # in with before signing in (M-19).
    'openapi_document',
    # The container's HEALTHCHECK, the entrypoint's readiness gate and an
    # orchestrator all probe without a credential (M-20). `/health` is the
    # readiness answer and touches the database; `/health/live` claims only that
    # the process is answering.
    'health_check',
    'health_live',
    'health_ready',
    # Prometheus scrapes without a session. The endpoint guards itself instead —
    # a bearer token, or a loopback caller (M-20).
    'metrics',
    'static',
    # First run: an installation with no users has to be claimable, and the SPA
    # asks whether it has been before it has a token (S-01).
    'setup.setup_status',
    'setup.complete_setup',
    # The second factor is checked before there is a session: the caller holds a
    # token that says "this password was right, now prove the code" (M-17).
    'auth.verify_mfa',
    # Branding images are rendered in <img> tags, which cannot send an
    # Authorization header, so the logo endpoint stays public.
    'settings.get_logo',
})

#: Endpoints that are authenticated with a *refresh* token instead of an access
#: token. Everything else in the API takes an access token or an API key.
REFRESH_TOKEN_ENDPOINTS = frozenset({'auth.refresh'})

#: Methods that never change anything (S-07: a read-only key may use these).
SAFE_METHODS = frozenset({'GET', 'HEAD', 'OPTIONS'})

#: Headers every response carries, so a deployment without the bundled nginx
#: still gets them (S-12).
SECURITY_HEADERS = {
    'X-Content-Type-Options': 'nosniff',
    'X-Frame-Options': 'SAMEORIGIN',
    # `no-referrer-when-downgrade` still leaked the full URL on a same-scheme
    # cross-origin request, which is exactly the case a token in a query string
    # used to be exposed to (S-15).
    'Referrer-Policy': 'strict-origin-when-cross-origin',
    'Permissions-Policy': 'camera=(), geolocation=(), microphone=()',
}


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    ma.init_app(app)

    # Cross-origin access is an allow-list, not a default (S-03). The container
    # serves the SPA and the API from one origin, so production configures none
    # and gets none; a split deployment names its own origins in CORS_ORIGINS.
    origins = app.config.get('CORS_ORIGINS') or []
    if origins:
        cors.init_app(
            app,
            resources={r"/api/*": {"origins": origins}},
            allow_headers=['Content-Type', 'Authorization', 'X-API-Key'],
        )

    # Observability first, so that every request gets an id and a start time
    # before anything else can fail, and the access line covers the whole request
    # including authentication (M-20).
    register_observability(app)
    register_jwt_hooks(app)
    register_request_gate(app)
    register_error_handlers(app)
    register_blueprints(app)
    # The reference is generated from the live `url_map` on every request, so it
    # describes every route the application has, including ones registered after
    # this line (M-19).
    register_api_docs(app)

    return app


def register_jwt_hooks(app):
    """Denylist and identity lookups flask-jwt-extended asks for (S-06)."""

    @jwt.token_in_blocklist_loader
    def is_token_revoked(jwt_header, jwt_payload):
        from .models.token import RevokedToken

        return RevokedToken.is_revoked(jwt_payload.get('jti'))

    @jwt.unauthorized_loader
    def missing_token(reason):
        return jsonify({"msg": "Authentication is required.", "detail": reason}), 401

    @jwt.invalid_token_loader
    def invalid_token(reason):
        return jsonify({"msg": "That token is not valid.", "detail": reason}), 401

    @jwt.expired_token_loader
    def expired_token(jwt_header, jwt_payload):
        return jsonify({
            "msg": "Your session has expired. Sign in again.",
            "error": "token_expired",
        }), 401

    @jwt.revoked_token_loader
    def revoked_token(jwt_header, jwt_payload):
        return jsonify({
            "msg": "That session has been signed out.",
            "error": "token_revoked",
        }), 401

    @jwt.needs_fresh_token_loader
    def needs_fresh_token(jwt_header, jwt_payload):
        return jsonify({"msg": "A fresh token is required."}), 401


def register_request_gate(app):
    """The single authentication and authorisation gate (S-02, S-06, S-07).

    Every request that is not on the public list passes through here and leaves
    with `g.current_user` set, or does not pass at all. Keeping it in one place
    is what makes the rules real: a disabled account, a token issued before a
    password change, a read-only API key trying to write, and a member reaching
    for an administrator's screen are all refused by the same function that lets
    everything else through.
    """

    @app.before_request
    def authenticate_request():
        from .models.api_key import ApiKey
        from .models.user import User
        from .utils.audit import new_request_id
        from .utils.authz import refusal

        g.request_id = new_request_id()
        g.api_key_auth = False
        g.current_user = None
        g.credential_type = 'none'

        if request.endpoint in PUBLIC_ENDPOINTS or request.method == 'OPTIONS':
            return None

        # API keys are bearer credentials, so they are accepted in the
        # Authorization header exactly like a JWT. X-API-Key stays supported for
        # integrations written against the previous header.
        raw_key = request.headers.get('X-API-Key')
        if not raw_key:
            bearer_token = ApiKey.extract_bearer_token(request.headers.get('Authorization'))
            if ApiKey.looks_like_key(bearer_token):
                raw_key = bearer_token

        if raw_key:
            return _authenticate_api_key(raw_key, ApiKey, User, refusal)

        try:
            verify_jwt_in_request(refresh=request.endpoint in REFRESH_TOKEN_ENDPOINTS)
        except (JWTExtendedException, pyjwt.exceptions.PyJWTError) as error:
            return jsonify({"msg": str(error)}), 401

        claims = get_jwt()
        identity = get_jwt_identity()

        # A token that only proves the first factor is good for one thing: the
        # endpoint that checks the second one (M-17). Everywhere else it is
        # refused, so a password alone never becomes a session.
        if claims.get('mfa_pending') and request.endpoint != 'auth.verify_mfa':
            return jsonify({
                "msg": "Finish signing in with your second factor.",
                "error": "mfa_required",
            }), 401

        user = User.query.filter_by(username=identity).first()
        if user is None:
            return jsonify({"msg": "User not found"}), 401

        # A token is not a standing permission: the account is re-read on every
        # request, so disabling a user or changing a password takes effect at
        # once rather than when the token happens to expire.
        if not user.is_active:
            return jsonify({"msg": "User account is disabled"}), 401

        if claims.get('token_version', 0) != (user.token_version or 0):
            return jsonify({
                "msg": "Your password changed, so this session ended. Sign in again.",
                "error": "session_ended",
            }), 401

        g.current_user = user
        g.credential_type = 'jwt'
        g.audit_actor = user.username

        return refusal(request.endpoint, request.blueprint)

    def _authenticate_api_key(raw_key, ApiKey, User, refusal):
        api_key = ApiKey.authenticate(raw_key)
        if api_key is None:
            return jsonify({"msg": "Invalid or expired API key"}), 401

        owner = User.query.filter_by(id=api_key.created_by).first()
        if owner is None or not owner.is_active:
            return jsonify({"msg": "The owner of this API key is disabled."}), 401

        # A key may only do what it was minted for (S-07).
        if request.method not in SAFE_METHODS and not api_key.has_scope('write'):
            return jsonify({
                "message": (
                    "This API key is read-only. Create a key with the 'write' scope "
                    "to change anything."
                ),
                "error": "scope_required",
            }), 403

        g.api_key_auth = True
        g.api_key_id = api_key.id
        g.api_key_scopes = api_key.scope_list
        g.api_key_user_id = api_key.created_by
        g.current_user = owner
        g.credential_type = 'api-key'
        g.audit_actor = f"api-key:{api_key.created_by}"

        return refusal(request.endpoint, request.blueprint)


def register_error_handlers(app):
    @app.errorhandler(ValueError)
    def handle_value_error(e):
        return jsonify({"msg": str(e), "error": "validation_error"}), 400

    @app.errorhandler(PermissionError)
    def handle_permission_error(e):
        return jsonify({"msg": str(e), "error": "forbidden"}), 403

    @app.errorhandler(IntegrityError)
    def handle_integrity_error(e):
        # Extract the original error from SQLite if possible
        msg = str(e.orig) if hasattr(e, 'orig') else str(e)

        # Provide more user-friendly messages for common integrity errors
        user_msg = "Database integrity error. Please check for related records."

        if "NOT NULL constraint failed: invoices.customer_id" in msg:
            user_msg = "Cannot delete customer because they have associated invoices."
        elif "NOT NULL constraint failed: bills.vendor_id" in msg:
            user_msg = "Cannot delete vendor because they have associated bills."
        elif "FOREIGN KEY constraint failed" in msg:
            user_msg = "This record is being used by other records and cannot be deleted."
        elif "UNIQUE constraint failed" in msg:
            user_msg = "This record already exists (duplicate entry)."
        else:
            # Fallback to the original message if it's not a common one,
            # but keep it as a 'msg' so the frontend can display it.
            user_msg = f"Database error: {msg}"

        return jsonify({"msg": user_msg, "message": user_msg, "error": "integrity_error"}), 409

    @app.errorhandler(404)
    def handle_404_error(e):
        return jsonify({"msg": "Resource not found", "error": "not_found"}), 404

    @app.errorhandler(413)
    def handle_request_too_large(e):
        # Reached by any upload over MAX_CONTENT_LENGTH, most visibly a data
        # snapshot. A JSON sentence is what the SPA can show; Flask's default is
        # an HTML page it can only report as "request failed".
        limit = app.config['MAX_CONTENT_LENGTH'] // (1024 * 1024)
        return jsonify({
            "msg": f"The upload is larger than {limit}MB.",
            "message": (
                f"The upload is larger than {limit}MB. Transfer a snapshot this size with "
                "scripts/transfer.py instead."
            ),
            "error": "request_too_large",
        }), 413

    @app.errorhandler(HTTPException)
    def handle_http_error(e):
        """Keep an HTTP error an HTTP error (S-10).

        Registering a handler for `Exception` caught Werkzeug's `HTTPException`
        as well, so a wrong method answered 500 instead of 405 and the same
        applied to 403, 413 and 415. Flask prefers the more specific handler, so
        this one exists purely to keep those statuses intact.
        """
        if request.path.startswith('/api/'):
            return jsonify({
                "msg": e.description,
                "error": e.name.lower().replace(' ', '_'),
            }), e.code
        return e

    @app.errorhandler(Exception)
    def handle_unexpected_error(e):
        """Answer a programming error with a 500 and a stack trace in the log.

        The response says nothing about what went wrong — an internal message is
        not the caller's business — while `exc_info=True` puts the trace in the
        log, which is where it used to be missing (S-10, S-14). The configured
        error sink gets the same trace, if there is one (M-20).
        """
        request_id = getattr(g, 'request_id', None)
        app.logger.exception(
            "Unhandled error for %s %s (request %s)",
            request.method,
            request.path,
            request_id or '-',
        )
        report_error((type(e), e, e.__traceback__), request_id, request.method, request.path)
        return jsonify({
            "msg": "An unexpected error occurred",
            "error": "server_error",
            "request_id": request_id,
        }), 500

    @app.after_request
    def apply_security_headers(response):
        for header, value in SECURITY_HEADERS.items():
            response.headers.setdefault(header, value)
        request_id = getattr(g, 'request_id', None)
        if request_id:
            response.headers.setdefault('X-Request-Id', request_id)
        return response


def register_blueprints(app):
    from .accounting_periods import accounting_periods_bp
    from .accounts import accounts_bp
    from .api_keys import api_keys_bp
    from .attachments import attachments_bp
    from .audit import audit_bp
    from .auth import auth_bp
    from .bank_accounts import bank_accounts_bp
    from .bills import bills_bp
    from .credit_notes import credit_notes_bp
    from .customers import customers_bp
    from .dashboard import dashboard_bp
    from .dunning import dunning_bp
    from .fx import fx_bp
    from .invoices import invoices_bp
    from .items import items_bp
    from .journals import journals_bp
    from .opening_balances import opening_balances_bp
    from .payments import payments_bp
    from .purchase_orders import purchase_orders_bp
    from .quotes import quotes_bp
    from .reconciliations import reconciliations_bp
    from .recurring import recurring_bp
    from .reports import reports_bp
    from .settings import settings_bp
    from .setup import setup_bp
    from .taxes import taxes_bp
    from .transfer import transfer_bp
    from .vendors import vendors_bp

    for blueprint in (
        auth_bp,
        setup_bp,
        customers_bp,
        vendors_bp,
        invoices_bp,
        credit_notes_bp,
        quotes_bp,
        accounts_bp,
        bills_bp,
        purchase_orders_bp,
        bank_accounts_bp,
        reconciliations_bp,
        attachments_bp,
        settings_bp,
        journals_bp,
        opening_balances_bp,
        payments_bp,
        dashboard_bp,
        reports_bp,
        fx_bp,
        accounting_periods_bp,
        taxes_bp,
        items_bp,
        api_keys_bp,
        transfer_bp,
        audit_bp,
        recurring_bp,
        dunning_bp,
    ):
        app.register_blueprint(blueprint, url_prefix='/api')


def main():
    """Run the development server.

    Bound to loopback with the debugger off unless it is asked for: `debug=True`
    on `0.0.0.0` — which is what the README documented — publishes Werkzeug's
    interactive traceback console, and that console runs code (S-10b).
    """
    debug = os.environ.get('FLASK_DEBUG', '').strip().lower() in ('1', 'true', 'yes', 'on')
    host = os.environ.get('FLASK_RUN_HOST', '127.0.0.1')
    app = create_app()
    app.run(host=host, port=int(os.environ.get('FLASK_RUN_PORT', 5001)), debug=debug)


if __name__ == '__main__':
    main()
