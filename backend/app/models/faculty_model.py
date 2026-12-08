"""SQLite data-access helpers for faculty profiles and linked subjects/interests."""

import json
import re
import sqlite3
from app.database.db import db_session, get_db_connection
from app.utils.validators import ConflictError, NotFoundError, ValidationError


def _infer_category_id(conn: sqlite3.Connection, text: str) -> int | None:
    """Best-effort category inference by whole-word keyword match for subjects/interests."""
    lowered = text.lower().strip()
    if not lowered:
        return None
    categories = conn.execute(
        "SELECT id, name, keywords FROM skill_categories"
    ).fetchall()
    best_id = None
    best_score = (0, 0)
    for cat in categories:
        tokens = [t.strip().lower() for t in (cat["keywords"] or "").split(",") if t.strip()]
        matched_tokens = [tok for tok in tokens if re.search(rf"\b{re.escape(tok)}\b", lowered)]
        hits = len(matched_tokens)
        if cat["name"].lower() in lowered:
            hits += 3
        max_phrase_len = max((len(tok) for tok in matched_tokens), default=0)
        score = (hits, max_phrase_len)
        if hits > 0 and score > best_score:
            best_score = score
            best_id = cat["id"]
    return best_id


def backfill_missing_item_categories(db_path: str | None = None) -> dict[str, int]:
    """Safely populate category_id ONLY for subjects/research_interests currently NULL.

    Existing non-NULL category mappings and faculty records are never overwritten.
    """
    updated_subjects = 0
    updated_interests = 0
    with db_session(db_path) as conn:
        for row in conn.execute(
            "SELECT id, name FROM subjects WHERE category_id IS NULL"
        ).fetchall():
            cat_id = _infer_category_id(conn, row["name"])
            if cat_id is not None:
                conn.execute(
                    "UPDATE subjects SET category_id = ? WHERE id = ? AND category_id IS NULL",
                    (cat_id, row["id"]),
                )
                updated_subjects += 1

        for row in conn.execute(
            "SELECT id, name FROM research_interests WHERE category_id IS NULL"
        ).fetchall():
            cat_id = _infer_category_id(conn, row["name"])
            if cat_id is not None:
                conn.execute(
                    "UPDATE research_interests SET category_id = ? WHERE id = ? AND category_id IS NULL",
                    (cat_id, row["id"]),
                )
                updated_interests += 1

    return {
        "updated_subjects": updated_subjects,
        "updated_research_interests": updated_interests,
    }


def _get_or_create_subject_id(
    conn: sqlite3.Connection, subject_name: str, department: str
) -> int:
    row = conn.execute(
        "SELECT id, category_id FROM subjects WHERE LOWER(name) = LOWER(?)", (subject_name,)
    ).fetchone()
    if row:
        if row["category_id"] is None:
            inferred = _infer_category_id(conn, subject_name)
            if inferred is not None:
                conn.execute(
                    "UPDATE subjects SET category_id = ? WHERE id = ? AND category_id IS NULL",
                    (inferred, row["id"]),
                )
        return row["id"]
    cat_id = _infer_category_id(conn, subject_name)
    cursor = conn.execute(
        "INSERT INTO subjects (name, department, category_id) VALUES (?, ?, ?)",
        (subject_name, department, cat_id),
    )
    return cursor.lastrowid


def _get_or_create_interest_id(conn: sqlite3.Connection, interest_name: str) -> int:
    row = conn.execute(
        "SELECT id, category_id FROM research_interests WHERE LOWER(name) = LOWER(?)",
        (interest_name,),
    ).fetchone()
    if row:
        if row["category_id"] is None:
            inferred = _infer_category_id(conn, interest_name)
            if inferred is not None:
                conn.execute(
                    "UPDATE research_interests SET category_id = ? WHERE id = ? AND category_id IS NULL",
                    (inferred, row["id"]),
                )
        return row["id"]
    cat_id = _infer_category_id(conn, interest_name)
    cursor = conn.execute(
        "INSERT INTO research_interests (name, category_id) VALUES (?, ?)",
        (interest_name, cat_id),
    )
    return cursor.lastrowid


