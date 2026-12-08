"""FastAPI REST routes for rule-based FDP coverage & potential gap analysis."""

from fastapi import APIRouter
from app.services.skill_gap_service import analyze_faculty_skill_gaps

router = APIRouter(prefix="/api/skill-gaps", tags=["skill-gaps"])


@router.get("/{faculty_id}")
def get_faculty_skill_gaps(faculty_id: int):
    return analyze_faculty_skill_gaps(faculty_id)
