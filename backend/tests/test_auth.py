"""Comprehensive tests for authentication, bcrypt hashing, JWT cookies, CSRF, revocation, and RBAC."""

import logging
import pytest
from fastapi.testclient import TestClient

from app import create_app
from app.database.db import get_db_connection, init_db
from app.models.faculty_model import create_faculty
from app.models.fdp_model import create_fdp
from app.services.auth_service import (
    bootstrap_admin_from_env,
    create_admin_user,
    hash_password,
    validate_jwt_configuration,
    verify_password,
)
from tests.auth_test_helpers import login_as_admin


def _seed_two_faculty_and_fdp(db_path: str) -> tuple[dict, dict, dict]:
    conn = get_db_connection(db_path)
    try:
        cats = {
            r["slug"]: r["id"]
            for r in conn.execute("SELECT id, slug FROM skill_categories").fetchall()
        }
    finally:
        conn.close()

    fac_a = create_faculty(
        {
            "faculty_code": "AUTH-FAC-A",
            "name": "Dr. Alice Auth",
            "email": "alice@college.edu",
            "department": "CSE",
            "designation": "Associate Professor",
            "subjects": ["Machine Learning"],
            "research_interests": ["Generative AI"],
        },
        db_path=db_path,
    )
    fac_b = create_faculty(
        {
            "faculty_code": "AUTH-FAC-B",
            "name": "Dr. Bob Auth",
            "email": "bob@college.edu",
            "department": "IT",
            "designation": "Professor",
            "subjects": ["Cybersecurity"],
            "research_interests": ["Zero Trust Security"],
        },
        db_path=db_path,
    )
    fdp = create_fdp(
        {
            "fdp_code": "AUTH-FDP-01",
            "title": "Applied Generative AI Systems",
            "description": "Hands-on LLM and RAG workshop.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [cats["ai-ml"]],
            "organizer": "AICTE Lab",
            "start_date": "2027-09-01",
            "end_date": "2027-09-05",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "LLMs, RAG, Python",
        },
        db_path=db_path,
    )
    return fac_a, fac_b, fdp


def test_bcrypt_hashing_production_secret_guard_and_admin_bootstrap(tmp_path, monkeypatch):
    # 1. bcrypt produces distinct salted hashes and verifies cleanly
    h1 = hash_password("StrongPass123")
    h2 = hash_password("StrongPass123")
    assert h1 != h2
    assert h1.startswith("$2")
    assert "StrongPass123" not in h1
    assert verify_password("StrongPass123", h1) is True
    assert verify_password("WrongPass123", h1) is False

    # 2. Production startup guard refuses missing or short JWT_SECRET_KEY
    monkeypatch.delenv("JWT_SECRET_KEY", raising=False)
    with pytest.raises(RuntimeError, match="JWT_SECRET_KEY"):
        validate_jwt_configuration({"FLASK_ENV": "production", "TESTING": False, "JWT_SECRET_KEY": ""})
    with pytest.raises(RuntimeError, match="at least 32 characters"):
        validate_jwt_configuration({"FLASK_ENV": "production", "TESTING": False, "JWT_SECRET_KEY": "short-secret"})

    # 3. Bootstrap admin strictly via env vars (idempotent)
    db_file = str(tmp_path / "bootstrap.db")
    init_db(db_file)
    monkeypatch.setenv("ADMIN_BOOTSTRAP_EMAIL", "coordinator@college.edu")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_PASSWORD", "AdminBoot99!")
    monkeypatch.setenv("ADMIN_BOOTSTRAP_NAME", "FDP Coordinator")
    created = bootstrap_admin_from_env(db_file)
    assert created is not None
    assert created["role"] == "admin"
    assert "password_hash" not in created
    # Repeating bootstrap does not duplicate or overwrite
    assert bootstrap_admin_from_env(db_file) is None


