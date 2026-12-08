"""Focused regression tests for Feature 1: Faculty LinkedIn Profile Integration."""

import io
import json
from types import SimpleNamespace
from urllib.error import HTTPError

from app import create_app
from app.ai.extractor import (
    extract_faculty_profile_preview,
    fetch_linkedin_oidc_userinfo,
    import_from_linkedin_url_preview,
)
from tests.test_documents_and_datasets import _build_minimal_text_pdf


class _SpyGroq:
    def __init__(self, payload: dict):
        self.payload = payload
        self.captured: list[str] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.captured.append(json.dumps(kwargs.get("messages", [])))
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.payload)))
            ]
        )


def test_linkedin_url_validation_and_crud(tmp_path):
    from tests.auth_test_helpers import login_as_admin

    db_file = str(tmp_path / "linkedin_crud.db")
    app = create_app({"TESTING": True, "DATABASE_PATH": db_file, "DISABLE_VECTOR_AUTO_SYNC": True})
    client = login_as_admin(app, db_file)

    # Reject invalid LinkedIn URLs
    for bad_url in [
        "javascript:alert(1)",
        "https://example.com/in/someone",
        "https://www.linkedin.com/company/openai",
        "not-a-url",
    ]:
        bad_res = client.post(
            "/api/faculty",
            json={
                "faculty_code": "LN-BAD",
                "name": "Prof. Bad Url",
                "department": "CSE",
                "designation": "Professor",
                "linkedin_url": bad_url,
            },
        )
        assert bad_res.status_code == 400
        assert "linkedin" in bad_res.get_json()["message"].lower()

    # Accept & normalize valid LinkedIn URL
    ok_res = client.post(
        "/api/faculty",
        json={
            "faculty_code": "LN-OK-01",
            "name": "Dr. Asha Nair",
            "email": "asha@college.edu",
            "department": "AI & DS",
            "designation": "Associate Professor",
            "linkedin_url": "http://linkedin.com/in/dr-asha-nair/",
            "subjects": ["Machine Learning"],
        },
    )
    assert ok_res.status_code == 201
    fac = ok_res.get_json()["faculty"]
    assert fac["linkedin_url"] == "https://www.linkedin.com/in/dr-asha-nair"

    # CSV export includes linkedin_url
    exp_csv = client.get("/api/datasets/export/faculty").get_data(as_text=True)
    assert "linkedin_url" in exp_csv
    assert "https://www.linkedin.com/in/dr-asha-nair" in exp_csv


