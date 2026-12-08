"""SQLite data access helpers for user accounts, faculty ownership links, and token revocation."""

import sqlite3
from typing import Any

from app.database.db import db_session, get_db_connection
from app.utils.validators import ConflictError, ForbiddenError, NotFoundError


def public_user_dict(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    """Return user DTO without sensitive fields (never exposes password_hash)."""
    return {
        "id": row["id"],
        "name": row["name"],
        "email": row["email"],
        "role": row["role"],
        "faculty_id": row["faculty_id"],
        "is_active": bool(row["is_active"]),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
        "last_login_at": row["last_login_at"],
    }


def find_matching_faculty_id_by_email(
    email: str, *, db_path: str | None = None
) -> int | None:
    """Locate an existing faculty record matching user email (case-insensitive)."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id FROM faculty WHERE LOWER(email) = LOWER(?) LIMIT 1",
            (normalized,),
        ).fetchone()
        return int(row["id"]) if row else None
    finally:
        conn.close()


def create_user(
    *,
    name: str,
    email: str,
    password_hash: str,
    role: str = "faculty",
    faculty_id: int | None = None,
    is_active: bool = True,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Insert a new user record while preventing duplicate emails."""
    normalized_email = email.strip().lower()
    linked_faculty_id = faculty_id
    if linked_faculty_id is None and role == "faculty":
        linked_faculty_id = find_matching_faculty_id_by_email(
            normalized_email, db_path=db_path
        )

    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT id FROM users WHERE LOWER(email) = LOWER(?)",
            (normalized_email,),
        ).fetchone()
        if existing:
            raise ConflictError("An account with this email address already exists.")
        try:
            cur = conn.execute(
                """
                INSERT INTO users (name, email, password_hash, role, faculty_id, is_active)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (
                    name.strip(),
                    normalized_email,
                    password_hash,
                    role,
                    linked_faculty_id,
                    1 if is_active else 0,
                ),
            )
        except sqlite3.IntegrityError as exc:
            raise ConflictError(
                "Unable to create user account due to constraint conflict."
            ) from exc
        row = conn.execute(
            "SELECT * FROM users WHERE id = ?", (cur.lastrowid,)
        ).fetchone()
        return public_user_dict(row)


def get_user_with_hash_by_email(
    email: str, *, db_path: str | None = None
) -> dict[str, Any] | None:
    """Load user record including password_hash strictly for credential verification."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return None
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM users WHERE LOWER(email) = LOWER(?) LIMIT 1",
            (normalized,),
        ).fetchone()
        return dict(row) if row else None
    finally:
        conn.close()


