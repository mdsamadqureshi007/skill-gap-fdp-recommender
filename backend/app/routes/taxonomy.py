"""REST API routes for skill categories, subjects, and research interests."""

from flask import Blueprint, jsonify, request
from app.models.taxonomy_model import (
    create_research_interest,
    create_subject,
    list_research_interests,
    list_skill_categories,
    list_subjects,
)
from app.utils.validators import ValidationError, require_non_empty_str

taxonomy_bp = Blueprint("taxonomy", __name__, url_prefix="/api")


@taxonomy_bp.get("/categories")
def get_categories():
    items = list_skill_categories()
    return jsonify({"categories": items, "count": len(items)}), 200


@taxonomy_bp.get("/subjects")
def get_subjects():
    items = list_subjects()
    return jsonify({"subjects": items, "count": len(items)}), 200


@taxonomy_bp.post("/subjects")
def add_subject():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    name = require_non_empty_str(payload, "name", max_length=150)
    code_raw = payload.get("code")
    code = code_raw.strip() if isinstance(code_raw, str) and code_raw.strip() else None
    dept_raw = payload.get("department")
    department = (
        dept_raw.strip() if isinstance(dept_raw, str) and dept_raw.strip() else "General"
    )
    cat_raw = payload.get("category_id")
    category_id = None
    if cat_raw is not None and cat_raw != "":
        try:
            category_id = int(cat_raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Field 'category_id' must be an integer.") from exc

    created = create_subject(
        name=name, code=code, department=department, category_id=category_id
    )
    return jsonify({"subject": created, "message": "Subject created."}), 201


@taxonomy_bp.get("/research-interests")
def get_research_interests():
    items = list_research_interests()
    return jsonify({"research_interests": items, "count": len(items)}), 200


@taxonomy_bp.post("/research-interests")
def add_research_interest():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    name = require_non_empty_str(payload, "name", max_length=150)
    cat_raw = payload.get("category_id")
    category_id = None
    if cat_raw is not None and cat_raw != "":
        try:
            category_id = int(cat_raw)
        except (TypeError, ValueError) as exc:
            raise ValidationError("Field 'category_id' must be an integer.") from exc

    created = create_research_interest(name=name, category_id=category_id)
    return (
        jsonify(
            {"research_interest": created, "message": "Research interest created."}
        ),
        201,
    )
