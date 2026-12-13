"""CSV/Excel dataset parsing, column mapping, validation, import, export, and demo mode."""

import csv
from datetime import date, datetime
import io
import json
import logging
from pathlib import Path
import re
import tempfile
import threading
from typing import Any

from openpyxl import load_workbook
from werkzeug.datastructures import FileStorage
from werkzeug.utils import secure_filename

from app.database.db import db_session, get_db_connection
from app.database.seed import clear_synthetic_data, seed_database
from app.models.attendance_model import create_attendance, list_attendance
from app.models.faculty_model import (
    create_faculty,
    find_duplicate_faculty,
    list_faculty,
)
from app.models.fdp_model import create_fdp, list_fdps
from app.models.taxonomy_model import list_skill_categories
from app.utils.validators import (
    ConflictError,
    NotFoundError,
    ValidationError,
    normalize_and_validate_linkedin_url,
)

logger = logging.getLogger(__name__)
MAX_DATASET_BYTES = 10 * 1024 * 1024  # 10 MB
ALLOWED_DATASET_EXTENSIONS = {".csv", ".xlsx"}
ALLOWED_EXPORT_MODES = {"spreadsheet_safe", "raw_roundtrip"}
_FORMULA_TRIGGER_PREFIXES = ("=", "+", "-", "@", "\t", "\r")
_PLAIN_NEGATIVE_NUMBER_RE = re.compile(r"^-\d+(?:\.\d+)?$")
_DEMO_OP_LOCK = threading.Lock()


def _sanitize_csv_cell(value: Any, export_mode: str = "spreadsheet_safe") -> Any:
    """Neutralize spreadsheet formula-injection prefixes on exported string cells.

    - In ``raw_roundtrip`` mode, values are returned verbatim for lossless backup/re-import.
    - In ``spreadsheet_safe`` mode, genuine negative integers/decimals (e.g. ``-42``,
      ``-3.14``) are preserved untouched, while formula-trigger prefixes (``=``, ``+``,
      non-numeric ``-``, ``@``, tab, CR) are prefixed with a leading apostrophe.
    """
    if export_mode == "raw_roundtrip" or not isinstance(value, str) or not value:
        return value
    if _PLAIN_NEGATIVE_NUMBER_RE.match(value.strip()):
        return value
    stripped_leading = value.lstrip()
    if value.startswith(_FORMULA_TRIGGER_PREFIXES) or stripped_leading.startswith(
        _FORMULA_TRIGGER_PREFIXES
    ):
        return "'" + value
    return value


def _sanitize_csv_row(row: list[Any], export_mode: str = "spreadsheet_safe") -> list[Any]:
    return [_sanitize_csv_cell(cell, export_mode=export_mode) for cell in row]

DATASET_FIELD_SPECS: dict[str, dict[str, list[str]]] = {
    "faculty": {
        "required": ["faculty_code", "name", "department", "designation"],
        "optional": [
            "email",
            "linkedin_url",
            "subjects",
            "research_interests",
            "qualifications",
            "skills_summary",
            "experience_summary",
            "publications_summary",
        ],
    },
    "fdps": {
        "required": [
            "fdp_code",
            "title",
            "description",
            "primary_category",
            "organizer",
            "start_date",
            "end_date",
            "duration_hours",
            "topics",
        ],
        "optional": ["mode", "secondary_categories"],
    },
    "attendance": {
        "required": ["faculty_code", "fdp_code", "attended_date"],
        "optional": ["completion_status", "certificate_ref", "notes"],
    },
}