def _hydrate_faculty_row(conn: sqlite3.Connection, row: sqlite3.Row) -> dict:
    fac = dict(row)
    fac["is_synthetic"] = bool(fac["is_synthetic"])
    fid = fac["id"]

    subj_rows = conn.execute(
        """
        SELECT s.id, s.code, s.name, s.department, s.category_id,
               sc.name AS category_name, sc.slug AS category_slug
        FROM faculty_subjects fs
        JOIN subjects s ON s.id = fs.subject_id
        LEFT JOIN skill_categories sc ON sc.id = s.category_id
        WHERE fs.faculty_id = ?
        ORDER BY s.name
        """,
        (fid,),
    ).fetchall()
    fac["subjects"] = [dict(r) for r in subj_rows]

    int_rows = conn.execute(
        """
        SELECT ri.id, ri.name, ri.category_id,
               sc.name AS category_name, sc.slug AS category_slug
        FROM faculty_research_interests fri
        JOIN research_interests ri ON ri.id = fri.research_interest_id
        LEFT JOIN skill_categories sc ON sc.id = ri.category_id
        WHERE fri.faculty_id = ?
        ORDER BY ri.name
        """,
        (fid,),
    ).fetchall()
    fac["research_interests"] = [dict(r) for r in int_rows]

    att_rows = conn.execute(
        """
        SELECT a.id AS attendance_id, a.fdp_id, a.attended_date,
               a.completion_status, a.certificate_ref,
               f.fdp_code, f.title AS fdp_title, f.organizer,
               f.duration_hours, f.primary_category_id,
               sc.name AS primary_category_name
        FROM attendance a
        JOIN fdps f ON f.id = a.fdp_id
        JOIN skill_categories sc ON sc.id = f.primary_category_id
        WHERE a.faculty_id = ?
        ORDER BY a.attended_date DESC
        """,
        (fid,),
    ).fetchall()
    fac["attended_fdps"] = [dict(r) for r in att_rows]
    fac["attendance_count"] = len(fac["attended_fdps"])

    update_rows = conn.execute(
        """
        SELECT id, updated_fields_json, source_type, source_filename, updated_at
        FROM faculty_profile_updates
        WHERE faculty_id = ?
        ORDER BY id DESC
        LIMIT 10
        """,
        (fid,),
    ).fetchall()
    fac["profile_updates"] = [
        {
            "id": u["id"],
            "updated_fields": json.loads(u["updated_fields_json"] or "[]"),
            "source_type": u["source_type"],
            "source_filename": u["source_filename"],
            "updated_at": u["updated_at"],
        }
        for u in update_rows
    ]
    return fac


def list_faculty(
    search: str | None = None,
    department: str | None = None,
    db_path: str | None = None,
) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        query = "SELECT * FROM faculty WHERE 1=1"
        params: list = []
        if search:
            like = f"%{search.strip()}%"
            query += " AND (name LIKE ? OR faculty_code LIKE ? OR department LIKE ?)"
            params.extend([like, like, like])
        if department:
            query += " AND department = ?"
            params.append(department.strip())
        query += " ORDER BY id ASC"
        rows = conn.execute(query, params).fetchall()
        return [_hydrate_faculty_row(conn, r) for r in rows]
    finally:
        conn.close()


def get_faculty_by_id(faculty_id: int, db_path: str | None = None) -> dict:
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM faculty WHERE id = ?", (faculty_id,)
        ).fetchone()
        if not row:
            raise NotFoundError(f"Faculty member with id {faculty_id} was not found.")
        return _hydrate_faculty_row(conn, row)
    finally:
        conn.close()


