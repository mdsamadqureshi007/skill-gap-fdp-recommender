"""FastAPI REST routes for AI-powered grounded FDP recommendations."""

from fastapi import APIRouter, Depends, Request
from app.ai.recommender import recommend_fdps_for_faculty
from app.fastapi_routes._helpers import read_json_object
from app.fastapi_routes.auth_deps import assert_faculty_access, get_current_user
from app.utils.validators import ValidationError

router = APIRouter(prefix="/api/recommendations", tags=["recommendations"])


@router.get("/{faculty_id}", operation_id="get_recommendations_query")
def get_recommendations_query(
    faculty_id: int, request: Request, user: dict = Depends(get_current_user)
):
    assert_faculty_access(user, faculty_id)
    top_k = 5
    use_llm = True
    include_expired = False

    raw_k = request.query_params.get("top_k")
    if raw_k:
        try:
            top_k = max(1, min(10, int(raw_k)))
        except ValueError as exc:
            raise ValidationError("Query param 'top_k' must be an integer.") from exc
    if request.query_params.get("use_llm") is not None:
        use_llm = request.query_params.get("use_llm", "true").lower() != "false"
    if request.query_params.get("include_expired") is not None:
        include_expired = request.query_params.get("include_expired", "false").lower() == "true"

    return recommend_fdps_for_faculty(
        faculty_id=faculty_id,
        top_k=top_k,
        use_llm=use_llm,
        include_expired=include_expired,
    )


@router.post("/{faculty_id}", operation_id="post_recommendations_query")
async def get_recommendations_post(
    faculty_id: int, request: Request, user: dict = Depends(get_current_user)
):
    assert_faculty_access(user, faculty_id)
    top_k = 5
    use_llm = True
    include_expired = False

    payload = await read_json_object(request, allow_empty=True)
    if "top_k" in payload:
        try:
            top_k = max(1, min(10, int(payload["top_k"])))
        except (TypeError, ValueError) as exc:
            raise ValidationError("Field 'top_k' must be an integer.") from exc
    if "use_llm" in payload:
        use_llm = bool(payload["use_llm"])
    if "include_expired" in payload:
        include_expired = bool(payload["include_expired"])

    return recommend_fdps_for_faculty(
        faculty_id=faculty_id,
        top_k=top_k,
        use_llm=use_llm,
        include_expired=include_expired,
    )
