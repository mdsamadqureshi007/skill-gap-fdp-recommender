"""Controlled external FDP collection, SSRF-safe fetching, staging, deduplication, and approval."""

from datetime import datetime, timezone
from html.parser import HTMLParser
import ipaddress
import json
import logging
import re
import socket
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.parse import urljoin, urlparse
from urllib.request import HTTPRedirectHandler, Request, build_opener
from urllib.robotparser import RobotFileParser
import xml.etree.ElementTree as ET

from werkzeug.datastructures import FileStorage

from app.ai.extractor import _match_best_category, extract_fdp_document_preview
from app.database.db import db_session, get_db_connection
from app.models.fdp_model import (
    create_fdp,
    get_fdp_by_id,
    is_fdp_expired,
    update_fdp_vector_sync_state,
)
from app.models.taxonomy_model import list_skill_categories
from app.services.dataset_service import (
    _parse_duration_hours,
    _parse_iso_date_flexible,
    _resolve_category_id,
    parse_tabular_upload,
    suggest_column_mapping,
)
from app.services.document_service import extract_text_from_upload
from app.utils.validators import (
    ApiError,
    NotFoundError,
    ValidationError,
    require_iso_date,
    require_non_empty_str,
    require_positive_int,
    validate_choice,
)

logger = logging.getLogger(__name__)

MAX_EXTERNAL_FETCH_BYTES = 5 * 1024 * 1024  # 5 MB response cap
FETCH_TIMEOUT_SECONDS = 10
MAX_REDIRECTS = 3

ALLOWED_SOURCE_KINDS = {
    "official_api",
    "rss_feed",
    "public_webpage",
    "manual_upload",
    "admin_url",
}
ALLOWED_EXTRACTION_STATUSES = {"pending", "successful", "failed"}
ALLOWED_REVIEW_STATUSES = {"pending_review", "approved", "rejected"}
ALLOWED_MODES = {"Online", "Offline", "Hybrid"}

EXTERNAL_SOURCE_PRESETS = [
    {
        "name": "AICTE ATAL Academy",
        "source_kind": "manual_upload",
        "base_url": "https://atalacademy.aicte-india.org",
        "feed_url": "",
        "auto_extract_permitted": False,
        "permission_note": "AICTE ATAL portal does not provide an open public REST API; upload downloaded ATAL PDF circulars or Excel/CSV schedules directly into staging.",
    },
    {
        "name": "NPTEL",
        "source_kind": "manual_upload",
        "base_url": "https://nptel.ac.in",
        "feed_url": "",
        "auto_extract_permitted": False,
        "permission_note": "Upload official NPTEL Local Chapter FDP Excel/CSV course lists or brochures into staging before approval.",
    },
    {
        "name": "SWAYAM",
        "source_kind": "public_webpage",
        "base_url": "https://swayam.gov.in",
        "feed_url": "",
        "auto_extract_permitted": False,
        "permission_note": "Verify portal terms before enabling URL extraction, or upload downloaded brochures/CSVs.",
    },
    {
        "name": "UGC HRDC / MMTTC",
        "source_kind": "manual_upload",
        "base_url": "https://mmc.ugc.ac.in",
        "feed_url": "",
        "auto_extract_permitted": False,
        "permission_note": "UGC MMTTC portals may require authentication; upload official brochure PDFs or schedule tables directly instead of automated crawling.",
    },
    {
        "name": "University / Institutional FDP Page",
        "source_kind": "public_webpage",
        "base_url": "",
        "feed_url": "",
        "auto_extract_permitted": False,
        "permission_note": "Administrator-curated institutional announcement page. Enable permission flag only for authorized public pages.",
    },
]

_BLOCKED_HOSTNAMES = {
    "localhost",
    "localhost.localdomain",
    "ip6-localhost",
    "ip6-loopback",
    "metadata.google.internal",
    "metadata",
}


class ExternalFetchBlockedError(ApiError):
    status_code = 400
    error_label = "Blocked External Source"


