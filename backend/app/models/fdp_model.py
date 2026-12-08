"""SQLite data-access helpers for FDP catalogue records."""

from datetime import date
import sqlite3
from app.database.db import db_session, get_db_connection
from app.utils.validators import ConflictError, NotFoundError, ValidationError


def is_fdp_expired(end_date: str | None, reference_date: str | None = None) -> bool:
    """Return True if an FDP end_date (YYYY-MM-DD) is strictly before reference_date."""
    if not end_date:
        return False
    today_str = reference_date or date.today().isoformat()
    return str(end_date) < today_str


def _hydrate_fdp_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    fdp = dict(row)
    fdp["is_synthetic"] = bool(fdp["is_synthetic"])
    fdp["is_expired"] = is_fdp_expired(fdp.get("end_date"))
    fid = fdp["id"]

    cats = conn.execute(
        """
        SELECT sc.id, sc.slug, sc.name, sc.parent_domain, fsc.relevance_weight
        FROM fdp_skill_categories fsc
        JOIN skill_categories sc ON sc.id = fsc.category_id
        WHERE fsc.fdp_id = ?
        ORDER BY fsc.relevance_weight DESC, sc.name
        """,
        (fid,),
    ).fetchall()
    fdp["categories"] = [dict(c) for c in cats]

    att_count = conn.execute(
        "SELECT COUNT(*) FROM attendance WHERE fdp_id = ?", (fid,)
    ).fetchone()[0]
    fdp["attendance_count"] = att_count
    return fdp


def list_fdps(
    search: str | None = None,
    category_id: int | None = None,
    include_expired: bool = True,
    db_path: str | None = None,
) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        query = """
            SELECT f.*, sc.name AS primary_category_name, sc.slug AS primary_category_slug
            FROM fdps f
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE 1=1
        """
        params: list = []
        if not include_expired:
            query += " AND f.end_date >= ?"
            params.append(date.today().isoformat())
        if search:
            like = f"%{search.strip()}%"
            query += (
                " AND (f.title LIKE ? OR f.description LIKE ? "
                "OR f.topics LIKE ? OR f.organizer LIKE ? OR f.fdp_code LIKE ?)"
            )
            params.extend([like, like, like, like, like])
        if category_id is not None:
            query += """
                AND (f.primary_category_id = ?
                     OR EXISTS (
                         SELECT 1 FROM fdp_skill_categories fsc
                         WHERE fsc.fdp_id = f.id AND fsc.category_id = ?
                     ))
            """
            params.extend([category_id, category_id])
        query += " ORDER BY f.start_date DESC, f.id ASC"
        rows = conn.execute(query, params).fetchall()
        return [_hydrate_fdp_row(conn, r) for r in rows]
    finally:
        conn.close()


def get_fdp_by_id(fdp_id: int, db_path: str | None = None) -> dict:
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            """
            SELECT f.*, sc.name AS primary_category_name, sc.slug AS primary_category_slug
            FROM fdps f
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE f.id = ?
            """,
            (fdp_id,),
        ).fetchone()
        if not row:
            raise NotFoundError(f"FDP program with id {fdp_id} was not found.")
        return _hydrate_fdp_row(conn, row)
    finally:
        conn.close()


def _validate_category_exists(conn: sqlite3.Connection, category_id: int) -> None:
    row = conn.execute(
        "SELECT id FROM skill_categories WHERE id = ?", (category_id,)
    ).fetchone()
    if not row:
        raise ValidationError(f"Skill category {category_id} does not exist.")


