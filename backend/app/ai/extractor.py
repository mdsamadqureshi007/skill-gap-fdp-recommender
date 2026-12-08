"""Groq-powered + deterministic fallback structured extraction from resumes & FDP docs.

Important constraints:
- Never fabricate missing information (use null / empty list when absent).
- Never assume a resume proves FDP attendance or lack of a skill.
- Never save automatically to SQLite; return preview for human verification first.
"""

import json
import logging
import re
from typing import Any
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from groq import Groq

from app.ai.groq_client import GroqUnavailableError, _resolve_groq_settings
from app.ai.pii_sanitizer import scrub_resume_text_for_llm
from app.models.faculty_model import find_duplicate_faculty, get_faculty_by_id
from app.models.taxonomy_model import list_skill_categories
from app.utils.validators import ValidationError, normalize_and_validate_linkedin_url

logger = logging.getLogger(__name__)

EXTRACTION_DISCLAIMER = (
    "Information below was extracted from your input/document and has NOT been saved yet. "
    "Missing fields are left blank rather than guessed. Not mentioning an FDP in a resume "
    "does not mean no training occurred, and absence of a skill in a resume does not mean "
    "lack of skill. Please review and edit all fields before confirming."
)


def _split_list(val: Any) -> list[str]:
    if isinstance(val, list):
        items = [str(v).strip() for v in val if str(v).strip()]
    elif isinstance(val, str):
        items = [s.strip() for s in re.split(r"[,;\n]+", val) if s.strip()]
    else:
        return []
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        key = item.casefold()
        if key not in seen:
            seen.add(key)
            out.append(item)
    return out


def _opt_str(val: Any) -> str | None:
    if val is None:
        return None
    s = str(val).strip()
    if not s or s.lower() in {
        "null",
        "none",
        "n/a",
        "unavailable",
        "not mentioned",
        "[redacted_email]",
        "[redacted_phone]",
        "[redacted_name]",
        "[redacted_address]",
        "[redacted_dob]",
        "[redacted_linkedin_url]",
        "[redacted_personal_info]",
    }:
        return None
    return s


def _extract_linkedin_url_from_text(text: str) -> str | None:
    match = re.search(
        r"(?:https?://)?(?:[a-z0-9-]+\.)?linkedin\.com/in/[A-Za-z0-9._%-]+/?",
        text,
        re.IGNORECASE,
    )
    if not match:
        return None
    try:
        return normalize_and_validate_linkedin_url(match.group(0))
    except ValidationError:
        return None


def _parse_linkedin_sections(text: str) -> dict[str, list[str]]:
    """Collect lines under common LinkedIn 'Save to PDF' section headings."""
    headings = {
        "top skills": "skills",
        "skills": "skills",
        "summary": "about",
        "about": "about",
        "experience": "experience",
        "education": "education",
        "publications": "publications",
        "courses": "courses",
        "subjects taught": "courses",
        "research interests": "research",
    }
    sections: dict[str, list[str]] = {}
    current_key: str | None = None
    for raw_ln in text.splitlines():
        ln = raw_ln.strip()
        if not ln:
            continue
        low = ln.rstrip(":").lower()
        if low in headings:
            current_key = headings[low]
            sections.setdefault(current_key, [])
            continue
        if current_key:
            sections[current_key].append(ln)
    return sections


