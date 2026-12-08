"""REST API route for dashboard metrics and charts."""

from flask import Blueprint, g, jsonify
from app.services.dashboard_service import get_dashboard_summary

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@dashboard_bp.get("")
def dashboard_summary():
    user = getattr(g, "current_user", None)
    if isinstance(user, dict) and user.get("role") != "admin":
        data = get_dashboard_summary(
            restrict_faculty_id=user.get("faculty_id"),
            is_faculty_scoped=True,
        )
    else:
        data = get_dashboard_summary()
    return jsonify(data), 200
