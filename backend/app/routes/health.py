"""Health-check endpoint for monitoring and deployment verification."""

from datetime import datetime, timezone
import os
from flask import Blueprint, current_app, jsonify

health_bp = Blueprint("health", __name__, url_prefix="/api")


@health_bp.get("/health")
def health_check():
    """Return service health metadata without exposing sensitive config."""
    if "GROQ_API_KEY" in current_app.config:
        groq_key = current_app.config.get("GROQ_API_KEY") or ""
    else:
        groq_key = os.getenv("GROQ_API_KEY") or ""
    groq_configured = bool(str(groq_key).strip())
    return (
        jsonify(
            {
                "status": "ok",
                "service": current_app.config["APP_NAME"],
                "version": current_app.config["APP_VERSION"],
                "environment": current_app.config["FLASK_ENV"],
                "groq_configured": groq_configured,
                "explanation_engine": (
                    "groq_llm" if groq_configured else "deterministic_fallback"
                ),
                "timestamp": datetime.now(timezone.utc).isoformat(),
            }
        ),
        200,
    )