_HEADER_ALIASES: dict[str, list[str]] = {
    "faculty_code": [
        "faculty_code",
        "faculty_id",
        "code",
        "emp_id",
        "emp_code",
        "employee_id",
        "staff_id",
        "staff_code",
        "id",
    ],
    "name": ["name", "faculty_name", "full_name"],
    "email": ["email", "email_id", "mail"],
    "linkedin_url": ["linkedin_url", "linkedin", "linkedin_profile", "linkedin_link"],
    "department": ["department", "dept", "department_name"],
    "designation": ["designation", "role", "position", "title"],
    "subjects": ["subjects", "subjects_taught", "courses", "courses_taught"],
    "research_interests": ["research_interests", "research", "research_areas"],
    "qualifications": ["qualifications", "qualification", "education", "degree"],
    "skills_summary": ["skills_summary", "skills", "technical_skills"],
    "experience_summary": ["experience_summary", "experience", "projects"],
    "publications_summary": ["publications_summary", "publications"],
    "fdp_code": [
        "fdp_code",
        "fdp_id",
        "code",
        "program_code",
        "program_id",
        "course_code",
        "course_id",
        "workshop_code",
        "id",
    ],
    "title": ["title", "fdp_title", "program_title", "program_name", "course_title", "name"],
    "description": ["description", "fdp_description", "overview", "summary", "details"],
    "primary_category": [
        "primary_category",
        "skill_categories",
        "skill_category",
        "category",
        "categories",
        "technical_category",
        "domain",
    ],
    "secondary_categories": [
        "secondary_categories",
        "extra_categories",
        "other_categories",
        "additional_categories",
    ],
    "organizer": [
        "organizer",
        "organized_by",
        "organizer_name",
        "conducted_by",
        "host",
        "institution",
    ],
    "start_date": ["start_date", "from_date", "begin_date", "fdp_start_date", "date", "fdp_date"],
    "end_date": ["end_date", "to_date", "finish_date", "fdp_end_date"],
    "duration_hours": [
        "duration_hours",
        "duration_in_hours",
        "duration",
        "hours",
        "total_hours",
        "duration_hrs",
        "hrs",
        "no_of_hours",
        "hours_count",
        "fdp_duration",
        "duration_days",
        "days",
        "no_of_days",
    ],
    "mode": ["mode", "delivery_mode", "format"],
    "topics": ["topics", "topics_covered", "relevant_topics", "keywords", "syllabus"],
    "attended_date": [
        "attended_date",
        "attendance_date",
        "attended_on",
        "completed_date",
        "completed_on",
        "date_attended",
        "participation_date",
        "session_date",
        "date",
        "completion_date",
        "fdp_date",
    ],
    "completion_status": ["completion_status", "status"],
    "certificate_ref": ["certificate_ref", "certificate", "cert_no"],
    "notes": ["notes", "remarks"],
}


def _normalize_col(col: str) -> str:
    return re.sub(r"[^a-z0-9]+", "_", col.strip().lower()).strip("_")


def _cell_to_str(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, datetime):
        return val.date().isoformat()
    if isinstance(val, date):
        return val.isoformat()
    return str(val).strip()


def parse_tabular_upload(file_storage: FileStorage) -> dict[str, Any]:
    """Safely parse an uploaded CSV or XLSX file into headers and normalized row dicts."""
    if not file_storage or not file_storage.filename:
        raise ValidationError("No CSV or Excel file was uploaded.")

    safe_name = secure_filename(file_storage.filename)
    if not safe_name:
        raise ValidationError("Invalid filename.")

    ext = Path(safe_name).suffix.lower()
    if ext not in ALLOWED_DATASET_EXTENSIONS:
        raise ValidationError(
            f"Unsupported dataset format '{ext}'. Please upload a .csv or .xlsx file."
        )

    payload = file_storage.stream.read(MAX_DATASET_BYTES + 1)
    if len(payload) == 0:
        raise ValidationError("Uploaded spreadsheet is empty.")
    if len(payload) > MAX_DATASET_BYTES:
        raise ValidationError(
            f"Dataset exceeds max size of {MAX_DATASET_BYTES // (1024 * 1024)} MB."
        )

    headers: list[str] = []
    rows: list[dict[str, str]] = []

    with tempfile.TemporaryDirectory(prefix="fdp_ds_") as tmp_dir:
        tmp_path = Path(tmp_dir) / safe_name
        tmp_path.write_bytes(payload)

        if ext == ".csv":
            try:
                decoded = payload.decode("utf-8-sig")
            except UnicodeDecodeError:
                decoded = payload.decode("latin-1", errors="replace")
            sample = decoded[:4096]
            delimiter = ","
            try:
                dialect = csv.Sniffer().sniff(sample, delimiters=",;\t|")
                delimiter = dialect.delimiter
            except csv.Error:
                delimiter = ","
            reader = csv.DictReader(io.StringIO(decoded), delimiter=delimiter)
            headers = [h.strip() for h in (reader.fieldnames or []) if h and h.strip()]
            for raw_row in reader:
                cleaned = {
                    k.strip(): _cell_to_str(v)
                    for k, v in raw_row.items()
                    if k and k.strip()
                }
                if any(cleaned.values()):
                    rows.append(cleaned)
        else:
            try:
                wb = load_workbook(filename=str(tmp_path), read_only=True, data_only=True)
                ws = wb.active
                row_iter = ws.iter_rows(values_only=True)
                first_row = next(row_iter, None)
                if first_row:
                    headers = [_cell_to_str(c) for c in first_row if _cell_to_str(c)]
                    raw_headers = [_cell_to_str(c) for c in first_row]
                    for raw_vals in row_iter:
                        cleaned = {}
                        for idx, col_name in enumerate(raw_headers):
                            if not col_name:
                                continue
                            val = raw_vals[idx] if idx < len(raw_vals) else None
                            cleaned[col_name] = _cell_to_str(val)
                        if any(cleaned.values()):
                            rows.append(cleaned)
                wb.close()
            except Exception as exc:
                raise ValidationError(
                    f"Unable to read Excel (.xlsx) workbook: {type(exc).__name__}"
                ) from exc

    if not headers:
        raise ValidationError("Spreadsheet has no header row.")

    return {
        "filename": safe_name,
        "file_format": ext.lstrip("."),
        "columns": headers,
        "rows": rows,
        "total_rows": len(rows),
    }