def _fallback_extract_faculty(text: str) -> dict[str, Any]:
    """Conservative heuristic parser (resumes + owner-downloaded LinkedIn PDFs)."""
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    email_match = re.search(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}", text)
    email = email_match.group(0).lower() if email_match else None
    linkedin_url = _extract_linkedin_url_from_text(text)
    sections = _parse_linkedin_sections(text)

    def _find_labeled(patterns: list[str]) -> str | None:
        for pat in patterns:
            m = re.search(rf"(?im)^(?:{pat})\s*[:\-]\s*(.+)$", text)
            if m:
                return _opt_str(m.group(1))
        return None

    name = _find_labeled(["faculty name", "full name", "name"])
    if not name and lines:
        first = lines[0]
        if (
            len(first.split()) <= 6
            and "@" not in first
            and "linkedin.com" not in first.lower()
            and not re.search(r"(?i)^(curriculum vitae|resume|bio|profile|contact)", first)
        ):
            name = first

    department = _find_labeled(["department", "dept"])
    designation = _find_labeled(["designation", "position", "role", "title"])
    qualifications = _find_labeled(["qualifications?", "education", "degree"])
    if not qualifications and sections.get("education"):
        qualifications = "; ".join(sections["education"][:3])

    subjects_raw = _find_labeled(["subjects? taught", "courses? taught", "teaching", "courses"])
    subjects_list = _split_list(subjects_raw)
    if not subjects_list and sections.get("courses"):
        subjects_list = _split_list(sections["courses"])

    skills_raw = _find_labeled(["technical skills?", "top skills?", "skills?", "core competencies"])
    skills_list = _split_list(skills_raw)
    if not skills_list and sections.get("skills"):
        skills_list = _split_list(sections["skills"])

    research_raw = _find_labeled(["research interests?", "research areas?", "research"])
    research_list = _split_list(research_raw)
    if not research_list and sections.get("research"):
        research_list = _split_list(sections["research"])

    exp_raw = _find_labeled(["experience", "projects?(?: and experience)?", "work experience"])
    if not exp_raw and sections.get("experience"):
        exp_raw = "; ".join(sections["experience"][:5])
    if not exp_raw and sections.get("about"):
        exp_raw = " ".join(sections["about"][:4])

    pub_raw = _find_labeled(["publications?", "papers?"])
    if not pub_raw and sections.get("publications"):
        pub_raw = "; ".join(sections["publications"][:5])

    fdp_raw = _find_labeled(["(?:previous )?fdps? attended", "workshops? attended", "fdp attendance"])

    # Also detect inline degree keywords if not labeled
    if not qualifications:
        deg_hits = re.findall(
            r"\b(?:Ph\.?D\.?|M\.?Tech\.?|M\.?E\.?|M\.?Sc\.?|B\.?Tech\.?|B\.?E\.?)\b[^,\n]{0,50}",
            text,
        )
        if deg_hits:
            qualifications = "; ".join(dict.fromkeys(d.strip() for d in deg_hits))

    return {
        "name": name,
        "email": email,
        "linkedin_url": linkedin_url,
        "department": department,
        "designation": designation,
        "qualifications": qualifications,
        "subjects_taught": subjects_list,
        "technical_skills": skills_list,
        "research_interests": research_list,
        "experience_summary": exp_raw,
        "publications_summary": pub_raw,
        "previous_fdps_attended": _split_list(fdp_raw),
    }


def _groq_extract_json(
    system_prompt: str,
    user_text: str,
    client: Any | None = None,
) -> dict[str, Any]:
    api_key, model_name = _resolve_groq_settings()
    if client is None and not api_key:
        raise GroqUnavailableError(
            "GROQ_API_KEY is not configured; using deterministic parser fallback."
        )
    groq_client = client or Groq(api_key=api_key, timeout=25.0)
    try:
        completion = groq_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_text[:12000]},
            ],
            temperature=0.0,
            max_tokens=1400,
            response_format={"type": "json_object"},
        )
        raw = completion.choices[0].message.content or ""
        return json.loads(raw)
    except Exception as exc:
        logger.warning("Groq document extraction fallback (%s).", type(exc).__name__)
        raise GroqUnavailableError(
            f"Groq extraction failed ({type(exc).__name__}); using deterministic fallback."
        ) from exc


def _build_field_comparison(existing: dict, extracted: dict) -> list[dict[str, Any]]:
    """Build side-by-side comparison between existing faculty record and extracted fields."""
    ext_map = {
        "name": ("Full Name", existing.get("name"), extracted.get("name")),
        "email": ("Email", existing.get("email"), extracted.get("email")),
        "linkedin_url": ("LinkedIn URL", existing.get("linkedin_url"), extracted.get("linkedin_url")),
        "department": ("Department", existing.get("department"), extracted.get("department")),
        "designation": ("Designation", existing.get("designation"), extracted.get("designation")),
        "qualifications": ("Qualifications", existing.get("qualifications"), extracted.get("qualifications")),
        "skills_summary": (
            "Technical Skills",
            existing.get("skills_summary"),
            ", ".join(extracted.get("technical_skills", [])) or None,
        ),
        "experience_summary": (
            "Teaching Experience",
            existing.get("experience_summary"),
            extracted.get("experience_summary"),
        ),
        "publications_summary": (
            "Publications",
            existing.get("publications_summary"),
            extracted.get("publications_summary"),
        ),
        "subjects": (
            "Subjects Taught",
            [s["name"] for s in existing.get("subjects", [])],
            extracted.get("subjects_taught", []),
        ),
        "research_interests": (
            "Research Interests",
            [r["name"] for r in existing.get("research_interests", [])],
            extracted.get("research_interests", []),
        ),
    }
    rows: list[dict[str, Any]] = []
    for field, (label, cur, ext) in ext_map.items():
        has_extracted = bool(ext) if isinstance(ext, list) else bool(ext and str(ext).strip())
        rows.append(
            {
                "field": field,
                "label": label,
                "current_value": cur,
                "extracted_value": ext,
                "has_extracted": has_extracted,
                "differs": has_extracted and cur != ext,
            }
        )
    return rows


