"""FastAPI application factory, security/size/metrics ASGI middleware, and test adapter."""

import json
import logging
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.config import Config
from app.database.db import init_db
from app.fastapi_routes import ALL_ROUTERS
from app.metrics import (
    HTTP_REQUESTS_IN_PROGRESS,
    record_http_observation,
    set_app_info,
)
from app.runtime_config import use_runtime_config
from app.services.auth_service import (
    bootstrap_admin_from_env,
    validate_jwt_configuration,
)
from app.utils.validators import ApiError


def _load_default_config(config_override: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg: dict[str, Any] = {
        key: getattr(Config, key)
        for key in dir(Config)
        if key.isupper()
    }
    if config_override:
        cfg.update(config_override)
    return cfg


class _PayloadTooLargeExc(Exception):
    """Internal signal raised when streamed body exceeds MAX_CONTENT_LENGTH."""


class _RequestGuardAndMetricsMiddleware:
    """Pure ASGI middleware enforcing MAX_CONTENT_LENGTH (413), ContextVar config, security headers, and Prometheus metrics."""

    def __init__(self, app, runtime_config: dict[str, Any]):
        self.app = app
        self.runtime_config = runtime_config
        self.max_content_length = int(
            runtime_config.get("MAX_CONTENT_LENGTH") or Config.MAX_CONTENT_LENGTH
        )

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")
        method = scope.get("method", "GET")

        # 1. Fast check on Content-Length header before reading any body
        headers_dict = {
            k.decode("latin-1").lower(): v.decode("latin-1")
            for k, v in scope.get("headers", [])
        }
        raw_cl = headers_dict.get("content-length")
        if raw_cl is not None:
            try:
                if int(raw_cl) > self.max_content_length:
                    await self._send_413(send, method, path)
                    return
            except ValueError:
                pass

        # 2. Lazily enforce byte cap if the route reads body without/with chunked Content-Length
        total_bytes = 0

        async def bounded_receive():
            nonlocal total_bytes
            message = await receive()
            if message.get("type") == "http.request":
                total_bytes += len(message.get("body", b""))
                if total_bytes > self.max_content_length:
                    raise _PayloadTooLargeExc()
            return message

        status_holder = {"status": 500}
        response_started = False

        async def send_with_headers(message):
            nonlocal response_started
            if message["type"] == "http.response.start":
                response_started = True
                status_holder["status"] = int(message.get("status", 200))
                headers = list(message.get("headers", []))
                existing = {k.decode("latin-1").lower() for k, _ in headers}
                defaults = [
                    (b"x-content-type-options", b"nosniff"),
                    (b"x-frame-options", b"DENY"),
                    (b"referrer-policy", b"strict-origin-when-cross-origin"),
                ]
                if path.startswith("/api/"):
                    defaults.append((b"cache-control", b"no-store"))
                for h_name, h_val in defaults:
                    if h_name.decode("latin-1") not in existing:
                        headers.append((h_name, h_val))
                message = {**message, "headers": headers}
            await send(message)

        started = time.perf_counter()
        HTTP_REQUESTS_IN_PROGRESS.inc()
        try:
            with use_runtime_config(self.runtime_config):
                await self.app(scope, bounded_receive, send_with_headers)
        except _PayloadTooLargeExc:
            if not response_started:
                await self._send_413(send, method, path)
                return
            raise
        finally:
            HTTP_REQUESTS_IN_PROGRESS.dec()
            elapsed = time.perf_counter() - started
            route_obj = scope.get("route")
            endpoint_label = getattr(route_obj, "path", None) or path
            record_http_observation(method, endpoint_label, status_holder["status"], elapsed)

    async def _send_413(self, send, method: str, path: str) -> None:
        started = time.perf_counter()
        body = json.dumps(
            {
                "error": "Payload Too Large",
                "message": "Request payload exceeds the maximum allowed upload size limit.",
            }
        ).encode("utf-8")
        headers = [
            (b"content-type", b"application/json"),
            (b"content-length", str(len(body)).encode("ascii")),
            (b"x-content-type-options", b"nosniff"),
            (b"x-frame-options", b"DENY"),
            (b"referrer-policy", b"strict-origin-when-cross-origin"),
        ]
        if path.startswith("/api/"):
            headers.append((b"cache-control", b"no-store"))
        await send({"type": "http.response.start", "status": 413, "headers": headers})
        await send({"type": "http.response.body", "body": body})
        record_http_observation(method, path, 413, time.perf_counter() - started)


class _CompatResponse:
    """Thin wrapper adding Flask-test-style .get_json() / .get_data() onto httpx.Response."""

    def __init__(self, inner):
        self._inner = inner

    @property
    def status_code(self) -> int:
        return self._inner.status_code

    @property
    def headers(self):
        return self._inner.headers

    @property
    def data(self) -> bytes:
        return self._inner.content

    @property
    def text(self) -> str:
        return self._inner.text

    def get_json(self, silent: bool = True):
        try:
            return self._inner.json()
        except Exception:
            if silent:
                return None
            raise

    def get_data(self, as_text: bool = False):
        return self._inner.text if as_text else self._inner.content

    def json(self):
        return self._inner.json()


class _CompatTestClient:
    """Adapter exposing Flask test_client() ergonomics over Starlette/FastAPI TestClient."""

    def __init__(self, app: FastAPI):
        self._client = TestClient(app, raise_server_exceptions=False)

    def _convert_flask_multipart(self, kwargs: dict) -> dict:
        out = dict(kwargs)
        content_type = out.pop("content_type", None)
        data = out.get("data")
        if (
            content_type
            and "multipart/form-data" in str(content_type).lower()
            and isinstance(data, dict)
        ):
            files = {}
            fields = {}
            for k, v in data.items():
                if isinstance(v, tuple) and len(v) >= 2:
                    stream, filename = v[0], v[1]
                    if hasattr(stream, "read"):
                        if hasattr(stream, "seek"):
                            stream.seek(0)
                        raw = stream.read()
                    else:
                        raw = stream
                    mime = v[2] if len(v) > 2 else "application/octet-stream"
                    files[k] = (filename, raw, mime)
                else:
                    fields[k] = str(v) if v is not None else ""
            out.pop("data", None)
            if fields:
                out["data"] = fields
            if files:
                out["files"] = files
        return out

    def request(self, method: str, url: str, **kwargs) -> _CompatResponse:
        adapted = self._convert_flask_multipart(kwargs)
        resp = self._client.request(method, url, **adapted)
        return _CompatResponse(resp)

    def get(self, url: str, **kwargs) -> _CompatResponse:
        return self.request("GET", url, **kwargs)

    def post(self, url: str, **kwargs) -> _CompatResponse:
        return self.request("POST", url, **kwargs)

    def put(self, url: str, **kwargs) -> _CompatResponse:
        return self.request("PUT", url, **kwargs)

    def delete(self, url: str, **kwargs) -> _CompatResponse:
        return self.request("DELETE", url, **kwargs)


def create_fastapi_app(config_override: dict[str, Any] | None = None) -> FastAPI:
    """Create and configure a FastAPI ASGI application with all routes, CORS, security headers, and Prometheus metrics."""
    if not logging.getLogger().handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(asctime)s %(levelname)s [%(name)s] %(message)s",
        )

    runtime_cfg = _load_default_config(config_override)
    validate_jwt_configuration(runtime_cfg)
    init_db(runtime_cfg["DATABASE_PATH"])
    bootstrap_admin_from_env(runtime_cfg["DATABASE_PATH"])

    app = FastAPI(
        title=runtime_cfg.get("APP_NAME", Config.APP_NAME),
        version=runtime_cfg.get("APP_VERSION", Config.APP_VERSION),
        description="AI-powered Skill Gap & FDP Recommender API (FastAPI + ChromaDB + Groq + MLflow + Prometheus)",
    )
    app.state.config = runtime_cfg
    app.config = runtime_cfg

    set_app_info(
        framework="fastapi",
        version=str(runtime_cfg.get("APP_VERSION", Config.APP_VERSION)),
        environment=str(runtime_cfg.get("FLASK_ENV", Config.FLASK_ENV)),
    )

    for router in ALL_ROUTERS:
        app.include_router(router)

    @app.exception_handler(ApiError)
    async def handle_api_error(_request: Request, error: ApiError):
        payload: dict[str, Any] = {"error": error.error_label, "message": error.message}
        if error.details:
            payload["details"] = error.details
        return JSONResponse(content=payload, status_code=error.status_code)

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_request: Request, exc: StarletteHTTPException):
        if exc.status_code == 404:
            return JSONResponse(
                content={"error": "Not Found", "message": "Resource not found."},
                status_code=404,
            )
        if exc.status_code == 405:
            return JSONResponse(
                content={
                    "error": "Method Not Allowed",
                    "message": "HTTP method not allowed for this endpoint.",
                },
                status_code=405,
            )
        return JSONResponse(
            content={"error": "HTTP Error", "message": str(exc.detail)},
            status_code=exc.status_code,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_exception(_request: Request, exc: RequestValidationError):
        return JSONResponse(
            content={
                "error": "Validation Error",
                "message": "Invalid request parameters.",
                "details": {"errors": exc.errors()},
            },
            status_code=400,
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_exception(_request: Request, _exc: Exception):
        return JSONResponse(
            content={
                "error": "Internal Server Error",
                "message": "An unexpected server error occurred.",
            },
            status_code=500,
        )

    # Order matters in Starlette: CORSMiddleware added before RequestGuard wraps inside RequestGuard -> guard runs outermost
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(runtime_cfg.get("CORS_ORIGINS", Config.CORS_ORIGINS)),
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    app.add_middleware(_RequestGuardAndMetricsMiddleware, runtime_config=runtime_cfg)

    # Test & rollback compatibility helpers attached cleanly onto FastAPI instance
    app.test_client = lambda: _CompatTestClient(app)  # type: ignore[attr-defined]
    app.app_context = lambda: use_runtime_config(runtime_cfg)  # type: ignore[attr-defined]

    return app
