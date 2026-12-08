"""Groq Cloud API client for generating grounded FDP recommendation explanations."""

import json
import logging
import os
from typing import Any
import uuid

from groq import Groq

from app.ai.pii_sanitizer import scrub_free_text_for_llm
from app.config import Config
from app.runtime_config import get_runtime_config

logger = logging.getLogger(__name__)


class GroqUnavailableError(Exception):
    """Raised when Groq API is unconfigured, unreachable, or returns invalid output."""


def _resolve_groq_settings() -> tuple[str, str]:
    api_key = os.getenv("GROQ_API_KEY", Config.GROQ_API_KEY).strip()
    model = os.getenv("GROQ_MODEL", Config.GROQ_MODEL).strip() or "openai/gpt-oss-120b"
    runtime_cfg = get_runtime_config()
    if runtime_cfg:
        if "GROQ_API_KEY" in runtime_cfg:
            api_key = str(runtime_cfg.get("GROQ_API_KEY") or "").strip()
        if "GROQ_MODEL" in runtime_cfg:
            model = str(runtime_cfg.get("GROQ_MODEL") or model).strip() or model
        return api_key, model
    try:
        from flask import current_app, has_app_context

        if has_app_context():
            api_key = str(current_app.config.get("GROQ_API_KEY", api_key)).strip()
            model = str(current_app.config.get("GROQ_MODEL", model)).strip() or model
    except ImportError:
        pass
    return api_key, model


def build_groq_prompt_payload(
    faculty: dict,
    potential_gaps: list[dict],
    candidates: list[dict],
) -> str:
    """Build a strictly grounded, PII-scrubbed JSON context payload for Groq."""
    redact_tokens = [
        faculty.get("name"),
        faculty.get("email"),
        faculty.get("faculty_code"),
    ]
    anon_ref = f"req-faculty-{uuid.uuid4().hex[:8]}"

    grounded_context = {
        "faculty": {
            "anonymous_profile_ref": anon_ref,
            "department": scrub_free_text_for_llm(
                faculty.get("department"), redact_identifiers=redact_tokens
            ),
            "designation": scrub_free_text_for_llm(
                faculty.get("designation"), redact_identifiers=redact_tokens
            ),
            "qualifications": scrub_free_text_for_llm(
                faculty.get("qualifications"), redact_identifiers=redact_tokens
            ),
            "skills_summary": scrub_free_text_for_llm(
                faculty.get("skills_summary"), redact_identifiers=redact_tokens
            ),
            "experience_summary": scrub_free_text_for_llm(
                faculty.get("experience_summary"), redact_identifiers=redact_tokens
            ),
            "publications_summary": scrub_free_text_for_llm(
                faculty.get("publications_summary"), redact_identifiers=redact_tokens
            ),
            "subjects_taught": [
                s_clean
                for s in faculty.get("subjects", [])
                if (s_clean := scrub_free_text_for_llm(s.get("name"), redact_identifiers=redact_tokens))
            ],
            "research_interests": [
                r_clean
                for r in faculty.get("research_interests", [])
                if (r_clean := scrub_free_text_for_llm(r.get("name"), redact_identifiers=redact_tokens))
            ],
            "previously_attended_fdps": [
                a["fdp_title"] for a in faculty.get("attended_fdps", [])
            ],
        },
        "potential_fdp_coverage_gaps": [
            {
                "category": g["name"],
                "priority": g["gap_priority"],
                "reason": g["explanation"],
            }
            for g in potential_gaps
        ],
        "retrieved_catalogue_fdps": [
            {
                "fdp_id": c["fdp"]["id"],
                "fdp_code": c["fdp"]["fdp_code"],
                "title": c["fdp"]["title"],
                "primary_category": c["fdp"]["primary_category_name"],
                "topics": c["fdp"]["topics"],
                "description": c["fdp"]["description"],
                "organizer": c["fdp"]["organizer"],
                "start_date": c["fdp"]["start_date"],
                "hybrid_score": c["hybrid_score"],
                "semantic_similarity": c["semantic_similarity"],
                "primary_matched_gaps": c.get("primary_matched_gaps", []),
                "secondary_matched_gaps": c.get("secondary_matched_gaps", []),
            }
            for c in candidates
        ],
    }
    return json.dumps(grounded_context, indent=2)