def extract_faculty_profile_preview(
    text: str,
    source_label: str = "pasted_text",
    filename: str | None = None,
    target_faculty_id: int | None = None,
    db_path: str | None = None,
    groq_client: Any | None = None,
) -> dict[str, Any]:
    """Extract structured faculty profile fields for human review (never saves to DB)."""
    system_prompt = (
        "You extract structured faculty academic details from resumes or LinkedIn PDFs. "
        "CRITICAL RULES:\n"
        "1. NEVER invent, guess, or assume missing information. If a field is not explicitly present, return null (or [] for lists).\n"
        "2. Populate previous_fdps_attended ONLY if FDPs/workshops/STTPs explicitly attended are named in the text.\n"
        "3. Return valid JSON ONLY with keys:\n"
        '{"name": str|null, "email": str|null, "department": str|null, "designation": str|null, '
        '"qualifications": str|null, "subjects_taught": [str], "technical_skills": [str], '
        '"research_interests": [str], "experience_summary": str|null, "publications_summary": str|null, '
        '"previous_fdps_attended": [str]}'
    )

    # Extract name, email & linkedin_url locally first so SQLite/preview keeps accurate identity,
    # while AI-facing prompt text omits unnecessary personal identifiers.
    local_preview = _fallback_extract_faculty(text)
    local_name = local_preview.get("name")
    local_email = local_preview.get("email")
    local_linkedin = local_preview.get("linkedin_url")

    extraction_mode = "groq_llm"
    status_message = "Extracted structured fields using Groq LLM. Please verify before saving."
    try:
        sanitized_text = scrub_resume_text_for_llm(text, extracted_name=local_name)
        raw_extracted = _groq_extract_json(
            system_prompt=system_prompt,
            user_text=f"Extract faculty profile fields from this text:\n\n{sanitized_text}",
            client=groq_client,
        )
    except GroqUnavailableError as exc:
        extraction_mode = "deterministic_fallback"
        status_message = str(exc)
        raw_extracted = local_preview

    subjects_list = _split_list(raw_extracted.get("subjects_taught")) or local_preview.get("subjects_taught", [])
    skills_list = _split_list(raw_extracted.get("technical_skills")) or local_preview.get("technical_skills", [])
    research_list = _split_list(raw_extracted.get("research_interests")) or local_preview.get("research_interests", [])

    extracted = {
        "name": _opt_str(raw_extracted.get("name")) or local_name,
        "email": _opt_str(raw_extracted.get("email")) or local_email,
        "linkedin_url": local_linkedin,
        "department": _opt_str(raw_extracted.get("department")) or local_preview.get("department"),
        "designation": _opt_str(raw_extracted.get("designation")) or local_preview.get("designation"),
        "qualifications": _opt_str(raw_extracted.get("qualifications")) or local_preview.get("qualifications"),
        "subjects_taught": subjects_list,
        "technical_skills": skills_list,
        "research_interests": research_list,
        "experience_summary": _opt_str(raw_extracted.get("experience_summary")) or local_preview.get("experience_summary"),
        "publications_summary": _opt_str(raw_extracted.get("publications_summary")) or local_preview.get("publications_summary"),
        "previous_fdps_attended": _split_list(
            raw_extracted.get("previous_fdps_attended")
        ),
    }

    target_faculty = None
    field_comparison = None
    if target_faculty_id is not None:
        target_faculty = get_faculty_by_id(target_faculty_id, db_path=db_path)
        field_comparison = _build_field_comparison(target_faculty, extracted)

    missing_fields: list[str] = []
    for key in [
        "name",
        "department",
        "designation",
        "qualifications",
        "email",
        "experience_summary",
    ]:
        if not extracted[key]:
            missing_fields.append(key)
    for list_key in ["subjects_taught", "research_interests", "technical_skills"]:
        if not extracted[list_key]:
            missing_fields.append(list_key)

    warnings: list[str] = []
    if not extracted["name"]:
        warnings.append("Faculty name could not be extracted; please enter it manually.")
    if not extracted["department"]:
        warnings.append("Department was not found in the document; please verify.")
    if not extracted["subjects_taught"]:
        warnings.append("No subjects taught were explicitly listed.")
    if not extracted["previous_fdps_attended"]:
        warnings.append(
            "No prior FDP attendance was mentioned (this does not imply absence of training)."
        )

    duplicates = find_duplicate_faculty(
        email=extracted["email"],
        name=extracted["name"],
        department=extracted["department"],
        db_path=db_path,
    )
    if duplicates:
        warnings.append(
            f"Potential duplicate faculty record(s) found in database ({len(duplicates)} match)."
        )

    return {
        "extracted": extracted,
        "missing_fields": missing_fields,
        "extraction_warnings": warnings,
        "duplicate_matches": duplicates,
        "target_faculty": target_faculty,
        "field_comparison": field_comparison,
        "extraction_mode": extraction_mode,
        "status_message": status_message,
        "source_type": source_label,
        "source_filename": filename,
        "requires_confirmation": True,
        "saved": False,
        "disclaimer": EXTRACTION_DISCLAIMER,
    }


