"""REST API routes for AI-powered grounded FDP recommendations."""

from flask import Blueprint, jsonify, request
from app.ai.recommender import recommend_fdps_for_faculty
from app.utils.validators import ValidationError

recommendations_bp = Blueprint(
    "recommendations", __name__, url_prefix="/api/recommendations"
)


@recommendations_bp.route("/<int:faculty_id>", methods=["GET", "POST"])
def get_recommendations(faculty_id: int):
    top_k = 5
    use_llm = True
    include_expired = False

    if request.method == "POST":
        payload = request.get_json(silent=True) or {}
        if not isinstance(payload, dict):
            raise ValidationError("Request body must be a valid JSON object.")
        if "top_k" in payload:
            try:
                top_k = max(1, min(10, int(payload["top_k"])))
            except (TypeError, ValueError) as exc:
                raise ValidationError("Field 'top_k' must be an integer.") from exc
        if "use_llm" in payload:
            use_llm = bool(payload["use_llm"])
        if "include_expired" in payload:
            include_expired = bool(payload["include_expired"])
    else:
        raw_k = request.args.get("top_k")
        if raw_k:
            try:
                top_k = max(1, min(10, int(raw_k)))
            except ValueError as exc:
                raise ValidationError("Query param 'top_k' must be an integer.") from exc
        if request.args.get("use_llm") is not None:
            use_llm = request.args.get("use_llm", "true").lower() != "false"
        if request.args.get("include_expired") is not None:
            include_expired = request.args.get("include_expired", "false").lower() == "true"

    result = recommend_fdps_for_faculty(
        faculty_id=faculty_id,
        top_k=top_k,
        use_llm=use_llm,
        include_expired=include_expired,
    )
    return jsonify(result), 200