def generate_groq_explanations(
    faculty: dict,
    potential_gaps: list[dict],
    candidates: list[dict],
    client: Any | None = None,
) -> dict[int, dict[str, Any]]:
    """Call Groq Cloud API to explain only the retrieved catalogue FDPs."""
    if not candidates:
        return {}

    api_key, model_name = _resolve_groq_settings()
    if client is None and not api_key:
        raise GroqUnavailableError(
            "GROQ_API_KEY is not configured in backend environment variables."
        )

    groq_client = client or Groq(api_key=api_key, timeout=25.0)
    system_prompt = (
        "You are an academic Faculty Development Program (FDP) advisor. "
        "Explain why each retrieved FDP from the provided catalogue is relevant for the faculty member. "
        "CRITICAL RULES:\n"
        "1. Recommend ONLY FDPs whose exact integer fdp_id appears in retrieved_catalogue_fdps.\n"
        "2. NEVER invent FDP IDs, titles, dates, organizers, or attendance records.\n"
        "3. Distinguish primary_matched_gaps (full category match) from secondary_matched_gaps (partial secondary topic overlap) and state the FDP's primary_category accurately.\n"
        "4. Frame uncovered areas respectfully as potential FDP coverage gaps, NEVER claiming the faculty lacks competence.\n"
        "5. Refer to the person neutrally as 'the faculty member' (or their department/designation); no personal contact PII is needed.\n"
        "6. Return valid JSON only with the schema:\n"
        '{"recommendations": [{"fdp_id": <int>, "why_recommended": "<2-3 clear sentences>", '
        '"alignment_highlights": ["<short point>", ...]}]}'
    )
    user_prompt = (
        "Generate grounded recommendation explanations for the retrieved FDPs below:\n\n"
        + build_groq_prompt_payload(faculty, potential_gaps, candidates)
    )

    try:
        completion = groq_client.chat.completions.create(
            model=model_name,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.2,
            max_tokens=1200,
            response_format={"type": "json_object"},
        )
        raw_content = completion.choices[0].message.content or ""
    except Exception as exc:
        logger.warning("Groq explanation call failed (%s); falling back.", type(exc).__name__)
        raise GroqUnavailableError(
            f"Groq API call failed: {type(exc).__name__}"
        ) from exc

    try:
        parsed = json.loads(raw_content)
        items = parsed.get("recommendations", [])
        if not isinstance(items, list):
            raise ValueError("Missing recommendations list in Groq JSON.")
    except Exception as exc:
        logger.warning("Groq explanation returned invalid JSON (%s).", type(exc).__name__)
        raise GroqUnavailableError("Groq returned invalid JSON structure.") from exc

    allowed_ids = {c["fdp"]["id"] for c in candidates}
    validated: dict[int, dict[str, Any]] = {}
    for item in items:
        if not isinstance(item, dict):
            continue
        raw_id = item.get("fdp_id")
        if isinstance(raw_id, bool) or raw_id is None:
            continue
        try:
            fdp_id = int(raw_id)
        except (TypeError, ValueError):
            continue
        # Reject any hallucinated ID not in retrieved SQLite candidates
        if fdp_id not in allowed_ids:
            continue
        why = str(item.get("why_recommended", "")).strip()
        highlights = item.get("alignment_highlights", [])
        if not isinstance(highlights, list):
            highlights = []
        highlights = [str(h).strip() for h in highlights if str(h).strip()][:4]
        if why:
            validated[fdp_id] = {
                "why_recommended": why,
                "alignment_highlights": highlights,
            }

    if not validated:
        raise GroqUnavailableError(
            "Groq response contained no valid explanations matching retrieved FDPs."
        )
    return validated
