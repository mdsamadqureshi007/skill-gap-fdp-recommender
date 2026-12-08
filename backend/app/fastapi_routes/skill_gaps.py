"""FastAPI REST routes for rule-based FDP coverage & potential gap analysis."""

from fastapi import APIRouter, Depends

from app.fastapi_routes.auth_deps import assert_faculty_access, get_current_user
from app.services.skill_gap_service import analyze_faculty_skill_gaps

router = APIRouter(prefix="/api/skill-gaps", tags=["skill-gaps"])


@router.get("/{faculty_id}")
def get_faculty_skill_gaps(faculty_id: int, user: dict = Depends(get_current_user)):
    assert_faculty_access(user, faculty_id)
    return analyze_faculty_skill_gaps(faculty_id)