def suggest_column_mapping(dataset_type: str, columns: list[str]) -> dict[str, str]:
    """Suggest mapping from database fields to uploaded spreadsheet headers."""
    if dataset_type not in DATASET_FIELD_SPECS:
        raise ValidationError("dataset_type must be one of: faculty, fdps, attendance.")

    norm_map = {_normalize_col(col): col for col in columns}
    all_fields = (
        DATASET_FIELD_SPECS[dataset_type]["required"]
        + DATASET_FIELD_SPECS[dataset_type]["optional"]
    )
    suggested: dict[str, str] = {}
    for field in all_fields:
        aliases = _HEADER_ALIASES.get(field, [field])
        for alias in aliases:
            if alias in norm_map:
                suggested[field] = norm_map[alias]
                break
    return suggested


def _resolve_category_id(raw_value: str, categories: list[dict]) -> int | None:
    cleaned = raw_value.strip().lower()
    if not cleaned:
        return None
    for cat in categories:
        if cleaned in (cat["slug"].lower(), cat["name"].lower()):
            return cat["id"]
    for cat in categories:
        if cleaned in cat["name"].lower():
            return cat["id"]
    for cat in categories:
        kw_list = [kw.strip().lower() for kw in (cat.get("keywords") or "").split(",") if kw.strip()]
        if cleaned in kw_list or any(
            re.search(rf"\b{re.escape(kw)}\b", cleaned) for kw in kw_list
        ):
            return cat["id"]
    return None


def _parse_duration_hours(raw_hours: str, source_col: str = "") -> int:
    """Parse numeric hours from strings like '30', '30 hours', '24 hrs', or '5 days'."""
    cleaned = raw_hours.strip()
    if not cleaned:
        raise ValueError("Empty duration")

    col_norm = _normalize_col(source_col)
    day_match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:days?|d)\s*$", cleaned, re.IGNORECASE)
    if day_match or ("day" in col_norm and re.match(r"^\s*(\d+(?:\.\d+)?)\s*$", cleaned)):
        num = float((day_match.group(1) if day_match else cleaned).strip())
        hours = int(round(num * 6))
        if hours <= 0:
            raise ValueError("Duration must be positive")
        return hours

    week_match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:weeks?|wks?|w)\s*$", cleaned, re.IGNORECASE)
    if week_match:
        hours = int(round(float(week_match.group(1)) * 30))
        if hours <= 0:
            raise ValueError("Duration must be positive")
        return hours

    match = re.match(r"^\s*(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)?\s*$", cleaned, re.IGNORECASE)
    if not match:
        raise ValueError(f"Invalid duration '{raw_hours}'")
    hours = int(round(float(match.group(1))))
    if hours <= 0:
        raise ValueError("Duration must be positive")
    return hours


def _split_multi(raw: str) -> list[str]:
    if not raw.strip():
        return []
    sep = ";" if ";" in raw else ","
    return [p.strip() for p in raw.split(sep) if p.strip()]


