"""Prometheus application metrics for HTTP requests, latency, and error monitoring."""

from fastapi.responses import Response
from prometheus_client import (
    CONTENT_TYPE_LATEST,
    Counter,
    Gauge,
    Histogram,
    REGISTRY,
    generate_latest,
)

HTTP_REQUESTS_TOTAL = Counter(
    "http_requests_total",
    "Total HTTP requests handled by the Skill Gap and FDP Recommender API",
    ["method", "endpoint", "status_code"],
)

HTTP_REQUEST_DURATION_SECONDS = Histogram(
    "http_request_duration_seconds",
    "HTTP request latency in seconds",
    ["method", "endpoint"],
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0),
)

HTTP_ERRORS_TOTAL = Counter(
    "http_errors_total",
    "Total HTTP error responses (4xx and 5xx)",
    ["method", "endpoint", "status_code"],
)

HTTP_REQUESTS_IN_PROGRESS = Gauge(
    "http_requests_in_progress",
    "Number of HTTP requests currently in progress",
)

SKILLGAP_APP_INFO = Gauge(
    "skillgap_app_info",
    "Skill Gap and FDP Recommender runtime metadata",
    ["framework", "version", "environment"],
)


def set_app_info(framework: str, version: str, environment: str) -> None:
    """Record application runtime info gauge cleanly."""
    SKILLGAP_APP_INFO.labels(
        framework=framework, version=version, environment=environment
    ).set(1)


def record_http_observation(
    method: str, endpoint: str, status_code: int, duration_seconds: float
) -> None:
    """Record request count, latency histogram, and error counters."""
    status_str = str(status_code)
    HTTP_REQUESTS_TOTAL.labels(
        method=method, endpoint=endpoint, status_code=status_str
    ).inc()
    HTTP_REQUEST_DURATION_SECONDS.labels(method=method, endpoint=endpoint).observe(
        max(0.0, duration_seconds)
    )
    if status_code >= 400:
        HTTP_ERRORS_TOTAL.labels(
            method=method, endpoint=endpoint, status_code=status_str
        ).inc()


def prometheus_metrics_response() -> Response:
    """Serialize Prometheus metrics in standard OpenMetrics/text exposition format."""
    return Response(content=generate_latest(REGISTRY), media_type=CONTENT_TYPE_LATEST)
