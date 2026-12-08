"""REST API routes for FDP catalogue management."""

import logging
from flask import Blueprint, current_app, has_app_context, jsonify, request
from app.models.fdp_model import (
    create_fdp,
    delete_fdp,
    get_fdp_by_id,
    list_fdps,
    update_fdp,
    update_fdp_vector_sync_state,
)
from app.utils.validators import (
    NotFoundError,
    ValidationError,
    require_iso_date,
    require_non_empty_str,
    require_positive_int,
    validate_choice,
)

fdps_bp = Blueprint("fdps", __name__, url_prefix="/api/fdps")
logger = logging.getLogger(__name__)

ALLOWED_MODES = {"Online", "Offline", "Hybrid"}


def _set_vector_sync_state_safe(fdp_id: int, sync_status: str, sync_error: str | None = None) -> None:
    try:
        update_fdp_vector_sync_state(fdp_id, sync_status, sync_error)
    except NotFoundError:
        pass


def _sync_vector_upsert_safe(fdp_record: dict) -> str:
    """Upsert an FDP embedding into ChromaDB and persist sync status cleanly."""
    from app.runtime_config import get_runtime_config

    runtime_cfg = get_runtime_config()
    if runtime_cfg.get("DISABLE_VECTOR_AUTO_SYNC") or (
        has_app_context() and current_app.config.get("DISABLE_VECTOR_AUTO_SYNC")
    ):
        _set_vector_sync_state_safe(fdp_record["id"], "pending", None)
        return "skipped"
    try:
        from app.ai.vector_store import upsert_fdp_embedding

        upsert_fdp_embedding(fdp_record)
        _set_vector_sync_state_safe(fdp_record["id"], "synced", None)
        return "indexed"
    except Exception as exc:
        # Keep relational CRUD reliable even if embedding model/Chroma fails
        err_msg = f"Vector indexing failed ({type(exc).__name__})"
        logger.warning(
            "Deferred ChromaDB vector upsert for fdp_id=%s (%s): %s",
            fdp_record.get("id"),
            fdp_record.get("fdp_code"),
            type(exc).__name__,
        )
        _set_vector_sync_state_safe(fdp_record["id"], "failed", err_msg)
        return "deferred"


def _sync_vector_delete_safe(fdp_id: int) -> str:
    from app.runtime_config import get_runtime_config

    runtime_cfg = get_runtime_config()
    if runtime_cfg.get("DISABLE_VECTOR_AUTO_SYNC") or (
        has_app_context() and current_app.config.get("DISABLE_VECTOR_AUTO_SYNC")
    ):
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


def _parse_fdp_payload(payload: dict | None) -> dict:
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")

    start_date = require_iso_date(payload, "start_date")
    end_date = require_iso_date(payload, "end_date")
    if end_date < start_date:
        raise ValidationError("Field 'end_date' cannot be earlier than 'start_date'.")

    secondary_raw = payload.get("secondary_category_ids", [])
    if secondary_raw is None:
        secondary_raw = []
    if not isinstance(secondary_raw, list):
        raise ValidationError("Field 'secondary_category_ids' must be an array of IDs.")
    secondary_ids: list[int] = []
    for val in secondary_raw:
        if isinstance(val, bool):
            raise ValidationError("Invalid category ID in 'secondary_category_ids'.")
        try:
            secondary_ids.append(int(val))
        except (TypeError, ValueError) as exc:
            raise ValidationError(
                "All entries in 'secondary_category_ids' must be integers."
            ) from exc

    source_type = payload.get("source_type")
    if not isinstance(source_type, str) or source_type.strip() not in {
        "manual",
        "document_extracted",
        "external_approved",
        "text_extracted",
        "csv_import",
        "excel_import",
        "synthetic_demo",
    }:
        source_type = "manual"
    else:
        source_type = source_type.strip()
    src_file = payload.get("source_filename")
    source_filename = src_file.strip()[:255] if isinstance(src_file, str) and src_file.strip() else None

    return {
        "fdp_code": require_non_empty_str(payload, "fdp_code", max_length=50),
        "title": require_non_empty_str(payload, "title", max_length=200),
        "description": require_non_empty_str(payload, "description", max_length=2000),
        "primary_category_id": require_positive_int(payload, "primary_category_id"),
        "secondary_category_ids": secondary_ids,
        "organizer": require_non_empty_str(payload, "organizer", max_length=160),
        "start_date": start_date,
        "end_date": end_date,
        "duration_hours": require_positive_int(payload, "duration_hours"),
        "mode": validate_choice(payload.get("mode"), ALLOWED_MODES, "mode", default="Online"),
        "topics": require_non_empty_str(payload, "topics", max_length=600),
        "source_type": source_type,
        "source_filename": source_filename,
        "is_synthetic": bool(payload.get("is_synthetic", False)),
    }