class _NoRedirectHandler(HTTPRedirectHandler):
    """Disable automatic urllib redirects so every redirect hop is validated for SSRF."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class _HTMLContentParser(HTMLParser):
    """Extract clean visible text, meta description, and JSON-LD scripts from public HTML."""

    def __init__(self):
        super().__init__()
        self._skip_depth = 0
        self._in_title = False
        self._in_jsonld = False
        self.page_title: str = ""
        self.meta_description: str = ""
        self.json_ld_blocks: list[str] = []
        self._jsonld_buf: list[str] = []
        self._text_chunks: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]):
        t = tag.lower()
        attr_map = {k.lower(): (v or "") for k, v in attrs}
        if t in {"script", "style", "noscript"}:
            self._skip_depth += 1
            if t == "script" and "ld+json" in attr_map.get("type", "").lower():
                self._in_jsonld = True
                self._jsonld_buf = []
        elif t == "title":
            self._in_title = True
        elif t == "meta" and attr_map.get("name", "").lower() == "description":
            if attr_map.get("content") and not self.meta_description:
                self.meta_description = attr_map["content"].strip()

    def handle_endtag(self, tag: str):
        t = tag.lower()
        if t in {"script", "style", "noscript"}:
            if t == "script" and self._in_jsonld:
                self.json_ld_blocks.append("".join(self._jsonld_buf))
                self._in_jsonld = False
            self._skip_depth = max(0, self._skip_depth - 1)
        elif t == "title":
            self._in_title = False

    def handle_data(self, data: str):
        if self._in_jsonld:
            self._jsonld_buf.append(data)
            return
        if self._skip_depth > 0:
            return
        cleaned = re.sub(r"\s+", " ", data).strip()
        if not cleaned:
            return
        if self._in_title:
            self.page_title = (self.page_title + " " + cleaned).strip()
        else:
            self._text_chunks.append(cleaned)


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def _normalize_url_value(url: str | None) -> str | None:
    if not url or not isinstance(url, str):
        return None
    trimmed = url.strip()
    if not trimmed:
        return None
    parsed = urlparse(trimmed)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        raise ValidationError(
            "URL must use http:// or https:// and include a valid hostname."
        )
    if parsed.username or parsed.password:
        raise ValidationError("Embedded credentials in URLs are not allowed.")
    return trimmed


def _is_forbidden_ip(ip_obj: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        ip_obj.is_private
        or ip_obj.is_loopback
        or ip_obj.is_link_local
        or ip_obj.is_reserved
        or ip_obj.is_multicast
        or ip_obj.is_unspecified
    )


def validate_public_url_ssrf(
    url: str,
    resolver=socket.getaddrinfo,
) -> str:
    """Validate URL scheme, hostname, and resolved IPs immediately before connecting."""
    clean_url = _normalize_url_value(url)
    if not clean_url:
        raise ValidationError("URL cannot be empty.")

    parsed = urlparse(clean_url)
    host = (parsed.hostname or "").strip().lower()
    if (
        not host
        or host in _BLOCKED_HOSTNAMES
        or host.endswith(".local")
        or host.endswith(".internal")
    ):
        raise ExternalFetchBlockedError(
            f"Blocked non-public or internal hostname '{host}'."
        )

    # Reject direct literal IPs in blocked ranges immediately
    try:
        literal_ip = ipaddress.ip_address(host)
        if _is_forbidden_ip(literal_ip):
            raise ExternalFetchBlockedError(
                f"Blocked private, loopback, link-local, metadata, or reserved IP '{host}'."
            )
        return clean_url
    except ValueError:
        pass

    port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
    try:
        addr_infos = resolver(host, port, type=socket.SOCK_STREAM)
    except OSError as exc:
        raise ExternalFetchBlockedError(
            f"DNS resolution failed for external host '{host}' ({type(exc).__name__})."
        ) from exc

    if not addr_infos:
        raise ExternalFetchBlockedError(f"No IP addresses resolved for '{host}'.")

    for info in addr_infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        raw_ip = sockaddr[0].split("%")[0]
        try:
            ip_obj = ipaddress.ip_address(raw_ip)
        except ValueError as exc:
            raise ExternalFetchBlockedError(
                f"Unrecognized resolved address for host '{host}'."
            ) from exc
        if _is_forbidden_ip(ip_obj):
            raise ExternalFetchBlockedError(
                f"Blocked destination IP ({raw_ip}) resolved for '{host}' "
                "(private, loopback, link-local/metadata, or reserved range)."
            )

    return clean_url


def safe_fetch_public_url(
    url: str,
    *,
    require_Robots: bool = True,
    resolver=socket.getaddrinfo,
    opener=None,
) -> dict[str, Any]:
    """Fetch a public HTTP(S) resource with DNS SSRF checks, manual redirect validation, and size cap."""
    active_opener = opener or build_opener(_NoRedirectHandler())
    current_url = validate_public_url_ssrf(url, resolver=resolver)

    def _raw_get(target_url: str) -> tuple[int, dict[str, str], bytes]:
        req = Request(
            target_url,
            headers={"User-Agent": "SkillGapFDPRecommender/1.0 (+academic-curator)"},
        )
        try:
            with active_opener.open(req, timeout=FETCH_TIMEOUT_SECONDS) as resp:
                status_code = getattr(resp, "status", 200)
                headers = {k.lower(): v for k, v in resp.headers.items()}
                body = resp.read(MAX_EXTERNAL_FETCH_BYTES + 1)
                if len(body) > MAX_EXTERNAL_FETCH_BYTES:
                    raise ExternalFetchBlockedError(
                        f"External response exceeds maximum limit of {MAX_EXTERNAL_FETCH_BYTES // (1024 * 1024)} MB."
                    )
                return status_code, headers, body
        except HTTPError as http_err:
            if http_err.code in {301, 302, 303, 307, 308}:
                headers = {k.lower(): v for k, v in (http_err.headers or {}).items()}
                return http_err.code, headers, b""
            if http_err.code in {401, 403}:
                raise ExternalFetchBlockedError(
                    f"Source denied access (HTTP {http_err.code}). Automated extraction is not permitted without authorization."
                ) from http_err
            raise ExternalFetchBlockedError(
                f"External source returned HTTP {http_err.code}."
            ) from http_err
        except URLError as url_err:
            raise ExternalFetchBlockedError(
                f"Unable to reach external source ({type(url_err.reason).__name__})."
            ) from url_err

    # Check robots.txt politely via SSRF-checked helper when enabled
    if require_Robots:
        parsed = urlparse(current_url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        try:
            validate_public_url_ssrf(robots_url, resolver=resolver)
            r_status, _, r_body = _raw_get(robots_url)
            if r_status == 200 and r_body:
                rp = RobotFileParser()
                rp.parse(r_body.decode("utf-8", errors="replace").splitlines())
                if not rp.can_fetch("SkillGapFDPRecommender", current_url):
                    raise ExternalFetchBlockedError(
                        f"Blocked by robots.txt policy on {parsed.netloc}."
                    )
        except ExternalFetchBlockedError as blk:
            if "robots.txt policy" in blk.message:
                raise
        except Exception:
            # Absence or parse error on optional robots.txt does not bypass explicit permission flag
            pass

    visited: set[str] = set()
    for _hop in range(MAX_REDIRECTS + 1):
        if current_url in visited:
            raise ExternalFetchBlockedError("Redirect loop detected.")
        visited.add(current_url)
        validate_public_url_ssrf(current_url, resolver=resolver)
        status, headers, body = _raw_get(current_url)
        if status in {301, 302, 303, 307, 308}:
            location = headers.get("location")
            if not location:
                raise ExternalFetchBlockedError("Redirect response missing Location header.")
            current_url = validate_public_url_ssrf(
                urljoin(current_url, location), resolver=resolver
            )
            continue
        return {
            "final_url": current_url,
            "status_code": status,
            "content_type": headers.get("content-type", ""),
            "body": body,
        }

    raise ExternalFetchBlockedError(f"Exceeded maximum redirect limit ({MAX_REDIRECTS}).")


def _norm_dup_url(url: str | None) -> str:
    if not url:
        return ""
    parsed = urlparse(url.strip().lower())
    return f"{parsed.netloc}{parsed.path.rstrip('/')}?{parsed.query}".rstrip("?")


def _norm_dup_text(val: str | None) -> str:
    return re.sub(r"[^a-z0-9]+", " ", (val or "").lower()).strip()


def detect_staged_duplicates(
    candidate: dict[str, Any],
    exclude_staging_id: int | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Check catalogue FDPs, pending staging items, and rejected staging items for duplicates."""
    ext_id = (candidate.get("external_source_item_id") or "").strip().lower()
    reg_norm = _norm_dup_url(candidate.get("registration_url"))
    src_norm = _norm_dup_url(candidate.get("original_source_url"))
    title_norm = _norm_dup_text(candidate.get("title"))
    org_norm = _norm_dup_text(candidate.get("organizer"))
    start_d = (candidate.get("start_date") or "").strip()

    conn = get_db_connection(db_path)
    try:
        # 1. Check published FDP catalogue
        fdp_rows = conn.execute(
            """
            SELECT id, fdp_code, title, organizer, start_date,
                   registration_url, source_url, external_source_id
            FROM fdps
            """
        ).fetchall()
        for f in fdp_rows:
            if ext_id and (f["external_source_id"] or "").strip().lower() == ext_id:
                return {
                    "duplicate_of_fdp_id": f["id"],
                    "duplicate_staging_id": None,
                    "duplicate_status": "catalogue_duplicate",
                    "duplicate_reason": f"Matches catalogue FDP {f['fdp_code']} on external source ID.",
                }
            f_reg = _norm_dup_url(f["registration_url"])
            f_src = _norm_dup_url(f["source_url"])
            if reg_norm and reg_norm in {f_reg, f_src}:
                return {
                    "duplicate_of_fdp_id": f["id"],
                    "duplicate_staging_id": None,
                    "duplicate_status": "catalogue_duplicate",
                    "duplicate_reason": f"Matches catalogue FDP {f['fdp_code']} on registration/source URL.",
                }
            if src_norm and src_norm in {f_reg, f_src}:
                return {
                    "duplicate_of_fdp_id": f["id"],
                    "duplicate_staging_id": None,
                    "duplicate_status": "catalogue_duplicate",
                    "duplicate_reason": f"Matches catalogue FDP {f['fdp_code']} on source URL.",
                }
            if (
                title_norm
                and _norm_dup_text(f["title"]) == title_norm
                and start_d
                and (f["start_date"] or "") == start_d
                and (not org_norm or _norm_dup_text(f["organizer"]) == org_norm)
            ):
                return {
                    "duplicate_of_fdp_id": f["id"],
                    "duplicate_staging_id": None,
                    "duplicate_status": "catalogue_duplicate",
                    "duplicate_reason": f"Matches catalogue FDP {f['fdp_code']} on title, start date, and organizer.",
                }

        # 2. Check pending & previously rejected staging records
        stg_rows = conn.execute(
            """
            SELECT id, title, organizer, start_date, registration_url,
                   original_source_url, external_source_item_id, review_status
            FROM external_fdp_staging
            WHERE review_status IN ('pending_review', 'rejected')
            ORDER BY id ASC
            """
        ).fetchall()
        for s in stg_rows:
            if exclude_staging_id and s["id"] == exclude_staging_id:
                continue
            status_tag = (
                "staging_pending_duplicate"
                if s["review_status"] == "pending_review"
                else "staging_rejected_duplicate"
            )
            label = "pending staging item" if s["review_status"] == "pending_review" else "previously rejected item"
            if ext_id and (s["external_source_item_id"] or "").strip().lower() == ext_id:
                return {
                    "duplicate_of_fdp_id": None,
                    "duplicate_staging_id": s["id"],
                    "duplicate_status": status_tag,
                    "duplicate_reason": f"Matches {label} #{s['id']} on external source ID.",
                }
            s_reg = _norm_dup_url(s["registration_url"])
            s_src = _norm_dup_url(s["original_source_url"])
            if reg_norm and reg_norm in {s_reg, s_src}:
                return {
                    "duplicate_of_fdp_id": None,
                    "duplicate_staging_id": s["id"],
                    "duplicate_status": status_tag,
                    "duplicate_reason": f"Matches {label} #{s['id']} on registration/source URL.",
                }
            if src_norm and src_norm in {s_reg, s_src}:
                return {
                    "duplicate_of_fdp_id": None,
                    "duplicate_staging_id": s["id"],
                    "duplicate_status": status_tag,
                    "duplicate_reason": f"Matches {label} #{s['id']} on source URL.",
                }
            if (
                title_norm
                and _norm_dup_text(s["title"]) == title_norm
                and start_d
                and (s["start_date"] or "") == start_d
            ):
                return {
                    "duplicate_of_fdp_id": None,
                    "duplicate_staging_id": s["id"],
                    "duplicate_status": status_tag,
                    "duplicate_reason": f"Matches {label} #{s['id']} on title and start date.",
                }
    finally:
        conn.close()

    return {
        "duplicate_of_fdp_id": None,
        "duplicate_staging_id": None,
        "duplicate_status": "none",
        "duplicate_reason": None,
    }


