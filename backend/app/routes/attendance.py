"""REST API routes for FDP attendance history."""

from flask import Blueprint, g, jsonify, request
from app.models.attendance_model import (
    create_attendance,
    delete_attendance,
    list_attendance,
)
from app.utils.validators import (
    ForbiddenError,
    ValidationError,
    require_iso_date,
    require_positive_int,
    validate_choice,
)

attendance_bp = Blueprint("attendance", __name__, url_prefix="/api/attendance")

ALLOWED_STATUSES = {"Completed", "In Progress", "Certified"}


@attendance_bp.get("")
def get_all_attendance():
    faculty_id = request.args.get("faculty_id")
    fdp_id = request.args.get("fdp_id")

    parsed_fac = None
    parsed_fdp = None
    if faculty_id:
        try:
            parsed_fac = int(faculty_id)
        except ValueError as exc:
            raise ValidationError("Query param 'faculty_id' must be an integer.") from exc
    if fdp_id:
        try:
            parsed_fdp = int(fdp_id)
        except ValueError as exc:
            raise ValidationError("Query param 'fdp_id' must be an integer.") from exc

    user = getattr(g, "current_user", None)
    if isinstance(user, dict) and user.get("role") != "admin":
        own_id = user.get("faculty_id")
        if parsed_fac is not None and parsed_fac != own_id:
            raise ForbiddenError(
                "You are not authorized to view another faculty member's attendance."
            )
        parsed_fac = own_id
        if parsed_fac is None:
            return jsonify({"attendance": [], "count": 0}), 200

    items = list_attendance(faculty_id=parsed_fac, fdp_id=parsed_fdp)
    return jsonify({"attendance": items, "count": len(items)}), 200


@attendance_bp.post("")
def add_attendance():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")

    cert_raw = payload.get("certificate_ref")
    notes_raw = payload.get("notes")

    data = {
        "faculty_id": require_positive_int(payload, "faculty_id"),
        "fdp_id": require_positive_int(payload, "fdp_id"),
        "attended_date": require_iso_date(payload, "attended_date"),
        "completion_status": validate_choice(
            payload.get("completion_status"),
            ALLOWED_STATUSES,
            "completion_status",
            default="Completed",
        ),
        "certificate_ref": cert_raw.strip() if isinstance(cert_raw, str) and cert_raw.strip() else None,
        "notes": notes_raw.strip() if isinstance(notes_raw, str) and notes_raw.strip() else None,
    }
    user = getattr(g, "current_user", None)
    if isinstance(user, dict) and user.get("role") != "admin":
        if data["faculty_id"] != user.get("faculty_id"):
            raise ForbiddenError(
                "You are not authorized to record attendance for another faculty member."
            )
    created = create_attendance(data)
    return (
        jsonify({"attendance": created, "message": "Attendance recorded."}),
        201,
    )


@attendance_bp.delete("/<int:attendance_id>")
def remove_attendance(attendance_id: int):
    deleted = delete_attendance(attendance_id)
    return (
        jsonify({"deleted": deleted, "message": "Attendance record removed."}),
        200,
    )