def find_duplicate_faculty(
    faculty_code: str | None = None,
    email: str | None = None,
    name: str | None = None,
    department: str | None = None,
    db_path: str | None = None,
) -> list[dict]:
    """Check for potential duplicate faculty records by code, email, or name+department."""
    conn = get_db_connection(db_path)
    try:
        matches: list[dict] = []
        seen_ids: set[int] = set()
        if faculty_code and faculty_code.strip():
            rows = conn.execute(
                "SELECT id, faculty_code, name, email, department FROM faculty WHERE LOWER(faculty_code) = LOWER(?)",
                (faculty_code.strip(),),
            ).fetchall()
            for r in rows:
                seen_ids.add(r["id"])
                matches.append({**dict(r), "match_reason": "faculty_code"})
        if email and email.strip():
            rows = conn.execute(
                "SELECT id, faculty_code, name, email, department FROM faculty WHERE LOWER(email) = LOWER(?)",
                (email.strip(),),
            ).fetchall()
            for r in rows:
                if r["id"] not in seen_ids:
                    seen_ids.add(r["id"])
                    matches.append({**dict(r), "match_reason": "email"})
        if name and name.strip() and department and department.strip():
            rows = conn.execute(
                "SELECT id, faculty_code, name, email, department FROM faculty WHERE LOWER(name) = LOWER(?) AND LOWER(department) = LOWER(?)",
                (name.strip(), department.strip()),
            ).fetchall()
            for r in rows:
                if r["id"] not in seen_ids:
                    seen_ids.add(r["id"])
                    matches.append({**dict(r), "match_reason": "name_and_department"})
        return matches
    finally:
        conn.close()


def create_faculty(
    data: dict,
    db_path: str | None = None,
    *,
    conn: sqlite3.Connection | None = None,
) -> dict:
    def _insert(active_conn: sqlite3.Connection) -> dict:
        try:
            cursor = active_conn.execute(
                """
                INSERT INTO faculty (
                    faculty_code, name, email, department, designation, linkedin_url,
                    qualifications, skills_summary, experience_summary,
                    publications_summary, source_type, source_filename, is_synthetic
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    data["faculty_code"],
                    data["name"],
                    data.get("email"),
                    data["department"],
                    data["designation"],
                    data.get("linkedin_url"),
                    data.get("qualifications"),
                    data.get("skills_summary"),
                    data.get("experience_summary"),
                    data.get("publications_summary"),
                    data.get("source_type", "manual"),
                    data.get("source_filename"),
                    1 if data.get("is_synthetic") else 0,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "A faculty member with this faculty_code or email already exists."
            ) from exc

        fac_id = cursor.lastrowid
        for subj in data.get("subjects", []):
            subj_id = _get_or_create_subject_id(active_conn, subj, data["department"])
            active_conn.execute(
                "INSERT OR IGNORE INTO faculty_subjects (faculty_id, subject_id) VALUES (?, ?)",
                (fac_id, subj_id),
            )
        for interest in data.get("research_interests", []):
            int_id = _get_or_create_interest_id(active_conn, interest)
            active_conn.execute(
                "INSERT OR IGNORE INTO faculty_research_interests (faculty_id, research_interest_id) VALUES (?, ?)",
                (fac_id, int_id),
            )

        row = active_conn.execute(
            "SELECT * FROM faculty WHERE id = ?", (fac_id,)
        ).fetchone()
        return _hydrate_faculty_row(active_conn, row)

    if conn is not None:
        return _insert(conn)
    with db_session(db_path) as active_conn:
        return _insert(active_conn)


def update_faculty(faculty_id: int, data: dict, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM faculty WHERE id = ?", (faculty_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"Faculty member with id {faculty_id} was not found.")

        try:
            conn.execute(
                """
                UPDATE faculty
                SET faculty_code = ?, name = ?, email = ?, department = ?,
                    designation = ?, linkedin_url = ?, qualifications = ?, skills_summary = ?,
                    experience_summary = ?, publications_summary = ?,
                    updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    data["faculty_code"],
                    data["name"],
                    data.get("email"),
                    data["department"],
                    data["designation"],
                    data.get("linkedin_url", existing["linkedin_url"]),
                    data.get("qualifications", existing["qualifications"]),
                    data.get("skills_summary", existing["skills_summary"]),
                    data.get("experience_summary", existing["experience_summary"]),
                    data.get("publications_summary", existing["publications_summary"]),
                    faculty_id,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "Another faculty member already uses this faculty_code or email."
            ) from exc

        if "subjects" in data:
            conn.execute(
                "DELETE FROM faculty_subjects WHERE faculty_id = ?", (faculty_id,)
            )
            for subj in data["subjects"]:
                subj_id = _get_or_create_subject_id(conn, subj, data["department"])
                conn.execute(
                    "INSERT OR IGNORE INTO faculty_subjects (faculty_id, subject_id) VALUES (?, ?)",
                    (faculty_id, subj_id),
                )

        if "research_interests" in data:
            conn.execute(
                "DELETE FROM faculty_research_interests WHERE faculty_id = ?",
                (faculty_id,),
            )
            for interest in data["research_interests"]:
                int_id = _get_or_create_interest_id(conn, interest)
                conn.execute(
                    "INSERT OR IGNORE INTO faculty_research_interests (faculty_id, research_interest_id) VALUES (?, ?)",
                    (faculty_id, int_id),
                )

        row = conn.execute(
            "SELECT * FROM faculty WHERE id = ?", (faculty_id,)
        ).fetchone()
        return _hydrate_faculty_row(conn, row)


