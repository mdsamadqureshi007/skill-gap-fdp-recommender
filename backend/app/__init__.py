"""Application factory supporting FastAPI (default) and Flask rollback (`BACKEND_FRAMEWORK=flask`)."""

import logging
import os
import re
from typing import Any
from flask import Flask, jsonify, request
from flask_cors import CORS
from werkzeug.exceptions import RequestEntityTooLarge

from app.config import Config
from app.database.db import init_db
from app.routes.attendance import attendance_bp
from app.routes.auth import auth_bp
from app.routes.dashboard import dashboard_bp
from app.routes.datasets import datasets_bp
from app.routes.documents import documents_bp
from app.routes.embeddings import embeddings_bp
from app.routes.external_fdps import external_fdps_bp
from app.routes.faculty import faculty_bp
from app.routes.fdps import fdps_bp
from app.routes.health import health_bp
from app.routes.recommendations import recommendations_bp
from app.routes.skill_gaps import skill_gaps_bp
from app.routes.taxonomy import taxonomy_bp
from app.services.auth_service import (
    authenticate_request_credentials,
    bootstrap_admin_from_env,
    validate_jwt_configuration,
)
from app.utils.validators import ApiError, ForbiddenError


def create_app(config_override: dict[str, Any] | None = None):
    """Create the backend ASGI/WSGI app (FastAPI by default; Flask when BACKEND_FRAMEWORK=flask)."""
    framework = str(
        (config_override or {}).get("BACKEND_FRAMEWORK")
        or os.getenv("BACKEND_FRAMEWORK", "fastapi")
    ).strip().lower()
    if framework == "flask":
        return create_flask_app(config_override)
    from app.fastapi_app import create_fastapi_app

    return create_fastapi_app(config_override)


def create_flask_app(config_override: dict | None = None) -> Flask:
    """Create and configure the legacy Flask application instance (rollback path)."""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )

    app = Flask(__name__)
    app.config.from_object(Config)

    if config_override:
        app.config.update(config_override)

    validate_jwt_configuration(app.config)
    init_db(app.config["DATABASE_PATH"])
    bootstrap_admin_from_env(app.config["DATABASE_PATH"])

    CORS(
        app,
        resources={r"/api/*": {"origins": app.config["CORS_ORIGINS"]}},
        supports_credentials=True,
    )

    @app.before_request
    def enforce_flask_auth_guard():
        from flask import g

        if request.method == "OPTIONS":
            return None
        public_paths = {"/api/health", "/api/auth/login", "/api/auth/register"}
        if request.path in public_paths or not request.path.startswith("/api/"):
            return None

        user, claims = authenticate_request_credentials(
            method=request.method,
            cookies=request.cookies,
            headers=request.headers,
        )
        g.current_user = user
        g.auth_claims = claims

        if user.get("role") != "admin":
            if (
                request.path.startswith("/api/external-fdps")
                or (
                    request.path.startswith("/api/datasets")
                    and not request.path.startswith("/api/datasets/template/")
                )
                or request.path == "/api/embeddings/reindex"
                or request.path == "/api/documents/extract-fdp"
                or (request.path in {"/api/subjects", "/api/research-interests"} and request.method != "GET")
                or (request.path.startswith("/api/fdps") and request.method != "GET")
                or (request.path.startswith("/api/faculty") and request.method == "DELETE")
                or (request.path.startswith("/api/attendance") and request.method == "DELETE")
            ):
                raise ForbiddenError("Administrator access is required for this resource.")

            own_fac_id = user.get("faculty_id")
            for pattern in (
                r"^/api/faculty/(\d+)(?:/confirm-merge)?$",
                r"^/api/skill-gaps/(\d+)$",
                r"^/api/recommendations/(\d+)$",
            ):
                m = re.match(pattern, request.path)
                if m and int(m.group(1)) != own_fac_id:
                    raise ForbiddenError(
                        "You are not authorized to access another faculty member's profile or recommendations."
                    )

            if request.path == "/api/attendance" and request.method == "GET":
                raw_fid = request.args.get("faculty_id")
                if raw_fid and raw_fid.isdigit() and int(raw_fid) != own_fac_id:
                    raise ForbiddenError(
                        "You are not authorized to access another faculty member's attendance."
                    )
        return None

    @app.after_request
    def apply_security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        if request.path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    app.register_blueprint(health_bp)
    app.register_blueprint(auth_bp)
    app.register_blueprint(faculty_bp)
    app.register_blueprint(fdps_bp)
    app.register_blueprint(attendance_bp)
    app.register_blueprint(taxonomy_bp)
    app.register_blueprint(dashboard_bp)
    app.register_blueprint(skill_gaps_bp)
    app.register_blueprint(recommendations_bp)
    app.register_blueprint(embeddings_bp)
    app.register_blueprint(documents_bp)
    app.register_blueprint(datasets_bp)
    app.register_blueprint(external_fdps_bp)

    register_error_handlers(app)

    return app


def register_error_handlers(app: Flask) -> None:
    """Return consistent JSON error payloads instead of HTML error pages."""

    @app.errorhandler(ApiError)
    def handle_api_error(error: ApiError):
        payload = {"error": error.error_label, "message": error.message}
        if error.details:
            payload["details"] = error.details
        return jsonify(payload), error.status_code

    @app.errorhandler(404)
    def not_found(_error):
        return jsonify({"error": "Not Found", "message": "Resource not found."}), 404

    @app.errorhandler(405)
    def method_not_allowed(_error):
        return (
            jsonify(
                {
                    "error": "Method Not Allowed",
                    "message": "HTTP method not allowed for this endpoint.",
                }
            ),
            405,
        )

    @app.errorhandler(413)
    @app.errorhandler(RequestEntityTooLarge)
    def payload_too_large(_error):
        return (
            jsonify(
                {
                    "error": "Payload Too Large",
                    "message": "Request payload exceeds the maximum allowed upload size limit.",
                }
            ),
            413,
        )

    @app.errorhandler(500)
    def internal_error(_error):
        return (
            jsonify(
                {
                    "error": "Internal Server Error",
                    "message": "An unexpected server error occurred.",
                }
            ),
            500,
        )