def get_user_by_id(
    user_id: int, *, db_path: str | None = None
) -> dict[str, Any]:
    """Return safe user DTO by primary key."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()
        if row is None:
            raise NotFoundError(f"User with ID {user_id} was not found.")
        return public_user_dict(row)
    finally:
        conn.close()


def reconcile_faculty_link(
    user: dict[str, Any], *, db_path: str | None = None
) -> dict[str, Any]:
    """If a faculty user has no linked faculty_id yet, attach an unowned matching faculty record by email."""
    if user.get("role") != "faculty" or user.get("faculty_id") is not None:
        return user
    matched_id = find_matching_faculty_id_by_email(user["email"], db_path=db_path)
    if matched_id is None:
        return user
    with db_session(db_path) as conn:
        owner = conn.execute(
            "SELECT id FROM users WHERE faculty_id = ? AND id != ? LIMIT 1",
            (matched_id, user["id"]),
        ).fetchone()
        if owner is not None:
            return user
        conn.execute(
            "UPDATE users SET faculty_id = ?, updated_at = datetime('now') WHERE id = ? AND faculty_id IS NULL",
            (matched_id, user["id"]),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (user["id"],)).fetchone()
        return public_user_dict(row)


def link_user_to_faculty(
    user_id: int,
    faculty_id: int,
    *,
    conn: sqlite3.Connection | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Conditionally bind an unlinked user account (faculty_id IS NULL) without overwriting existing links."""

    def _run(active_conn: sqlite3.Connection) -> dict[str, Any]:
        cur = active_conn.execute(
            """
            UPDATE users
            SET faculty_id = ?, updated_at = datetime('now')
            WHERE id = ?
              AND faculty_id IS NULL
              AND NOT EXISTS (
                  SELECT 1 FROM users AS existing
                  WHERE existing.faculty_id = ? AND existing.id != ?
              )
            """,
            (faculty_id, user_id, faculty_id, user_id),
        )
        if cur.rowcount == 0:
            row = active_conn.execute(
                "SELECT * FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                raise NotFoundError(f"User with ID {user_id} was not found.")
            existing_fac_id = row["faculty_id"]
            if existing_fac_id == faculty_id:
                raise ConflictError(
                    "User account is already linked to this faculty profile."
                )
            if existing_fac_id is not None:
                raise ForbiddenError(
                    "User account is already linked to another faculty profile."
                )
            owner = active_conn.execute(
                "SELECT id FROM users WHERE faculty_id = ? AND id != ? LIMIT 1",
                (faculty_id, user_id),
            ).fetchone()
            if owner is not None:
                raise ConflictError(
                    "This faculty profile is already linked to another user account."
                )
            raise ConflictError("Unable to link user account to faculty profile.")
        row = active_conn.execute(
            "SELECT * FROM users WHERE id = ?", (user_id,)
        ).fetchone()
        return public_user_dict(row)

    if conn is not None:
        return _run(conn)
    with db_session(db_path) as active_conn:
        return _run(active_conn)


def is_email_claimed_by_other_user(
    email: str, current_user_id: int, *, db_path: str | None = None
) -> bool:
    """Return True if email belongs to another user account or unowned other faculty profile."""
    normalized = (email or "").strip().lower()
    if not normalized:
        return False
    conn = get_db_connection(db_path)
    try:
        other_user = conn.execute(
            "SELECT id FROM users WHERE LOWER(email) = LOWER(?) AND id != ? LIMIT 1",
            (normalized, current_user_id),
        ).fetchone()
        if other_user is not None:
            return True
        user_row = conn.execute(
            "SELECT faculty_id FROM users WHERE id = ? LIMIT 1",
            (current_user_id,),
        ).fetchone()
        own_faculty_id = user_row["faculty_id"] if user_row else None
        if own_faculty_id is None:
            other_fac = conn.execute(
                "SELECT id FROM faculty WHERE LOWER(email) = LOWER(?) LIMIT 1",
                (normalized,),
            ).fetchone()
        else:
            other_fac = conn.execute(
                "SELECT id FROM faculty WHERE LOWER(email) = LOWER(?) AND id != ? LIMIT 1",
                (normalized, own_faculty_id),
            ).fetchone()
        return other_fac is not None
    finally:
        conn.close()


def update_user_last_login(
    user_id: int, *, db_path: str | None = None
) -> None:
    with db_session(db_path) as conn:
        conn.execute(
            "UPDATE users SET last_login_at = datetime('now'), updated_at = datetime('now') WHERE id = ?",
            (user_id,),
        )


def promote_or_create_admin(
    *,
    name: str,
    email: str,
    password_hash: str,
    db_path: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Create a new admin user or update/promote an existing matching email cleanly."""
    normalized_email = email.strip().lower()
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM users WHERE LOWER(email) = LOWER(?)",
            (normalized_email,),
        ).fetchone()
        if existing:
            conn.execute(
                """
                UPDATE users
                SET name = ?, password_hash = ?, role = 'admin', is_active = 1, updated_at = datetime('now')
                WHERE id = ?
                """,
                (name.strip(), password_hash, existing["id"]),
            )
            row = conn.execute(
                "SELECT * FROM users WHERE id = ?", (existing["id"],)
            ).fetchone()
            return public_user_dict(row), "updated"
        cur = conn.execute(
            """
            INSERT INTO users (name, email, password_hash, role, faculty_id, is_active)
            VALUES (?, ?, ?, 'admin', NULL, 1)
            """,
            (name.strip(), normalized_email, password_hash),
        )
        row = conn.execute("SELECT * FROM users WHERE id = ?", (cur.lastrowid,)).fetchone()
        return public_user_dict(row), "created"


def revoke_token_jti(
    *,
    jti: str,
    user_id: int,
    expires_at: int,
    db_path: str | None = None,
) -> None:
    """Persist revoked JWT jti and prune already-expired denylist entries."""
    with db_session(db_path) as conn:
        conn.execute(
            "DELETE FROM auth_revoked_tokens WHERE expires_at < CAST(strftime('%s', 'now') AS INTEGER)"
        )
        conn.execute(
            """
            INSERT OR IGNORE INTO auth_revoked_tokens (jti, user_id, expires_at)
            VALUES (?, ?, ?)
            """,
            (jti, user_id, int(expires_at)),
        )


def is_token_jti_revoked(jti: str, *, db_path: str | None = None) -> bool:
    """Check whether a JWT jti has been revoked via logout."""
    if not jti:
        return True
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT 1 FROM auth_revoked_tokens WHERE jti = ? LIMIT 1",
            (jti,),
        ).fetchone()
        return row is not None
    finally:
        conn.close()
