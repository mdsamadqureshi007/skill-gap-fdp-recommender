"""Tests for the Milestone 0 health-check and error handling."""

from app import create_app


def test_health_check_returns_ok(tmp_path):
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": str(tmp_path / "health.db"),
            "GROQ_API_KEY": "",
        }
    )
    client = app.test_client()

    response = client.get("/api/health")
    assert response.status_code == 200

    data = response.get_json()
    assert data["status"] == "ok"
    assert data["service"] == "Skill Gap and FDP Recommender API"
    assert data["groq_configured"] is False
    assert data["explanation_engine"] == "deterministic_fallback"
    assert "version" in data
    assert "timestamp" in data


def test_health_check_reports_groq_configured_without_leaking_key(tmp_path):
    secret = "gsk_test_never_expose_this_secret"
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": str(tmp_path / "health_groq.db"),
            "GROQ_API_KEY": secret,
        }
    )
    client = app.test_client()

    response = client.get("/api/health")
    assert response.status_code == 200
    raw_text = response.get_data(as_text=True)
    assert secret not in raw_text

    data = response.get_json()
    assert data["groq_configured"] is True
    assert data["explanation_engine"] == "groq_llm"


def test_unknown_route_returns_json_404():
    app = create_app({"TESTING": True})
    client = app.test_client()

    response = client.get("/api/nonexistent")
    assert response.status_code == 404

    data = response.get_json()
    assert data["error"] == "Not Found"