def test_registration_privilege_escalation_blocked_cookies_csrf_and_logout_revocation(tmp_path, caplog):
    db_file = str(tmp_path / "auth_lifecycle.db")
    init_db(db_file)
    fac_a, _fac_b, _fdp = _seed_two_faculty_and_fdp(db_file)

    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "DISABLE_VECTOR_AUTO_SYNC": True,
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }
    )
    client = TestClient(app)

    # 1. Privilege escalation attempt via public registration must fail (403)
    with caplog.at_level(logging.INFO):
        esc = client.post(
            "/api/auth/register",
            json={
                "name": "Evil Admin",
                "email": "evil@college.edu",
                "password": "Password123!",
                "role": "admin",
            },
        )
    assert esc.status_code == 403
    assert "Password123!" not in caplog.text

    # 2. Weak passwords rejected cleanly
    weak = client.post(
        "/api/auth/register",
        json={"name": "Weak", "email": "weak@college.edu", "password": "abc"},
    )
    assert weak.status_code == 400

    # 3. Valid registration ALWAYS creates faculty role, auto-links matching faculty_id, sets HttpOnly cookie
    reg = client.post(
        "/api/auth/register",
        json={
            "name": "Dr. Alice Auth",
            "email": "ALICE@college.edu",
            "password": "AlicePass123!",
        },
    )
    assert reg.status_code == 201
    reg_data = reg.json()
    assert reg_data["user"]["role"] == "faculty"
    assert reg_data["user"]["faculty_id"] == fac_a["id"]
    assert "password_hash" not in reg_data["user"]
    assert "access_token" not in reg_data
    set_cookie_headers = reg.headers.get_list("set-cookie")
    assert any("skillgap_access_token=" in h and "HttpOnly" in h for h in set_cookie_headers)
    assert any("skillgap_csrf_token=" in h for h in set_cookie_headers)

    # Duplicate email registration -> 409 Conflict
    dup = client.post(
        "/api/auth/register",
        json={"name": "Dup", "email": "alice@college.edu", "password": "AlicePass123!"},
    )
    assert dup.status_code == 409

    # Wrong password -> uniform 401
    bad_login = client.post(
        "/api/auth/login",
        json={"email": "alice@college.edu", "password": "WrongPassword99"},
    )
    assert bad_login.status_code == 401

    # Fresh login as Alice
    login_res = client.post(
        "/api/auth/login",
        json={"email": "alice@college.edu", "password": "AlicePass123!"},
    )
    assert login_res.status_code == 200
    csrf_token = login_res.json()["csrf_token"]
    saved_cookie = login_res.cookies.get("skillgap_access_token")
    assert saved_cookie

    # Cookie-authenticated state-changing request WITHOUT X-CSRF-Token must fail with 403
    no_csrf = client.post(f"/api/recommendations/{fac_a['id']}", json={"use_llm": False})
    assert no_csrf.status_code == 403
    assert "CSRF" in no_csrf.json()["message"]

    # Cookie-authenticated state-changing request WITH valid X-CSRF-Token succeeds
    with_csrf = client.post(
        f"/api/recommendations/{fac_a['id']}",
        json={"use_llm": False},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert with_csrf.status_code == 200

    # Logout without CSRF rejected; logout WITH CSRF revokes jti server-side
    assert client.post("/api/auth/logout").status_code == 403
    out_res = client.post("/api/auth/logout", headers={"X-CSRF-Token": csrf_token})
    assert out_res.status_code == 200

    # Logged-out client cannot access /api/auth/me even if stolen cookie is replayed
    assert client.get("/api/auth/me").status_code == 401
    replay_client = TestClient(app)
    replay_client.cookies.set("skillgap_access_token", saved_cookie)
    assert replay_client.get("/api/auth/me").status_code == 401


def test_all_protected_endpoints_reject_unauthenticated_and_enforce_faculty_isolation(tmp_path):
    db_file = str(tmp_path / "rbac_isolation.db")
    chroma_dir = str(tmp_path / "rbac_chroma")
    init_db(db_file)
    fac_a, fac_b, fdp = _seed_two_faculty_and_fdp(db_file)

    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "CHROMA_PERSIST_DIR": chroma_dir,
            "DISABLE_VECTOR_AUTO_SYNC": True,
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }
    )

    # 1. Public health/metrics work without login; EVERY protected API endpoint returns 401
    anon = TestClient(app)
    assert anon.get("/api/health").status_code == 200
    for method, path in [
        ("GET", "/api/auth/me"),
        ("GET", "/api/dashboard"),
        ("GET", "/api/faculty"),
        ("GET", f"/api/faculty/{fac_a['id']}"),
        ("POST", "/api/faculty"),
        ("GET", "/api/fdps"),
        ("POST", "/api/fdps"),
        ("GET", "/api/attendance"),
        ("GET", "/api/categories"),
        ("GET", f"/api/skill-gaps/{fac_a['id']}"),
        ("GET", f"/api/recommendations/{fac_a['id']}"),
        ("POST", f"/api/recommendations/{fac_a['id']}"),
        ("GET", "/api/embeddings/status"),
        ("POST", "/api/embeddings/reindex"),
        ("POST", "/api/documents/extract-faculty"),
        ("GET", "/api/datasets/export/faculty"),
        ("GET", "/api/external-fdps/staging"),
    ]:
        resp = anon.request(method, path)
        assert resp.status_code == 401, f"Expected 401 for unauthenticated {method} {path}, got {resp.status_code}"

    # 2. Register Faculty A (alice) — verify isolation from Faculty B & Admin endpoints
    c_alice = TestClient(app)
    reg_a = c_alice.post(
        "/api/auth/register",
        json={"name": "Alice", "email": "alice@college.edu", "password": "AlicePass123!"},
    )
    assert reg_a.status_code == 201
    csrf_a = reg_a.json()["csrf_token"]

    # Own data allowed
    fac_list = c_alice.get("/api/faculty").json()
    assert fac_list["count"] == 1
    assert fac_list["faculty"][0]["id"] == fac_a["id"]
    assert c_alice.get(f"/api/faculty/{fac_a['id']}").status_code == 200
    assert c_alice.get(f"/api/skill-gaps/{fac_a['id']}").status_code == 200
    assert c_alice.get(f"/api/recommendations/{fac_a['id']}?use_llm=false").status_code == 200
    dash_a = c_alice.get("/api/dashboard").json()
    assert len(dash_a["faculty_coverage"]) == 1
    assert dash_a["faculty_coverage"][0]["faculty_id"] == fac_a["id"]

    # Cross-faculty access strictly forbidden (403)
    assert c_alice.get(f"/api/faculty/{fac_b['id']}").status_code == 403
    assert c_alice.get(f"/api/skill-gaps/{fac_b['id']}").status_code == 403
    assert c_alice.get(f"/api/recommendations/{fac_b['id']}?use_llm=false").status_code == 403
    assert c_alice.post(
        f"/api/recommendations/{fac_b['id']}",
        json={"use_llm": False},
        headers={"X-CSRF-Token": csrf_a},
    ).status_code == 403
    assert c_alice.get(f"/api/attendance?faculty_id={fac_b['id']}").status_code == 403
    assert c_alice.post(
        "/api/documents/import-linkedin-url",
        json={"linkedin_url": "https://www.linkedin.com/in/bob", "target_faculty_id": fac_b["id"]},
        headers={"X-CSRF-Token": csrf_a},
    ).status_code == 403

    # Admin-only actions strictly forbidden (403) for faculty role
    assert c_alice.delete(
        f"/api/faculty/{fac_a['id']}", headers={"X-CSRF-Token": csrf_a}
    ).status_code == 403
    assert c_alice.delete(
        f"/api/fdps/{fdp['id']}", headers={"X-CSRF-Token": csrf_a}
    ).status_code == 403
    assert c_alice.get("/api/datasets/export/faculty").status_code == 403
    assert c_alice.get("/api/external-fdps/staging").status_code == 403
    assert c_alice.post(
        "/api/embeddings/reindex", json={}, headers={"X-CSRF-Token": csrf_a}
    ).status_code == 403

    # 3. Admin provisioned via CLI/service helper can access all faculty and admin operations
    admin_client = login_as_admin(app, db_file)
    assert admin_client.get("/api/faculty").get_json()["count"] == 2
    assert admin_client.get(f"/api/recommendations/{fac_b['id']}?use_llm=false").status_code == 200
    assert admin_client.get("/api/datasets/export/faculty").status_code == 200
    assert admin_client.get("/api/external-fdps/staging").status_code == 200


