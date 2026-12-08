"""REST API route for dashboard metrics and charts."""

from flask import Blueprint, jsonify
from app.services.dashboard_service import get_dashboard_summary

dashboard_bp = Blueprint("dashboard", __name__, url_prefix="/api/dashboard")


@dashboard_bp.get("")
def dashboard_summary():
    data = get_dashboard_summary()
    return jsonify(data), 200