def fetch_linkedin_oidc_userinfo(
    access_token: str,
    opener: Any | None = None,
) -> dict[str, Any]:
    """Query ONLY LinkedIn's official OpenID Connect /v2/userinfo endpoint with an authorized Bearer token.

    LinkedIn OIDC (scopes: openid, profile, email) provides basic identity ONLY
    (sub, name, email) and never exposes employment, skills, qualifications, or courses.
    """
    req = Request(
        "https://api.linkedin.com/v2/userinfo",
        headers={
            "Authorization": f"Bearer {access_token.strip()}",
            "Accept": "application/json",
        },
    )
    open_fn = opener.open if opener is not None else urlopen
    with open_fn(req, timeout=8) as resp:
        raw = resp.read(65536).decode("utf-8", errors="replace")
    data = json.loads(raw)
    return {
        "name": _opt_str(data.get("name")),
        "email": _opt_str(data.get("email")),
    }


def import_from_linkedin_url_preview(
    linkedin_url: str,
    target_faculty_id: int | None = None,
    oidc_access_token: str | None = None,
    oidc_fetcher: Any | None = None,
    db_path: str | None = None,
) -> dict[str, Any]:
    """Validate a LinkedIn URL cleanly without scraping; optionally use permitted OIDC userinfo."""
    normalized_url = normalize_and_validate_linkedin_url(linkedin_url, field="linkedin_url")
    if not normalized_url:
        raise ValidationError("Please enter a valid LinkedIn profile URL.")

    extracted: dict[str, Any] = {
        "name": None,
        "email": None,
        "linkedin_url": normalized_url,
        "department": None,
        "designation": None,
        "qualifications": None,
        "subjects_taught": [],
        "technical_skills": [],
        "research_interests": [],
        "experience_summary": None,
        "publications_summary": None,
        "previous_fdps_attended": [],
    }

    authorized_api_available = False
    retrieval_status = "manual_pdf_required"
    extraction_mode = "url_validation_only"
    warnings: list[str] = []

    token = (oidc_access_token or "").strip()
    if token or oidc_fetcher is not None:
        try:
            oidc_data = (
                oidc_fetcher(normalized_url)
                if oidc_fetcher is not None
                else fetch_linkedin_oidc_userinfo(token)
            )
            if isinstance(oidc_data, dict):
                authorized_api_available = True
                retrieval_status = "oidc_basic_identity_only"
                extraction_mode = "linkedin_oidc_userinfo"
                extracted["name"] = _opt_str(oidc_data.get("name"))
                extracted["email"] = _opt_str(oidc_data.get("email"))
                status_message = (
                    "Retrieved basic identity (name/email) via permitted LinkedIn OpenID Connect API. "
                    "Academic fields (qualifications, teaching, skills, publications) are not exposed by "
                    "LinkedIn OIDC; upload an owner-downloaded LinkedIn PDF or edit fields manually."
                )
                warnings.append(
                    "LinkedIn OpenID Connect returns basic identity only; upload your LinkedIn PDF for complete academic fields."
                )
        except (HTTPError, URLError, Exception) as exc:
            logger.warning(
                "Authorized LinkedIn OIDC userinfo unavailable (%s); guiding user to PDF upload fallback.",
                type(exc).__name__,
            )
            warnings.append(
                f"LinkedIn OIDC token check could not complete ({type(exc).__name__}); falling back to manual PDF upload."
            )

    if not authorized_api_available:
        status_message = (
            "LinkedIn profile URL validated, but automatic profile data retrieval is unavailable "
            "(public LinkedIn pages cannot be scraped without authorization, and self-serve LinkedIn OIDC API "
            "provides only basic name/email with user login consent). Please download the profile as PDF "
            "(LinkedIn → Resources / More → Save to PDF) and upload it, or review & save the validated LinkedIn URL."
        )
        warnings.append(
            "Only the validated LinkedIn URL is populated below — no profile fields were fabricated."
        )

    fallback_instructions = (
        "Open the faculty member's LinkedIn profile -> click 'Resources' or 'More' -> select 'Save to PDF' -> "
        "switch to 'LinkedIn Profile PDF (Owner Download)' above and upload the saved PDF for full extraction."
    )

    target_faculty = None
    field_comparison = None
    if target_faculty_id is not None:
        target_faculty = get_faculty_by_id(target_faculty_id, db_path=db_path)
        field_comparison = _build_field_comparison(target_faculty, extracted)

    duplicates = find_duplicate_faculty(
        email=extracted["email"],
        name=extracted["name"],
        department=extracted["department"],
        db_path=db_path,
    )

    return {
        "extracted": extracted,
        "missing_fields": [
            k
            for k in ["name", "department", "designation", "qualifications", "subjects_taught", "research_interests"]
            if not extracted.get(k)
        ],
        "extraction_warnings": warnings,
        "duplicate_matches": duplicates,
        "target_faculty": target_faculty,
        "field_comparison": field_comparison,
        "retrieval_status": retrieval_status,
        "authorized_api_available": authorized_api_available,
        "fallback_instructions": fallback_instructions,
        "extraction_mode": extraction_mode,
        "status_message": status_message,
        "source_type": "linkedin_url_imported",
        "source_filename": None,
        "requires_confirmation": True,
        "saved": False,
        "disclaimer": EXTRACTION_DISCLAIMER,
    }


