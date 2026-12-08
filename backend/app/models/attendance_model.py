"""SQLite data-access helpers for FDP attendance history."""

import sqlite3
from app.database.db import db_session, get_db_connection
from app.utils.validators import ConflictError, NotFoundError


def list_attendance(
    faculty_id: int | None = None,
    fdp_id: int | None = None,
    db_path: str | None = None,
) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        query = """
            SELECT a.id, a.faculty_id, a.fdp_id, a.attended_date,
                   a.completion_status, a.certificate_ref, a.notes, a.created_at,
                   fac.faculty_code, fac.name AS faculty_name, fac.department,
                   f.fdp_code, f.title AS fdp_title, f.organizer,
                   f.duration_hours, sc.name AS primary_category_name
            FROM attendance a
            JOIN faculty fac ON fac.id = a.faculty_id
            JOIN fdps f ON f.id = a.fdp_id
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE 1=1
        """
        params: list = []
        if faculty_id is not None:
            query += " AND a.faculty_id = ?"
            params.append(faculty_id)
        if fdp_id is not None:
            query += " AND a.fdp_id = ?"
            params.append(fdp_id)
        query += " ORDER BY a.attended_date DESC, a.id DESC"
        rows = conn.execute(query, params).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_attendance(data: dict, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        fac = conn.execute(
            "SELECT id FROM faculty WHERE id = ?", (data["faculty_id"],)
        ).fetchone()
        if not fac:
            raise NotFoundError(
                f"Faculty member with id {data['faculty_id']} was not found."
            )

        fdp = conn.execute(
            "SELECT id FROM fdps WHERE id = ?", (data["fdp_id"],)
        ).fetchone()
        if not fdp:
            raise NotFoundError(
                f"FDP program with id {data['fdp_id']} was not found."
            )

        try:
            cursor = conn.execute(
                """
                INSERT INTO attendance (
                    faculty_id, fdp_id, attended_date, completion_status, certificate_ref, notes
                )
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    data["faculty_id"],
                    data["fdp_id"],
                    data["attended_date"],
                    data["completion_status"],
                    data.get("certificate_ref"),
                    data.get("notes"),
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "Duplicate attendance entry: this faculty member already has a record for this FDP."
            ) from exc

        row = conn.execute(
            """
            SELECT a.id, a.faculty_id, a.fdp_id, a.attended_date,
                   a.completion_status, a.certificate_ref, a.notes, a.created_at,
                   fac.faculty_code, fac.name AS faculty_name, fac.department,
                   f.fdp_code, f.title AS fdp_title, f.organizer,
                   f.duration_hours, sc.name AS primary_category_name
            FROM attendance a
            JOIN faculty fac ON fac.id = a.faculty_id
            JOIN fdps f ON f.id = a.fdp_id
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE a.id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
        return dict(row)


def delete_attendance(attendance_id: int, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id, faculty_id, fdp_id FROM attendance WHERE id = ?",
            (attendance_id,),
        ).fetchone()
        if not existing:
            raise NotFoundError(
                f"Attendance record with id {attendance_id} was not found."
            )
        conn.execute("DELETE FROM attendance WHERE id = ?", (attendance_id,))
        return dict(existing)
