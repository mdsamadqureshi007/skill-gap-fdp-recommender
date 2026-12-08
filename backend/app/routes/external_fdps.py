"""REST API routes for external FDP source management and staging/review queue."""

from flask import Blueprint, current_app, jsonify, request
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
from app.utils.validators import ValidationError

external_fdps_bp = Blueprint(
    "external_fdps", __name__, url_prefix="/api/external-fdps"
)


@external_fdps_bp.get("/presets")
def get_source_presets():
    return jsonify({"presets": EXTERNAL_SOURCE_PRESETS}), 200


@external_fdps_bp.get("/sources")
def get_sources():
    items = list_external_sources()
    return jsonify({"sources": items, "count": len(items)}), 200


@external_fdps_bp.post("/sources")
def add_source():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    created = create_external_source(payload)
    return jsonify({"source": created, "message": "External FDP source added."}), 201


@external_fdps_bp.put("/sources/<int:source_id>")
def edit_source(source_id: int):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    updated = update_external_source(source_id, payload)
    return jsonify({"source": updated, "message": "External FDP source updated."}), 200


@external_fdps_bp.post("/sources/<int:source_id>/collect")
def trigger_source_collection(source_id: int):
    payload = request.get_json(silent=True) or {}
    override_url = payload.get("url") if isinstance(payload, dict) else None
    result = collect_from_external_source(source_id, override_url=override_url)
    return jsonify(result), 200


@external_fdps_bp.post("/collect-url")
def collect_admin_url():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    url = str(payload.get("url") or "").strip()
    source_name = str(payload.get("source_name") or "Administrator Public URL").strip()
    permitted = bool(payload.get("auto_extract_permitted", False))
    result = stage_from_admin_url(
        url=url, source_name=source_name, auto_extract_permitted=permitted
    )
    return jsonify(result), 200


@external_fdps_bp.post("/stage-upload")
def stage_uploaded_brochure_or_csv():
    upload = request.files.get("file") if request.files else None
    source_id_raw = request.form.get("source_id") if request.form else None
    source_id = int(source_id_raw) if source_id_raw and source_id_raw.isdigit() else None
    source_name = (
        request.form.get("source_name")
        if request.form and request.form.get("source_name")
        else "Uploaded Brochure / Schedule"
    )
    reg_url = request.form.get("registration_url") if request.form else None
    src_url = request.form.get("original_source_url") if request.form else None
    result = stage_from_uploaded_file(
        upload,
        source_id=source_id,
        source_name=source_name,
        registration_url=reg_url,
        original_source_url=src_url,
    )
    return jsonify(result), 201


@external_fdps_bp.get("/staging")
def get_staging_queue():
    review_status = request.args.get("review_status")
    extraction_status = request.args.get("extraction_status")
    items = list_staged_fdps(
        review_status=review_status,
        extraction_status=extraction_status,
    )
    return jsonify({"items": items, "count": len(items)}), 200


@external_fdps_bp.put("/staging/<int:staging_id>")
def edit_staged_item(staging_id: int):
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    updated = update_staged_fdp(staging_id, payload)
    return jsonify({"item": updated, "message": "Staged FDP updated."}), 200


@external_fdps_bp.post("/staging/<int:staging_id>/approve")
def approve_staged_item(staging_id: int):
    overrides = request.get_json(silent=True) or {}
    if not isinstance(overrides, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    sync_vectors = not bool(current_app.config.get("DISABLE_VECTOR_AUTO_SYNC"))
    result = approve_staged_fdp(
        staging_id=staging_id,
        overrides=overrides,
        sync_vectors=sync_vectors,
    )
    return jsonify({"message": "FDP approved into SQLite catalogue.", **result}), 200


@external_fdps_bp.post("/staging/<int:staging_id>/reject")
def reject_staged_item(staging_id: int):
    updated = reject_staged_fdp(staging_id)
    return jsonify({"item": updated, "message": "Staged FDP rejected."}), 200


@external_fdps_bp.post("/staging/<int:staging_id>/retry-extraction")
def retry_staged_extraction(staging_id: int):
    updated = retry_failed_extraction(staging_id)
    return jsonify({"item": updated, "message": "Extraction retry completed."}), 200


@external_fdps_bp.post("/staging/<int:staging_id>/retry-sync")
def retry_staged_sync(staging_id: int):
    result = retry_staged_vector_sync(staging_id)
    return jsonify({"message": "Vector synchronization retry finished.", **result}), 200
