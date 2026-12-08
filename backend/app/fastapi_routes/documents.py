"""FastAPI REST routes for resume and FDP document upload + extraction preview."""

from fastapi import APIRouter, Depends, Request

from app.ai.extractor import (
    extract_faculty_profile_preview,
    extract_fdp_document_preview,
    import_from_linkedin_url_preview,
)
from app.fastapi_routes._helpers import (
    as_file_storage,
    get_cfg_value,
    parse_optional_int_param,
    read_json_object,
)
from app.fastapi_routes.auth_deps import (
    assert_faculty_access,
    get_current_user,
    require_admin,
)
from app.services.document_service import extract_text_from_upload
from app.utils.validators import ValidationError

router = APIRouter(prefix="/api/documents", tags=["documents"])


async def _extract_input_and_metadata(
    request: Request,
) -> tuple[str, str, str | None, str | None, int | None]:
    """Read multipart upload/form or JSON body once cleanly."""
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type or "application/x-www-form-urlencoded" in content_type:
        form = await request.form()
        raw_kind = form.get("source_kind")
        raw_target = form.get("target_faculty_id")
        target_id = parse_optional_int_param(
            str(raw_target) if raw_target not in (None, "") else None,
            "target_faculty_id",
            source="Field",
        )
        upload = form.get("file")
        if upload is not None and getattr(upload, "filename", None):
            storage = as_file_storage(upload)
            extracted_doc = extract_text_from_upload(storage)
            return (
                extracted_doc["text"],
                "document_upload",
                extracted_doc.get("filename"),
                str(raw_kind) if raw_kind is not None else None,
                target_id,
            )
        raw_text_val = form.get("text")
        if isinstance(raw_text_val, str):
            raw_text = raw_text_val.strip()
            if len(raw_text) < 15:
                raise ValidationError(
                    "Please enter at least 15 characters of profile or FDP text."
                )
            return (
                raw_text,
                "text_extracted",
                None,
                str(raw_kind) if raw_kind is not None else None,
                target_id,
            )
        raise ValidationError(
            "Provide either a document upload ('file') or pasted 'text' in the request."
        )

    payload = await read_json_object(request, allow_empty=True)
    if isinstance(payload.get("text"), str):
        raw_text = payload["text"].strip()
        if len(raw_text) < 15:
            raise ValidationError(
                "Please enter at least 15 characters of profile or FDP text."
            )
        raw_kind = payload.get("source_kind")
        raw_target = payload.get("target_faculty_id")
        target_id = parse_optional_int_param(
            str(raw_target) if raw_target not in (None, "") else None,
            "target_faculty_id",
            source="Field",
        )
        return (
            raw_text,
            "text_extracted",
            None,
            str(raw_kind) if raw_kind is not None else None,
            target_id,
        )

    raise ValidationError(
        "Provide either a document upload ('file') or pasted 'text' in the request."
    )


@router.post("/extract-faculty")
async def extract_faculty_document(
    request: Request, user: dict = Depends(get_current_user)
):
    text, source_label, filename, raw_kind, target_faculty_id = (
        await _extract_input_and_metadata(request)
    )
    if target_faculty_id is not None:
        assert_faculty_access(user, target_faculty_id)
    if raw_kind == "linkedin_pdf":
        source_type = "linkedin_pdf_extracted"
    else:
        source_type = (
            "resume_extracted" if source_label == "document_upload" else "text_extracted"
        )

    return extract_faculty_profile_preview(
        text=text,
        source_label=source_type,
        filename=filename,
        target_faculty_id=target_faculty_id,
    )


@router.post("/import-linkedin-url")
async def import_linkedin_url(
    request: Request, user: dict = Depends(get_current_user)
):
    """Validate a LinkedIn URL (no scraping) and return editable preview or PDF fallback guidance."""
    payload = await read_json_object(request)
    raw_url = str(payload.get("linkedin_url") or "").strip()
    raw_target = payload.get("target_faculty_id")
    target_faculty_id = parse_optional_int_param(
        str(raw_target) if raw_target not in (None, "") else None,
        "target_faculty_id",
        source="Field",
    )
    if target_faculty_id is not None:
        assert_faculty_access(user, target_faculty_id)

    oidc_token = (
        payload.get("oidc_access_token")
        or get_cfg_value("LINKEDIN_OIDC_ACCESS_TOKEN", "")
        or ""
    )
    return import_from_linkedin_url_preview(
        linkedin_url=raw_url,
        target_faculty_id=target_faculty_id,
        oidc_access_token=str(oidc_token) if oidc_token else None,
    )


@router.post("/extract-fdp")
async def extract_fdp_document(
    request: Request, _admin: dict = Depends(require_admin)
):
    text, source_label, filename, _, _ = await _extract_input_and_metadata(request)
    source_type = (
        "document_extracted" if source_label == "document_upload" else "text_extracted"
    )
    return extract_fdp_document_preview(
        text=text, source_label=source_type, filename=filename
    )
