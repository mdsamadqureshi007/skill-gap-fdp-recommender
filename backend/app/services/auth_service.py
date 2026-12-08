"""Core authentication service: bcrypt hashing, JWT lifecycle, CSRF verification, and admin bootstrap."""

from datetime import datetime, timedelta, timezone
import hmac
import logging
import os
import re
import secrets
from typing import Any, Mapping
import uuid

import bcrypt
import jwt

from app.config import Config
from app.database.db import db_session
from app.models.faculty_model import create_faculty
from app.models.user_model import (
    create_user,
    get_user_by_id,
    get_user_with_hash_by_email,
    is_email_claimed_by_other_user,
    is_token_jti_revoked,
    link_user_to_faculty,
    promote_or_create_admin,
    reconcile_faculty_link,
    revoke_token_jti,
    update_user_last_login,
)
from app.runtime_config import get_runtime_config
from app.utils.validators import (
    ConflictError,
    ForbiddenError,
    NotFoundError,
    UnauthorizedError,
    ValidationError,
    optional_email,
    require_non_empty_str,
)

logger = logging.getLogger(__name__)

_EPHEMERAL_DEV_SECRET: str | None = None
_SECRET_WARNED = False

_STATE_CHANGING_METHODS = {"POST", "PUT", "PATCH", "DELETE"}


def _get_setting(key: str, default: Any = None, config_override: Mapping[str, Any] | None = None) -> Any:
    if config_override and key in config_override:
        return config_override[key]
    runtime_cfg = get_runtime_config()
    if key in runtime_cfg:
        return runtime_cfg[key]
    try:
        from flask import current_app, has_app_context

        if has_app_context() and key in current_app.config:
            return current_app.config[key]
    except ImportError:
        pass
    return getattr(Config, key, default)


def resolve_jwt_secret(config_override: Mapping[str, Any] | None = None) -> str:
    """Resolve JWT signing secret from environment/config; never return a hardcoded literal."""
    global _EPHEMERAL_DEV_SECRET, _SECRET_WARNED

    raw = str(
        _get_setting("JWT_SECRET_KEY", os.getenv("JWT_SECRET_KEY", ""), config_override)
        or ""
    ).strip()
    env_name = str(_get_setting("FLASK_ENV", Config.FLASK_ENV, config_override) or "development").lower()
    is_testing = bool(_get_setting("TESTING", False, config_override))

    if raw:
        if env_name == "production" and not is_testing and len(raw) < 32:
            raise RuntimeError(
                "JWT_SECRET_KEY must be at least 32 characters in production."
            )
        return raw

    if env_name == "production" and not is_testing:
        raise RuntimeError(
            "JWT_SECRET_KEY environment variable is required in production."
        )

    if _EPHEMERAL_DEV_SECRET is None:
        _EPHEMERAL_DEV_SECRET = secrets.token_urlsafe(48)
    if not _SECRET_WARNED:
        logger.warning(
            "JWT_SECRET_KEY is not set; using ephemeral per-process secret for non-production runtime."
        )
        _SECRET_WARNED = True
    return _EPHEMERAL_DEV_SECRET


def validate_jwt_configuration(config_override: Mapping[str, Any] | None = None) -> None:
    """Fail fast during production startup if JWT_SECRET_KEY is missing or weak."""
    resolve_jwt_secret(config_override)


def get_cookie_settings(config_override: Mapping[str, Any] | None = None) -> dict[str, Any]:
    """Resolve cookie names and security flags for HttpOnly JWT + CSRF cookies."""
    env_name = str(_get_setting("FLASK_ENV", Config.FLASK_ENV, config_override) or "development").lower()
    samesite = str(_get_setting("AUTH_COOKIE_SAMESITE", Config.AUTH_COOKIE_SAMESITE, config_override) or "lax").lower()
    if samesite not in {"lax", "strict", "none"}:
        samesite = "lax"
    secure = bool(_get_setting("AUTH_COOKIE_SECURE", Config.AUTH_COOKIE_SECURE, config_override))
    if samesite == "none" or env_name == "production":
        secure = True
    ttl_minutes = max(5, int(_get_setting("JWT_EXPIRES_MINUTES", Config.JWT_EXPIRES_MINUTES, config_override) or 60))
    return {
        "auth_cookie_name": str(_get_setting("AUTH_COOKIE_NAME", Config.AUTH_COOKIE_NAME, config_override)),
        "csrf_cookie_name": str(_get_setting("CSRF_COOKIE_NAME", Config.CSRF_COOKIE_NAME, config_override)),
        "samesite": samesite,
        "secure": secure,
        "max_age_seconds": ttl_minutes * 60,
    }


def validate_password_strength(password: Any) -> str:
    """Enforce strong password rules without echoing password characters in errors or logs."""
    if not isinstance(password, str) or len(password) < 8 or len(password) > 128:
        raise ValidationError(
            "Password must be between 8 and 128 characters."
        )
    if (
        not re.search(r"[A-Z]", password)
        or not re.search(r"[a-z]", password)
        or not re.search(r"\d", password)
    ):
        raise ValidationError(
            "Password must include at least one uppercase letter, one lowercase letter, and one digit."
        )
    return password


