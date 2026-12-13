"""Application configuration loaded from environment variables."""

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")


def _resolve_backend_path(raw_path: str, default_rel: str) -> str:
    """Resolve relative paths against backend/ so scripts work from any CWD."""
    target = Path(raw_path or default_rel)
    if not target.is_absolute():
        target = (BASE_DIR / target).resolve()
    return str(target)


class Config:
    """Base configuration for the Skill Gap and FDP Recommender API."""

    APP_NAME = "Skill Gap and FDP Recommender API"
    APP_VERSION = "1.0.0"
    FLASK_ENV = os.getenv("FLASK_ENV", "development")
    DEBUG = os.getenv("FLASK_DEBUG", "false").lower() == "true"
    HOST = os.getenv("HOST", "127.0.0.1")
    PORT = int(os.getenv("PORT", "5000"))
    MAX_CONTENT_LENGTH = int(os.getenv("MAX_CONTENT_LENGTH", str(16 * 1024 * 1024)))

    DATABASE_PATH = _resolve_backend_path(
        os.getenv("DATABASE_PATH", ""), "../data/skill_gap_fdp.db"
    )
    CHROMA_PERSIST_DIR = _resolve_backend_path(
        os.getenv("CHROMA_PERSIST_DIR", ""), "../data/chroma_db"
    )
    EMBEDDING_MODEL_NAME = os.getenv(
        "EMBEDDING_MODEL_NAME", "sentence-transformers/all-MiniLM-L6-v2"
    )
    EMBEDDING_BACKEND = (
        os.getenv("EMBEDDING_BACKEND", "auto").strip().lower() or "auto"
    )
    EMBEDDING_BATCH_SIZE = max(
        1, min(32, int(os.getenv("EMBEDDING_BATCH_SIZE", "4")))
    )
    GROQ_API_KEY = os.getenv("GROQ_API_KEY", "").strip()
    GROQ_MODEL = os.getenv("GROQ_MODEL", "openai/gpt-oss-120b").strip()

    # Authentication & Cookie/CSRF configuration (never hardcode JWT_SECRET_KEY)
    JWT_SECRET_KEY = os.getenv("JWT_SECRET_KEY", "").strip()
    JWT_ALGORITHM = os.getenv("JWT_ALGORITHM", "HS256").strip() or "HS256"
    JWT_EXPIRES_MINUTES = int(os.getenv("JWT_EXPIRES_MINUTES", "60"))
    AUTH_COOKIE_NAME = os.getenv("AUTH_COOKIE_NAME", "skillgap_access_token").strip()
    CSRF_COOKIE_NAME = os.getenv("CSRF_COOKIE_NAME", "skillgap_csrf_token").strip()
    AUTH_COOKIE_SAMESITE = (
        os.getenv("AUTH_COOKIE_SAMESITE", "lax").strip().lower() or "lax"
    )
    AUTH_COOKIE_SECURE = (
        os.getenv(
            "AUTH_COOKIE_SECURE",
            "true" if os.getenv("FLASK_ENV", "development").lower() == "production" else "false",
        ).lower()
        == "true"
    )

    raw_origins = os.getenv(
        "CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173"
    )
    CORS_ORIGINS = [
        origin.strip() for origin in raw_origins.split(",") if origin.strip()
    ]