def test_flask_rollback_enforces_identical_auth_csrf_and_rbac(tmp_path):
    db_file = str(tmp_path / "flask_auth.db")
    init_db(db_file)
    create_admin_user(
        name="Rollback Admin",
        email="rb.admin@college.edu",
        password="AdminPass123!",
        db_path=db_file,
    )
    flask_app = create_app(
        {
            "BACKEND_FRAMEWORK": "flask",
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "DISABLE_VECTOR_AUTO_SYNC": True,
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }
    )
    c = flask_app.test_client()
    assert c.get("/api/faculty").status_code == 401
    assert c.get("/api/health").status_code == 200

    # Register faculty via Flask rollback
    reg = c.post(
        "/api/auth/register",
        json={"name": "Flask Faculty", "email": "ff@college.edu", "password": "FacultyPass123!"},
    )
    assert reg.status_code == 201
    csrf = reg.get_json()["csrf_token"]
    assert c.get("/api/external-fdps/staging").status_code == 403
    assert c.post("/api/auth/logout").status_code == 403
    assert c.post("/api/auth/logout", headers={"X-CSRF-Token": csrf}).status_code == 200
    assert c.get("/api/auth/me").status_code == 401


def test_non_destructive_auth_migration_preserves_existing_records(tmp_path):
    """Existing SQLite DBs missing auth tables migrate cleanly without deleting any rows."""
    import sqlite3

    legacy_db = str(tmp_path / "legacy_pre_auth.db")
    conn = sqlite3.connect(legacy_db)
    conn.executescript(
        """
        CREATE TABLE skill_categories (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            slug TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL UNIQUE,
            parent_domain TEXT NOT NULL,
            description TEXT NOT NULL,
            keywords TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE faculty (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            faculty_code TEXT NOT NULL UNIQUE,
            name TEXT NOT NULL,
            email TEXT UNIQUE,
            department TEXT NOT NULL,
            designation TEXT NOT NULL,
            is_synthetic INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        CREATE TABLE fdps (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            fdp_code TEXT NOT NULL UNIQUE,
            title TEXT NOT NULL,
            description TEXT NOT NULL,
            primary_category_id INTEGER NOT NULL,
            organizer TEXT NOT NULL,
            start_date TEXT NOT NULL,
            end_date TEXT NOT NULL,
            duration_hours INTEGER NOT NULL,
            mode TEXT NOT NULL DEFAULT 'Online',
            topics TEXT NOT NULL,
            is_synthetic INTEGER NOT NULL DEFAULT 0,
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now'))
        );
        INSERT INTO skill_categories (id, slug, name, parent_domain, description, keywords)
        VALUES (1, 'ai-ml', 'AI & ML', 'AI', 'AI fundamentals', 'ai,ml');
        INSERT INTO faculty (id, faculty_code, name, email, department, designation)
        VALUES (1, 'PRE-001', 'Dr. Legacy Preserved', 'legacy@college.edu', 'CSE', 'Professor');
        INSERT INTO fdps (id, fdp_code, title, description, primary_category_id, organizer, start_date, end_date, duration_hours, topics)
        VALUES (1, 'FDP-PRE-1', 'Legacy FDP', 'Preserved FDP', 1, 'IIT', '2027-01-01', '2027-01-05', 30, 'AI');
        """
    )
    conn.commit()
    conn.close()

    init_db(legacy_db)

    check = get_db_connection(legacy_db)
    try:
        tables = {
            r["name"]
            for r in check.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        assert "users" in tables
        assert "auth_revoked_tokens" in tables
        fac = check.execute("SELECT faculty_code, name FROM faculty WHERE id = 1").fetchone()
        fdp = check.execute("SELECT fdp_code, title FROM fdps WHERE id = 1").fetchone()
        assert fac["faculty_code"] == "PRE-001"
        assert fac["name"] == "Dr. Legacy Preserved"
        assert fdp["fdp_code"] == "FDP-PRE-1"
    finally:
        check.close()
