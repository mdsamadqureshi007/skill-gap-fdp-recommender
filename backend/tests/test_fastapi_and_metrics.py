"""Tests for Stage 4 FastAPI migration, rollback path, and Stage 8 Prometheus metrics."""

from fastapi import FastAPI
from fastapi.testclient import TestClient
from flask import Flask

from app import create_app


def test_fastapi_default_openapi_and_endpoint_parity(tmp_path):
    db_file = str(tmp_path / "fastapi_stage4.db")
    chroma_dir = str(tmp_path / "fastapi_chroma")
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "CHROMA_PERSIST_DIR": chroma_dir,
            "DISABLE_VECTOR_AUTO_SYNC": True,
            "GROQ_API_KEY": "",
        }
    )
    assert isinstance(app, FastAPI)

    client = TestClient(app)

    # OpenAPI schema and docs must be live and cover migrated routers
    openapi = client.get("/openapi.json")
    assert openapi.status_code == 200
    paths = openapi.json()["paths"]
    for expected in (
        "/api/health",
        "/api/faculty",
        "/api/fdps",
        "/api/attendance",
        "/api/categories",
        "/api/dashboard",
        "/api/skill-gaps/{faculty_id}",
        "/api/recommendations/{faculty_id}",
        "/api/embeddings/status",
        "/api/documents/extract-faculty",
        "/api/datasets/export/{dataset_type}",
        "/api/external-fdps/staging",
    ):
        assert expected in paths

    docs = client.get("/docs")
    assert docs.status_code == 200

    # Health check reports FastAPI runtime cleanly without secrets
    health = client.get("/api/health")
    assert health.status_code == 200
    hjson = health.json()
    assert hjson["status"] == "ok"
    assert hjson["framework"] == "fastapi"

    # Unauthenticated request to protected resource is blocked cleanly with 401
    unauth = client.get("/api/faculty/999999")
    assert unauth.status_code == 401

    # Authenticate via real admin login and verify 404 Not Found + Prometheus metrics
    from app.services.auth_service import create_admin_user

    create_admin_user(
        name="FastAPI Admin",
        email="fa.admin@college.edu",
        password="AdminPass123!",
        db_path=db_file,
    )
    login_res = client.post(
        "/api/auth/login",
        json={"email": "fa.admin@college.edu", "password": "AdminPass123!"},
    )
    assert login_res.status_code == 200

    # Trigger a 404 to populate error metrics as well
    miss = client.get("/api/faculty/999999")
    assert miss.status_code == 404
    assert miss.json()["error"] == "Not Found"

    # Prometheus /metrics endpoint exposes counters, latency histograms, errors, and app info
    metrics_resp = client.get("/metrics")
    assert metrics_resp.status_code == 200
    metrics_text = metrics_resp.text
    assert "http_requests_total" in metrics_text
    assert "http_request_duration_seconds_bucket" in metrics_text
    assert "http_errors_total" in metrics_text
    assert "http_requests_in_progress" in metrics_text
    assert "skillgap_app_info" in metrics_text


def test_flask_rollback_factory_works(tmp_path):
    """Verify BACKEND_FRAMEWORK=flask cleanly instantiates the rollback Flask app."""
    db_file = str(tmp_path / "flask_rollback.db")
    flask_app = create_app(
        {
            "BACKEND_FRAMEWORK": "flask",
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "GROQ_API_KEY": "",
        }
    )
    assert isinstance(flask_app, Flask)
    client = flask_app.test_client()
    res = client.get("/api/health")
    assert res.status_code == 200
    assert res.get_json()["status"] == "ok"
