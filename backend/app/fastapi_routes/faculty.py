"""FastAPI REST routes for faculty profile management."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import read_json_object
from app.fastapi_routes.auth_deps import (
    assert_faculty_access,
    get_current_user,
    require_admin,
)
from app.models.faculty_model import (
    MERGEABLE_FACULTY_SCALARS,
    apply_selective_faculty_update,
    create_faculty,
    delete_faculty,
    get_faculty_by_id,
    list_faculty,
    update_faculty,
)
from app.models.user_model import reconcile_faculty_link
from app.utils.validators import (
    ForbiddenError,
    ValidationError,
    optional_email,
    optional_linkedin_url,
    require_non_empty_str,
    validate_string_list,
)

router = APIRouter(prefix="/api/faculty", tags=["faculty"])


def _optional_text(payload: dict, field: str, max_length: int = 2000) -> str | None:
    val = payload.get(field)
    if val is None:
        return None
    if not isinstance(val, str):
        raise ValidationError(f"Field '{field}' must be a string.")
    cleaned = val.strip()
    if not cleaned:
        return None
    if len(cleaned) > max_length:
        raise ValidationError(f"Field '{field}' must be at most {max_length} characters.")
    return cleaned


def _parse_faculty_payload(payload: dict) -> dict:
    source_type = _optional_text(payload, "source_type", max_length=40) or "manual"
    allowed_sources = {
        "manual",
        "resume_extracted",
        "linkedin_pdf_extracted",
        "linkedin_url_imported",
        "text_extracted",
        "csv_import",
        "excel_import",
        "synthetic_demo",
    }
    if source_type not in allowed_sources:
        source_type = "manual"
    return {
        "faculty_code": require_non_empty_str(payload, "faculty_code", max_length=50),
        "name": require_non_empty_str(payload, "name", max_length=120),
        "email": optional_email(payload, "email"),
        "department": require_non_empty_str(payload, "department", max_length=80),
        "designation": require_non_empty_str(payload, "designation", max_length=80),
        "linkedin_url": optional_linkedin_url(payload, "linkedin_url"),
        "qualifications": _optional_text(payload, "qualifications", max_length=1000),
        "skills_summary": _optional_text(payload, "skills_summary", max_length=1500),
        "experience_summary": _optional_text(payload, "experience_summary", max_length=2500),
        "publications_summary": _optional_text(payload, "publications_summary", max_length=2500),
        "source_type": source_type,
        "source_filename": _optional_text(payload, "source_filename", max_length=255),
        "subjects": validate_string_list(payload, "subjects"),
        "research_interests": validate_string_list(payload, "research_interests"),
        "is_synthetic": bool(payload.get("is_synthetic", False)),
    }


@router.get("")
def get_all_faculty(
    search: str | None = None,
    department: str | None = None,
    user: dict = Depends(get_current_user),
):
    if user.get("role") != "admin":
        linked_id = user.get("faculty_id")
        if linked_id is None:
            return {"faculty": [], "count": 0}
        item = get_faculty_by_id(linked_id)
        return {"faculty": [item], "count": 1}
    items = list_faculty(search=search, department=department)
    return {"faculty": items, "count": len(items)}


@router.post("", status_code=201)
async def add_faculty(request: Request, user: dict = Depends(get_current_user)):
    payload = await read_json_object(request)
    data = _parse_faculty_payload(payload)
    if user.get("role") != "admin":
        if user.get("faculty_id") is not None:
            raise ForbiddenError(
                "You already have a linked faculty profile. Administrators must create additional faculty records."
            )
        if data.get("email") and data["email"].lower() != user["email"].lower():
            raise ForbiddenError(
                "Faculty self-profile email must match your registered login email."
            )
        data["email"] = user["email"]
    created = create_faculty(data)
    if user.get("role") != "admin":
        reconcile_faculty_link(user)
    return JSONResponse(
        content={"faculty": created, "message": "Faculty profile created."},
        status_code=201,
    )


@router.get("/{faculty_id}")
def get_single_faculty(faculty_id: int, user: dict = Depends(get_current_user)):
    assert_faculty_access(user, faculty_id)
    item = get_faculty_by_id(faculty_id)
    return {"faculty": item}


@router.put("/{faculty_id}")
async def edit_faculty(
    faculty_id: int, request: Request, user: dict = Depends(get_current_user)
):
    assert_faculty_access(user, faculty_id)
    payload = await read_json_object(request)
    data = _parse_faculty_payload(payload)
    updated = update_faculty(faculty_id, data)
    return {"faculty": updated, "message": "Faculty profile updated."}


@router.delete("/{faculty_id}")
def remove_faculty(faculty_id: int, _admin: dict = Depends(require_admin)):
    deleted = delete_faculty(faculty_id)
    return {"deleted": deleted, "message": "Faculty profile deleted."}


@router.post("/{faculty_id}/confirm-merge")
async def confirm_faculty_profile_merge(
    faculty_id: int, request: Request, user: dict = Depends(get_current_user)
):
    assert_faculty_access(user, faculty_id)
    """Apply ONLY user-selected fields from an edited extraction preview after explicit confirmation."""
    payload = await read_json_object(request)
    if payload.get("confirmed") is not True:
        raise ValidationError(
            "Explicit confirmation ('confirmed': true) is required before updating an existing faculty profile."
        )

    selected_raw = payload.get("selected_fields")
    if not isinstance(selected_raw, list) or not selected_raw:
        raise ValidationError("Field 'selected_fields' must be a non-empty list of field names.")
    allowed_merge_fields = MERGEABLE_FACULTY_SCALARS | {"subjects", "research_interests"}
    selected_fields: list[str] = []
    for f in selected_raw:
        if isinstance(f, str) and f.strip() in allowed_merge_fields and f.strip() not in selected_fields:
            selected_fields.append(f.strip())
    if not selected_fields:
        raise ValidationError("No valid merge fields specified in 'selected_fields'.")

    values = payload.get("values")
    if not isinstance(values, dict):
        raise ValidationError("Field 'values' must be an object containing edited field values.")

    sanitized_values: dict = {}
    for field in selected_fields:
        if field == "name":
            sanitized_values["name"] = require_non_empty_str(values, "name", max_length=120)
        elif field == "department":
            sanitized_values["department"] = require_non_empty_str(values, "department", max_length=80)
        elif field == "designation":
            sanitized_values["designation"] = require_non_empty_str(values, "designation", max_length=80)
        elif field == "email":
            sanitized_values["email"] = optional_email(values, "email")
        elif field == "linkedin_url":
            sanitized_values["linkedin_url"] = optional_linkedin_url(values, "linkedin_url")
        elif field in {"qualifications", "skills_summary", "experience_summary", "publications_summary"}:
            sanitized_values[field] = _optional_text(values, field, max_length=2500)
        elif field == "subjects":
            sanitized_values["subjects"] = validate_string_list(values, "subjects")
        elif field == "research_interests":
            sanitized_values["research_interests"] = validate_string_list(values, "research_interests")

    source_type = _optional_text(payload, "source_type", max_length=40) or "linkedin_pdf_extracted"
    source_filename = _optional_text(payload, "source_filename", max_length=255)
    updated, applied_fields = apply_selective_faculty_update(
        faculty_id=faculty_id,
        selected_fields=selected_fields,
        values=sanitized_values,
        source_type=source_type,
        source_filename=source_filename,
    )
    return {
        "faculty": updated,
        "updated_fields": applied_fields,
        "message": f"Updated {len(applied_fields)} confirmed field(s) while preserving existing unselected data.",
    }
