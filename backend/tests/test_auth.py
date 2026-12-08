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


def test_faculty_self_onboarding_resume_email_mismatch_shared_catalogue_and_isolation(tmp_path):
    """End-to-end test: newly registered faculty self-onboards with resume, links profile, uses shared FDP catalogue, and stays isolated."""
    db_file = str(tmp_path / "self_onboard.db")
    chroma_dir = str(tmp_path / "self_onboard_chroma")
    init_db(db_file)

    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "CHROMA_PERSIST_DIR": chroma_dir,
            "GROQ_API_KEY": "",
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }
    )

    # 1. Admin populates shared FDP catalogue (synced to ChromaDB)
    admin_client = login_as_admin(app, db_file)
    cats = {c["slug"]: c["id"] for c in admin_client.get("/api/categories").get_json()["categories"]}
    fdp_res = admin_client.post(
        "/api/fdps",
        json={
            "fdp_code": "SHARED-FDP-01",
            "title": "Applied Generative AI & RAG for Engineering Faculty",
            "description": "Hands-on LLM, embeddings, and retrieval systems FDP.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [cats["ai-ml"]],
            "organizer": "IIT Academy",
            "start_date": "2027-07-01",
            "end_date": "2027-07-05",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "LLMs, Generative AI, RAG, Embeddings",
        },
    )
    assert fdp_res.status_code == 201
    shared_fdp_id = fdp_res.get_json()["fdp"]["id"]

    # 2. Faculty A registers cleanly (faculty_id starts None)
    c_fac_a = TestClient(app)
    reg_a = c_fac_a.post(
        "/api/auth/register",
        json={
            "name": "Prof. Ananya",
            "email": "ananya@college.edu",
            "password": "FacultyPass123!",
        },
    )
    assert reg_a.status_code == 201
    csrf_a = reg_a.json()["csrf_token"]
    assert reg_a.json()["user"]["faculty_id"] is None

    # 3. Faculty A extracts resume text containing a DIFFERENT personal contact email
    ext_res = c_fac_a.post(
        "/api/documents/extract-faculty",
        json={
            "text": (
                "Name: Prof. Ananya Rao\n"
                "Email: ananya.personal@gmail.com\n"
                "Department: CSE\n"
                "Designation: Assistant Professor\n"
                "Qualifications: Ph.D. Machine Learning\n"
                "Subjects Taught: Artificial Intelligence, Database Management Systems\n"
                "Research Interests: Generative AI, Retrieval-Augmented Generation"
            )
        },
        headers={"X-CSRF-Token": csrf_a},
    )
    assert ext_res.status_code == 200
    assert ext_res.json()["extracted"]["email"] == "ananya.personal@gmail.com"

    # Saving self-profile with personal resume email succeeds and explicitly links faculty_id
    save_a = c_fac_a.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-SELF-01",
            "name": "Prof. Ananya Rao",
            "email": "ananya.personal@gmail.com",
            "department": "CSE",
            "designation": "Assistant Professor",
            "qualifications": "Ph.D. Machine Learning",
            "subjects": ["Artificial Intelligence", "Database Management Systems"],
            "research_interests": ["Generative AI", "Retrieval-Augmented Generation"],
            "source_type": "text_extracted",
        },
        headers={"X-CSRF-Token": csrf_a},
    )
    assert save_a.status_code == 201
    fac_a_id = save_a.json()["faculty"]["id"]

    me_a = c_fac_a.get("/api/auth/me")
    assert me_a.status_code == 200
    assert me_a.json()["user"]["faculty_id"] == fac_a_id
    assert me_a.json()["user"]["role"] == "faculty"

    # Creating a second profile by the same faculty user is blocked (403)
    dup_profile = c_fac_a.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-SELF-02",
            "name": "Second Profile",
            "department": "CSE",
            "designation": "Lecturer",
        },
        headers={"X-CSRF-Token": csrf_a},
    )
    assert dup_profile.status_code == 403

    # Faculty A can browse shared FDP catalogue, inspect skill gaps, and generate personalized recommendations
    assert c_fac_a.get("/api/fdps").json()["count"] == 1
    gaps_a = c_fac_a.get(f"/api/skill-gaps/{fac_a_id}")
    assert gaps_a.status_code == 200
    rec_a = c_fac_a.get(f"/api/recommendations/{fac_a_id}?use_llm=false")
    assert rec_a.status_code == 200
    assert len(rec_a.json()["recommendations"]) == 1
    assert rec_a.json()["recommendations"][0]["fdp_code"] == "SHARED-FDP-01"
    assert shared_fdp_id > 0

    # Faculty A still cannot modify shared FDP catalogue (require_admin preserved)
    assert (
        c_fac_a.post(
            "/api/fdps",
            json={"fdp_code": "HACK"},
            headers={"X-CSRF-Token": csrf_a},
        ).status_code
        == 403
    )

    # 4. Faculty B registers and attempts email takeover of Faculty A -> rejected (409 Conflict)
    c_fac_b = TestClient(app)
    reg_b = c_fac_b.post(
        "/api/auth/register",
        json={
            "name": "Prof. Vikram",
            "email": "vikram@college.edu",
            "password": "FacultyPass123!",
        },
    )
    assert reg_b.status_code == 201
    csrf_b = reg_b.json()["csrf_token"]

    for stolen_email in ("ananya@college.edu", "ananya.personal@gmail.com"):
        takeover = c_fac_b.post(
            "/api/faculty",
            json={
                "faculty_code": "FAC-THIEF",
                "name": "Attempt",
                "email": stolen_email,
                "department": "CSE",
                "designation": "Lecturer",
            },
            headers={"X-CSRF-Token": csrf_b},
        )
        assert takeover.status_code == 409

    # Faculty B creates own legitimate profile -> sees 0 recommendations overlap/leakage from Faculty A
    save_b = c_fac_b.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-SELF-B",
            "name": "Prof. Vikram",
            "department": "IT",
            "designation": "Professor",
            "subjects": ["Cloud Computing"],
        },
        headers={"X-CSRF-Token": csrf_b},
    )
    assert save_b.status_code == 201
    fac_b_id = save_b.json()["faculty"]["id"]
    assert c_fac_b.get(f"/api/faculty/{fac_a_id}").status_code == 403
    assert c_fac_b.get(f"/api/skill-gaps/{fac_a_id}").status_code == 403
    assert c_fac_b.get(f"/api/recommendations/{fac_a_id}?use_llm=false").status_code == 403
    assert c_fac_b.get("/api/faculty").json()["count"] == 1
    assert c_fac_b.get("/api/faculty").json()["faculty"][0]["id"] == fac_b_id


