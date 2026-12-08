"""FastAPI REST routes for skill categories, subjects, and research interests."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import parse_optional_int_param, read_json_object
from app.fastapi_routes.auth_deps import get_current_user, require_admin
from app.models.taxonomy_model import (
    create_research_interest,
    create_subject,
    list_research_interests,
    list_skill_categories,
    list_subjects,
)
from app.utils.validators import require_non_empty_str

router = APIRouter(prefix="/api", tags=["taxonomy"])


@router.get("/categories")
def get_categories(_user: dict = Depends(get_current_user)):
    items = list_skill_categories()
    return {"categories": items, "count": len(items)}


@router.get("/subjects")
def get_subjects(_user: dict = Depends(get_current_user)):
    items = list_subjects()
    return {"subjects": items, "count": len(items)}


@router.post("/subjects", status_code=201)
async def add_subject(request: Request, _admin: dict = Depends(require_admin)):
    payload = await read_json_object(request)
    name = require_non_empty_str(payload, "name", max_length=150)
    code_raw = payload.get("code")
    code = code_raw.strip() if isinstance(code_raw, str) and code_raw.strip() else None
    dept_raw = payload.get("department")
    department = (
        dept_raw.strip() if isinstance(dept_raw, str) and dept_raw.strip() else "General"
    )
    cat_raw = payload.get("category_id")
    category_id = parse_optional_int_param(
        str(cat_raw) if cat_raw not in (None, "") else None,
        "category_id",
        source="Field",
    )

    created = create_subject(
        name=name, code=code, department=department, category_id=category_id
    )
    return JSONResponse(
        content={"subject": created, "message": "Subject created."},
        status_code=201,
    )


@router.get("/research-interests")
def get_research_interests(_user: dict = Depends(get_current_user)):
    items = list_research_interests()
    return {"research_interests": items, "count": len(items)}


@router.post("/research-interests", status_code=201)
async def add_research_interest(
    request: Request, _admin: dict = Depends(require_admin)
):
    payload = await read_json_object(request)
    name = require_non_empty_str(payload, "name", max_length=150)
    cat_raw = payload.get("category_id")
    category_id = parse_optional_int_param(
        str(cat_raw) if cat_raw not in (None, "") else None,
        "category_id",
        source="Field",
    )

    created = create_research_interest(name=name, category_id=category_id)
    return JSONResponse(
        content={
            "research_interest": created,
            "message": "Research interest created.",
        },
        status_code=201,
    )
