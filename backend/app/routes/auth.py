"""Flask rollback blueprint for authentication endpoints."""

from flask import Blueprint, g, jsonify, make_response, request

from app.services.auth_service import (
    authenticate_request_credentials,
    authenticate_user,
    get_cookie_settings,
    logout_token,
    register_faculty_user,
)
from app.utils.validators import ValidationError

auth_bp = Blueprint("auth", __name__, url_prefix="/api/auth")


def _attach_flask_auth_cookies(response, token: str, csrf_token: str) -> None:
    cfg = get_cookie_settings()
    response.set_cookie(
        cfg["auth_cookie_name"],
        value=token,
        max_age=cfg["max_age_seconds"],
        httponly=True,
        secure=cfg["secure"],
        samesite=cfg["samesite"].capitalize() if cfg["samesite"] != "none" else "None",
        path="/",
    )
    response.set_cookie(
        cfg["csrf_cookie_name"],
        value=csrf_token,
        max_age=cfg["max_age_seconds"],
        httponly=False,
        secure=cfg["secure"],
        samesite=cfg["samesite"].capitalize() if cfg["samesite"] != "none" else "None",
        path="/",
    )


def _clear_flask_auth_cookies(response) -> None:
    cfg = get_cookie_settings()
    for name in (cfg["auth_cookie_name"], cfg["csrf_cookie_name"]):
        response.delete_cookie(name, path="/")


@auth_bp.post("/register")
def register():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    user, token, csrf_token = register_faculty_user(payload)
    resp = make_response(
        jsonify(
            {
                "user": user,
                "csrf_token": csrf_token,
                "message": "Faculty account registered successfully.",
            }
        ),
        201,
    )
    _attach_flask_auth_cookies(resp, token, csrf_token)
    return resp


@auth_bp.post("/login")
def login():
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")
    user, token, csrf_token = authenticate_user(payload)
    resp = make_response(
        jsonify(
            {
                "user": user,
                "csrf_token": csrf_token,
                "message": "Login successful.",
            }
        ),
        200,
    )
    _attach_flask_auth_cookies(resp, token, csrf_token)
    return resp


@auth_bp.get("/me")
def current_session():
    user, _claims = authenticate_request_credentials(
        method=request.method,
        cookies=request.cookies,
        headers=request.headers,
    )
    cfg = get_cookie_settings()
    csrf_token = (request.cookies.get(cfg["csrf_cookie_name"]) or "").strip()
    return jsonify({"user": user, "csrf_token": csrf_token or None}), 200


@auth_bp.post("/logout")
def logout():
    user = getattr(g, "current_user", None)
    claims = getattr(g, "auth_claims", None)
    if not user or not claims:
        user, claims = authenticate_request_credentials(
            method=request.method,
            cookies=request.cookies,
            headers=request.headers,
        )
    logout_token(claims, user["id"])
    resp = make_response(jsonify({"message": "Logged out successfully."}), 200)
    _clear_flask_auth_cookies(resp)
    return resp
