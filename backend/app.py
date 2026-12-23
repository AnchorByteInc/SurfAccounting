import os

import jwt as pyjwt
from flask import Flask, g, jsonify, request
from flask_jwt_extended import verify_jwt_in_request
from flask_jwt_extended.exceptions import (
    InvalidHeaderError,
    JWTDecodeError,
    NoAuthorizationError,
    WrongTokenError,
)
from sqlalchemy.exc import IntegrityError

from .config import Config
from .extensions import cors, db, jwt, ma, migrate


def create_app(config_class=Config):
    app = Flask(__name__)
    app.config.from_object(config_class)

    # Security warnings for default keys
    if not os.environ.get('SECRET_KEY') and app.config['ENV'] != 'production':
        app.logger.warning("SECRET_KEY not set, using development default. DO NOT USE IN PRODUCTION.")
    if not os.environ.get('JWT_SECRET_KEY') and app.config['ENV'] != 'production':
        app.logger.warning("JWT_SECRET_KEY not set, using development default. DO NOT USE IN PRODUCTION.")

    # Initialize extensions
    db.init_app(app)
    migrate.init_app(app, db)
    jwt.init_app(app)
    cors.init_app(app)
    ma.init_app(app)

    # Global JWT / API key protection
    @app.before_request
    def protect_routes():
        # List of public endpoints
        public_endpoints = [
            'auth.login', 
            'auth.forgot_password', 
            'auth.reset_password', 
            'health_check', 
            'static', 
            # Branding images are rendered in <img> tags, which cannot send an
            # Authorization header, so the logo endpoint stays public.
            'settings.get_logo'
        ]
        
        # Check if the current endpoint is public or if it's an OPTIONS request (for CORS)
        if request.endpoint in public_endpoints or request.method == 'OPTIONS':
            return

        # API keys are bearer credentials, so they are accepted in the
        # Authorization header exactly like a JWT. X-API-Key stays supported for
        # integrations written against the previous header.
        from .models.api_key import ApiKey
        raw_key = request.headers.get('X-API-Key')
        if not raw_key:
            bearer_token = ApiKey.extract_bearer_token(request.headers.get('Authorization'))
            if ApiKey.looks_like_key(bearer_token):
                raw_key = bearer_token

        if raw_key:
            api_key = ApiKey.authenticate(raw_key)
            if api_key:
                db.session.commit()
                g.api_key_auth = True
                g.api_key_user_id = api_key.created_by
                return
            return jsonify({"msg": "Invalid or expired API key"}), 401

        try:
            verify_jwt_in_request()
        except (NoAuthorizationError, InvalidHeaderError, JWTDecodeError, WrongTokenError, pyjwt.exceptions.PyJWTError) as e:
            return jsonify({"msg": str(e)}), 401

    # Register blueprints
    from .accounting_periods import accounting_periods_bp
    from .accounts import accounts_bp
    from .api_keys import api_keys_bp
    from .auth import auth_bp
    from .bank_accounts import bank_accounts_bp
    from .bills import bills_bp
    from .customers import customers_bp
    from .dashboard import dashboard_bp
    from .fx import fx_bp
    from .invoices import invoices_bp
    from .items import items_bp
    from .journals import journals_bp
    from .payments import payments_bp
    from .reports import reports_bp
    from .settings import settings_bp
    from .taxes import taxes_bp
    from .transfer import transfer_bp
    from .vendors import vendors_bp

    app.register_blueprint(auth_bp, url_prefix='/api')
    app.register_blueprint(customers_bp, url_prefix='/api')
    app.register_blueprint(vendors_bp, url_prefix='/api')
    app.register_blueprint(invoices_bp, url_prefix='/api')
    app.register_blueprint(accounts_bp, url_prefix='/api')
    app.register_blueprint(bills_bp, url_prefix='/api')
    app.register_blueprint(bank_accounts_bp, url_prefix='/api')
    app.register_blueprint(settings_bp, url_prefix='/api')
    app.register_blueprint(journals_bp, url_prefix='/api')
    app.register_blueprint(payments_bp, url_prefix='/api')
    app.register_blueprint(dashboard_bp, url_prefix='/api')
    app.register_blueprint(reports_bp, url_prefix='/api')
    app.register_blueprint(fx_bp, url_prefix='/api')
    app.register_blueprint(accounting_periods_bp, url_prefix='/api')
    app.register_blueprint(taxes_bp, url_prefix='/api')
    app.register_blueprint(items_bp, url_prefix='/api')
    app.register_blueprint(api_keys_bp, url_prefix='/api')
    app.register_blueprint(transfer_bp, url_prefix='/api')

    # Global Error Handlers (10.1.3)
    @app.errorhandler(ValueError)
    def handle_value_error(e):
        return jsonify({"msg": str(e), "error": "validation_error"}), 400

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

    @app.errorhandler(Exception)
    def handle_unexpected_error(e):
        # We don't want to leak detailed info in production, but in debug we might.
        # But for this project, let's keep it consistent.
        app.logger.error(f"Unexpected error: {e!s}")
        return jsonify({"msg": "An unexpected error occurred", "error": "server_error"}), 500

    @app.route('/health', methods=['GET'])
    def health_check():
        return jsonify({"status": "healthy", "service": "surf-backend"}), 200

    return app

def main():
    app = create_app()
    app.run(host='0.0.0.0', port=5001, debug=True)

if __name__ == '__main__':
    main()
