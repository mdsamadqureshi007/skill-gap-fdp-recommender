"""FastAPI REST routes for dataset CSV/Excel import, export, templates, and demo mode."""

import json
from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import (
    as_file_storage,
    get_cfg_value,
    read_json_object,
)
from app.fastapi_routes.auth_deps import get_current_user, require_admin
from app.services.dataset_service import (
    DATASET_FIELD_SPECS,
    clear_demo_sample_dataset,
    export_dataset_csv,
    get_import_error_csv,
    get_template_csv,
    import_dataset_rows,
    list_import_history,
    load_demo_sample_dataset,
    parse_tabular_upload,
    suggest_column_mapping,
)
from app.utils.validators import ValidationError

router = APIRouter(prefix="/api/datasets", tags=["datasets"])


@router.post("/preview")
async def preview_dataset(request: Request, _admin: dict = Depends(require_admin)):
    form = await request.form()
    dataset_type = str(form.get("dataset_type") or "").strip()
    if dataset_type not in DATASET_FIELD_SPECS:
        raise ValidationError(
            "Form field 'dataset_type' must be one of: faculty, fdps, attendance."
        )
    upload = form.get("file")
    storage = as_file_storage(upload)
    if storage is None:
        raise ValidationError("Please upload a .csv or .xlsx file in field 'file'.")

    parsed = parse_tabular_upload(storage)
    mapping = suggest_column_mapping(dataset_type, parsed["columns"])
    return {
        "dataset_type": dataset_type,
        "filename": parsed["filename"],
        "file_format": parsed["file_format"],
        "columns": parsed["columns"],
        "suggested_mapping": mapping,
        "field_specs": DATASET_FIELD_SPECS[dataset_type],
        "total_rows": parsed["total_rows"],
        "preview_rows": parsed["rows"][:10],
        "rows": parsed["rows"],
    }


@router.post("/import")
async def import_dataset(request: Request, _admin: dict = Depends(require_admin)):
    sync_vectors = not bool(get_cfg_value("DISABLE_VECTOR_AUTO_SYNC", False))
    content_type = (request.headers.get("content-type") or "").lower()

    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        storage = as_file_storage(upload)
        if storage is None:
            raise ValidationError("Please upload a .csv or .xlsx file in field 'file'.")
        dataset_type = str(form.get("dataset_type") or "").strip()
        dry_run = str(form.get("dry_run") or "false").lower() == "true"
        raw_mapping = str(form.get("column_mapping") or "{}")
        try:
            mapping = json.loads(raw_mapping)
        except json.JSONDecodeError as exc:
            raise ValidationError("Invalid JSON in 'column_mapping'.") from exc
        parsed = parse_tabular_upload(storage)
        result = import_dataset_rows(
            dataset_type=dataset_type,
            rows=parsed["rows"],
            column_mapping=mapping,
            filename=parsed["filename"],
            file_format=parsed["file_format"],
            dry_run=dry_run,
            sync_vectors=sync_vectors,
        )
        return JSONResponse(content=result, status_code=200 if dry_run else 201)

    payload = await read_json_object(
        request,
        error_msg="Provide either multipart file upload or JSON rows payload.",
    )
    dataset_type = str(payload.get("dataset_type") or "").strip()
    rows = payload.get("rows")
    if not isinstance(rows, list):
        raise ValidationError("Field 'rows' must be an array of row objects.")
    mapping = payload.get("column_mapping") or {}
    if not isinstance(mapping, dict):
        raise ValidationError("Field 'column_mapping' must be an object.")
    dry_run = bool(payload.get("dry_run", False))
    filename = str(payload.get("filename") or "uploaded_dataset.csv")
    file_format = str(payload.get("file_format") or "csv")

    result = import_dataset_rows(
        dataset_type=dataset_type,
        rows=rows,
        column_mapping=mapping,
        filename=filename,
        file_format=file_format,
        dry_run=dry_run,
        sync_vectors=sync_vectors,
    )
    return JSONResponse(content=result, status_code=200 if dry_run else 201)


@router.get("/history")
def dataset_history(_admin: dict = Depends(require_admin)):
    history = list_import_history()
    return {"history": history, "count": len(history)}


@router.get("/history/{import_id}/errors.csv")
def download_error_report(import_id: int, _admin: dict = Depends(require_admin)):
    csv_text = get_import_error_csv(import_id)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=import_errors_{import_id}.csv"
        },
    )


@router.get("/export/{dataset_type}")
def export_dataset(
    dataset_type: str,
    mode: str = "spreadsheet_safe",
    _admin: dict = Depends(require_admin),
):
    export_mode = mode.strip() or "spreadsheet_safe"
    csv_text = export_dataset_csv(dataset_type, export_mode=export_mode)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={dataset_type}_export.csv",
            "X-CSV-Export-Mode": export_mode,
        },
    )


@router.get("/template/{dataset_type}")
def download_template(dataset_type: str, _user: dict = Depends(get_current_user)):
    csv_text = get_template_csv(dataset_type)
    return Response(
        content=csv_text,
        media_type="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={dataset_type}_template.csv"
        },
    )


@router.post("/demo/load", status_code=201)
def load_demo(_admin: dict = Depends(require_admin)):
    sync_vectors = not bool(get_cfg_value("DISABLE_VECTOR_AUTO_SYNC", False))
    res = load_demo_sample_dataset(sync_vectors=sync_vectors)
    vec_status = (res.get("vector_sync") or {}).get("status")
    msg = (
        "Synthetic demo records saved, but ChromaDB vector indexing was deferred. Retry Load Demo or Reindex to finish indexing."
        if vec_status == "deferred"
        else "Synthetic demonstration dataset loaded and indexed cleanly."
    )
    return JSONResponse(
        content={"message": msg, **res},
        status_code=201,
    )


@router.post("/demo/clear")
def clear_demo(_admin: dict = Depends(require_admin)):
    sync_vectors = not bool(get_cfg_value("DISABLE_VECTOR_AUTO_SYNC", False))
    res = clear_demo_sample_dataset(sync_vectors=sync_vectors)
    return {
        "message": "Synthetic demo records removed (database backed up first; real records preserved).",
        **res,
    }
