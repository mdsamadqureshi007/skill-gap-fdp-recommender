"""REST API routes for resume and FDP document upload + extraction preview."""

from flask import Blueprint, current_app, g, jsonify, request
from app.ai.extractor import (
    extract_faculty_profile_preview,
    extract_fdp_document_preview,
    import_from_linkedin_url_preview,
)
from app.services.document_service import extract_text_from_upload
from app.utils.validators import ForbiddenError, ValidationError

documents_bp = Blueprint("documents", __name__, url_prefix="/api/documents")


def _extract_input_text() -> tuple[str, str, str | None]:
    """Read either uploaded file (multipart) or pasted text (JSON/form)."""
    if request.files and "file" in request.files:
        upload = request.files["file"]
        extracted_doc = extract_text_from_upload(upload)
        return (
            extracted_doc["text"],
            "document_upload",
            extracted_doc.get("filename"),
        )

    payload = request.get_json(silent=True)
    if payload is None and request.form:
        payload = dict(request.form)
    if isinstance(payload, dict) and isinstance(payload.get("text"), str):
        raw_text = payload["text"].strip()
        if len(raw_text) < 15:
            raise ValidationError(
                "Please enter at least 15 characters of profile or FDP text."
            )
        return raw_text, "text_extracted", None

    raise ValidationError(
        "Provide either a document upload ('file') or pasted 'text' in the request."
    )


@documents_bp.post("/extract-faculty")
def extract_faculty_document():
    text, source_label, filename = _extract_input_text()

    raw_kind = (
        request.form.get("source_kind")
        if request.form
        else (request.get_json(silent=True) or {}).get("source_kind")
    )
    if raw_kind == "linkedin_pdf":
        source_type = "linkedin_pdf_extracted"
    else:
        source_type = (
            "resume_extracted" if source_label == "document_upload" else "text_extracted"
        )

    raw_target = (
        request.form.get("target_faculty_id")
        if request.form
        else (request.get_json(silent=True) or {}).get("target_faculty_id")
    )
    target_faculty_id = None
    if raw_target not in (None, ""):
        try:
            target_faculty_id = int(raw_target)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Field 'target_faculty_id' must be an integer.") from exc
    user = getattr(g, "current_user", None)
    if (
        isinstance(user, dict)
        and user.get("role") != "admin"
        and target_faculty_id is not None
        and target_faculty_id != user.get("faculty_id")
    ):
        raise ForbiddenError(
            "You are not authorized to access another faculty member's profile."
        )

    preview = extract_faculty_profile_preview(
        text=text,
        source_label=source_type,
        filename=filename,
        target_faculty_id=target_faculty_id,
    )
    return jsonify(preview), 200


@documents_bp.post("/import-linkedin-url")
def import_linkedin_url():
    """Validate a LinkedIn URL (no scraping) and return editable preview or PDF fallback guidance."""
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")

    raw_url = str(payload.get("linkedin_url") or "").strip()
    raw_target = payload.get("target_faculty_id")
    target_faculty_id = None
    if raw_target not in (None, ""):
        try:
            target_faculty_id = int(raw_target)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Field 'target_faculty_id' must be an integer.") from exc
    user = getattr(g, "current_user", None)
    if (
        isinstance(user, dict)
        and user.get("role") != "admin"
        and target_faculty_id is not None
        and target_faculty_id != user.get("faculty_id")
    ):
        raise ForbiddenError(
            "You are not authorized to access another faculty member's profile."
        )

    oidc_token = (
        payload.get("oidc_access_token")
        or current_app.config.get("LINKEDIN_OIDC_ACCESS_TOKEN")
        or ""
    )
    preview = import_from_linkedin_url_preview(
        linkedin_url=raw_url,
        target_faculty_id=target_faculty_id,
        oidc_access_token=str(oidc_token) if oidc_token else None,
    )
    return jsonify(preview), 200


@documents_bp.post("/extract-fdp")
def extract_fdp_document():
    text, source_label, filename = _extract_input_text()
    source_type = (
        "document_extracted" if source_label == "document_upload" else "text_extracted"
    )
    preview = extract_fdp_document_preview(
        text=text, source_label=source_type, filename=filename
    )
    return jsonify(preview), 200