def _hydrate_source(row) -> dict[str, Any]:
    item = dict(row)
    item["is_enabled"] = bool(item["is_enabled"])
    item["auto_extract_permitted"] = bool(item["auto_extract_permitted"])
    return item


def _hydrate_staging(row, cat_name_by_id: dict[int, str] | None = None) -> dict[str, Any]:
    item = dict(row)
    item["suggested_categories"] = json.loads(
        item.pop("suggested_categories_json", "[]") or "[]"
    )
    item["raw_payload"] = json.loads(item.pop("raw_payload_json", "{}") or "{}")
    item["is_expired"] = is_fdp_expired(item.get("end_date"))
    if cat_name_by_id and item.get("primary_category_id"):
        item["primary_category_name"] = cat_name_by_id.get(item["primary_category_id"])
    else:
        item["primary_category_name"] = None
    missing = [
        k
        for k in ["title", "organizer", "description", "topics", "start_date", "end_date", "duration_hours"]
        if not item.get(k)
    ]
    if not item.get("primary_category_id"):
        missing.append("primary_category_id")
    item["missing_required_fields"] = missing
    return item


# --- External Source Management ---

def list_external_sources(db_path: str | None = None) -> list[dict[str, Any]]:
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            "SELECT * FROM external_fdp_sources ORDER BY id DESC"
        ).fetchall()
        return [_hydrate_source(r) for r in rows]
    finally:
        conn.close()


def create_external_source(
    payload: dict[str, Any], db_path: str | None = None
) -> dict[str, Any]:
    name = require_non_empty_str(payload, "name", max_length=120)
    kind = validate_choice(
        payload.get("source_kind"), ALLOWED_SOURCE_KINDS, "source_kind"
    )
    base_url = _normalize_url_value(payload.get("base_url"))
    feed_url = _normalize_url_value(payload.get("feed_url"))
    is_enabled = 1 if payload.get("is_enabled", True) else 0
    auto_extract_permitted = 1 if payload.get("auto_extract_permitted", False) else 0
    permission_note = (str(payload.get("permission_note") or "").strip()[:500]) or None

    with db_session(db_path) as conn:
        try:
            cursor = conn.execute(
                """
                INSERT INTO external_fdp_sources (
                    name, source_kind, base_url, feed_url, is_enabled,
                    auto_extract_permitted, permission_note
                )
                VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    name,
                    kind,
                    base_url,
                    feed_url,
                    is_enabled,
                    auto_extract_permitted,
                    permission_note,
                ),
            )
        except Exception as exc:
            if "UNIQUE" in str(exc):
                raise ValidationError(
                    f"An external source named '{name}' already exists."
                ) from exc
            raise
        row = conn.execute(
            "SELECT * FROM external_fdp_sources WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _hydrate_source(row)


def update_external_source(
    source_id: int, payload: dict[str, Any], db_path: str | None = None
) -> dict[str, Any]:
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM external_fdp_sources WHERE id = ?", (source_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"External source {source_id} was not found.")

        name = (
            require_non_empty_str(payload, "name", max_length=120)
            if "name" in payload
            else existing["name"]
        )
        kind = (
            validate_choice(
                payload.get("source_kind"), ALLOWED_SOURCE_KINDS, "source_kind"
            )
            if "source_kind" in payload
            else existing["source_kind"]
        )
        base_url = (
            _normalize_url_value(payload.get("base_url"))
            if "base_url" in payload
            else existing["base_url"]
        )
        feed_url = (
            _normalize_url_value(payload.get("feed_url"))
            if "feed_url" in payload
            else existing["feed_url"]
        )
        is_enabled = (
            1
            if payload.get("is_enabled", bool(existing["is_enabled"]))
            else 0
        )
        auto_permitted = (
            1
            if payload.get(
                "auto_extract_permitted", bool(existing["auto_extract_permitted"])
            )
            else 0
        )
        permission_note = (
            (str(payload.get("permission_note") or "").strip()[:500]) or None
            if "permission_note" in payload
            else existing["permission_note"]
        )

        conn.execute(
            """
            UPDATE external_fdp_sources
            SET name = ?, source_kind = ?, base_url = ?, feed_url = ?,
                is_enabled = ?, auto_extract_permitted = ?, permission_note = ?,
                updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                name,
                kind,
                base_url,
                feed_url,
                is_enabled,
                auto_permitted,
                permission_note,
                source_id,
            ),
        )
        row = conn.execute(
            "SELECT * FROM external_fdp_sources WHERE id = ?", (source_id,)
        ).fetchone()
        return _hydrate_source(row)


