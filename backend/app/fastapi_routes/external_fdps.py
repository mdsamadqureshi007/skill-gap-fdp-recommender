"""FastAPI REST routes for external FDP source management and staging/review queue."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import (
    as_file_storage,
    get_cfg_value,
    read_json_object,
)
from app.fastapi_routes.auth_deps import require_admin
from app.services.external_fdp_service import (
    EXTERNAL_SOURCE_PRESETS,
    approve_staged_fdp,
    collect_from_external_source,
    create_external_source,
    list_external_sources,
    list_staged_fdps,
    reject_staged_fdp,
    retry_failed_extraction,
    retry_staged_vector_sync,
    stage_from_admin_url,
    stage_from_uploaded_file,
    update_external_source,
    update_staged_fdp,
)

router = APIRouter(
    prefix="/api/external-fdps",
    tags=["external-fdps"],
    dependencies=[Depends(require_admin)],
)


@router.get("/presets")
def get_source_presets():
    return {"presets": EXTERNAL_SOURCE_PRESETS}


@router.get("/sources")
def get_sources():
    items = list_external_sources()
    return {"sources": items, "count": len(items)}


@router.post("/sources", status_code=201)
async def add_source(request: Request):
    payload = await read_json_object(request)
    created = create_external_source(payload)
    return JSONResponse(
        content={"source": created, "message": "External FDP source added."},
        status_code=201,
    )


@router.put("/sources/{source_id}")
async def edit_source(source_id: int, request: Request):
    payload = await read_json_object(request)
    updated = update_external_source(source_id, payload)
    return {"source": updated, "message": "External FDP source updated."}


@router.post("/sources/{source_id}/collect")
async def trigger_source_collection(source_id: int, request: Request):
    payload = await read_json_object(request, allow_empty=True)
    override_url = payload.get("url")
    return collect_from_external_source(source_id, override_url=override_url)


@router.post("/collect-url")
async def collect_admin_url(request: Request):
    payload = await read_json_object(request)
    url = str(payload.get("url") or "").strip()
    source_name = str(payload.get("source_name") or "Administrator Public URL").strip()
    permitted = bool(payload.get("auto_extract_permitted", False))
    return stage_from_admin_url(
        url=url, source_name=source_name, auto_extract_permitted=permitted
    )


@router.post("/stage-upload", status_code=201)
async def stage_uploaded_brochure_or_csv(request: Request):
    form = await request.form()
    storage = as_file_storage(form.get("file"))
    source_id_raw = str(form.get("source_id") or "")
    source_id = int(source_id_raw) if source_id_raw.isdigit() else None
    source_name = (
        str(form.get("source_name")).strip()
        if form.get("source_name")
        else "Uploaded Brochure / Schedule"
    )
    reg_url = str(form.get("registration_url")) if form.get("registration_url") else None
    src_url = (
        str(form.get("original_source_url")) if form.get("original_source_url") else None
    )
    result = stage_from_uploaded_file(
        storage,
        source_id=source_id,
        source_name=source_name,
        registration_url=reg_url,
        original_source_url=src_url,
    )
    return JSONResponse(content=result, status_code=201)


@router.get("/staging")
def get_staging_queue(
    review_status: str | None = None,
    extraction_status: str | None = None,
):
    items = list_staged_fdps(
        review_status=review_status,
        extraction_status=extraction_status,
    )
    return {"items": items, "count": len(items)}


@router.put("/staging/{staging_id}")
async def edit_staged_item(staging_id: int, request: Request):
    payload = await read_json_object(request)
    updated = update_staged_fdp(staging_id, payload)
    return {"item": updated, "message": "Staged FDP updated."}


@router.post("/staging/{staging_id}/approve")
async def approve_staged_item(staging_id: int, request: Request):
    overrides = await read_json_object(request, allow_empty=True)
    sync_vectors = not bool(get_cfg_value("DISABLE_VECTOR_AUTO_SYNC", False))
    result = approve_staged_fdp(
        staging_id=staging_id,
        overrides=overrides,
        sync_vectors=sync_vectors,
    )
    return {"message": "FDP approved into SQLite catalogue.", **result}


@router.post("/staging/{staging_id}/reject")
def reject_staged_item(staging_id: int):
    updated = reject_staged_fdp(staging_id)
    return {"item": updated, "message": "Staged FDP rejected."}


@router.post("/staging/{staging_id}/retry-extraction")
def retry_staged_extraction(staging_id: int):
    updated = retry_failed_extraction(staging_id)
    return {"item": updated, "message": "Extraction retry completed."}


@router.post("/staging/{staging_id}/retry-sync")
def retry_staged_sync(staging_id: int):
    result = retry_staged_vector_sync(staging_id)
    return {"message": "Vector synchronization retry finished.", **result}