def delete_faculty(faculty_id: int, db_path: str | None = None) -> dict:
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id, faculty_code, name FROM faculty WHERE id = ?", (faculty_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"Faculty member with id {faculty_id} was not found.")
        conn.execute("DELETE FROM faculty WHERE id = ?", (faculty_id,))
        return dict(existing)


MERGEABLE_FACULTY_SCALARS = {
    "name",
    "email",
    "department",
    "designation",
    "linkedin_url",
    "qualifications",
    "skills_summary",
    "experience_summary",
    "publications_summary",
}


def apply_selective_faculty_update(
    faculty_id: int,
    selected_fields: list[str],
    values: dict,
    source_type: str = "linkedin_pdf_extracted",
    source_filename: str | None = None,
    db_path: str | None = None,
) -> tuple[dict, list[str]]:
    """Update ONLY explicitly selected faculty fields, keeping all unselected values intact.

    Records an audit entry in faculty_profile_updates listing which fields were changed.
    """
    if not selected_fields:
        raise ValidationError("Select at least one field to update before confirming.")

    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM faculty WHERE id = ?", (faculty_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"Faculty member with id {faculty_id} was not found.")

        applied_fields: list[str] = []
        scalar_updates: dict[str, object] = {}

        for field in selected_fields:
            if field in MERGEABLE_FACULTY_SCALARS:
                scalar_updates[field] = values.get(field)
                applied_fields.append(field)
            elif field == "subjects":
                applied_fields.append("subjects")
            elif field == "research_interests":
                applied_fields.append("research_interests")

        if not applied_fields:
            raise ValidationError("No valid updatable fields were selected.")

        if scalar_updates:
            set_clauses = [f"{col} = ?" for col in scalar_updates]
            set_clauses.append("updated_at = datetime('now')")
            params = list(scalar_updates.values()) + [faculty_id]
            try:
                conn.execute(
                    f"UPDATE faculty SET {', '.join(set_clauses)} WHERE id = ?",
                    params,
                )
            except sqlite3.IntegrityError as exc:
                raise ConflictError(
                    "Updated email conflicts with an existing faculty profile."
                ) from exc
        else:
            conn.execute(
                "UPDATE faculty SET updated_at = datetime('now') WHERE id = ?",
                (faculty_id,),
            )

        dept = scalar_updates.get("department") or existing["department"]
        if "subjects" in applied_fields:
            conn.execute(
                "DELETE FROM faculty_subjects WHERE faculty_id = ?", (faculty_id,)
            )
            for subj in values.get("subjects", []):
                subj_id = _get_or_create_subject_id(conn, subj, str(dept))
                conn.execute(
                    "INSERT OR IGNORE INTO faculty_subjects (faculty_id, subject_id) VALUES (?, ?)",
                    (faculty_id, subj_id),
                )

        if "research_interests" in applied_fields:
            conn.execute(
                "DELETE FROM faculty_research_interests WHERE faculty_id = ?",
                (faculty_id,),
            )
            for interest in values.get("research_interests", []):
                int_id = _get_or_create_interest_id(conn, interest)
                conn.execute(
                    "INSERT OR IGNORE INTO faculty_research_interests (faculty_id, research_interest_id) VALUES (?, ?)",
                    (faculty_id, int_id),
                )

        conn.execute(
            """
            INSERT INTO faculty_profile_updates (faculty_id, updated_fields_json, source_type, source_filename)
            VALUES (?, ?, ?, ?)
            """,
            (
                faculty_id,
                json.dumps(applied_fields),
                source_type,
                source_filename,
            ),
        )

        row = conn.execute(
            "SELECT * FROM faculty WHERE id = ?", (faculty_id,)
        ).fetchone()
        return _hydrate_faculty_row(conn, row), applied_fields
