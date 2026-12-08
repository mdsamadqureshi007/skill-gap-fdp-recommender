"""FastAPI REST routes for FDP attendance history with user/role authorization."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import parse_optional_int_param, read_json_object
from app.fastapi_routes.auth_deps import (
    assert_faculty_access,
    get_current_user,
    require_admin,
)
from app.models.attendance_model import (
    create_attendance,
    delete_attendance,
    list_attendance,
)
from app.utils.validators import (
    require_iso_date,
    require_positive_int,
    validate_choice,
)

router = APIRouter(prefix="/api/attendance", tags=["attendance"])

ALLOWED_STATUSES = {"Completed", "In Progress", "Certified"}


@router.get("")
def get_all_attendance(
    faculty_id: str | None = None,
    fdp_id: str | None = None,
    user: dict = Depends(get_current_user),
):
    parsed_fac = parse_optional_int_param(faculty_id, "faculty_id")
    parsed_fdp = parse_optional_int_param(fdp_id, "fdp_id")
    if user.get("role") != "admin":
        if parsed_fac is not None:
            assert_faculty_access(user, parsed_fac)
        else:
            parsed_fac = user.get("faculty_id")
            if parsed_fac is None:
                return {"attendance": [], "count": 0}
    items = list_attendance(faculty_id=parsed_fac, fdp_id=parsed_fdp)
    return {"attendance": items, "count": len(items)}


@router.post("", status_code=201)
async def add_attendance(request: Request, user: dict = Depends(get_current_user)):
    payload = await read_json_object(request)
    target_faculty_id = require_positive_int(payload, "faculty_id")
    assert_faculty_access(user, target_faculty_id)
    cert_raw = payload.get("certificate_ref")
    notes_raw = payload.get("notes")

    data = {
        "faculty_id": target_faculty_id,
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
    created = create_attendance(data)
    return JSONResponse(
        content={"attendance": created, "message": "Attendance recorded."},
        status_code=201,
    )


@router.delete("/{attendance_id}")
def remove_attendance(attendance_id: int, _admin: dict = Depends(require_admin)):
    deleted = delete_attendance(attendance_id)
    return {"deleted": deleted, "message": "Attendance record removed."}