# --- Candidate Normalization & Staging Persistence (NEVER writes to fdps directly) ---

def _safe_date_or_none(raw_val: Any) -> str | None:
    if not raw_val:
        return None
    try:
        return _parse_iso_date_flexible(str(raw_val))
    except ValueError:
        return None


def _safe_duration_or_none(raw_val: Any) -> int | None:
    if raw_val is None or raw_val == "":
        return None
    try:
        return _parse_duration_hours(str(raw_val))
    except ValueError:
        return None


def _stage_candidate_record(
    candidate: dict[str, Any],
    *,
    source_id: int | None,
    source_name: str,
    extraction_method: str,
    extraction_status: str = "successful",
    extraction_error: str | None = None,
    raw_payload: dict[str, Any] | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}

    topics_list = candidate.get("topics") or []
    if isinstance(topics_list, list):
        topics_str = ", ".join(str(t).strip() for t in topics_list if str(t).strip()) or None
    else:
        topics_str = str(topics_list).strip() or None

    suggested_cats = candidate.get("skill_categories") or []
    if isinstance(suggested_cats, str):
        suggested_cats = [s.strip() for s in re.split(r"[,;]+", suggested_cats) if s.strip()]

    primary_cat_id = candidate.get("primary_category_id")
    if not primary_cat_id and suggested_cats:
        for sc_name in suggested_cats:
            resolved = _resolve_category_id(sc_name, categories)
            if resolved:
                primary_cat_id = resolved
                break
    if not primary_cat_id and (candidate.get("title") or topics_str or candidate.get("description")):
        matched = _match_best_category(
            candidate.get("title"),
            candidate.get("description"),
            [t.strip() for t in (topics_str or "").split(",") if t.strip()],
            suggested_cats,
            db_path=db_path,
        )
        if matched:
            primary_cat_id = matched["id"]

    mode_val = candidate.get("mode")
    if mode_val not in ALLOWED_MODES:
        mode_val = None

    normalized = {
        "external_source_item_id": (str(candidate.get("external_source_item_id") or "").strip()[:120]) or None,
        "original_source_url": _normalize_url_value(candidate.get("original_source_url")),
        "registration_url": _normalize_url_value(candidate.get("registration_url")),
        "title": (str(candidate.get("title") or "").strip()[:200]) or None,
        "organizer": (str(candidate.get("organizer") or "").strip()[:160]) or None,
        "description": (str(candidate.get("description") or "").strip()[:2000]) or None,
        "topics": topics_str,
        "primary_category_id": primary_cat_id,
        "start_date": _safe_date_or_none(candidate.get("start_date")),
        "end_date": _safe_date_or_none(candidate.get("end_date")),
        "duration_hours": _safe_duration_or_none(candidate.get("duration_hours")),
        "mode": mode_val,
    }
    if normalized["start_date"] and normalized["end_date"] and normalized["end_date"] < normalized["start_date"]:
        # Never invent valid dates silently; drop invalid end_date so admin reviews it
        normalized["end_date"] = None

    dup = detect_staged_duplicates(normalized, db_path=db_path)
    now_ts = _utc_now_iso()

    with db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO external_fdp_staging (
                source_id, external_source_item_id, source_name,
                original_source_url, registration_url,
                title, organizer, description, topics, primary_category_id,
                suggested_categories_json, start_date, end_date, duration_hours, mode,
                extraction_method, extraction_status, review_status,
                vector_sync_status, extraction_error,
                duplicate_of_fdp_id, duplicate_staging_id, duplicate_status, duplicate_reason,
                raw_payload_json, extracted_at, last_verified_at
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending_review', 'not_indexed', ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                source_id,
                normalized["external_source_item_id"],
                source_name,
                normalized["original_source_url"],
                normalized["registration_url"],
                normalized["title"],
                normalized["organizer"],
                normalized["description"],
                normalized["topics"],
                normalized["primary_category_id"],
                json.dumps(suggested_cats),
                normalized["start_date"],
                normalized["end_date"],
                normalized["duration_hours"],
                normalized["mode"],
                extraction_method,
                extraction_status,
                extraction_error,
                dup["duplicate_of_fdp_id"],
                dup["duplicate_staging_id"],
                dup["duplicate_status"],
                dup["duplicate_reason"],
                json.dumps(raw_payload or {}),
                now_ts,
                now_ts,
            ),
        )
        row = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (cursor.lastrowid,)
        ).fetchone()
        return _hydrate_staging(row, cat_map)


def _record_failed_stage_attempt(
    *,
    source_id: int | None,
    source_name: str,
    target_url: str | None,
    extraction_method: str,
    error_message: str,
    db_path: str | None = None,
) -> dict[str, Any]:
    logger.warning(
        "External FDP extraction failed (%s, source=%s): %s",
        extraction_method,
        source_name,
        error_message,
    )
    now_ts = _utc_now_iso()
    if source_id is not None:
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE external_fdp_sources
                SET last_checked_at = ?, last_status = 'failed', last_error = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (now_ts, error_message[:500], source_id),
            )
    return _stage_candidate_record(
        {
            "original_source_url": target_url,
            "title": f"[Extraction Failed] {source_name}",
        },
        source_id=source_id,
        source_name=source_name,
        extraction_method=extraction_method,
        extraction_status="failed",
        extraction_error=error_message[:500],
        raw_payload={"failed_url": target_url},
        db_path=db_path,
    )