def _match_best_category(
    title: str | None,
    description: str | None,
    topics: list[str],
    suggested_names: list[str],
    db_path: str | None = None,
) -> dict | None:
    categories = list_skill_categories(db_path=db_path)
    haystack = " ".join(
        [title or "", description or "", " ".join(topics), " ".join(suggested_names)]
    ).lower()
    best_cat = None
    best_score = 0
    for cat in categories:
        score = 0
        if cat["name"].lower() in haystack:
            score += 5
        for kw in (cat.get("keywords") or "").split(","):
            token = kw.strip().lower()
            if token and re.search(rf"\b{re.escape(token)}\b", haystack):
                score += 1
        if score > best_score:
            best_score = score
            best_cat = cat
    return best_cat or (categories[0] if categories else None)


def _fallback_extract_fdp(text: str) -> dict[str, Any]:
    lines = [ln.strip() for ln in text.splitlines() if ln.strip()]

    def _find(patterns: list[str]) -> str | None:
        for pat in patterns:
            m = re.search(rf"(?im)^(?:{pat})\s*[:\-]\s*(.+)$", text)
            if m:
                return _opt_str(m.group(1))
        return None

    title = _find(["fdp title", "program title", "title", "workshop"]) or (
        lines[0][:180] if lines else None
    )
    organizer = _find(["organizer", "organized by", "institution", "host"])
    topics = _split_list(_find(["topics?(?: covered)?", "agenda", "modules?"]))
    desc = _find(["description", "overview", "about"]) or (
        " ".join(lines[1:4])[:600] if len(lines) > 1 else None
    )
    hours_match = re.search(r"(\d{1,3})\s*(?:hours?|hrs?)", text, re.IGNORECASE)
    duration_hours = int(hours_match.group(1)) if hours_match else None

    iso_dates = re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", text)
    start_date = iso_dates[0] if len(iso_dates) >= 1 else None
    end_date = iso_dates[1] if len(iso_dates) >= 2 else start_date

    mode = None
    if re.search(r"\bhybrid\b", text, re.IGNORECASE):
        mode = "Hybrid"
    elif re.search(r"\boffline\b|\bin-person\b", text, re.IGNORECASE):
        mode = "Offline"
    elif re.search(r"\bonline\b|\bvirtual\b", text, re.IGNORECASE):
        mode = "Online"

    return {
        "title": title,
        "description": desc,
        "topics": topics,
        "skill_categories": [],
        "organizer": organizer,
        "start_date": start_date,
        "end_date": end_date,
        "duration_hours": duration_hours,
        "mode": mode,
    }


