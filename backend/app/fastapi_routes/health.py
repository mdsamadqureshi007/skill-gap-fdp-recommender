"""Health-check and Prometheus metrics FastAPI routes."""

from datetime import datetime, timezone
import os
from fastapi import APIRouter

from app.fastapi_routes._helpers import get_cfg_value
from app.metrics import prometheus_metrics_response

router = APIRouter(tags=["health-and-metrics"])


@router.get("/api/health")
def health_check():
    """Return service health metadata without exposing sensitive config."""
    groq_key = get_cfg_value("GROQ_API_KEY", os.getenv("GROQ_API_KEY") or "")
    groq_configured = bool(str(groq_key or "").strip())
    return {
        "status": "ok",
        "service": get_cfg_value("APP_NAME", "Skill Gap and FDP Recommender API"),
        "version": get_cfg_value("APP_VERSION", "1.0.0"),
        "environment": get_cfg_value("FLASK_ENV", "development"),
        "framework": "fastapi",
        "groq_configured": groq_configured,
        "explanation_engine": (
            "groq_llm" if groq_configured else "deterministic_fallback"
        ),
        "timestamp": datetime.now(timezone.utc).isoformat(),
    }


@router.get("/metrics", include_in_schema=False)
def metrics_endpoint():
    """Expose Prometheus metrics for scraping."""
    return prometheus_metrics_response()
