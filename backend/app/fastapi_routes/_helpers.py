"""Shared helpers for FastAPI route handlers preserving existing Flask API contracts."""

import io
import json
import logging
from typing import Any

from fastapi import Request
from starlette.datastructures import UploadFile
from werkzeug.datastructures import FileStorage

from app.config import Config
from app.models.fdp_model import update_fdp_vector_sync_state
from app.runtime_config import get_runtime_config
from app.utils.validators import NotFoundError, ValidationError

logger = logging.getLogger(__name__)


def get_cfg_value(key: str, default: Any = None) -> Any:
    """Read configuration from active runtime ContextVar, falling back to Config."""
    cfg = get_runtime_config()
    if key in cfg:
        return cfg[key]
    return getattr(Config, key, default)


async def read_json_object(
    request: Request, *, allow_empty: bool = False, error_msg: str = "Request body must be a valid JSON object."
) -> dict[str, Any]:
    """Read raw body and decode a JSON object, raising ValidationError (400) on invalid input."""
    raw = await request.body()
    if not raw or not raw.strip():
        if allow_empty:
            return {}
        raise ValidationError(error_msg)
    try:
        payload = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError) as exc:
        if allow_empty:
            return {}
        raise ValidationError(error_msg) from exc
    if not isinstance(payload, dict):
        raise ValidationError(error_msg)
    return payload


def as_file_storage(upload: UploadFile | None) -> FileStorage | None:
    """Adapt FastAPI UploadFile to Werkzeug FileStorage expected by existing services."""
    if upload is None or not upload.filename:
        return None
    upload.file.seek(0)
    return FileStorage(
        stream=upload.file,
        filename=upload.filename,
        content_type=upload.content_type or "application/octet-stream",
    )


def parse_optional_int_param(raw_val: str | None, param_name: str, *, source: str = "Query param") -> int | None:
    """Parse optional integer query/form parameter matching original 400 ValidationError messages."""
    if raw_val in (None, ""):
        return None
    try:
        return int(raw_val)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"{source} '{param_name}' must be an integer.") from exc


def _set_vector_sync_state_safe(
    fdp_id: int, sync_status: str, sync_error: str | None = None
) -> None:
    try:
        update_fdp_vector_sync_state(fdp_id, sync_status, sync_error)
    except NotFoundError:
        pass


def sync_vector_upsert_safe(fdp_record: dict) -> str:
    """Upsert an FDP embedding into ChromaDB and persist sync status cleanly."""
    if get_cfg_value("DISABLE_VECTOR_AUTO_SYNC", False):
        _set_vector_sync_state_safe(fdp_record["id"], "pending", None)
        return "skipped"
    try:
        from app.ai.vector_store import upsert_fdp_embedding

        upsert_fdp_embedding(fdp_record)
        _set_vector_sync_state_safe(fdp_record["id"], "synced", None)
        return "indexed"
    except Exception as exc:
        err_msg = f"Vector indexing failed ({type(exc).__name__})"
        logger.warning(
            "Deferred ChromaDB vector upsert for fdp_id=%s (%s): %s",
            fdp_record.get("id"),
            fdp_record.get("fdp_code"),
            type(exc).__name__,
        )
        _set_vector_sync_state_safe(fdp_record["id"], "failed", err_msg)
        return "deferred"


def sync_vector_delete_safe(fdp_id: int) -> str:
    """Delete an FDP embedding from ChromaDB cleanly without blocking relational deletes."""
    if get_cfg_value("DISABLE_VECTOR_AUTO_SYNC", False):
        return "skipped"
    try:
        from app.ai.vector_store import delete_fdp_embedding

        delete_fdp_embedding(fdp_id)
        return "removed"
    except Exception as exc:
        logger.warning(
            "Deferred ChromaDB vector deletion for fdp_id=%s: %s",
            fdp_id,
            type(exc).__name__,
        )
        return "deferred"
