"""Request-scoped runtime configuration bridging FastAPI ASGI and Flask rollback."""

from contextlib import contextmanager
from contextvars import ContextVar
from typing import Any, Iterator

_RUNTIME_CONFIG: ContextVar[dict[str, Any] | None] = ContextVar(
    "skillgap_runtime_config", default=None
)


def get_runtime_config() -> dict[str, Any]:
    """Return active request/app configuration mapping, or empty dict if unset."""
    cfg = _RUNTIME_CONFIG.get()
    return cfg if isinstance(cfg, dict) else {}


def set_runtime_config(config: dict[str, Any] | None):
    """Set active runtime configuration in ContextVar and return reset token."""
    return _RUNTIME_CONFIG.set(dict(config) if isinstance(config, dict) else None)


def reset_runtime_config(token) -> None:
    """Restore previous runtime configuration ContextVar value."""
    _RUNTIME_CONFIG.reset(token)


@contextmanager
def use_runtime_config(config: dict[str, Any] | None) -> Iterator[None]:
    """Temporarily bind app configuration in the current execution context."""
    token = set_runtime_config(config)
    try:
        yield
    finally:
        reset_runtime_config(token)
