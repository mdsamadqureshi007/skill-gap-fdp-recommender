"""FastAPI REST route for dashboard metrics and charts."""

from fastapi import APIRouter
from app.services.dashboard_service import get_dashboard_summary

router = APIRouter(prefix="/api/dashboard", tags=["dashboard"])


@router.get("")
def dashboard_summary():
    return get_dashboard_summary()
