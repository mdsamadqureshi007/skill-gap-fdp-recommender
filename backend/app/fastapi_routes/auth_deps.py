"""FastAPI authentication and role/ownership authorization dependencies."""

from typing import Any
from fastapi import Depends, Request

from app.services.auth_service import authenticate_request_credentials
from app.utils.validators import ForbiddenError


def get_current_user_and_claims(request: Request) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify JWT + CSRF (when cookie-authenticated) and attach user to request.state."""
    user, claims = authenticate_request_credentials(
        method=request.method,
        cookies=request.cookies,
        headers=request.headers,
    )
    request.state.current_user = user
    request.state.auth_claims = claims
    return user, claims


def get_current_user(
    auth_ctx: tuple[dict[str, Any], dict[str, Any]] = Depends(get_current_user_and_claims),
) -> dict[str, Any]:
    """Dependency requiring any authenticated, active user (admin or faculty)."""
    return auth_ctx[0]


def require_admin(user: dict[str, Any] = Depends(get_current_user)) -> dict[str, Any]:
    """Dependency requiring administrator privileges."""
    if user.get("role") != "admin":
        raise ForbiddenError("Administrator access is required for this resource.")
    return user


def assert_faculty_access(user: dict[str, Any], target_faculty_id: int) -> None:
    """Allow admins or the specific faculty member linked to target_faculty_id."""
    if user.get("role") == "admin":
        return
    if user.get("faculty_id") != target_faculty_id:
        raise ForbiddenError(
            "You are not authorized to access another faculty member's profile or recommendations."
        )