def _parse_api_or_feed_or_html(
    *,
    fetched: dict[str, Any],
    source_kind: str,
    db_path: str | None = None,
) -> tuple[list[dict[str, Any]], str]:
    body_text = fetched["body"].decode("utf-8", errors="replace")
    ctype = fetched.get("content_type", "").lower()
    final_url = fetched["final_url"]

    # 1. Official JSON API
    if source_kind == "official_api" or "json" in ctype:
        data = json.loads(body_text)
        raw_items = (
            data
            if isinstance(data, list)
            else data.get("fdps") or data.get("items") or data.get("courses") or [data]
        )
        candidates = []
        for entry in raw_items:
            if not isinstance(entry, dict):
                continue
            candidates.append(
                {
                    "external_source_item_id": entry.get("id") or entry.get("code") or entry.get("fdp_code"),
                    "title": entry.get("title") or entry.get("name"),
                    "organizer": entry.get("organizer") or entry.get("institution"),
                    "description": entry.get("description") or entry.get("summary"),
                    "topics": entry.get("topics") or entry.get("keywords") or [],
                    "skill_categories": entry.get("skill_categories") or entry.get("category") or [],
                    "start_date": entry.get("start_date"),
                    "end_date": entry.get("end_date"),
                    "duration_hours": entry.get("duration_hours") or entry.get("duration"),
                    "mode": entry.get("mode"),
                    "registration_url": entry.get("registration_url"),
                    "original_source_url": entry.get("source_url") or final_url,
                }
            )
        return candidates, "api"

    # 2. RSS / Atom Feed
    if source_kind == "rss_feed" or "xml" in ctype or body_text.lstrip().startswith("<rss") or body_text.lstrip().startswith("<feed"):
        root = ET.fromstring(body_text)
        candidates = []
        # Handle RSS <item> and Atom <entry>
        entries = root.findall(".//item")
        if entries:
            for item in entries:
                title = (item.findtext("title") or "").strip() or None
                link = (item.findtext("link") or "").strip() or None
                desc = (item.findtext("description") or "").strip() or None
                guid = (item.findtext("guid") or "").strip() or None
                cats = [c.text.strip() for c in item.findall("category") if c.text and c.text.strip()]
                candidates.append(
                    {
                        "external_source_item_id": guid or link,
                        "title": title,
                        "description": desc,
                        "topics": cats,
                        "skill_categories": cats,
                        "registration_url": link,
                        "original_source_url": final_url,
                    }
                )
        else:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns) or root.findall(".//entry"):
                title = (entry.findtext("atom:title", namespaces=ns) or entry.findtext("title") or "").strip() or None
                desc = (entry.findtext("atom:summary", namespaces=ns) or entry.findtext("summary") or "").strip() or None
                eid = (entry.findtext("atom:id", namespaces=ns) or entry.findtext("id") or "").strip() or None
                link_el = entry.find("atom:link", ns)
                if link_el is None:
                    link_el = entry.find("link")
                link = link_el.attrib.get("href") if link_el is not None else None
                candidates.append(
                    {
                        "external_source_item_id": eid or link,
                        "title": title,
                        "description": desc,
                        "registration_url": link,
                        "original_source_url": final_url,
                    }
                )
        return candidates, "feed"

    # 3. Permitted Public Webpage HTML
    parser = _HTMLContentParser()
    parser.feed(body_text)
    candidates = []
    for ld_raw in parser.json_ld_blocks:
        try:
            ld_data = json.loads(ld_raw)
        except json.JSONDecodeError:
            continue
        ld_items = ld_data if isinstance(ld_data, list) else [ld_data]
        for obj in ld_items:
            if not isinstance(obj, dict):
                continue
            otype = str(obj.get("@type") or "").lower()
            if otype in {"course", "event", "educationevent"}:
                org_val = obj.get("organizer") or obj.get("provider")
                if isinstance(org_val, dict):
                    org_val = org_val.get("name")
                candidates.append(
                    {
                        "external_source_item_id": obj.get("@id") or obj.get("courseCode"),
                        "title": obj.get("name"),
                        "organizer": org_val,
                        "description": obj.get("description"),
                        "start_date": obj.get("startDate"),
                        "end_date": obj.get("endDate"),
                        "registration_url": obj.get("url"),
                        "original_source_url": final_url,
                    }
                )

    if not candidates:
        visible_text = "\n".join(
            [p for p in [parser.page_title, parser.meta_description] if p]
            + parser._text_chunks[:120]
        )
        preview = extract_fdp_document_preview(text=visible_text, db_path=db_path)["extracted"]
        candidates.append(
            {
                "title": preview.get("title") or parser.page_title or None,
                "organizer": preview.get("organizer"),
                "description": preview.get("description") or parser.meta_description or None,
                "topics": preview.get("topics") or [],
                "skill_categories": preview.get("skill_categories") or [],
                "start_date": preview.get("start_date"),
                "end_date": preview.get("end_date"),
                "duration_hours": preview.get("duration_hours"),
                "mode": preview.get("mode"),
                "original_source_url": final_url,
            }
        )
    return candidates, "webpage"


def collect_from_external_source(
    source_id: int,
    *,
    override_url: str | None = None,
    resolver=socket.getaddrinfo,
    opener=None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Fetch & stage candidates from a configured external source (API, RSS, or permitted webpage)."""
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM external_fdp_sources WHERE id = ?", (source_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise NotFoundError(f"External source {source_id} was not found.")
    src = _hydrate_source(row)
    if not src["is_enabled"]:
        raise ValidationError(
            f"External source '{src['name']}' is currently disabled. Enable it before extracting."
        )

    target_url = override_url or src.get("feed_url") or src.get("base_url")
    if not target_url:
        raise ValidationError(
            f"Source '{src['name']}' has no configured URL. Upload a brochure/CSV or specify a public URL."
        )

    method = (
        "api"
        if src["source_kind"] == "official_api"
        else ("feed" if src["source_kind"] == "rss_feed" else "webpage")
    )

    if src["source_kind"] in {"public_webpage", "admin_url", "manual_upload"} and not src["auto_extract_permitted"]:
        err = (
            f"Automated extraction is not enabled for '{src['name']}'. "
            "Respect website terms and explicitly confirm extraction permission or upload a brochure/CSV instead."
        )
        failed_item = _record_failed_stage_attempt(
            source_id=source_id,
            source_name=src["name"],
            target_url=target_url,
            extraction_method=method,
            error_message=err,
            db_path=db_path,
        )
        return {"staged": [failed_item], "failed": True, "error": err}

    try:
        fetched = safe_fetch_public_url(
            target_url,
            require_Robots=src["source_kind"] in {"public_webpage", "admin_url"},
            resolver=resolver,
            opener=opener,
        )
        candidates, detected_method = _parse_api_or_feed_or_html(
            fetched=fetched, source_kind=src["source_kind"], db_path=db_path
        )
        staged_items = [
            _stage_candidate_record(
                cand,
                source_id=source_id,
                source_name=src["name"],
                extraction_method=detected_method,
                extraction_status="successful",
                raw_payload=cand,
                db_path=db_path,
            )
            for cand in candidates
        ]
        now_ts = _utc_now_iso()
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE external_fdp_sources
                SET last_checked_at = ?, last_status = 'successful', last_error = NULL, updated_at = datetime('now')
                WHERE id = ?
                """,
                (now_ts, source_id),
            )
        return {"staged": staged_items, "failed": False, "error": None}
    except Exception as exc:
        err = getattr(exc, "message", str(exc)) or type(exc).__name__
        failed_item = _record_failed_stage_attempt(
            source_id=source_id,
            source_name=src["name"],
            target_url=target_url,
            extraction_method=method,
            error_message=err,
            db_path=db_path,
        )
        return {"staged": [failed_item], "failed": True, "error": err}