def extract_fdp_document_preview(
    text: str,
    source_label: str = "pasted_text",
    filename: str | None = None,
    db_path: str | None = None,
    groq_client: Any | None = None,
) -> dict[str, Any]:
    """Extract structured FDP catalogue fields for human review (never saves to DB)."""
    system_prompt = (
        "You extract Faculty Development Program (FDP) details from brochures or documents. "
        "CRITICAL RULES:\n"
        "1. NEVER invent missing information. Return null for unavailable scalars and [] for unavailable lists.\n"
        "2. Dates must be YYYY-MM-DD if explicitly stated, otherwise null.\n"
        "3. Return valid JSON ONLY with keys:\n"
        '{"title": str|null, "description": str|null, "topics": [str], "skill_categories": [str], '
        '"organizer": str|null, "start_date": str|null, "end_date": str|null, '
        '"duration_hours": int|null, "mode": "Online"|"Offline"|"Hybrid"|null}'
    )

    extraction_mode = "groq_llm"
    status_message = "Extracted FDP details using Groq LLM. Please verify before saving."
    try:
        raw_extracted = _groq_extract_json(
            system_prompt=system_prompt,
            user_text=f"Extract FDP details from this document:\n\n{text}",
            client=groq_client,
        )
    except GroqUnavailableError as exc:
        extraction_mode = "deterministic_fallback"
        status_message = str(exc)
        raw_extracted = _fallback_extract_fdp(text)

    topics = _split_list(raw_extracted.get("topics"))
    suggested_cats = _split_list(raw_extracted.get("skill_categories"))
    title = _opt_str(raw_extracted.get("title"))
    description = _opt_str(raw_extracted.get("description"))

    raw_hours = raw_extracted.get("duration_hours")
    duration_hours = None
    if isinstance(raw_hours, int) and raw_hours > 0:
        duration_hours = raw_hours
    elif isinstance(raw_hours, str) and raw_hours.strip().isdigit():
        val = int(raw_hours.strip())
        if val > 0:
            duration_hours = val

    mode = raw_extracted.get("mode")
    if mode not in {"Online", "Offline", "Hybrid"}:
        mode = None

    best_cat = _match_best_category(
        title, description, topics, suggested_cats, db_path=db_path
    )

    extracted = {
        "title": title,
        "description": description,
        "topics": topics,
        "skill_categories": suggested_cats,
        "primary_category_id": best_cat["id"] if best_cat else None,
        "primary_category_name": best_cat["name"] if best_cat else None,
        "organizer": _opt_str(raw_extracted.get("organizer")),
        "start_date": _opt_str(raw_extracted.get("start_date")),
        "end_date": _opt_str(raw_extracted.get("end_date")),
        "duration_hours": duration_hours,
        "mode": mode,
    }

    missing_fields = [
        k
        for k in ["title", "description", "organizer", "start_date", "end_date", "duration_hours"]
        if not extracted[k]
    ]
    if not extracted["topics"]:
        missing_fields.append("topics")

    warnings: list[str] = []
    if missing_fields:
        warnings.append(
            f"Missing or unavailable fields ({', '.join(missing_fields)}) must be filled or confirmed before saving."
        )

    return {
        "extracted": extracted,
        "missing_fields": missing_fields,
        "extraction_warnings": warnings,
        "extraction_mode": extraction_mode,
        "status_message": status_message,
        "source_type": source_label,
        "source_filename": filename,
        "requires_confirmation": True,
        "saved": False,
        "disclaimer": EXTRACTION_DISCLAIMER,
    }