def create_fdp(data: dict, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        _validate_category_exists(conn, data["primary_category_id"])
        for extra_cat_id in data.get("secondary_category_ids", []):
            _validate_category_exists(conn, extra_cat_id)

        try:
            cursor = conn.execute(
                """
                INSERT INTO fdps (
                    fdp_code, title, description, primary_category_id,
                    organizer, start_date, end_date, duration_hours,
                    mode, topics, source_type, source_filename,
                    registration_url, source_name, source_url, external_source_id,
                    extracted_at, last_verified_at, vector_sync_status, vector_sync_error,
                    is_synthetic
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["fdp_code"],
                    data["title"],
                    data["description"],
                    data["primary_category_id"],
                    data["organizer"],
                    data["start_date"],
                    data["end_date"],
                    data["duration_hours"],
                    data["mode"],
                    data["topics"],
                    data.get("source_type", "manual"),
                    data.get("source_filename"),
                    data.get("registration_url"),
                    data.get("source_name"),
                    data.get("source_url"),
                    data.get("external_source_id"),
                    data.get("extracted_at"),
                    data.get("last_verified_at"),
                    data.get("vector_sync_status", "synced"),
                    data.get("vector_sync_error"),
                    1 if data.get("is_synthetic") else 0,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "An FDP program with this fdp_code already exists."
            ) from exc

        fdp_id = cursor.lastrowid
        conn.execute(
            "INSERT INTO fdp_skill_categories (fdp_id, category_id, relevance_weight) VALUES (?, ?, 1.0)",
            (fdp_id, data["primary_category_id"]),
        )
        for sec_id in data.get("secondary_category_ids", []):
            if sec_id != data["primary_category_id"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO fdp_skill_categories (fdp_id, category_id, relevance_weight)
                    VALUES (?, ?, 0.6)
                    """,
                    (fdp_id, sec_id),
                )

        row = conn.execute(
            """
            SELECT f.*, sc.name AS primary_category_name, sc.slug AS primary_category_slug
            FROM fdps f
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE f.id = ?
            """,
            (fdp_id,),
        ).fetchone()
        return _hydrate_fdp_row(conn, row)


def update_fdp(fdp_id: int, data: dict, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM fdps WHERE id = ?", (fdp_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"FDP program with id {fdp_id} was not found.")

        _validate_category_exists(conn, data["primary_category_id"])
        for extra_cat_id in data.get("secondary_category_ids", []):
            _validate_category_exists(conn, extra_cat_id)

        try:
            conn.execute(
                """
                UPDATE fdps
                SET fdp_code = ?, title = ?, description = ?, primary_category_id = ?,
                    organizer = ?, start_date = ?, end_date = ?, duration_hours = ?,
                    mode = ?, topics = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    data["fdp_code"],
                    data["title"],
                    data["description"],
                    data["primary_category_id"],
                    data["organizer"],
                    data["start_date"],
                    data["end_date"],
                    data["duration_hours"],
                    data["mode"],
                    data["topics"],
                    fdp_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "Another FDP program already uses this fdp_code."
            ) from exc

        conn.execute("DELETE FROM fdp_skill_categories WHERE fdp_id = ?", (fdp_id,))
        conn.execute(
            "INSERT INTO fdp_skill_categories (fdp_id, category_id, relevance_weight) VALUES (?, ?, 1.0)",
            (fdp_id, data["primary_category_id"]),
        )
        for sec_id in data.get("secondary_category_ids", []):
            if sec_id != data["primary_category_id"]:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO fdp_skill_categories (fdp_id, category_id, relevance_weight)
                    VALUES (?, ?, 0.6)
                    """,
                    (fdp_id, sec_id),
                )

        row = conn.execute(
            """
            SELECT f.*, sc.name AS primary_category_name, sc.slug AS primary_category_slug
            FROM fdps f
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE f.id = ?
            """,
            (fdp_id,),
        ).fetchone()
        return _hydrate_fdp_row(conn, row)


def delete_fdp(fdp_id: int, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id, fdp_code, title FROM fdps WHERE id = ?", (fdp_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"FDP program with id {fdp_id} was not found.")
        conn.execute("DELETE FROM fdps WHERE id = ?", (fdp_id,))
        return dict(existing)


def update_fdp_vector_sync_state(
    fdp_id: int,
    sync_status: str,
    sync_error: str | None = None,
    db_path: str | None = None,
) -> dict:
    """Persist ChromaDB vector synchronization status ('synced'|'pending'|'failed') for an FDP."""
    if sync_status not in {"synced", "pending", "failed"}:
        raise ValidationError("Invalid vector_sync_status.")
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE fdps
            SET vector_sync_status = ?, vector_sync_error = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (sync_status, sync_error, fdp_id),
        )
        conn.execute(
            """
            UPDATE external_fdp_staging
            SET vector_sync_status = ?, vector_sync_error = ?, updated_at = datetime('now')
            WHERE approved_fdp_id = ?
            """,
            (sync_status, sync_error, fdp_id),
        )
        row = conn.execute(
            """
            SELECT f.*, sc.name AS primary_category_name, sc.slug AS primary_category_slug
            FROM fdps f
            JOIN skill_categories sc ON sc.id = f.primary_category_id
            WHERE f.id = ?
            """,
            (fdp_id,),
        ).fetchone()
        if not row:
            raise NotFoundError(f"FDP program with id {fdp_id} was not found.")
        return _hydrate_fdp_row(conn, row)