def stage_from_admin_url(
    *,
    url: str,
    source_name: str = "Administrator Public URL",
    auto_extract_permitted: bool = False,
    resolver=socket.getaddrinfo,
    opener=None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Collect directly from an admin-submitted public URL into external_fdp_staging."""
    clean_url = _normalize_url_value(url)
    if not clean_url:
        raise ValidationError("A valid HTTP/HTTPS URL is required.")
    if not auto_extract_permitted:
        err = (
            "Permission confirmation required before automated webpage extraction. "
            "robots.txt compliance alone is not proof of permission."
        )
        failed = _record_failed_stage_attempt(
            source_id=None,
            source_name=source_name,
            target_url=clean_url,
            extraction_method="webpage",
            error_message=err,
            db_path=db_path,
        )
        return {"staged": [failed], "failed": True, "error": err}

    try:
        fetched = safe_fetch_public_url(
            clean_url, require_Robots=True, resolver=resolver, opener=opener
        )
        candidates, detected_method = _parse_api_or_feed_or_html(
            fetched=fetched, source_kind="public_webpage", db_path=db_path
        )
        staged = [
            _stage_candidate_record(
                c,
                source_id=None,
                source_name=source_name,
                extraction_method=detected_method,
                extraction_status="successful",
                raw_payload=c,
                db_path=db_path,
            )
            for c in candidates
        ]
        return {"staged": staged, "failed": False, "error": None}
    except Exception as exc:
        err = getattr(exc, "message", str(exc)) or type(exc).__name__
        failed = _record_failed_stage_attempt(
            source_id=None,
            source_name=source_name,
            target_url=clean_url,
            extraction_method="webpage",
            error_message=err,
            db_path=db_path,
        )
        return {"staged": [failed], "failed": True, "error": err}


def stage_from_uploaded_file(
    file_storage: FileStorage,
    *,
    source_id: int | None = None,
    source_name: str = "Uploaded Brochure / Schedule",
    registration_url: str | None = None,
    original_source_url: str | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Extract FDP candidates from an admin-uploaded brochure (PDF/DOCX/TXT) or CSV/XLSX into staging."""
    if not file_storage or not file_storage.filename:
        raise ValidationError("Please upload a PDF, DOCX, TXT, CSV, or XLSX file.")

    ext = "." + file_storage.filename.rsplit(".", 1)[-1].lower() if "." in file_storage.filename else ""
    reg_clean = _normalize_url_value(registration_url)
    src_clean = _normalize_url_value(original_source_url)

    if ext in {".csv", ".xlsx"}:
        parsed = parse_tabular_upload(file_storage)
        rows = parsed["rows"]
        mapping = suggest_column_mapping("fdps", parsed["columns"])
        staged_list: list[dict[str, Any]] = []
        for r in rows:
            def _val(key: str, fallback: str | None = None) -> Any:
                col = mapping.get(key)
                if col and col in r and r[col]:
                    return r[col]
                if key in r and r[key]:
                    return r[key]
                return fallback

            cand = {
                "external_source_item_id": _val("fdp_code"),
                "title": _val("title"),
                "organizer": _val("organizer"),
                "description": _val("description"),
                "topics": _val("topics") or "",
                "skill_categories": _val("primary_category") or "",
                "start_date": _val("start_date"),
                "end_date": _val("end_date"),
                "duration_hours": _val("duration_hours"),
                "mode": _val("mode"),
                "registration_url": r.get("registration_url") or reg_clean,
                "original_source_url": r.get("source_url") or src_clean,
            }
            staged_list.append(
                _stage_candidate_record(
                    cand,
                    source_id=source_id,
                    source_name=source_name,
                    extraction_method="csv_upload",
                    extraction_status="successful",
                    raw_payload=r,
                    db_path=db_path,
                )
            )
        return {"staged": staged_list, "count": len(staged_list)}

    extracted_doc = extract_text_from_upload(file_storage)
    preview = extract_fdp_document_preview(
        text=extracted_doc["text"],
        source_label="document_extracted",
        filename=extracted_doc.get("filename"),
        db_path=db_path,
    )["extracted"]
    cand = {
        "title": preview.get("title"),
        "organizer": preview.get("organizer"),
        "description": preview.get("description"),
        "topics": preview.get("topics") or [],
        "skill_categories": preview.get("skill_categories") or [],
        "primary_category_id": preview.get("primary_category_id"),
        "start_date": preview.get("start_date"),
        "end_date": preview.get("end_date"),
        "duration_hours": preview.get("duration_hours"),
        "mode": preview.get("mode"),
        "registration_url": reg_clean,
        "original_source_url": src_clean,
    }
    staged_item = _stage_candidate_record(
        cand,
        source_id=source_id,
        source_name=source_name,
        extraction_method="brochure_upload",
        extraction_status="successful",
        raw_payload={"filename": extracted_doc.get("filename")},
        db_path=db_path,
    )
    return {"staged": [staged_item], "count": 1}


# --- Staging Queue Listing, Editing, Retry, Reject, and Approval ---

def list_staged_fdps(
    *,
    review_status: str | None = None,
    extraction_status: str | None = None,
    db_path: str | None = None,
) -> list[dict[str, Any]]:
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}
    conn = get_db_connection(db_path)
    try:
        query = "SELECT * FROM external_fdp_staging WHERE 1=1"
        params: list[Any] = []
        if review_status:
            if review_status not in ALLOWED_REVIEW_STATUSES:
                raise ValidationError("Invalid review_status filter.")
            query += " AND review_status = ?"
            params.append(review_status)
        if extraction_status:
            if extraction_status not in ALLOWED_EXTRACTION_STATUSES:
                raise ValidationError("Invalid extraction_status filter.")
            query += " AND extraction_status = ?"
            params.append(extraction_status)
        query += " ORDER BY id DESC"
        rows = conn.execute(query, params).fetchall()
        return [_hydrate_staging(r, cat_map) for r in rows]
    finally:
        conn.close()


