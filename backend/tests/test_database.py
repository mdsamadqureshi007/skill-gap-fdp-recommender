"""Tests for SQLite schema, foreign keys, constraints, and repeatable seeding."""

import sqlite3
import pytest

from app.database.db import get_db_connection, init_db
from app.database.seed import seed_database


def test_schema_creates_all_required_tables(tmp_path):
    db_file = str(tmp_path / "test_schema.db")
    init_db(db_file)

    conn = get_db_connection(db_file)
    try:
        rows = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
        ).fetchall()
        table_names = {row["name"] for row in rows}
        expected = {
            "skill_categories",
            "faculty",
            "subjects",
            "faculty_subjects",
            "research_interests",
            "faculty_research_interests",
            "fdps",
            "fdp_skill_categories",
            "attendance",
        }
        assert expected.issubset(table_names)
    finally:
        conn.close()


def test_foreign_key_enforcement_and_unique_constraints(tmp_path):
    db_file = str(tmp_path / "test_constraints.db")
    counts = seed_database(db_file)
    assert counts["faculty"] == 12
    assert counts["fdps"] == 24

    conn = get_db_connection(db_file)
    try:
        fk_enabled = conn.execute("PRAGMA foreign_keys").fetchone()[0]
        assert fk_enabled == 1

        # Foreign key violation on attendance with invalid faculty_id
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO attendance (faculty_id, fdp_id, attended_date) VALUES (99999, 1, '2026-01-01')"
            )

        # Unique constraint violation on duplicate attendance (faculty_id=1, fdp_id=1)
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(
                "INSERT INTO attendance (faculty_id, fdp_id, attended_date) VALUES (1, 1, '2026-01-01')"
            )
    finally:
        conn.close()


def test_repeatable_seeding_and_cascade_delete(tmp_path):
    db_file = str(tmp_path / "test_repeatable.db")
    first = seed_database(db_file)
    second = seed_database(db_file)
    assert first == second
    assert second["faculty"] >= 10
    assert second["fdps"] >= 20

    # Cascade delete removes linked subjects, research interests, and attendance
    conn = get_db_connection(db_file)
    try:
        fac_id = conn.execute(
            "SELECT id FROM faculty WHERE faculty_code = 'SYN-FAC-001'"
        ).fetchone()["id"]
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM attendance WHERE faculty_id = ?", (fac_id,)
            ).fetchone()[0]
            > 0
        )
        conn.execute("DELETE FROM faculty WHERE id = ?", (fac_id,))
        conn.commit()
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM attendance WHERE faculty_id = ?", (fac_id,)
            ).fetchone()[0]
            == 0
        )
        assert (
            conn.execute(
                "SELECT COUNT(*) FROM faculty_subjects WHERE faculty_id = ?", (fac_id,)
            ).fetchone()[0]
            == 0
        )
    finally:
        conn.close()
