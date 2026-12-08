"""SQLite data-access helpers for skill categories, subjects, and research interests."""

from app.database.db import db_session, get_db_connection
from app.utils.validators import ConflictError, ValidationError


def list_skill_categories(db_path: str | None = None) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, slug, name, parent_domain, description, keywords
            FROM skill_categories
            ORDER BY parent_domain, name
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_category_by_id(category_id: int, db_path: str | None = None) -> dict | None:
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, slug, name, parent_domain, description, keywords FROM skill_categories WHERE id = ?",
            (category_id,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def list_subjects(db_path: str | None = None) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT s.id, s.code, s.name, s.department, s.category_id,
                   sc.name AS category_name, sc.slug AS category_slug
            FROM subjects s
            LEFT JOIN skill_categories sc ON sc.id = s.category_id
            ORDER BY s.name
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_subject(
    name: str,
    code: str | None = None,
    department: str = "General",
    category_id: int | None = None,
    db_path: str | None = None,
) -> dict:
    with db_session(db_path) as conn:
        if category_id is not None:
            cat = conn.execute(
                "SELECT id FROM skill_categories WHERE id = ?", (category_id,)
            ).fetchone()
            if not cat:
                raise ValidationError(f"Skill category {category_id} does not exist.")

        existing = conn.execute(
            "SELECT id FROM subjects WHERE LOWER(name) = LOWER(?)", (name,)
        ).fetchone()
        if existing:
            raise ConflictError(f"Subject '{name}' already exists.")

        cursor = conn.execute(
            """
            INSERT INTO subjects (code, name, department, category_id)
            VALUES (?, ?, ?, ?)
            """,
            (code, name, department, category_id),
        )
        row = conn.execute(
            """
            SELECT s.id, s.code, s.name, s.department, s.category_id,
                   sc.name AS category_name, sc.slug AS category_slug
            FROM subjects s
            LEFT JOIN skill_categories sc ON sc.id = s.category_id
            WHERE s.id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
        return dict(row)


def list_research_interests(db_path: str | None = None) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT ri.id, ri.name, ri.category_id,
                   sc.name AS category_name, sc.slug AS category_slug
            FROM research_interests ri
            LEFT JOIN skill_categories sc ON sc.id = ri.category_id
            ORDER BY ri.name
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def create_research_interest(
    name: str,
    category_id: int | None = None,
    db_path: str | None = None,
) -> dict:
    with db_session(db_path) as conn:
        if category_id is not None:
            cat = conn.execute(
                "SELECT id FROM skill_categories WHERE id = ?", (category_id,)
            ).fetchone()
            if not cat:
                raise ValidationError(f"Skill category {category_id} does not exist.")

        existing = conn.execute(
            "SELECT id FROM research_interests WHERE LOWER(name) = LOWER(?)", (name,)
        ).fetchone()
        if existing:
            raise ConflictError(f"Research interest '{name}' already exists.")

        cursor = conn.execute(
            "INSERT INTO research_interests (name, category_id) VALUES (?, ?)",
            (name, category_id),
        )
        row = conn.execute(
            """
            SELECT ri.id, ri.name, ri.category_id,
                   sc.name AS category_name, sc.slug AS category_slug
            FROM research_interests ri
            LEFT JOIN skill_categories sc ON sc.id = ri.category_id
            WHERE ri.id = ?
            """,
            (cursor.lastrowid,),
        ).fetchone()
        return dict(row)
