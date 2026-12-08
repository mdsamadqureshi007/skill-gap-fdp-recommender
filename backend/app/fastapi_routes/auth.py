"""FastAPI authentication routes: public faculty registration, login, session inspection, and logout."""

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse

from app.fastapi_routes._helpers import read_json_object
from app.fastapi_routes.auth_deps import get_current_user, get_current_user_and_claims
from app.services.auth_service import (
    authenticate_user,
    get_cookie_settings,
    logout_token,
    register_faculty_user,
)

router = APIRouter(prefix="/api/auth", tags=["authentication"])


def _attach_auth_cookies(response: JSONResponse, token: str, csrf_token: str) -> None:
    cfg = get_cookie_settings()
    response.set_cookie(
        key=cfg["auth_cookie_name"],
        value=token,
        max_age=cfg["max_age_seconds"],
        httponly=True,
        secure=cfg["secure"],
        samesite=cfg["samesite"],
        path="/",
    )
    response.set_cookie(
        key=cfg["csrf_cookie_name"],
        value=csrf_token,
        max_age=cfg["max_age_seconds"],
        httponly=False,
        secure=cfg["secure"],
        samesite=cfg["samesite"],
        path="/",
    )


def _clear_auth_cookies(response: JSONResponse) -> None:
    cfg = get_cookie_settings()
    for name in (cfg["auth_cookie_name"], cfg["csrf_cookie_name"]):
        response.delete_cookie(
            key=name,
            path="/",
            secure=cfg["secure"],
            samesite=cfg["samesite"],
        )


@router.post("/register", status_code=201)
async def register(request: Request):
    """Public registration endpoint: strictly creates 'faculty' accounts (never admin)."""
    payload = await read_json_object(request)
    user, token, csrf_token = register_faculty_user(payload)
    response = JSONResponse(
        content={
            "user": user,
            "csrf_token": csrf_token,
            "message": "Faculty account registered successfully.",
        },
        status_code=201,
    )
    _attach_auth_cookies(response, token, csrf_token)
    return response


@router.post("/login")
async def login(request: Request):
    """Authenticate credentials and issue HttpOnly JWT cookie + CSRF token."""
    payload = await read_json_object(request)
    user, token, csrf_token = authenticate_user(payload)
    response = JSONResponse(
        content={
            "user": user,
            "csrf_token": csrf_token,
            "message": "Login successful.",
        },
        status_code=200,
    )
    _attach_auth_cookies(response, token, csrf_token)
    return response


@router.get("/me")
def current_session(user: dict = Depends(get_current_user), request: Request = None):
    """Return authenticated user metadata cleanly without sensitive credentials."""
    cfg = get_cookie_settings()
    csrf_token = (request.cookies.get(cfg["csrf_cookie_name"]) or "").strip() if request else ""
    return {
        "user": user,
        "csrf_token": csrf_token or None,
    }


@router.post("/logout")
def logout(auth_ctx: tuple[dict, dict] = Depends(get_current_user_and_claims)):
    """Revoke current JWT jti server-side and clear session cookies."""
    user, claims = auth_ctx
    logout_token(claims, user["id"])
    response = JSONResponse(
        content={"message": "Logged out successfully."},
        status_code=200,
    )
    _clear_auth_cookies(response)
    return response
