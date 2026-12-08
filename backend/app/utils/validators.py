"""Domain exceptions and request payload validation helpers."""

from datetime import date
import re
from typing import Any


class ApiError(Exception):
    """Base API error mapped cleanly to JSON responses."""

    status_code = 400
    error_label = "Bad Request"

    def __init__(self, message: str, details: dict[str, Any] | None = None):
        super().__init__(message)
        self.message = message
        self.details = details


class ValidationError(ApiError):
    status_code = 400
    error_label = "Validation Error"


class NotFoundError(ApiError):
    status_code = 404
    error_label = "Not Found"


class ConflictError(ApiError):
    status_code = 409
    error_label = "Conflict"


class UnauthorizedError(ApiError):
    status_code = 401
    error_label = "Unauthorized"


class ForbiddenError(ApiError):
    status_code = 403
    error_label = "Forbidden"


_EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
_LINKEDIN_PROFILE_URL_RE = re.compile(
    r"^(?:https?://)?(?:[a-z0-9-]+\.)?linkedin\.com/in/([A-Za-z0-9][A-Za-z0-9._%-]{1,98})/?(?:\?.*)?$",
    re.IGNORECASE,
)


def require_non_empty_str(
    payload: dict[str, Any], field: str, max_length: int = 250
) -> str:
    """Validate that a required string field is present and non-empty."""
    value = payload.get(field)
    if not isinstance(value, str) or not value.strip():
        raise ValidationError(f"Field '{field}' is required and must be a non-empty string.")
    cleaned = value.strip()
    if len(cleaned) > max_length:
        raise ValidationError(
            f"Field '{field}' must be at most {max_length} characters."
        )
    return cleaned


def optional_email(payload: dict[str, Any], field: str = "email") -> str | None:
    """Validate an optional email address."""
    value = payload.get(field)
    if value is None or (isinstance(value, str) and not value.strip()):
        return None
    if not isinstance(value, str) or not _EMAIL_RE.match(value.strip()):
        raise ValidationError(f"Field '{field}' must be a valid email address.")
    return value.strip().lower()


def normalize_and_validate_linkedin_url(
    raw_url: str | None, field: str = "linkedin_url"
) -> str | None:
    """Validate and normalize an optional LinkedIn profile URL (https://www.linkedin.com/in/<slug>)."""
    if raw_url is None:
        return None
    if not isinstance(raw_url, str):
        raise ValidationError(f"Field '{field}' must be a valid LinkedIn profile URL string.")
    cleaned = raw_url.strip()
    if not cleaned:
        return None
    match = _LINKEDIN_PROFILE_URL_RE.match(cleaned)
    if not match:
        raise ValidationError(
            f"Field '{field}' must be a valid LinkedIn profile URL (e.g. https://www.linkedin.com/in/username)."
        )
    slug = match.group(1).strip("/")
    return f"https://www.linkedin.com/in/{slug}"


def optional_linkedin_url(
    payload: dict[str, Any], field: str = "linkedin_url"
) -> str | None:
    return normalize_and_validate_linkedin_url(payload.get(field), field=field)


def require_iso_date(payload: dict[str, Any], field: str) -> str:
    """Validate an ISO YYYY-MM-DD date string."""
    raw = require_non_empty_str(payload, field, max_length=20)
    try:
        date.fromisoformat(raw)
    except ValueError as exc:
        raise ValidationError(
            f"Field '{field}' must be a valid date in YYYY-MM-DD format."
        ) from exc
    return raw


def require_positive_int(payload: dict[str, Any], field: str) -> int:
    """Validate a positive integer field."""
    value = payload.get(field)
    if isinstance(value, bool) or value is None:
        raise ValidationError(f"Field '{field}' must be a positive integer.")
    try:
        parsed = int(value)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Field '{field}' must be a positive integer.") from exc
    if parsed <= 0:
        raise ValidationError(f"Field '{field}' must be greater than zero.")
    return parsed


def validate_choice(
    value: Any, allowed: set[str], field: str, default: str | None = None
) -> str:
    """Validate that a value belongs to an allowed set of strings."""
    if value is None and default is not None:
        return default
    if not isinstance(value, str) or value.strip() not in allowed:
        options = ", ".join(sorted(allowed))
        raise ValidationError(f"Field '{field}' must be one of: {options}.")
    return value.strip()


def validate_string_list(payload: dict[str, Any], field: str) -> list[str]:
    """Validate an optional list of non-empty unique strings (preserving order)."""
    raw = payload.get(field, [])
    if raw is None:
        return []
    if not isinstance(raw, list):
        raise ValidationError(f"Field '{field}' must be an array of strings.")
    seen: set[str] = set()
    cleaned: list[str] = []
    for item in raw:
        if not isinstance(item, str) or not item.strip():
            continue
        name = item.strip()
        key = name.casefold()
        if key not in seen:
            seen.add(key)
            cleaned.append(name)
    return cleaned