def update_staged_fdp(
    staging_id: int, updates: dict[str, Any], db_path: str | None = None
) -> dict[str, Any]:
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}
    with db_session(db_path) as conn:
        existing = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
        if not existing:
            raise NotFoundError(f"Staged FDP {staging_id} was not found.")
        if existing["review_status"] == "approved":
            raise ValidationError("Approved staged records cannot be edited in staging.")

        fields = {
            "title": (updates.get("title", existing["title"]) or "").strip() or None,
            "organizer": (updates.get("organizer", existing["organizer"]) or "").strip() or None,
            "description": (updates.get("description", existing["description"]) or "").strip() or None,
            "topics": (updates.get("topics", existing["topics"]) or "").strip() or None,
            "primary_category_id": updates.get("primary_category_id", existing["primary_category_id"]),
            "start_date": _safe_date_or_none(updates["start_date"])
            if "start_date" in updates
            else existing["start_date"],
            "end_date": _safe_date_or_none(updates["end_date"])
            if "end_date" in updates
            else existing["end_date"],
            "duration_hours": _safe_duration_or_none(updates["duration_hours"])
            if "duration_hours" in updates
            else existing["duration_hours"],
            "mode": updates.get("mode", existing["mode"]),
            "registration_url": _normalize_url_value(updates.get("registration_url"))
            if "registration_url" in updates
            else existing["registration_url"],
            "original_source_url": _normalize_url_value(updates.get("original_source_url"))
            if "original_source_url" in updates
            else existing["original_source_url"],
            "external_source_item_id": existing["external_source_item_id"],
        }
        if fields["mode"] not in ALLOWED_MODES:
            fields["mode"] = None

        dup = detect_staged_duplicates(
            fields, exclude_staging_id=staging_id, db_path=db_path
        )
        conn.execute(
            """
            UPDATE external_fdp_staging
            SET title = ?, organizer = ?, description = ?, topics = ?,
                primary_category_id = ?, start_date = ?, end_date = ?,
                duration_hours = ?, mode = ?, registration_url = ?,
                original_source_url = ?, duplicate_of_fdp_id = ?,
                duplicate_staging_id = ?, duplicate_status = ?, duplicate_reason = ?,
                last_verified_at = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                fields["title"],
                fields["organizer"],
                fields["description"],
                fields["topics"],
                fields["primary_category_id"],
                fields["start_date"],
                fields["end_date"],
                fields["duration_hours"],
                fields["mode"],
                fields["registration_url"],
                fields["original_source_url"],
                dup["duplicate_of_fdp_id"],
                dup["duplicate_staging_id"],
                dup["duplicate_status"],
                dup["duplicate_reason"],
                _utc_now_iso(),
                staging_id,
            ),
        )
        row = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
        return _hydrate_staging(row, cat_map)


def approve_staged_fdp(
    staging_id: int,
    overrides: dict[str, Any] | None = None,
    *,
    sync_vectors: bool = True,
    db_path: str | None = None,
    persist_dir: str | None = None,
    embedder=None,
) -> dict[str, Any]:
    """Validate staged FDP, insert once into SQLite fdps, and attempt ChromaDB sync safely."""
    overrides = overrides or {}
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}

    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise NotFoundError(f"Staged FDP {staging_id} was not found.")
    staged = _hydrate_staging(row, cat_map)

    # Idempotency: if already approved & linked FDP exists, do NOT duplicate SQLite FDP!
    if staged["review_status"] == "approved" and staged.get("approved_fdp_id"):
        existing_fdp = get_fdp_by_id(staged["approved_fdp_id"], db_path=db_path)
        if existing_fdp.get("vector_sync_status") != "synced" and sync_vectors:
            return retry_staged_vector_sync(
                staging_id, db_path=db_path, persist_dir=persist_dir, embedder=embedder
            )
        return {"staged": staged, "fdp": existing_fdp, "vector_sync": existing_fdp.get("vector_sync_status", "synced")}

    if staged["review_status"] == "rejected":
        raise ValidationError("Rejected staged FDP cannot be approved directly without restoring/re-staging.")

    # Apply final edits if provided before approval
    merged = {
        "title": overrides.get("title") if "title" in overrides else staged.get("title"),
        "description": overrides.get("description") if "description" in overrides else staged.get("description"),
        "organizer": overrides.get("organizer") if "organizer" in overrides else staged.get("organizer"),
        "topics": overrides.get("topics") if "topics" in overrides else staged.get("topics"),
        "primary_category_id": overrides.get("primary_category_id") if "primary_category_id" in overrides else staged.get("primary_category_id"),
        "start_date": overrides.get("start_date") if "start_date" in overrides else staged.get("start_date"),
        "end_date": overrides.get("end_date") if "end_date" in overrides else staged.get("end_date"),
        "duration_hours": overrides.get("duration_hours") if "duration_hours" in overrides else staged.get("duration_hours"),
        "mode": overrides.get("mode") if "mode" in overrides else (staged.get("mode") or "Online"),
        "registration_url": _normalize_url_value(overrides.get("registration_url")) if "registration_url" in overrides else staged.get("registration_url"),
        "original_source_url": _normalize_url_value(overrides.get("original_source_url")) if "original_source_url" in overrides else staged.get("original_source_url"),
    }

    validated_payload = {
        "title": require_non_empty_str(merged, "title", max_length=200),
        "description": require_non_empty_str(merged, "description", max_length=2000),
        "organizer": require_non_empty_str(merged, "organizer", max_length=160),
        "topics": require_non_empty_str(merged, "topics", max_length=600),
        "primary_category_id": require_positive_int(merged, "primary_category_id"),
        "secondary_category_ids": overrides.get("secondary_category_ids") or [],
        "start_date": require_iso_date(merged, "start_date"),
        "end_date": require_iso_date(merged, "end_date"),
        "duration_hours": require_positive_int(merged, "duration_hours"),
        "mode": validate_choice(merged.get("mode"), ALLOWED_MODES, "mode", default="Online"),
        "fdp_code": (str(overrides.get("fdp_code") or "").strip()[:50]) or f"EXT-FDP-{staging_id:04d}",
        "source_type": "external_approved",
        "source_filename": staged.get("source_name"),
        "registration_url": merged["registration_url"],
        "source_name": staged.get("source_name"),
        "source_url": merged["original_source_url"],
        "external_source_id": staged.get("external_source_item_id"),
        "extracted_at": staged.get("extracted_at"),
        "last_verified_at": _utc_now_iso(),
        "vector_sync_status": "pending",
        "vector_sync_error": None,
        "is_synthetic": False,
    }
    if validated_payload["end_date"] < validated_payload["start_date"]:
        raise ValidationError("Field 'end_date' cannot be earlier than 'start_date'.")

    created_fdp = create_fdp(validated_payload, db_path=db_path)
    now_ts = _utc_now_iso()
    with db_session(db_path) as conn:
        conn.execute(
            """
            UPDATE external_fdp_staging
            SET title = ?, organizer = ?, description = ?, topics = ?,
                primary_category_id = ?, start_date = ?, end_date = ?,
                duration_hours = ?, mode = ?, registration_url = ?,
                original_source_url = ?, review_status = 'approved',
                vector_sync_status = 'pending', reviewed_at = ?, last_verified_at = ?,
                approved_fdp_id = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (
                validated_payload["title"],
                validated_payload["organizer"],
                validated_payload["description"],
                validated_payload["topics"],
                validated_payload["primary_category_id"],
                validated_payload["start_date"],
                validated_payload["end_date"],
                validated_payload["duration_hours"],
                validated_payload["mode"],
                validated_payload["registration_url"],
                validated_payload["source_url"],
                now_ts,
                now_ts,
                created_fdp["id"],
                staging_id,
            ),
        )

    sync_outcome = "pending"
    if sync_vectors:
        try:
            from app.ai.vector_store import upsert_fdp_embedding

            upsert_fdp_embedding(
                created_fdp, persist_dir=persist_dir, embedder=embedder
            )
            created_fdp = update_fdp_vector_sync_state(
                created_fdp["id"], "synced", None, db_path=db_path
            )
            sync_outcome = "synced"
        except Exception as exc:
            err_msg = f"ChromaDB vector indexing failed ({type(exc).__name__}); SQLite record preserved."
            logger.warning(
                "Approved external FDP id=%s (staging_id=%s) saved in SQLite but vector indexing failed: %s",
                created_fdp["id"],
                staging_id,
                type(exc).__name__,
            )
            created_fdp = update_fdp_vector_sync_state(
                created_fdp["id"], "failed", err_msg, db_path=db_path
            )
            sync_outcome = "failed"

    conn = get_db_connection(db_path)
    try:
        refreshed = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
    finally:
        conn.close()

    return {
        "staged": _hydrate_staging(refreshed, cat_map),
        "fdp": created_fdp,
        "vector_sync": sync_outcome,
    }