def test_cross_faculty_negative_rbac_unlinked_extraction_atomic_link_and_flask_parity(tmp_path):
    """Verify negative RBAC for attendance/update/unlinked extraction, atomic rollback on link failure, and Flask parity."""
    from app.models.user_model import link_user_to_faculty
    from app.services.auth_service import create_faculty_for_user
    from app.utils.validators import ConflictError, ForbiddenError

    db_file = str(tmp_path / "rbac_strict.db")
    chroma_dir = str(tmp_path / "rbac_strict_chroma")
    init_db(db_file)

    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "CHROMA_PERSIST_DIR": chroma_dir,
            "DISABLE_VECTOR_AUTO_SYNC": True,
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }
    )

    admin_client = login_as_admin(app, db_file)
    cats = {c["slug"]: c["id"] for c in admin_client.get("/api/categories").get_json()["categories"]}
    fdp = admin_client.post(
        "/api/fdps",
        json={
            "fdp_code": "STRICT-FDP-01",
            "title": "Cloud Native Systems",
            "description": "Cloud architecture workshop.",
            "primary_category_id": cats["cloud-devops"],
            "organizer": "NIT Lab",
            "start_date": "2027-08-01",
            "end_date": "2027-08-05",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "Docker, Cloud",
        },
    ).get_json()["fdp"]

    # Register & onboard Faculty A
    c_a = TestClient(app)
    reg_a = c_a.post(
        "/api/auth/register",
        json={"name": "Alice", "email": "alice.strict@college.edu", "password": "FacultyPass123!"},
    )
    csrf_a = reg_a.json()["csrf_token"]
    fac_a = c_a.post(
        "/api/faculty",
        json={
            "faculty_code": "STRICT-A",
            "name": "Alice",
            "department": "CSE",
            "designation": "Professor",
        },
        headers={"X-CSRF-Token": csrf_a},
    ).json()["faculty"]
    fac_a_id = fac_a["id"]
    user_a = c_a.get("/api/auth/me").json()["user"]

    # Faculty A logs own attendance
    assert (
        c_a.post(
            "/api/attendance",
            json={"faculty_id": fac_a_id, "fdp_id": fdp["id"], "attended_date": "2027-08-05"},
            headers={"X-CSRF-Token": csrf_a},
        ).status_code
        == 201
    )

    # Unlinked Faculty B registers (faculty_id is None) -> cannot target Faculty A's document extraction
    c_b = TestClient(app)
    reg_b = c_b.post(
        "/api/auth/register",
        json={"name": "Bob", "email": "bob.strict@college.edu", "password": "FacultyPass123!"},
    )
    csrf_b = reg_b.json()["csrf_token"]
    assert reg_b.json()["user"]["faculty_id"] is None
    assert (
        c_b.post(
            "/api/documents/extract-faculty",
            json={"text": "Name: Intruder\nDepartment: CSE\nSubjects: Python", "target_faculty_id": fac_a_id},
            headers={"X-CSRF-Token": csrf_b},
        ).status_code
        == 403
    )
    assert (
        c_b.post(
            "/api/documents/import-linkedin-url",
            json={"linkedin_url": "https://www.linkedin.com/in/alice", "target_faculty_id": fac_a_id},
            headers={"X-CSRF-Token": csrf_b},
        ).status_code
        == 403
    )

    # Onboard Faculty B -> cannot read/create Faculty A's attendance or update/merge Faculty A's profile
    fac_b = c_b.post(
        "/api/faculty",
        json={"faculty_code": "STRICT-B", "name": "Bob", "department": "IT", "designation": "Lecturer"},
        headers={"X-CSRF-Token": csrf_b},
    ).json()["faculty"]
    fac_b_id = fac_b["id"]

    assert c_b.get(f"/api/attendance?faculty_id={fac_a_id}").status_code == 403
    assert c_b.get("/api/attendance").json()["count"] == 0
    assert (
        c_b.post(
            "/api/attendance",
            json={"faculty_id": fac_a_id, "fdp_id": fdp["id"], "attended_date": "2027-08-05"},
            headers={"X-CSRF-Token": csrf_b},
        ).status_code
        == 403
    )
    assert (
        c_b.put(
            f"/api/faculty/{fac_a_id}",
            json={"faculty_code": "STRICT-A", "name": "Tampered", "department": "CSE", "designation": "Professor"},
            headers={"X-CSRF-Token": csrf_b},
        ).status_code
        == 403
    )
    assert (
        c_b.post(
            f"/api/faculty/{fac_a_id}/confirm-merge",
            json={"confirmed": True, "selected_fields": ["name"], "values": {"name": "Tampered"}},
            headers={"X-CSRF-Token": csrf_b},
        ).status_code
        == 403
    )

    # Existing link protections: link_user_to_faculty never overwrites existing association & rolls back orphan insert
    with pytest.raises(ConflictError, match="already linked to this faculty profile"):
        link_user_to_faculty(user_a["id"], fac_a_id, db_path=db_file)
    with pytest.raises(ForbiddenError, match="already linked to another faculty profile"):
        link_user_to_faculty(user_a["id"], fac_b_id, db_path=db_file)

    # Simulate stale user snapshot (faculty_id=None) racing against already-linked DB row -> rollback leaves 0 orphan rows
    stale_user_a = {**user_a, "faculty_id": None}
    with pytest.raises(ForbiddenError, match="already linked to another faculty profile"):
        create_faculty_for_user(
            stale_user_a,
            {
                "faculty_code": "ORPHAN-SHOULD-ROLLBACK",
                "name": "Orphan Check",
                "email": "orphan.unused@college.edu",
                "department": "CSE",
                "designation": "Lecturer",
            },
            db_path=db_file,
        )
    conn = get_db_connection(db_file)
    try:
        assert (
            conn.execute(
                "SELECT 1 FROM faculty WHERE faculty_code = 'ORPHAN-SHOULD-ROLLBACK'"
            ).fetchone()
            is None
        )
        assert (
            conn.execute(
                "SELECT faculty_id FROM users WHERE id = ?", (user_a["id"],)
            ).fetchone()["faculty_id"]
            == fac_a_id
        )
    finally:
        conn.close()

    # Flask rollback enforces the same ownership protections for Bob and an unlinked user
    flask_app = create_app(
        {
            "BACKEND_FRAMEWORK": "flask",
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "DISABLE_VECTOR_AUTO_SYNC": True,
            "JWT_SECRET_KEY": "test-jwt-secret-key-at-least-32-chars-long",
        }
    )
    fb = flask_app.test_client()
    fb_login = fb.post(
        "/api/auth/login",
        json={"email": "bob.strict@college.edu", "password": "FacultyPass123!"},
    )
    assert fb_login.status_code == 200
    fb_csrf = fb_login.get_json()["csrf_token"]

    assert fb.get(f"/api/attendance?faculty_id={fac_a_id}").status_code == 403
    assert fb.get("/api/attendance").get_json()["count"] == 0
    assert (
        fb.post(
            "/api/attendance",
            json={"faculty_id": fac_a_id, "fdp_id": fdp["id"], "attended_date": "2027-08-05"},
            headers={"X-CSRF-Token": fb_csrf},
        ).status_code
        == 403
    )
    assert (
        fb.put(
            f"/api/faculty/{fac_a_id}",
            json={"faculty_code": "STRICT-A", "name": "Tampered", "department": "CSE", "designation": "Professor"},
            headers={"X-CSRF-Token": fb_csrf},
        ).status_code
        == 403
    )
    assert (
        fb.post(
            f"/api/faculty/{fac_a_id}/confirm-merge",
            json={"confirmed": True, "selected_fields": ["name"], "values": {"name": "Tampered"}},
            headers={"X-CSRF-Token": fb_csrf},
        ).status_code
        == 403
    )
    # Unlinked user on Flask rollback cannot extract targeting Faculty A
    fu = flask_app.test_client()
    fu_reg = fu.post(
        "/api/auth/register",
        json={"name": "Unlinked", "email": "unlinked.rb@college.edu", "password": "FacultyPass123!"},
    )
    fu_csrf = fu_reg.get_json()["csrf_token"]
    assert (
        fu.post(
            "/api/documents/extract-faculty",
            json={"text": "Name: Intruder\nDepartment: CSE\nSubjects: Python", "target_faculty_id": fac_a_id},
            headers={"X-CSRF-Token": fu_csrf},
        ).status_code
        == 403
    )
