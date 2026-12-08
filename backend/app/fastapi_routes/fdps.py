"""FastAPI REST routes for FDP catalogue management."""

import logging
from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import (
    parse_optional_int_param,
    read_json_object,
    sync_vector_delete_safe,
    sync_vector_upsert_safe,
)
from app.fastapi_routes.auth_deps import get_current_user, require_admin
from app.models.fdp_model import (
    create_fdp,
    delete_fdp,
    get_fdp_by_id,
    list_fdps,
    update_fdp,
    update_fdp_vector_sync_state,
)
from app.utils.validators import (
    ValidationError,
    require_iso_date,
    require_non_empty_str,
    require_positive_int,
    validate_choice,
)

router = APIRouter(prefix="/api/fdps", tags=["fdps"])
logger = logging.getLogger(__name__)

ALLOWED_MODES = {"Online", "Offline", "Hybrid"}


def _parse_fdp_payload(payload: dict) -> dict:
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


@router.get("")
def get_all_fdps(
    search: str | None = None,
    category_id: str | None = None,
    include_expired: str = "true",
    _user: dict = Depends(get_current_user),
):
    parsed_cat = parse_optional_int_param(category_id, "category_id")
    items = list_fdps(
        search=search,
        category_id=parsed_cat,
        include_expired=include_expired.lower() != "false",
    )
    return {"fdps": items, "count": len(items)}


@router.post("", status_code=201)
async def add_fdp(request: Request, _admin: dict = Depends(require_admin)):
    payload = await read_json_object(request)
    data = _parse_fdp_payload(payload)
    created = create_fdp(data)
    vector_status = sync_vector_upsert_safe(created)
    if vector_status == "indexed":
        created["vector_sync_status"] = "synced"
        created["vector_sync_error"] = None
    elif vector_status == "deferred":
        created = get_fdp_by_id(created["id"])
    return JSONResponse(
        content={
            "fdp": created,
            "vector_sync": vector_status,
            "message": "FDP program added to catalogue.",
        },
        status_code=201,
    )


@router.get("/{fdp_id}")
def get_single_fdp(fdp_id: int, _user: dict = Depends(get_current_user)):
    item = get_fdp_by_id(fdp_id)
    return {"fdp": item}


@router.put("/{fdp_id}")
async def edit_fdp(fdp_id: int, request: Request, _admin: dict = Depends(require_admin)):
    payload = await read_json_object(request)
    data = _parse_fdp_payload(payload)
    updated = update_fdp(fdp_id, data)
    vector_status = sync_vector_upsert_safe(updated)
    if vector_status == "deferred":
        updated = get_fdp_by_id(updated["id"])
    return {
        "fdp": updated,
        "vector_sync": vector_status,
        "message": "FDP program updated.",
    }


@router.post("/{fdp_id}/retry-sync")
def retry_fdp_vector_sync(fdp_id: int, _admin: dict = Depends(require_admin)):
    """Retry ChromaDB vector indexing for an existing SQLite FDP without duplicating records."""
    fdp = get_fdp_by_id(fdp_id)
    from app.ai.vector_store import upsert_fdp_embedding

    try:
        upsert_fdp_embedding(fdp)
        updated = update_fdp_vector_sync_state(fdp_id, "synced", None)
        return {
            "fdp": updated,
            "vector_sync": "indexed",
            "message": "FDP vector synchronized with ChromaDB.",
        }
    except Exception as exc:
        err_msg = f"Vector sync retry failed ({type(exc).__name__})"
        logger.warning("Retry ChromaDB sync failed for fdp_id=%s: %s", fdp_id, type(exc).__name__)
        updated = update_fdp_vector_sync_state(fdp_id, "failed", err_msg)
        return {
            "fdp": updated,
            "vector_sync": "failed",
            "message": f"{err_msg}. Approved SQLite record remains preserved.",
        }


@router.delete("/{fdp_id}")
def remove_fdp(fdp_id: int, _admin: dict = Depends(require_admin)):
    deleted = delete_fdp(fdp_id)
    vector_status = sync_vector_delete_safe(fdp_id)
    return {
        "deleted": deleted,
        "vector_sync": vector_status,
        "message": "FDP program deleted.",
    }
