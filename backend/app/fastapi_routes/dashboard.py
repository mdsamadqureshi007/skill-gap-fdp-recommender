"""FastAPI REST route for dashboard metrics and charts (role-scoped)."""

from fastapi import APIRouter, Depends

from app.fastapi_routes.auth_deps import get_current_user
from app.services.dashboard_service import get_dashboard_summary

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard_summary(user: dict = Depends(get_current_user)):
    if user.get("role") != "admin":
        return get_dashboard_summary(
            restrict_faculty_id=user.get("faculty_id"),
            is_faculty_scoped=True,
        )
    return get_dashboard_summary()