def _parse_iso_date_flexible(raw: str) -> str:
    cleaned = raw.strip()
    if not cleaned:
        raise ValueError("Empty date")
    # Strip trailing time/timezone components such as ' 00:00:00' or 'T10:30:00Z'
    cleaned = re.sub(
        r"(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?(?:Z|[+-]\d{2}:?\d{2})?)$",
        "",
        cleaned,
    ).strip()
    for fmt in (
        "%Y-%m-%d",
        "%d-%m-%Y",
        "%d/%m/%Y",
        "%m/%d/%Y",
        "%m-%d-%Y",
        "%Y/%m/%d",
        "%d.%m.%Y",
        "%d-%b-%Y",
        "%d %b %Y",
        "%d-%B-%Y",
        "%d %B %Y",
        "%b %d, %Y",
        "%B %d, %Y",
        "%Y-%b-%d",
        "%d-%b-%y",
        "%d-%m-%y",
        "%d/%m/%y",
        "%m/%d/%y",
    ):
        try:
            return datetime.strptime(cleaned, fmt).date().isoformat()
        except ValueError:
            continue
    return date.fromisoformat(cleaned).isoformat()


def _record_import_history(
    dataset_type: str,
    filename: str,
    file_format: str,
    total_rows: int,
    imported_count: int,
    skipped_duplicates: int,
    failed_count: int,
    errors: list[dict],
    db_path: str | None = None,
) -> int:
    with db_session(db_path) as conn:
        cursor = conn.execute(
            """
            INSERT INTO import_history (
                dataset_type, filename, file_format, total_rows,
                imported_count, skipped_duplicates, failed_count, error_report_json
            )
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                dataset_type,
                filename,
                file_format,
                total_rows,
                imported_count,
                skipped_duplicates,
                failed_count,
                json.dumps(errors),
            ),
        )
        return cursor.lastrowid


def import_dataset_rows(
    dataset_type: str,
    rows: list[dict[str, Any]],
    column_mapping: dict[str, str],
    filename: str = "uploaded_dataset.csv",
    file_format: str = "csv",
    dry_run: bool = False,
    sync_vectors: bool = True,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Validate and optionally commit mapped dataset rows into SQLite."""
    if dataset_type not in DATASET_FIELD_SPECS:
        raise ValidationError("dataset_type must be one of: faculty, fdps, attendance.")

    categories = list_skill_categories(db_path=db_path)
    errors: list[dict[str, Any]] = []
    imported_count = 0
    valid_count = 0
    skipped_duplicates = 0
    created_fdps: list[dict] = []

    seen_codes_in_batch: set[str] = set()
    seen_att_in_batch: set[tuple[str, str]] = set()

    def _get_with_col(row: dict, field: str) -> tuple[str, str]:
        mapped_col = column_mapping.get(field)
        if mapped_col and mapped_col in row:
            return _cell_to_str(row.get(mapped_col)), mapped_col
        if field in row:
            return _cell_to_str(row.get(field)), field
        norm_row = {_normalize_col(k): (k, v) for k, v in row.items() if k}
        for alias in _HEADER_ALIASES.get(field, [field]):
            if alias in norm_row:
                orig_col, val = norm_row[alias]
                return _cell_to_str(val), orig_col
        return "", ""

    def _get(row: dict, field: str) -> str:
        return _get_with_col(row, field)[0]

    for idx, row in enumerate(rows, start=1):
        try:
            if dataset_type == "faculty":
                code = _get(row, "faculty_code")
                name = _get(row, "name")
                dept = _get(row, "department")
                desig = _get(row, "designation")
                email = _get(row, "email").lower() or None

                missing_fac = [
                    fname
                    for fname, fval in [
                        ("faculty_code", code),
                        ("name", name),
                        ("department", dept),
                        ("designation", desig),
                    ]
                    if not fval
                ]
                if missing_fac:
                    raise ValidationError(
                        f"Missing required faculty field(s): {', '.join(missing_fac)}."
                    )
                if code.lower() in seen_codes_in_batch:
                    skipped_duplicates += 1
                    errors.append(
                        {"row": idx, "type": "duplicate", "reason": f"Duplicate faculty_code '{code}' in file."}
                    )
                    continue
                dups = find_duplicate_faculty(
                    faculty_code=code, email=email, db_path=db_path
                )
                if dups:
                    skipped_duplicates += 1
                    errors.append(
                        {
                            "row": idx,
                            "type": "duplicate",
                            "reason": f"Already exists in database ({dups[0]['match_reason']}: {dups[0]['faculty_code']}).",
                        }
                    )
                    continue

                seen_codes_in_batch.add(code.lower())
                raw_linkedin = _get(row, "linkedin_url")
                linkedin_val = normalize_and_validate_linkedin_url(
                    raw_linkedin or None, field="linkedin_url"
                )
                payload = {
                    "faculty_code": code,
                    "name": name,
                    "email": email,
                    "department": dept,
                    "designation": desig,
                    "linkedin_url": linkedin_val,
                    "qualifications": _get(row, "qualifications") or None,
                    "skills_summary": _get(row, "skills_summary") or None,
                    "experience_summary": _get(row, "experience_summary") or None,
                    "publications_summary": _get(row, "publications_summary") or None,
                    "subjects": _split_multi(_get(row, "subjects")),
                    "research_interests": _split_multi(_get(row, "research_interests")),
                    "source_type": "excel_import" if file_format == "xlsx" else "csv_import",
                    "source_filename": filename,
                    "is_synthetic": False,
                }
                valid_count += 1
                if not dry_run:
                    create_faculty(payload, db_path=db_path)
                    imported_count += 1

            elif dataset_type == "fdps":
                code = _get(row, "fdp_code")
                title = _get(row, "title")
                desc = _get(row, "description")
                cat_raw = _get(row, "primary_category")
                organizer = _get(row, "organizer")
                topics = _get(row, "topics")
                raw_hours, hours_col = _get_with_col(row, "duration_hours")
                raw_start = _get(row, "start_date")
                raw_end = _get(row, "end_date")

                missing_fdp = [
                    fname
                    for fname, fval in [
                        ("fdp_code", code),
                        ("title", title),
                        ("description", desc),
                        ("primary_category", cat_raw),
                        ("organizer", organizer),
                        ("start_date", raw_start),
                        ("end_date", raw_end),
                        ("duration_hours", raw_hours),
                        ("topics", topics),
                    ]
                    if not fval
                ]
                if missing_fdp:
                    raise ValidationError(
                        f"Missing required FDP field(s): {', '.join(missing_fdp)}."
                    )

                cat_tokens = _split_multi(cat_raw)
                resolved_primary_list = [
                    sid
                    for tok in cat_tokens
                    if (sid := _resolve_category_id(tok, categories)) is not None
                ]
                if not resolved_primary_list:
                    raise ValidationError(f"Unknown skill category '{cat_raw}'.")
                cat_id = resolved_primary_list[0]

                try:
                    start_d = _parse_iso_date_flexible(raw_start)
                    end_d = _parse_iso_date_flexible(raw_end)
                except ValueError as exc:
                    raise ValidationError(
                        f"Invalid start_date ('{raw_start}') or end_date ('{raw_end}'). "
                        "Use YYYY-MM-DD, DD-MM-YYYY, DD/MM/YYYY, or DD-Mon-YYYY."
                    ) from exc
                if end_d < start_d:
                    raise ValidationError("end_date cannot be earlier than start_date.")

                try:
                    hours = _parse_duration_hours(raw_hours, source_col=hours_col)
                except ValueError as exc:
                    raise ValidationError(
                        f"Invalid duration_hours '{raw_hours}'. Use a positive number (e.g., 30, '30 hours', or '5 days')."
                    ) from exc

                mode = _get(row, "mode") or "Online"
                if mode not in {"Online", "Offline", "Hybrid"}:
                    mode = "Online"

                if code.lower() in seen_codes_in_batch:
                    skipped_duplicates += 1
                    errors.append(
                        {"row": idx, "type": "duplicate", "reason": f"Duplicate fdp_code '{code}' in file."}
                    )
                    continue

                conn = get_db_connection(db_path)
                try:
                    exists = conn.execute(
                        "SELECT id FROM fdps WHERE LOWER(fdp_code) = LOWER(?)", (code,)
                    ).fetchone()
                finally:
                    conn.close()
                if exists:
                    skipped_duplicates += 1
                    errors.append(
                        {"row": idx, "type": "duplicate", "reason": f"fdp_code '{code}' already exists in database."}
                    )
                    continue

                sec_ids = [sid for sid in resolved_primary_list[1:] if sid != cat_id]
                for sec_name in _split_multi(_get(row, "secondary_categories")):
                    sid = _resolve_category_id(sec_name, categories)
                    if sid and sid != cat_id and sid not in sec_ids:
                        sec_ids.append(sid)

                seen_codes_in_batch.add(code.lower())
                payload = {
                    "fdp_code": code,
                    "title": title,
                    "description": desc,
                    "primary_category_id": cat_id,
                    "secondary_category_ids": sec_ids,
                    "organizer": organizer,
                    "start_date": start_d,
                    "end_date": end_d,
                    "duration_hours": hours,
                    "mode": mode,
                    "topics": topics,
                    "source_type": "excel_import" if file_format == "xlsx" else "csv_import",
                    "source_filename": filename,
                    "is_synthetic": False,
                }
                valid_count += 1
                if not dry_run:
                    created = create_fdp(payload, db_path=db_path)
                    created_fdps.append(created)
                    imported_count += 1

            elif dataset_type == "attendance":
                fac_code = _get(row, "faculty_code")
                fdp_code = _get(row, "fdp_code")
                raw_date = _get(row, "attended_date")
                missing_att = [
                    fname
                    for fname, fval in [
                        ("faculty_code", fac_code),
                        ("fdp_code", fdp_code),
                        ("attended_date", raw_date),
                    ]
                    if not fval
                ]
                if missing_att:
                    raise ValidationError(
                        f"Missing required attendance field(s): {', '.join(missing_att)}."
                    )
                try:
                    att_date = _parse_iso_date_flexible(raw_date)
                except ValueError as exc:
                    raise ValidationError(
                        f"Invalid attended_date '{raw_date}'. "
                        "Use YYYY-MM-DD, DD-MM-YYYY, DD/MM/YYYY, or DD-Mon-YYYY."
                    ) from exc

                status = _get(row, "completion_status") or "Completed"
                if status not in {"Completed", "In Progress", "Certified"}:
                    status = "Completed"

                pair = (fac_code.lower(), fdp_code.lower())
                if pair in seen_att_in_batch:
                    skipped_duplicates += 1
                    errors.append(
                        {"row": idx, "type": "duplicate", "reason": f"Duplicate ({fac_code}, {fdp_code}) in file."}
                    )
                    continue

                conn = get_db_connection(db_path)
                try:
                    fac_row = conn.execute(
                        "SELECT id FROM faculty WHERE LOWER(faculty_code) = LOWER(?)",
                        (fac_code,),
                    ).fetchone()
                    fdp_row = conn.execute(
                        "SELECT id FROM fdps WHERE LOWER(fdp_code) = LOWER(?)",
                        (fdp_code,),
                    ).fetchone()
                    dup_row = None
                    if fac_row and fdp_row:
                        dup_row = conn.execute(
                            "SELECT id FROM attendance WHERE faculty_id = ? AND fdp_id = ?",
                            (fac_row["id"], fdp_row["id"]),
                        ).fetchone()
                finally:
                    conn.close()

                if not fac_row:
                    raise ValidationError(f"Faculty code '{fac_code}' not found in database.")
                if not fdp_row:
                    raise ValidationError(f"FDP code '{fdp_code}' not found in database.")
                if dup_row:
                    skipped_duplicates += 1
                    errors.append(
                        {"row": idx, "type": "duplicate", "reason": f"Attendance for ({fac_code}, {fdp_code}) already exists."}
                    )
                    continue

                seen_att_in_batch.add(pair)
                valid_count += 1
                if not dry_run:
                    create_attendance(
                        {
                            "faculty_id": fac_row["id"],
                            "fdp_id": fdp_row["id"],
                            "attended_date": att_date,
                            "completion_status": status,
                            "certificate_ref": _get(row, "certificate_ref") or None,
                            "notes": _get(row, "notes") or None,
                        },
                        db_path=db_path,
                    )
                    imported_count += 1

        except (ValidationError, ConflictError, NotFoundError) as exc:
            errors.append({"row": idx, "type": "error", "reason": exc.message})

    vector_sync_status = "skipped" if (dry_run or not created_fdps or not sync_vectors) else "synced"
    if not dry_run and created_fdps and sync_vectors:
        try:
            from app.ai.vector_store import upsert_fdp_embedding

            for fdp_rec in created_fdps:
                upsert_fdp_embedding(fdp_rec)
        except Exception as exc:
            logger.warning(
                "Deferred ChromaDB vector sync after CSV/Excel FDP import (%d records): %s",
                len(created_fdps),
                type(exc).__name__,
            )
            vector_sync_status = "deferred"

    failed_count = sum(1 for e in errors if e["type"] == "error")
    import_id = None
    if not dry_run:
        import_id = _record_import_history(
            dataset_type=dataset_type,
            filename=filename,
            file_format=file_format,
            total_rows=len(rows),
            imported_count=imported_count,
            skipped_duplicates=skipped_duplicates,
            failed_count=failed_count,
            errors=errors,
            db_path=db_path,
        )

    return {
        "dataset_type": dataset_type,
        "dry_run": dry_run,
        "total_rows": len(rows),
        "valid_count": valid_count,
        "imported_count": imported_count,
        "skipped_duplicates": skipped_duplicates,
        "failed_count": failed_count,
        "errors": errors,
        "import_id": import_id,
        "vector_sync": vector_sync_status,
    }


def list_import_history(db_path: str | None = None) -> list[dict]:
    conn = get_db_connection(db_path)
    try:
        rows = conn.execute(
            """
            SELECT id, dataset_type, filename, file_format, total_rows,
                   imported_count, skipped_duplicates, failed_count, created_at
            FROM import_history
            ORDER BY id DESC
            LIMIT 50
            """
        ).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def get_import_error_csv(import_id: int, db_path: str | None = None) -> str:
    conn = get_db_connection(db_path)
    try:
        row = conn.execute(
            "SELECT id, error_report_json FROM import_history WHERE id = ?",
            (import_id,),
        ).fetchone()
        if not row:
            raise NotFoundError(f"Import history record {import_id} was not found.")
        errors = json.loads(row["error_report_json"] or "[]")
    finally:
        conn.close()

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(["row", "type", "reason"])
    for err in errors:
        writer.writerow(
            _sanitize_csv_row([err.get("row", ""), err.get("type", ""), err.get("reason", "")])
        )
    return buf.getvalue()


def export_dataset_csv(
    dataset_type: str,
    db_path: str | None = None,
    export_mode: str = "spreadsheet_safe",
) -> str:
    """Export faculty, FDP, or attendance records as CSV.

    ``export_mode`` supports:
    - ``"spreadsheet_safe"`` (default): protects Excel/Calc/Sheets against formula injection
      while keeping genuine negative numbers untouched.
    - ``"raw_roundtrip"``: preserves exact verbatim strings without adding apostrophes
      so re-importing an exported CSV recovers original values losslessly.
    """
    if export_mode not in ALLOWED_EXPORT_MODES:
        raise ValidationError(
            "Invalid export mode. Must be 'spreadsheet_safe' or 'raw_roundtrip'."
        )

    buf = io.StringIO()
    writer = csv.writer(buf)

    if dataset_type == "faculty":
        writer.writerow([
            "faculty_code", "name", "email", "department", "designation", "linkedin_url",
            "qualifications", "subjects", "research_interests",
            "skills_summary", "experience_summary", "publications_summary",
            "source_type", "is_synthetic",
        ])
        for f in list_faculty(db_path=db_path):
            writer.writerow(
                _sanitize_csv_row([
                    f["faculty_code"], f["name"], f.get("email") or "",
                    f["department"], f["designation"], f.get("linkedin_url") or "",
                    f.get("qualifications") or "",
                    "; ".join(s["name"] for s in f["subjects"]),
                    "; ".join(r["name"] for r in f["research_interests"]),
                    f.get("skills_summary") or "",
                    f.get("experience_summary") or "",
                    f.get("publications_summary") or "",
                    f.get("source_type", "manual"),
                    1 if f["is_synthetic"] else 0,
                ], export_mode=export_mode)
            )
    elif dataset_type == "fdps":
        writer.writerow([
            "fdp_code", "title", "description", "primary_category",
            "secondary_categories", "organizer", "start_date", "end_date",
            "duration_hours", "mode", "topics", "source_type", "is_synthetic",
        ])
        for fdp in list_fdps(db_path=db_path):
            secondary_names = "; ".join(
                c["name"]
                for c in fdp.get("categories", [])
                if c["id"] != fdp["primary_category_id"]
            )
            writer.writerow(
                _sanitize_csv_row([
                    fdp["fdp_code"], fdp["title"], fdp["description"],
                    fdp["primary_category_name"], secondary_names, fdp["organizer"],
                    fdp["start_date"], fdp["end_date"], fdp["duration_hours"],
                    fdp["mode"], fdp["topics"],
                    fdp.get("source_type", "manual"),
                    1 if fdp["is_synthetic"] else 0,
                ], export_mode=export_mode)
            )
    elif dataset_type == "attendance":
        writer.writerow([
            "faculty_code", "faculty_name", "fdp_code", "fdp_title",
            "attended_date", "completion_status", "certificate_ref", "notes",
        ])
        for att in list_attendance(db_path=db_path):
            writer.writerow(
                _sanitize_csv_row([
                    att["faculty_code"], att["faculty_name"], att["fdp_code"],
                    att["fdp_title"], att["attended_date"], att["completion_status"],
                    att.get("certificate_ref") or "", att.get("notes") or "",
                ], export_mode=export_mode)
            )
    else:
        raise ValidationError("Export dataset_type must be faculty, fdps, or attendance.")

    return buf.getvalue()


def get_template_csv(dataset_type: str) -> str:
    if dataset_type not in DATASET_FIELD_SPECS:
        raise ValidationError("Template dataset_type must be faculty, fdps, or attendance.")
    headers = (
        DATASET_FIELD_SPECS[dataset_type]["required"]
        + DATASET_FIELD_SPECS[dataset_type]["optional"]
    )
    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(headers)
    if dataset_type == "faculty":
        writer.writerow([
            "FAC-001", "Dr. Example Faculty", "faculty@college.edu", "CSE",
            "Associate Professor", "Ph.D. CSE; M.Tech AI",
            "Machine Learning; Database Management Systems",
            "Generative AI; Data Mining",
            "Python, PyTorch, SQL", "10 years teaching & curriculum design",
            "5 IEEE journal papers",
        ])
    elif dataset_type == "fdps":
        writer.writerow([
            "FDP-001", "Practical GenAI and RAG Workshop",
            "Hands-on FDP on embeddings, ChromaDB, and LLMs.",
            "Generative AI & Large Language Models", "AICTE Academy",
            "2026-06-15", "2026-06-19", "30", "Online",
            "RAG, ChromaDB, Embeddings, Evaluation", "Artificial Intelligence & Machine Learning",
        ])
    elif dataset_type == "attendance":
        writer.writerow([
            "FAC-001", "FDP-001", "2026-06-19", "Certified", "CERT-2026-01", "",
        ])
    return buf.getvalue()


def load_demo_sample_dataset(
    db_path: str | None = None,
    persist_dir: str | None = None,
    sync_vectors: bool = True,
) -> dict[str, Any]:
    """Explicitly load synthetic demo records idempotently and guard against concurrent runs."""
    if not _DEMO_OP_LOCK.acquire(blocking=False):
        raise ConflictError(
            "A synthetic demo dataset operation is already in progress. Please wait for it to finish and retry if needed."
        )
    try:
        counts = seed_database(db_path=db_path, reset=False)
        _record_import_history(
            dataset_type="demo_sample",
            filename="synthetic_demo_dataset",
            file_format="demo",
            total_rows=counts["faculty"] + counts["fdps"] + counts["attendance"],
            imported_count=counts["faculty"] + counts["fdps"] + counts["attendance"],
            skipped_duplicates=0,
            failed_count=0,
            errors=[],
            db_path=db_path,
        )
        vector_summary: dict[str, Any] | None = None
        if sync_vectors:
            try:
                from app.ai.vector_store import reindex_all_fdps

                vector_summary = reindex_all_fdps(db_path=db_path, persist_dir=persist_dir)
                vector_summary["status"] = "synced"
            except Exception as exc:
                logger.warning(
                    "Deferred ChromaDB reindex after demo dataset load: %s",
                    type(exc).__name__,
                )
                vector_summary = {
                    "status": "deferred",
                    "error": type(exc).__name__,
                    "message": (
                        "Synthetic SQLite records were saved, but vector indexing could not complete yet. "
                        "Retry loading demo data or run FDP re-indexing to resume safely."
                    ),
                }
        return {"counts": counts, "vector_sync": vector_summary}
    finally:
        _DEMO_OP_LOCK.release()


def clear_demo_sample_dataset(
    db_path: str | None = None,
    persist_dir: str | None = None,
    sync_vectors: bool = True,
) -> dict[str, Any]:
    """Backup DB, remove ONLY synthetic demo records, and reconcile ChromaDB."""
    if not _DEMO_OP_LOCK.acquire(blocking=False):
        raise ConflictError(
            "A synthetic demo dataset operation is already in progress. Please wait for it to finish and try again."
        )
    try:
        result = clear_synthetic_data(db_path=db_path)
        if sync_vectors:
            try:
                from app.ai.vector_store import reindex_all_fdps

                vec_res = reindex_all_fdps(db_path=db_path, persist_dir=persist_dir)
                vec_res["status"] = "synced"
                result["vector_sync"] = vec_res
            except Exception as exc:
                logger.warning(
                    "Deferred ChromaDB reindex after clearing demo data: %s",
                    type(exc).__name__,
                )
                result["vector_sync"] = {
                    "status": "deferred",
                    "error": type(exc).__name__,
                    "message": "Synthetic records removed, but ChromaDB cleanup was deferred.",
                }
        return result
    finally:
        _DEMO_OP_LOCK.release()
