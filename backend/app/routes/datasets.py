"""REST API routes for dataset CSV/Excel import, export, templates, and demo mode."""

import json
from flask import Blueprint, Response, current_app, jsonify, request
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

datasets_bp = Blueprint("datasets", __name__, url_prefix="/api/datasets")


@datasets_bp.post("/preview")
def preview_dataset():
    dataset_type = (request.form.get("dataset_type") or "").strip()
    if dataset_type not in DATASET_FIELD_SPECS:
        raise ValidationError(
            "Form field 'dataset_type' must be one of: faculty, fdps, attendance."
        )
    if not request.files or "file" not in request.files:
        raise ValidationError("Please upload a .csv or .xlsx file in field 'file'.")

    parsed = parse_tabular_upload(request.files["file"])
    mapping = suggest_column_mapping(dataset_type, parsed["columns"])
    return (
        jsonify(
            {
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
        ),
        200,
    )


@datasets_bp.post("/import")
def import_dataset():
    sync_vectors = not bool(current_app.config.get("DISABLE_VECTOR_AUTO_SYNC"))

    if request.files and "file" in request.files:
        dataset_type = (request.form.get("dataset_type") or "").strip()
        dry_run = request.form.get("dry_run", "false").lower() == "true"
        raw_mapping = request.form.get("column_mapping") or "{}"
        try:
            mapping = json.loads(raw_mapping)
        except json.JSONDecodeError as exc:
            raise ValidationError("Invalid JSON in 'column_mapping'.") from exc
        parsed = parse_tabular_upload(request.files["file"])
        result = import_dataset_rows(
            dataset_type=dataset_type,
            rows=parsed["rows"],
            column_mapping=mapping,
            filename=parsed["filename"],
            file_format=parsed["file_format"],
            dry_run=dry_run,
            sync_vectors=sync_vectors,
        )
        return jsonify(result), 200 if dry_run else 201

    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Provide either multipart file upload or JSON rows payload.")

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
    return jsonify(result), 200 if dry_run else 201


@datasets_bp.get("/history")
def dataset_history():
    history = list_import_history()
    return jsonify({"history": history, "count": len(history)}), 200


@datasets_bp.get("/history/<int:import_id>/errors.csv")
def download_error_report(import_id: int):
    csv_text = get_import_error_csv(import_id)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename=import_errors_{import_id}.csv"
        },
    )


@datasets_bp.get("/export/<dataset_type>")
def export_dataset(dataset_type: str):
    export_mode = str(request.args.get("mode", "spreadsheet_safe")).strip() or "spreadsheet_safe"
    csv_text = export_dataset_csv(dataset_type, export_mode=export_mode)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={dataset_type}_export.csv",
            "X-CSV-Export-Mode": export_mode,
        },
    )


@datasets_bp.get("/template/<dataset_type>")
def download_template(dataset_type: str):
    csv_text = get_template_csv(dataset_type)
    return Response(
        csv_text,
        mimetype="text/csv",
        headers={
            "Content-Disposition": f"attachment; filename={dataset_type}_template.csv"
        },
    )


@datasets_bp.post("/demo/load")
def load_demo():
    sync_vectors = not bool(current_app.config.get("DISABLE_VECTOR_AUTO_SYNC"))
    res = load_demo_sample_dataset(sync_vectors=sync_vectors)
    vec_status = (res.get("vector_sync") or {}).get("status")
    msg = (
        "Synthetic demo records saved, but ChromaDB vector indexing was deferred. Retry Load Demo or Reindex to finish indexing."
        if vec_status == "deferred"
        else "Synthetic demonstration dataset loaded and indexed cleanly."
    )
    return jsonify({"message": msg, **res}), 201


@datasets_bp.post("/demo/clear")
def clear_demo():
    sync_vectors = not bool(current_app.config.get("DISABLE_VECTOR_AUTO_SYNC"))
    res = clear_demo_sample_dataset(sync_vectors=sync_vectors)
    return (
        jsonify(
            {
                "message": "Synthetic demo records removed (database backed up first; real records preserved).",
                **res,
            }
        ),
        200,
    )
