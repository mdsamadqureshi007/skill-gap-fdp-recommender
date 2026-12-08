"""SQLite3 connection helper, safe migrations, backups, and schema initialization."""

from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
import shutil
import sqlite3
from typing import Iterator

from app.config import Config
from app.runtime_config import get_runtime_config

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"


def resolve_db_path(db_path: str | None = None) -> str:
    """Resolve database path from argument, active runtime/Flask config, or Config."""
    if db_path:
        return db_path
    runtime_cfg = get_runtime_config()
    if runtime_cfg.get("DATABASE_PATH"):
        return str(runtime_cfg["DATABASE_PATH"])
    try:
        from flask import current_app, has_app_context

        if has_app_context() and "DATABASE_PATH" in current_app.config:
            return str(current_app.config["DATABASE_PATH"])
    except ImportError:
        pass
    return Config.DATABASE_PATH


def get_db_connection(db_path: str | None = None) -> sqlite3.Connection:
    """Open a SQLite connection with row factory and foreign key enforcement."""
    target = Path(resolve_db_path(db_path))
    target.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(str(target), timeout=15.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    conn.execute("PRAGMA busy_timeout = 15000;")
    return conn


@contextmanager
def db_session(db_path: str | None = None) -> Iterator[sqlite3.Connection]:
    """Context manager that commits on success, rolls back on error, and closes."""
    conn = get_db_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def _apply_migrations(conn: sqlite3.Connection) -> None:
    """Add new columns safely to pre-existing SQLite databases without losing data."""
    faculty_cols = {
        r["name"] for r in conn.execute("PRAGMA table_info(faculty)").fetchall()
    }
    faculty_additions = [
        ("linkedin_url", "TEXT"),
        ("qualifications", "TEXT"),
        ("skills_summary", "TEXT"),
        ("experience_summary", "TEXT"),
        ("publications_summary", "TEXT"),
        ("source_type", "TEXT NOT NULL DEFAULT 'manual'"),
        ("source_filename", "TEXT"),
    ]
    for col_name, col_def in faculty_additions:
        if col_name not in faculty_cols:
            conn.execute(f"ALTER TABLE faculty ADD COLUMN {col_name} {col_def};")

    fdp_cols = {r["name"] for r in conn.execute("PRAGMA table_info(fdps)").fetchall()}
    fdp_additions = [
        ("source_type", "TEXT NOT NULL DEFAULT 'manual'"),
        ("source_filename", "TEXT"),
        ("registration_url", "TEXT"),
        ("source_name", "TEXT"),
        ("source_url", "TEXT"),
        ("external_source_id", "TEXT"),
        ("extracted_at", "TEXT"),
        ("last_verified_at", "TEXT"),
        ("vector_sync_status", "TEXT NOT NULL DEFAULT 'synced'"),
        ("vector_sync_error", "TEXT"),
    ]
    for col_name, col_def in fdp_additions:
        if col_name not in fdp_cols:
            conn.execute(f"ALTER TABLE fdps ADD COLUMN {col_name} {col_def};")

    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_fdps_external_source_id ON fdps(external_source_id);"
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS users (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT NOT NULL,
            email TEXT NOT NULL UNIQUE COLLATE NOCASE,
            password_hash TEXT NOT NULL,
            role TEXT NOT NULL DEFAULT 'faculty' CHECK (role IN ('admin', 'faculty')),
            faculty_id INTEGER,
            is_active INTEGER NOT NULL DEFAULT 1 CHECK (is_active IN (0, 1)),
            created_at TEXT NOT NULL DEFAULT (datetime('now')),
            updated_at TEXT NOT NULL DEFAULT (datetime('now')),
            last_login_at TEXT,
            FOREIGN KEY (faculty_id) REFERENCES faculty(id) ON DELETE SET NULL
        );
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS auth_revoked_tokens (
            jti TEXT PRIMARY KEY,
            user_id INTEGER NOT NULL,
            expires_at INTEGER NOT NULL,
            revoked_at TEXT NOT NULL DEFAULT (datetime('now')),
            FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE
        );
        """
    )
    conn.execute("CREATE INDEX IF NOT EXISTS idx_users_email ON users(email);")
    conn.execute("CREATE INDEX IF NOT EXISTS idx_users_faculty_id ON users(faculty_id);")
    conn.execute(
        "CREATE INDEX IF NOT EXISTS idx_revoked_tokens_expires ON auth_revoked_tokens(expires_at);"
    )


def backup_database(db_path: str | None = None, reason: str = "manual") -> str | None:
    """Create a timestamped backup of the SQLite database file if it exists."""
    target = Path(resolve_db_path(db_path))
    if not target.exists() or target.stat().st_size == 0:
        return None
    backup_dir = target.parent / "backups"
    backup_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    dest = backup_dir / f"{target.stem}_{reason}_{ts}{target.suffix}"
    shutil.copy2(str(target), str(dest))
    return str(dest)


def init_db(db_path: str | None = None, seed_default_taxonomy: bool = True) -> None:
    """Create tables/indexes, run safe migrations, and ensure taxonomy categories exist.

    NOTE: This NEVER inserts synthetic faculty, FDPs, or attendance records.
    """
    schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
    conn = get_db_connection(db_path)
    try:
        conn.executescript(schema_sql)
        _apply_migrations(conn)
        conn.commit()
    finally:
        conn.close()

    if seed_default_taxonomy:
        from app.database.seed import seed_taxonomy
        from app.models.faculty_model import backfill_missing_item_categories

        resolved = resolve_db_path(db_path)
        seed_taxonomy(resolved)
        backfill_missing_item_categories(resolved)