@fdps_bp.get("")
def get_all_fdps():
    search = request.args.get("search")
    raw_cat = request.args.get("category_id")
    category_id = None
    if raw_cat:
        try:
            category_id = int(raw_cat)
        except ValueError as exc:
            raise ValidationError("Query param 'category_id' must be an integer.") from exc
    include_expired = request.args.get("include_expired", "true").lower() != "false"
    items = list_fdps(
        search=search,
        category_id=category_id,
        include_expired=include_expired,
    )
    return jsonify({"fdps": items, "count": len(items)}), 200


@fdps_bp.post("")
def add_fdp():
    data = _parse_fdp_payload(request.get_json(silent=True))
    created = create_fdp(data)
    vector_status = _sync_vector_upsert_safe(created)
    if vector_status == "indexed":
        created["vector_sync_status"] = "synced"
        created["vector_sync_error"] = None
    elif vector_status == "deferred":
        created = get_fdp_by_id(created["id"])
    return (
        jsonify(
            {
                "fdp": created,
                "vector_sync": vector_status,
                "message": "FDP program added to catalogue.",
            }
        ),
        201,
    )


@fdps_bp.get("/<int:fdp_id>")
def get_single_fdp(fdp_id: int):
    item = get_fdp_by_id(fdp_id)
    return jsonify({"fdp": item}), 200


@fdps_bp.put("/<int:fdp_id>")
def edit_fdp(fdp_id: int):
    data = _parse_fdp_payload(request.get_json(silent=True))
    updated = update_fdp(fdp_id, data)
    vector_status = _sync_vector_upsert_safe(updated)
    if vector_status == "deferred":
        updated = get_fdp_by_id(updated["id"])
    return (
        jsonify(
            {
                "fdp": updated,
                "vector_sync": vector_status,
                "message": "FDP program updated.",
            }
        ),
        200,
    )


@fdps_bp.post("/<int:fdp_id>/retry-sync")
def retry_fdp_vector_sync(fdp_id: int):
    """Retry ChromaDB vector indexing for an existing SQLite FDP without duplicating records."""
    fdp = get_fdp_by_id(fdp_id)
    from app.ai.vector_store import upsert_fdp_embedding

    try:
        upsert_fdp_embedding(fdp)
        updated = update_fdp_vector_sync_state(fdp_id, "synced", None)
        return (
            jsonify(
                {
                    "fdp": updated,
                    "vector_sync": "indexed",
                    "message": "FDP vector synchronized with ChromaDB.",
                }
            ),
            200,
        )
    except Exception as exc:
        err_msg = f"Vector sync retry failed ({type(exc).__name__})"
        logger.warning("Retry ChromaDB sync failed for fdp_id=%s: %s", fdp_id, type(exc).__name__)
        updated = update_fdp_vector_sync_state(fdp_id, "failed", err_msg)
        return (
            jsonify(
                {
                    "fdp": updated,
                    "vector_sync": "failed",
                    "message": f"{err_msg}. Approved SQLite record remains preserved.",
                }
            ),
            200,
        )


@fdps_bp.delete("/<int:fdp_id>")
def remove_fdp(fdp_id: int):
    deleted = delete_fdp(fdp_id)
    vector_status = _sync_vector_delete_safe(fdp_id)
    return (
        jsonify(
            {
                "deleted": deleted,
                "vector_sync": vector_status,
                "message": "FDP program deleted.",
            }
        ),
        200,
    )