def retry_staged_vector_sync(
    staging_id: int,
    *,
    db_path: str | None = None,
    persist_dir: str | None = None,
    embedder=None,
) -> dict[str, Any]:
    """Retry ChromaDB vector indexing for an approved staged FDP without creating duplicates."""
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise NotFoundError(f"Staged FDP {staging_id} was not found.")
    if row["review_status"] != "approved" or not row["approved_fdp_id"]:
        raise ValidationError(
            "Vector synchronization retry is only valid for already-approved FDPs."
        )

    fdp = get_fdp_by_id(row["approved_fdp_id"], db_path=db_path)
    try:
        from app.ai.vector_store import upsert_fdp_embedding

        upsert_fdp_embedding(fdp, persist_dir=persist_dir, embedder=embedder)
        updated_fdp = update_fdp_vector_sync_state(
            fdp["id"], "synced", None, db_path=db_path
        )
        sync_outcome = "synced"
    except Exception as exc:
        err_msg = f"ChromaDB retry failed ({type(exc).__name__}); SQLite record preserved."
        logger.warning(
            "Vector sync retry failed for approved fdp_id=%s (staging_id=%s): %s",
            fdp["id"],
            staging_id,
            type(exc).__name__,
        )
        updated_fdp = update_fdp_vector_sync_state(
            fdp["id"], "failed", err_msg, db_path=db_path
        )
        sync_outcome = "failed"

    conn = get_db_connection(db_path)
    try:
        refreshed = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
    finally:
        conn.close()
    return {
        "staged": _hydrate_staging(refreshed, cat_map),
        "fdp": updated_fdp,
        "vector_sync": sync_outcome,
    }


def reject_staged_fdp(staging_id: int, db_path: str | None = None) -> dict[str, Any]:
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}
    with db_session(db_path) as conn:
        row = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
        if not row:
            raise NotFoundError(f"Staged FDP {staging_id} was not found.")
        if row["review_status"] == "approved":
            raise ValidationError("Already-approved FDPs cannot be rejected from staging.")
        now_ts = _utc_now_iso()
        conn.execute(
            """
            UPDATE external_fdp_staging
            SET review_status = 'rejected', reviewed_at = ?, updated_at = datetime('now')
            WHERE id = ?
            """,
            (now_ts, staging_id),
        )
        refreshed = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
        return _hydrate_staging(refreshed, cat_map)


def retry_failed_extraction(
    staging_id: int,
    *,
    resolver=socket.getaddrinfo,
    opener=None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Retry extraction on a previously failed staging entry in-place without overwriting review history."""
    categories = list_skill_categories(db_path=db_path)
    cat_map = {c["id"]: c["name"] for c in categories}
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
    finally:
        conn.close()
    if not row:
        raise NotFoundError(f"Staged FDP {staging_id} was not found.")
    if row["review_status"] == "approved":
        raise ValidationError("Approved items do not need re-extraction.")

    target_url = row["original_source_url"] or row["registration_url"]
    if not target_url:
        raise ValidationError("No source URL recorded on this failed staging record to retry.")

    source_kind = (
        "official_api"
        if row["extraction_method"] == "api"
        else ("rss_feed" if row["extraction_method"] == "feed" else "public_webpage")
    )
    if row["source_id"]:
        conn = get_db_connection(db_path)
        try:
            src_row = conn.execute(
                "SELECT * FROM external_fdp_sources WHERE id = ?", (row["source_id"],)
            ).fetchone()
        finally:
            conn.close()
        if src_row:
            if not src_row["is_enabled"]:
                raise ValidationError("Configured source is disabled.")
            if src_row["source_kind"] in {"public_webpage", "admin_url", "manual_upload"} and not src_row["auto_extract_permitted"]:
                raise ExternalFetchBlockedError(
                    f"Automated extraction is not enabled for '{src_row['name']}'."
                )
            source_kind = src_row["source_kind"]

    try:
        fetched = safe_fetch_public_url(
            target_url,
            require_Robots=source_kind in {"public_webpage", "admin_url"},
            resolver=resolver,
            opener=opener,
        )
        candidates, detected_method = _parse_api_or_feed_or_html(
            fetched=fetched, source_kind=source_kind, db_path=db_path
        )
        cand = candidates[0] if candidates else {}
        matched_cat = None
        if cand.get("title") or cand.get("topics"):
            matched_cat = _match_best_category(
                cand.get("title"),
                cand.get("description"),
                cand.get("topics") or [],
                cand.get("skill_categories") or [],
                db_path=db_path,
            )
        topics_str = (
            ", ".join(str(t).strip() for t in cand.get("topics", []) if str(t).strip())
            if isinstance(cand.get("topics"), list)
            else (str(cand.get("topics") or "").strip() or None)
        )
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE external_fdp_staging
                SET title = ?, organizer = ?, description = ?, topics = ?,
                    primary_category_id = ?, start_date = ?, end_date = ?,
                    duration_hours = ?, mode = ?, registration_url = ?,
                    extraction_method = ?, extraction_status = 'successful',
                    extraction_error = NULL, last_verified_at = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (
                    cand.get("title") or row["title"],
                    cand.get("organizer"),
                    cand.get("description"),
                    topics_str,
                    matched_cat["id"] if matched_cat else None,
                    _safe_date_or_none(cand.get("start_date")),
                    _safe_date_or_none(cand.get("end_date")),
                    _safe_duration_or_none(cand.get("duration_hours")),
                    cand.get("mode") if cand.get("mode") in ALLOWED_MODES else None,
                    _normalize_url_value(cand.get("registration_url")),
                    detected_method,
                    _utc_now_iso(),
                    staging_id,
                ),
            )
    except Exception as exc:
        err = getattr(exc, "message", str(exc)) or type(exc).__name__
        logger.warning(
            "Retry extraction failed for staging_id=%s: %s", staging_id, err
        )
        with db_session(db_path) as conn:
            conn.execute(
                """
                UPDATE external_fdp_staging
                SET extraction_status = 'failed', extraction_error = ?, updated_at = datetime('now')
                WHERE id = ?
                """,
                (err[:500], staging_id),
            )

    conn = get_db_connection(db_path)
    try:
        refreshed = conn.execute(
            "SELECT * FROM external_fdp_staging WHERE id = ?", (staging_id,)
        ).fetchone()
        return _hydrate_staging(refreshed, cat_map)
    finally:
        conn.close()
