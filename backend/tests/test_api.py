"""Integration tests for Flask REST APIs, validation, and error handling."""

import pytest

from app import create_app
from app.database.seed import seed_database
from tests.auth_test_helpers import login_as_admin


@pytest.fixture()
def client(tmp_path):
    db_file = str(tmp_path / "api_test.db")
    seed_database(db_file)
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "DISABLE_VECTOR_AUTO_SYNC": True,
        }
    )
    return login_as_admin(app, db_file)


def test_faculty_crud_and_validation(client):
    # List seeded synthetic faculty
    res = client.get("/api/faculty")
    assert res.status_code == 200
    assert res.get_json()["count"] == 12

    # Validation error on empty name
    bad = client.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-TEST-01",
            "name": "",
            "department": "CSE",
            "designation": "Assistant Professor",
        },
    )
    assert bad.status_code == 400
    assert bad.get_json()["error"] == "Validation Error"

    # Create valid faculty with new subject and research interest
    created_res = client.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-TEST-01",
            "name": "Dr. Test Faculty",
            "email": "test.faculty@example.edu",
            "department": "CSE",
            "designation": "Assistant Professor",
            "subjects": ["Machine Learning", "Quantum Software"],
            "research_interests": ["Retrieval-Augmented Generation (RAG) & LLMs"],
        },
    )
    assert created_res.status_code == 201
    fac = created_res.get_json()["faculty"]
    fac_id = fac["id"]
    assert fac["faculty_code"] == "FAC-TEST-01"
    assert len(fac["subjects"]) == 2

    # Update faculty
    upd_res = client.put(
        f"/api/faculty/{fac_id}",
        json={
            "faculty_code": "FAC-TEST-01",
            "name": "Dr. Test Faculty Updated",
            "email": "test.faculty@example.edu",
            "department": "AI & DS",
            "designation": "Associate Professor",
            "subjects": ["Machine Learning"],
            "research_interests": ["Explainable AI & Computer Vision"],
        },
    )
    assert upd_res.status_code == 200
    assert upd_res.get_json()["faculty"]["department"] == "AI & DS"
    assert len(upd_res.get_json()["faculty"]["subjects"]) == 1

    # Delete faculty
    del_res = client.delete(f"/api/faculty/{fac_id}")
    assert del_res.status_code == 200
    assert client.get(f"/api/faculty/{fac_id}").status_code == 404


def test_fdp_crud_and_date_validation(client):
    res = client.get("/api/fdps")
    assert res.status_code == 200
    assert res.get_json()["count"] == 24

    # Invalid date range (end_date < start_date)
    bad = client.post(
        "/api/fdps",
        json={
            "fdp_code": "FDP-TEST-01",
            "title": "Invalid Dates FDP",
            "description": "Testing date check",
            "primary_category_id": 1,
            "organizer": "Test Org",
            "start_date": "2026-06-10",
            "end_date": "2026-06-05",
            "duration_hours": 10,
            "mode": "Online",
            "topics": "Testing",
        },
    )
    assert bad.status_code == 400

    created = client.post(
        "/api/fdps",
        json={
            "fdp_code": "FDP-TEST-01",
            "title": "Vector Search & RAG Workshop",
            "description": "Hands-on workshop covering ChromaDB and Flask APIs.",
            "primary_category_id": 2,
            "secondary_category_ids": [1],
            "organizer": "Test Academy",
            "start_date": "2026-06-05",
            "end_date": "2026-06-09",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "ChromaDB, embeddings, Groq",
        },
    )
    assert created.status_code == 201
    fdp_id = created.get_json()["fdp"]["id"]

    upd = client.put(
        f"/api/fdps/{fdp_id}",
        json={
            "fdp_code": "FDP-TEST-01",
            "title": "Vector Search & RAG Workshop Updated",
            "description": "Updated description.",
            "primary_category_id": 2,
            "organizer": "Test Academy",
            "start_date": "2026-06-05",
            "end_date": "2026-06-09",
            "duration_hours": 30,
            "mode": "Hybrid",
            "topics": "ChromaDB, embeddings, Groq, evaluation",
        },
    )
    assert upd.status_code == 200
    assert upd.get_json()["fdp"]["duration_hours"] == 30

    assert client.delete(f"/api/fdps/{fdp_id}").status_code == 200


def test_attendance_duplicate_prevention_and_dashboard(client):
    # SYN-FAC-004 (id=4) has 0 attendance in seed; record new attendance for fdp_id=18
    res = client.post(
        "/api/attendance",
        json={
            "faculty_id": 4,
            "fdp_id": 18,
            "attended_date": "2026-03-01",
            "completion_status": "Certified",
        },
    )
    assert res.status_code == 201
    att_id = res.get_json()["attendance"]["id"]

    # Duplicate entry returns 409 Conflict
    dup = client.post(
        "/api/attendance",
        json={
            "faculty_id": 4,
            "fdp_id": 18,
            "attended_date": "2026-03-01",
            "completion_status": "Completed",
        },
    )
    assert dup.status_code == 409

    # Dashboard endpoint aggregates cleanly
    dash = client.get("/api/dashboard")
    assert dash.status_code == 200
    totals = dash.get_json()["totals"]
    assert totals["total_faculty"] == 12
    assert totals["total_fdps"] == 24
    assert totals["total_attendance"] == 19

    # Delete attendance record
    assert client.delete(f"/api/attendance/{att_id}").status_code == 200