def test_linkedin_pdf_upload_extraction_privacy_and_selective_merge(tmp_path):
    from tests.auth_test_helpers import login_as_admin

    db_file = str(tmp_path / "linkedin_merge.db")
    app = create_app({"TESTING": True, "DATABASE_PATH": db_file, "DISABLE_VECTOR_AUTO_SYNC": True})
    client = login_as_admin(app, db_file)

    # Pre-existing faculty member with curated data that must not be blindly overwritten
    seed_fac = client.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-MERGE-01",
            "name": "Dr. Vikram Patel",
            "email": "vikram.existing@univ.edu",
            "department": "Computer Science",
            "designation": "Associate Professor",
            "qualifications": "Ph.D. Distributed Systems (IIT Bombay)",
            "skills_summary": "Python, Docker",
            "subjects": ["Operating Systems", "Computer Networks"],
            "research_interests": ["Edge Computing"],
        },
    ).get_json()["faculty"]
    fac_id = seed_fac["id"]

    # Owner-downloaded LinkedIn Profile PDF (multi-page text stream)
    linkedin_pdf_bytes = _build_minimal_text_pdf(
        [
            (
                "Name: Dr. Vikram Patel\n"
                "Contact: www.linkedin.com/in/vikram-patel-phd\n"
                "Email: vikram.personal@gmail.com\n"
                "Phone: +91 98450-12345\n"
                "Address: Flat 12, HSR Layout, Bengaluru 560102\n"
                "Department: Computer Science\n"
                "Designation: Associate Professor"
            ),
            (
                "Top Skills\n"
                "Python, Kubernetes, Retrieval-Augmented Generation, PyTorch\n"
                "Education\n"
                "Ph.D. Distributed Systems; Postdoc Cloud Security\n"
                "Experience\n"
                "12 years teaching Operating Systems and Cloud Systems\n"
                "Publications\n"
                "IEEE TPDS 2025 paper on Serverless Edge Offloading\n"
                "Courses\n"
                "Distributed Systems, Cloud Computing\n"
                "Research Interests: Edge Computing, Cloud Native AI"
            ),
        ]
    )

    prev_res = client.post(
        "/api/documents/extract-faculty",
        data={
            "source_kind": "linkedin_pdf",
            "target_faculty_id": str(fac_id),
            "file": (io.BytesIO(linkedin_pdf_bytes), "Profile.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert prev_res.status_code == 200
    preview = prev_res.get_json()
    assert preview["saved"] is False
    assert preview["requires_confirmation"] is True
    assert preview["source_type"] == "linkedin_pdf_extracted"
    assert preview["extracted"]["linkedin_url"] == "https://www.linkedin.com/in/vikram-patel-phd"
    assert preview["extracted"]["email"] == "vikram.personal@gmail.com"
    assert isinstance(preview["field_comparison"], list)

    # Verify DB is STILL completely unchanged before user confirmation
    unchanged = client.get(f"/api/faculty/{fac_id}").get_json()["faculty"]
    assert unchanged["linkedin_url"] is None
    assert unchanged["publications_summary"] is None
    assert unchanged["email"] == "vikram.existing@univ.edu"

    # Reject merge without explicit confirmation
    unconfirmed = client.post(
        f"/api/faculty/{fac_id}/confirm-merge",
        json={
            "confirmed": False,
            "selected_fields": ["linkedin_url"],
            "values": {"linkedin_url": "https://www.linkedin.com/in/vikram-patel-phd"},
        },
    )
    assert unconfirmed.status_code == 400

    # Confirm selective update for ONLY linkedin_url and publications_summary (edited by user)
    merge_res = client.post(
        f"/api/faculty/{fac_id}/confirm-merge",
        json={
            "confirmed": True,
            "selected_fields": ["linkedin_url", "publications_summary"],
            "values": {
                "linkedin_url": "https://www.linkedin.com/in/vikram-patel-phd",
                "publications_summary": "IEEE TPDS 2025 (verified)",
            },
            "source_type": "linkedin_pdf_extracted",
            "source_filename": "Profile.pdf",
        },
    )
    assert merge_res.status_code == 200
    merged = merge_res.get_json()["faculty"]
    assert merged["linkedin_url"] == "https://www.linkedin.com/in/vikram-patel-phd"
    assert merged["publications_summary"] == "IEEE TPDS 2025 (verified)"
    # Unselected existing fields preserved 100%!
    assert merged["email"] == "vikram.existing@univ.edu"
    assert merged["qualifications"] == "Ph.D. Distributed Systems (IIT Bombay)"
    assert [s["name"] for s in merged["subjects"]] == ["Computer Networks", "Operating Systems"]
    assert len(merged["profile_updates"]) == 1
    assert merged["profile_updates"][0]["updated_fields"] == [
        "linkedin_url",
        "publications_summary",
    ]

    # Verify Groq prompt sanitization during LinkedIn PDF extraction
    spy = _SpyGroq(
        {
            "name": "[REDACTED_NAME]",
            "email": None,
            "department": "CSE",
            "designation": "Professor",
            "qualifications": "Ph.D. CS",
            "subjects_taught": ["Machine Learning"],
            "technical_skills": ["Python"],
            "research_interests": ["AI"],
            "experience_summary": "10 years teaching ML",
            "publications_summary": "3 IEEE papers",
            "previous_fdps_attended": [],
        }
    )
    scrub_preview = extract_faculty_profile_preview(
        text=(
            "Name: Dr. Meera Subramanian\n"
            "www.linkedin.com/in/meera-sub\n"
            "Email: meera.sub@univ.edu\n"
            "Phone: +91 98111-22334\n"
            "Address: 18 Anna Nagar, Chennai 600040\n"
            "Qualifications: Ph.D. CS\n"
            "Subjects Taught: Machine Learning"
        ),
        source_label="linkedin_pdf_extracted",
        db_path=db_file,
        groq_client=spy,
    )
    sent = spy.captured[0]
    for pii in ["Dr. Meera Subramanian", "meera-sub", "meera.sub@univ.edu", "98111", "600040", "Anna Nagar"]:
        assert pii not in sent
    assert scrub_preview["extracted"]["name"] == "Dr. Meera Subramanian"
    assert scrub_preview["extracted"]["linkedin_url"] == "https://www.linkedin.com/in/meera-sub"


def test_import_from_linkedin_url_unavailable_api_oidc_and_pdf_fallback(tmp_path):
    """Test URL import: rejects invalid URLs, avoids scraping, supports OIDC /v2/userinfo, and guides PDF fallback."""
    from tests.auth_test_helpers import login_as_admin

    db_file = str(tmp_path / "linkedin_url_import.db")
    app = create_app({"TESTING": True, "DATABASE_PATH": db_file, "DISABLE_VECTOR_AUTO_SYNC": True})
    client = login_as_admin(app, db_file)

    fac = client.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-LN-02",
            "name": "Dr. Priya S",
            "email": "priya@college.edu",
            "department": "CSE",
            "designation": "Professor",
            "qualifications": "Ph.D. AI",
            "subjects": ["Machine Learning"],
            "research_interests": ["Explainable AI"],
        },
    ).get_json()["faculty"]
    fid = fac["id"]

    # 1. Reject invalid LinkedIn URL via endpoint
    bad_url = client.post(
        "/api/documents/import-linkedin-url",
        json={"linkedin_url": "https://notlinkedin.com/in/user"},
    )
    assert bad_url.status_code == 400

    # 2. Valid URL when authorized API is unavailable -> never scrapes, never fabricates fields, suggests PDF fallback
    res = client.post(
        "/api/documents/import-linkedin-url",
        json={
            "linkedin_url": "http://linkedin.com/in/dr-priya-s/",
            "target_faculty_id": fid,
        },
    )
    assert res.status_code == 200
    data = res.get_json()
    assert data["saved"] is False
    assert data["requires_confirmation"] is True
    assert data["authorized_api_available"] is False
    assert data["retrieval_status"] == "manual_pdf_required"
    assert data["extracted"]["linkedin_url"] == "https://www.linkedin.com/in/dr-priya-s"
    assert data["extracted"]["name"] is None
    assert data["extracted"]["qualifications"] is None
    assert data["extracted"]["subjects_taught"] == []
    assert "Save to PDF" in data["fallback_instructions"]
    assert isinstance(data["field_comparison"], list)

    # DB stays completely unmodified until confirmed
    unchanged = client.get(f"/api/faculty/{fid}").get_json()["faculty"]
    assert unchanged["linkedin_url"] is None

    # Confirm merging ONLY linkedin_url while keeping existing fields intact + recording audit history
    merge_url_res = client.post(
        f"/api/faculty/{fid}/confirm-merge",
        json={
            "confirmed": True,
            "selected_fields": ["linkedin_url"],
            "values": {"linkedin_url": data["extracted"]["linkedin_url"]},
            "source_type": "linkedin_url_imported",
        },
    )
    assert merge_url_res.status_code == 200
    updated_fac = merge_url_res.get_json()["faculty"]
    assert updated_fac["linkedin_url"] == "https://www.linkedin.com/in/dr-priya-s"
    assert updated_fac["qualifications"] == "Ph.D. AI"
    assert [s["name"] for s in updated_fac["subjects"]] == ["Machine Learning"]
    assert updated_fac["profile_updates"][0]["source_type"] == "linkedin_url_imported"

    # 3. Permitted LinkedIn OIDC (/v2/userinfo) test with fake authorized Bearer response
    class _OidcOpener:
        def open(self, req, timeout=8):
            assert req.full_url == "https://api.linkedin.com/v2/userinfo"
            assert req.get_header("Authorization") == "Bearer valid-oidc-token"
            return io.BytesIO(
                json.dumps({"sub": "abc123", "name": "Dr. Priya S (OIDC)", "email": "priya@college.edu"}).encode("utf-8")
            )

    oidc_info = fetch_linkedin_oidc_userinfo("valid-oidc-token", opener=_OidcOpener())
    assert oidc_info == {"name": "Dr. Priya S (OIDC)", "email": "priya@college.edu"}

    oidc_preview = import_from_linkedin_url_preview(
        linkedin_url="https://www.linkedin.com/in/dr-priya-s",
        oidc_fetcher=lambda _u: oidc_info,
        db_path=db_file,
    )
    assert oidc_preview["authorized_api_available"] is True
    assert oidc_preview["retrieval_status"] == "oidc_basic_identity_only"
    assert oidc_preview["extracted"]["name"] == "Dr. Priya S (OIDC)"
    assert oidc_preview["extracted"]["email"] == "priya@college.edu"
    # OIDC still never fabricates unreturned academic fields
    assert oidc_preview["extracted"]["qualifications"] is None
    assert oidc_preview["extracted"]["subjects_taught"] == []

    # 4. Rejected OIDC token (HTTP 401) falls back cleanly to manual PDF instructions
    def _unauth_oidc(_u):
        raise HTTPError("https://api.linkedin.com/v2/userinfo", 401, "Unauthorized", {}, None)

    fallback_preview = import_from_linkedin_url_preview(
        linkedin_url="https://www.linkedin.com/in/dr-priya-s",
        oidc_fetcher=_unauth_oidc,
        db_path=db_file,
    )
    assert fallback_preview["authorized_api_available"] is False
    assert fallback_preview["retrieval_status"] == "manual_pdf_required"
    assert "Save to PDF" in fallback_preview["fallback_instructions"]