def hash_password(password: str) -> str:
    """Hash password with per-user bcrypt salt."""
    rounds = int(os.getenv("BCRYPT_ROUNDS", "12"))
    rounds = max(4, min(14, rounds))
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt(rounds=rounds)).decode("utf-8")


def verify_password(plain_password: str, password_hash: str) -> bool:
    """Constant-time bcrypt password verification."""
    if not plain_password or not password_hash:
        return False
    try:
        return bcrypt.checkpw(plain_password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def create_access_token(
    user: dict[str, Any], *, config_override: Mapping[str, Any] | None = None
) -> tuple[str, dict[str, Any]]:
    """Sign a short-lived HS256 JWT with unique jti for revocation support."""
    secret = resolve_jwt_secret(config_override)
    alg = str(_get_setting("JWT_ALGORITHM", Config.JWT_ALGORITHM, config_override) or "HS256")
    ttl_minutes = max(
        5, int(_get_setting("JWT_EXPIRES_MINUTES", Config.JWT_EXPIRES_MINUTES, config_override) or 60)
    )
    now = datetime.now(timezone.utc)
    exp = now + timedelta(minutes=ttl_minutes)
    claims = {
        "sub": str(user["id"]),
        "email": user["email"],
        "role": user["role"],
        "jti": uuid.uuid4().hex,
        "iat": int(now.timestamp()),
        "exp": int(exp.timestamp()),
    }
    token = jwt.encode(claims, secret, algorithm=alg)
    return token, claims


def generate_csrf_token() -> str:
    return secrets.token_urlsafe(32)


def register_faculty_user(
    payload: dict[str, Any], *, db_path: str | None = None
) -> tuple[dict[str, Any], str, str]:
    """Public registration endpoint service: ALWAYS creates a 'faculty' role user."""
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")

    requested_role = payload.get("role")
    if requested_role is not None and str(requested_role).strip().lower() != "faculty":
        raise ForbiddenError(
            "Public registration only permits faculty accounts. Admin accounts must be provisioned by an administrator."
        )

    name = require_non_empty_str(payload, "name", max_length=120)
    email = optional_email(payload, "email")
    if not email:
        raise ValidationError("Field 'email' is required.")
    password = validate_password_strength(payload.get("password"))

    pw_hash = hash_password(password)
    user = create_user(
        name=name,
        email=email,
        password_hash=pw_hash,
        role="faculty",
        db_path=db_path,
    )
    token, _ = create_access_token(user)
    csrf_token = generate_csrf_token()
    logger.info("Registered new faculty user id=%s linked_faculty_id=%s", user["id"], user["faculty_id"])
    return user, token, csrf_token


def authenticate_user(
    payload: dict[str, Any], *, db_path: str | None = None
) -> tuple[dict[str, Any], str, str]:
    """Authenticate email + password and return (safe_user, jwt_token, csrf_token)."""
    if not isinstance(payload, dict):
        raise ValidationError("Request body must be a valid JSON object.")

    email = optional_email(payload, "email")
    password = payload.get("password")
    if not email or not isinstance(password, str) or not password:
        raise ValidationError("Email and password are required.")

    record = get_user_with_hash_by_email(email, db_path=db_path)
    if not record or not verify_password(password, record.get("password_hash", "")):
        logger.warning("Failed login attempt.")
        raise UnauthorizedError("Invalid email or password.")

    if not record.get("is_active"):
        raise ForbiddenError("This user account has been deactivated.")

    update_user_last_login(record["id"], db_path=db_path)
    user = get_user_by_id(record["id"], db_path=db_path)
    user = reconcile_faculty_link(user, db_path=db_path)
    token, _ = create_access_token(user)
    csrf_token = generate_csrf_token()
    logger.info("Authenticated user id=%s role=%s", user["id"], user["role"])
    return user, token, csrf_token


def authenticate_request_credentials(
    *,
    method: str,
    cookies: Mapping[str, str],
    headers: Mapping[str, str],
    db_path: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Verify JWT (from HttpOnly cookie or Bearer header), revocation list, and double-submit CSRF."""
    cookie_cfg = get_cookie_settings()
    auth_cookie_name = cookie_cfg["auth_cookie_name"]
    csrf_cookie_name = cookie_cfg["csrf_cookie_name"]

    cookie_token = (cookies.get(auth_cookie_name) or "").strip()
    auth_header = ""
    for k, v in headers.items():
        if k.lower() == "authorization":
            auth_header = (v or "").strip()
            break

    bearer_token = ""
    if auth_header.lower().startswith("bearer "):
        bearer_token = auth_header[7:].strip()

    auth_via_cookie = bool(cookie_token) and not bool(bearer_token)
    token = bearer_token or cookie_token
    if not token:
        raise UnauthorizedError("Authentication credentials were not provided.")

    if auth_via_cookie and method.upper() in _STATE_CHANGING_METHODS:
        csrf_cookie = (cookies.get(csrf_cookie_name) or "").strip()
        csrf_header = ""
        for k, v in headers.items():
            if k.lower() == "x-csrf-token":
                csrf_header = (v or "").strip()
                break
        if not csrf_cookie or not csrf_header or not hmac.compare_digest(csrf_cookie, csrf_header):
            raise ForbiddenError("Missing or invalid CSRF token.")

    secret = resolve_jwt_secret()
    alg = str(_get_setting("JWT_ALGORITHM", Config.JWT_ALGORITHM) or "HS256")
    try:
        claims = jwt.decode(
            token,
            secret,
            algorithms=[alg],
            options={"require": ["sub", "jti", "exp", "iat"]},
        )
    except jwt.ExpiredSignatureError as exc:
        raise UnauthorizedError("Session token has expired. Please log in again.") from exc
    except jwt.InvalidTokenError as exc:
        raise UnauthorizedError("Invalid authentication token.") from exc

    jti = str(claims.get("jti") or "")
    if is_token_jti_revoked(jti, db_path=db_path):
        raise UnauthorizedError("Session token has been logged out.")

    try:
        user_id = int(claims["sub"])
        user = get_user_by_id(user_id, db_path=db_path)
    except (ValueError, TypeError, NotFoundError) as exc:
        raise UnauthorizedError("Authenticated user account no longer exists.") from exc

    if not user.get("is_active"):
        raise ForbiddenError("User account is deactivated.")

    user = reconcile_faculty_link(user, db_path=db_path)
    return user, claims


def logout_token(claims: dict[str, Any], user_id: int, *, db_path: str | None = None) -> None:
    """Invalidate current JWT jti immediately so it cannot be reused."""
    jti = str(claims.get("jti") or "")
    exp = int(claims.get("exp") or 0)
    if jti:
        revoke_token_jti(jti=jti, user_id=user_id, expires_at=exp, db_path=db_path)


def create_admin_user(
    *,
    name: str,
    email: str,
    password: str,
    db_path: str | None = None,
) -> tuple[dict[str, Any], str]:
    """Provision or promote an admin account after validating email and password strength."""
    clean_name = require_non_empty_str({"name": name}, "name", max_length=120)
    clean_email = optional_email({"email": email}, "email")
    if not clean_email:
        raise ValidationError("A valid admin email is required.")
    clean_password = validate_password_strength(password)
    pw_hash = hash_password(clean_password)
    return promote_or_create_admin(
        name=clean_name, email=clean_email, password_hash=pw_hash, db_path=db_path
    )


def bootstrap_admin_from_env(db_path: str | None = None) -> dict[str, Any] | None:
    """Optionally provision initial admin strictly when ADMIN_BOOTSTRAP_* env vars are supplied."""
    email = os.getenv("ADMIN_BOOTSTRAP_EMAIL", "").strip()
    password = os.getenv("ADMIN_BOOTSTRAP_PASSWORD", "").strip()
    name = os.getenv("ADMIN_BOOTSTRAP_NAME", "System Administrator").strip() or "System Administrator"
    if not email or not password:
        return None
    existing = get_user_with_hash_by_email(email, db_path=db_path)
    if existing and existing.get("role") == "admin":
        return None
    user, action = create_admin_user(name=name, email=email, password=password, db_path=db_path)
    logger.info("Bootstrapped admin account action=%s user_id=%s", action, user["id"])
    return user


def prepare_faculty_self_profile_data(
    user: dict[str, Any],
    data: dict[str, Any],
    *,
    is_create: bool,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Validate self-service faculty profile creation/updates without allowing duplicates or email takeover."""
    if user.get("role") == "admin":
        return data

    if is_create and user.get("faculty_id") is not None:
        raise ForbiddenError(
            "You already have a linked faculty profile. Administrators must create additional faculty records."
        )

    out = dict(data)
    candidate_email = (out.get("email") or "").strip().lower()
    if is_create and not candidate_email:
        candidate_email = str(user.get("email") or "").strip().lower()
        out["email"] = candidate_email or None

    if candidate_email and is_email_claimed_by_other_user(
        candidate_email, int(user["id"]), db_path=db_path
    ):
        raise ConflictError(
            "This email address is already associated with another registered user or faculty profile."
        )
    return out


def create_faculty_for_user(
    user: dict[str, Any],
    data: dict[str, Any],
    *,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Atomically create a faculty profile and bind it to an unlinked faculty user in one transaction."""
    if user.get("role") == "admin":
        return create_faculty(data, db_path=db_path)

    prepared = prepare_faculty_self_profile_data(
        user, data, is_create=True, db_path=db_path
    )
    with db_session(db_path) as conn:
        created = create_faculty(prepared, conn=conn)
        link_user_to_faculty(int(user["id"]), int(created["id"]), conn=conn)
        return created
