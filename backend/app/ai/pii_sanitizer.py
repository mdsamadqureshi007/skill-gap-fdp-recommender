"""Shared PII sanitization helpers for AI-facing prompts (Groq payloads only).

SQLite records and local human-review extraction previews retain full fields;
these helpers ensure unnecessary personal information is removed before external
transmission to Groq.
"""

import re

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_LINKEDIN_URL_RE = re.compile(
    r"(?:https?://)?(?:[A-Za-z0-9-]+\.)?linkedin\.com/(?:in|pub|profile)/[^\s,;)>\"']+",
    re.IGNORECASE,
)

# ISO dates (YYYY-MM-DD, YYYY/MM/DD) and DD-MM-YYYY / DD/MM/YYYY must NOT match phone rules.
_DATE_TOKEN_RE = re.compile(
    r"^(?:\d{4}[-/]\d{1,2}[-/]\d{1,2}|\d{1,2}[-/]\d{1,2}[-/]\d{4})$"
)

# Genuine phone number patterns:
# 1. International +CC ... (at least 7 digits total after +)
# 2. Labelled phone/mobile/tel/fax/contact number
# 3. Parenthesized area code + number: (415) 555-0199
# 4. Indian mobile number (10 digits starting with 6-9, optional separator or 0 prefix)
# 5. STD landline: 0XX-XXXXXXXX
_PHONE_CANDIDATE_RE = re.compile(
    r"(?:"
    r"\+\d{1,3}(?:[\s.\-]?\(?\d{1,5}\)?){2,5}"
    r"|\(\d{2,5}\)[\s.\-]?\d{3,5}[\s.\-]?\d{3,5}"
    r"|\b0\d{2,4}[\s.\-]\d{6,8}\b"
    r"|\b(?:0)?[6-9]\d{4}[\s.\-]?\d{5}\b"
    r")"
)
_LABELED_PHONE_RE = re.compile(
    r"(?im)^(\s*(?:phone|mobile|mob|tel|telephone|contact(?:\s*(?:no|number))?|whatsapp|fax)\s*[:\-]\s*)(.+)$"
)
_LABELED_NAME_RE = re.compile(
    r"(?im)^(\s*(?:faculty\s+name|full\s+name|candidate\s+name|applicant\s+name|name)\s*[:\-]\s*)(.+)$"
)
_LABELED_ADDRESS_RE = re.compile(
    r"(?im)^(\s*(?:residential\s+|permanent\s+|home\s+|mailing\s+|correspondence\s+|current\s+)?address\s*[:\-]\s*)(.+)$"
)
_LABELED_DOB_RE = re.compile(
    r"(?im)^(\s*(?:dob|date\s+of\s+birth|birth\s+date|birthday)\s*[:\-]\s*)(.+)$"
)
_LABELED_PERSONAL_META_RE = re.compile(
    r"(?im)^(\s*(?:gender|marital\s+status|nationality|aadhaar|aadhar|pan(?:\s+card)?|passport(?:\s+no\.?)?|ssn)\s*[:\-]\s*)(.+)$"
)
_INLINE_ADDRESS_PIN_RE = re.compile(
    r"(?i)\b(?:flat|apt|apartment|house|door|plot|street|road|rd|lane|colony|nagar|residency|enclave|sector|block)\b"
    r"[^.\n;]{0,90}\b\d{5,6}\b"
)
_INLINE_LIVES_AT_RE = re.compile(
    r"(?i)\b(?:residing\s+at|lives?\s+at|resident\s+of)\s+[^.\n;]{4,90}"
)


def _replace_phone_match(match: re.Match[str]) -> str:
    candidate = match.group(0).strip()
    if _DATE_TOKEN_RE.match(candidate):
        return match.group(0)
    digits = re.sub(r"\D", "", candidate)
    if 7 <= len(digits) <= 15:
        return "[REDACTED_PHONE]"
    return match.group(0)


def scrub_resume_text_for_llm(
    text: str,
    extracted_name: str | None = None,
) -> str:
    """Redact personal identifiers from raw resume text before sending to Groq.

    Preserves academic information (departments, degrees/qualifications,
    subjects taught, technical skills, research interests, experience duration,
    and publication topics) as well as legitimate non-DOB ISO dates.
    """
    scrubbed = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    scrubbed = _LINKEDIN_URL_RE.sub("[REDACTED_LINKEDIN_URL]", scrubbed)
    scrubbed = _LABELED_NAME_RE.sub(r"\1[REDACTED_NAME]", scrubbed)
    scrubbed = _LABELED_ADDRESS_RE.sub(r"\1[REDACTED_ADDRESS]", scrubbed)
    scrubbed = _LABELED_DOB_RE.sub(r"\1[REDACTED_DOB]", scrubbed)
    scrubbed = _LABELED_PERSONAL_META_RE.sub(r"\1[REDACTED_PERSONAL_INFO]", scrubbed)
    scrubbed = _LABELED_PHONE_RE.sub(r"\1[REDACTED_PHONE]", scrubbed)
    scrubbed = _INLINE_ADDRESS_PIN_RE.sub("[REDACTED_ADDRESS]", scrubbed)
    scrubbed = _INLINE_LIVES_AT_RE.sub("[REDACTED_ADDRESS]", scrubbed)
    scrubbed = _PHONE_CANDIDATE_RE.sub(_replace_phone_match, scrubbed)

    if extracted_name:
        clean_name = extracted_name.strip()
        if len(clean_name) >= 3:
            scrubbed = re.sub(
                rf"(?i)\b{re.escape(clean_name)}\b",
                "[REDACTED_NAME]",
                scrubbed,
            )

    return scrubbed


def scrub_free_text_for_llm(
    value: str | None,
    redact_identifiers: list[str | None] | None = None,
) -> str | None:
    """Sanitize free-text academic summary fields before recommendation prompts."""
    if value is None:
        return None
    text = str(value).strip()
    if not text:
        return None

    scrubbed = _EMAIL_RE.sub("[REDACTED_EMAIL]", text)
    scrubbed = _LINKEDIN_URL_RE.sub("[REDACTED_LINKEDIN_URL]", scrubbed)
    scrubbed = _LABELED_ADDRESS_RE.sub(r"\1[REDACTED_ADDRESS]", scrubbed)
    scrubbed = _LABELED_DOB_RE.sub(r"\1[REDACTED_DOB]", scrubbed)
    scrubbed = _LABELED_PERSONAL_META_RE.sub(r"\1[REDACTED_PERSONAL_INFO]", scrubbed)
    scrubbed = _LABELED_PHONE_RE.sub(r"\1[REDACTED_PHONE]", scrubbed)
    scrubbed = _INLINE_ADDRESS_PIN_RE.sub("[REDACTED_ADDRESS]", scrubbed)
    scrubbed = _INLINE_LIVES_AT_RE.sub("[REDACTED_ADDRESS]", scrubbed)
    scrubbed = _PHONE_CANDIDATE_RE.sub(_replace_phone_match, scrubbed)

    for ident in redact_identifiers or []:
        if ident:
            token = str(ident).strip()
            if len(token) >= 3:
                scrubbed = re.sub(
                    rf"(?i)(?<!\w){re.escape(token)}(?!\w)",
                    "[REDACTED_IDENTIFIER]",
                    scrubbed,
                )

    return scrubbed
