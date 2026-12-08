"""REST API routes for rule-based FDP coverage & potential gap analysis."""

from flask import Blueprint, jsonify
from app.services.skill_gap_service import analyze_faculty_skill_gaps

skill_gaps_bp = Blueprint("skill_gaps", __name__, url_prefix="/api/skill-gaps")


@skill_gaps_bp.get("/<int:faculty_id>")
def get_faculty_skill_gaps(faculty_id: int):
    analysis = analyze_faculty_skill_gaps(faculty_id)
    return jsonify(analysis), 200
