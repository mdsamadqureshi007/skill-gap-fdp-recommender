"""Tests for deterministic Python rule-based skill-gap analysis."""

import pytest

from app import create_app
from app.database.db import get_db_connection
from app.database.seed import seed_database
from app.services.skill_gap_service import analyze_faculty_skill_gaps


@pytest.fixture()
def seeded_db(tmp_path):
    db_file = str(tmp_path / "gap_test.db")
    seed_database(db_file)
    return db_file


def _get_faculty_id_by_code(db_file: str, code: str) -> int:
    conn = get_db_connection(db_file)
    try:
        return conn.execute(
            "SELECT id FROM faculty WHERE faculty_code = ?", (code,)
        ).fetchone()["id"]
    finally:
        conn.close()


def test_broad_coverage_faculty_has_100_percent_direct_coverage(seeded_db):
    fid = _get_faculty_id_by_code(seeded_db, "SYN-FAC-001")
    result = analyze_faculty_skill_gaps(fid, db_path=seeded_db)

    assert result["summary"]["directly_relevant_gap_count"] == 0
    assert result["summary"]["coverage_percentage"] == 100.0
    assert "does not indicate lack of skill" in result["disclaimer"]


def test_zero_attendance_faculty_identifies_high_priority_potential_gaps(seeded_db):
    fid = _get_faculty_id_by_code(seeded_db, "SYN-FAC-004")
    result = analyze_faculty_skill_gaps(fid, db_path=seeded_db)

    assert result["summary"]["directly_relevant_covered"] == 0
    assert result["summary"]["directly_relevant_gap_count"] >= 2
    assert result["summary"]["unrelated_category_count"] >= 1
    high_gaps = [
        g for g in result["potential_coverage_gaps"] if g["gap_priority"] == "high"
    ]
    assert len(high_gaps) >= 2
    assert all("potential training coverage gap" in g["explanation"] for g in high_gaps)


def test_subject_research_divergence_detected(seeded_db):
    # SYN-FAC-006 teaches DBMS & OS, researches RAG/LLMs & Knowledge Graphs
    fid = _get_faculty_id_by_code(seeded_db, "SYN-FAC-006")
    result = analyze_faculty_skill_gaps(fid, db_path=seeded_db)

    divergent_names = {d["category_name"] for d in result["subject_research_divergence"]}
    assert "Generative AI & Large Language Models" in divergent_names
    gap_names = {g["name"] for g in result["potential_coverage_gaps"]}
    assert "Generative AI & Large Language Models" in gap_names


def test_skill_gap_endpoint(seeded_db):
    from tests.auth_test_helpers import login_as_admin

    app = create_app({"TESTING": True, "DATABASE_PATH": seeded_db})
    client = login_as_admin(app, seeded_db)
    fid = _get_faculty_id_by_code(seeded_db, "SYN-FAC-006")

    res = client.get(f"/api/skill-gaps/{fid}")
    assert res.status_code == 200
    payload = res.get_json()
    assert payload["faculty"]["faculty_code"] == "SYN-FAC-006"
    assert len(payload["category_breakdown"]) == 10
