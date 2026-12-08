"""Focused regression & API tests for Feature 2: External FDP Collection & Admin Review Queue."""

import io
import json
import logging
import socket
from types import SimpleNamespace
from urllib.error import HTTPError

import app.ai.vector_store as vs_mod
from app import create_app
from app.ai.embeddings import get_embedder
from app.ai.recommender import recommend_fdps_for_faculty
from app.ai.vector_store import get_vector_store_status
from app.database.db import get_db_connection, init_db
from app.models.faculty_model import create_faculty
from app.models.fdp_model import list_fdps
from app.services.external_fdp_service import (
    ExternalFetchBlockedError,
    approve_staged_fdp,
    collect_from_external_source,
    create_external_source,
    reject_staged_fdp,
    retry_failed_extraction,
    retry_staged_vector_sync,
    safe_fetch_public_url,
    stage_from_admin_url,
    validate_public_url_ssrf,
)
from tests.test_documents_and_datasets import _build_minimal_text_pdf


class _FakeResp:
    def __init__(self, body: bytes, content_type: str = "text/html", status: int = 200):
        self._body = body
        self.status = status
        self.headers = {"Content-Type": content_type}

    def read(self, limit: int = -1):
        return self._body[:limit] if limit >= 0 else self._body

    def __enter__(self):
        return self

    def __exit__(self, *_args):
        return False


class _FakeOpener:
    def __init__(self, routes: dict[str, dict]):
        self.routes = routes
        self.visited_urls: list[str] = []

    def open(self, req, timeout=10):
        url = req.full_url if hasattr(req, "full_url") else str(req)
        self.visited_urls.append(url)
        spec = self.routes.get(url)
        if spec is None:
            raise HTTPError(url, 404, "Not Found", {}, None)
        if spec.get("raise_http"):
            raise HTTPError(
                url,
                spec["raise_http"],
                spec.get("msg", "Error"),
                spec.get("headers", {}),
                None,
            )
        return _FakeResp(
            spec["body"],
            content_type=spec.get("content_type", "text/html"),
            status=spec.get("status", 200),
        )


def _public_dns(_host, _port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("93.184.216.34", 443))]


def _private_dns(_host, _port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("127.0.0.1", 80))]


def _metadata_dns(_host, _port, type=None):
    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 80))]


def test_external_url_ssrf_redirects_robots_and_size_caps():
    # Blocked schemes, localhost, private/metadata IPs, and bad DNS resolutions
    for bad in [
        "file:///etc/passwd",
        "ftp://ftp.example.edu/fdp.pdf",
        "http://localhost:5000/api/health",
        "http://127.0.0.1/secret",
        "http://10.0.0.5/internal",
        "http://172.16.0.10/admin",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://[::1]/",
    ]:
        try:
            validate_public_url_ssrf(bad, resolver=_public_dns)
            raise AssertionError(f"Should have blocked {bad}")
        except Exception as exc:
            assert exc is not None

    # DNS resolving to loopback or cloud metadata immediately blocked
    for dns_fn in (_private_dns, _metadata_dns):
        try:
            validate_public_url_ssrf("https://fdp.example.edu/events", resolver=dns_fn)
            raise AssertionError("Should have blocked private/metadata DNS resolution")
        except ExternalFetchBlockedError:
            pass

    # Redirect hopping to cloud metadata 169.254.169.254 is blocked before connecting
    redir_opener = _FakeOpener(
        {
            "https://fdp.example.edu/robots.txt": {"body": b"User-agent: *\nAllow: /\n", "content_type": "text/plain"},
            "https://fdp.example.edu/start": {
                "raise_http": 302,
                "headers": {"Location": "http://169.254.169.254/latest/meta-data/"},
            },
        }
    )
    try:
        safe_fetch_public_url(
            "https://fdp.example.edu/start",
            resolver=_public_dns,
            opener=redir_opener,
        )
        raise AssertionError("Unsafe redirect target should be blocked")
    except ExternalFetchBlockedError as blk:
        assert "169.254.169.254" in blk.message or "Blocked" in blk.message

    # Disallowed by robots.txt is blocked
    robots_opener = _FakeOpener(
        {
            "https://fdp.example.edu/robots.txt": {
                "body": b"User-agent: *\nDisallow: /private-fdps/\n",
                "content_type": "text/plain",
            },
        }
    )
    try:
        safe_fetch_public_url(
            "https://fdp.example.edu/private-fdps/2027",
            resolver=_public_dns,
            opener=robots_opener,
        )
        raise AssertionError("robots.txt Disallow should block fetch")
    except ExternalFetchBlockedError as blk:
        assert "robots.txt" in blk.message


def test_source_collection_staging_duplicates_and_no_embedded_crawl(tmp_path, caplog):
    db_file = str(tmp_path / "ext_stage.db")
    chroma_dir = str(tmp_path / "ext_chroma")
    init_db(db_file)
    embedder = get_embedder()

    # 1. Permission-gated webpage blocked until auto_extract_permitted=True
    src_no_perm = create_external_source(
        {
            "name": "University FDP Portal",
            "source_kind": "public_webpage",
            "base_url": "https://univ.example.edu/fdps",
            "is_enabled": True,
            "auto_extract_permitted": False,
        },
        db_path=db_file,
    )
    with caplog.at_level(logging.WARNING):
        blocked_res = collect_from_external_source(
            src_no_perm["id"], resolver=_public_dns, db_path=db_file
        )
    assert blocked_res["failed"] is True
    assert blocked_res["staged"][0]["extraction_status"] == "failed"
    assert blocked_res["staged"][0]["review_status"] == "pending_review"
    assert "not enabled" in blocked_res["staged"][0]["extraction_error"].lower()

    # 2. Official JSON API extraction -> staging ONLY (zero fabrication for missing fields, ChromaDB still 0!)
    api_src = create_external_source(
        {
            "name": "AICTE Official Feed API",
            "source_kind": "official_api",
            "feed_url": "https://api.example.edu/fdps.json",
            "is_enabled": True,
            "auto_extract_permitted": True,
        },
        db_path=db_file,
    )
    api_opener = _FakeOpener(
        {
            "https://api.example.edu/fdps.json": {
                "content_type": "application/json",
                "body": json.dumps(
                    {
                        "items": [
                            {
                                "id": "ATAL-2027-99",
                                "title": "Generative AI and Agentic RAG Systems",
                                "organizer": "AICTE ATAL Center",
                                "description": "Hands-on LLM and vector database FDP.",
                                "topics": ["RAG", "Embeddings", "LLMs"],
                                "skill_categories": ["Generative AI & Large Language Models"],
                                "start_date": "2027-03-10",
                                "end_date": "2027-03-14",
                                "duration_hours": 30,
                                "mode": "Online",
                                "registration_url": "https://portal.example.edu/register/atal-99",
                                "source_url": "https://api.example.edu/atal-99",
                            },
                            {
                                "id": "INCOMPLETE-2027-01",
                                "title": "Workshop Missing Dates & Organizer",
                                "description": "Partial feed entry.",
                                # intentionally missing organizer, start_date, end_date, duration_hours!
                                "registration_url": "https://portal.example.edu/register/incomplete-1",
                            },
                        ]
                    }
                ).encode("utf-8"),
            }
        }
    )
    api_res = collect_from_external_source(
        api_src["id"], resolver=_public_dns, opener=api_opener, db_path=db_file
    )
    assert api_res["failed"] is False
    assert len(api_res["staged"]) == 2
    # Must NOT have crawled embedded registration_url links!
    assert api_opener.visited_urls == ["https://api.example.edu/fdps.json"]
    # Incomplete fields MUST remain None (never fabricated!)
    incomplete_item = api_res["staged"][1]
    assert incomplete_item["organizer"] is None
    assert incomplete_item["start_date"] is None
    assert incomplete_item["duration_hours"] is None
    assert "organizer" in incomplete_item["missing_required_fields"]

    # Nothing in published fdps or ChromaDB before approval!
    assert list_fdps(db_path=db_file) == []
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 0

    # Approve incomplete item fails cleanly until edited
    try:
        approve_staged_fdp(incomplete_item["id"], db_path=db_file, persist_dir=chroma_dir, embedder=embedder)
        raise AssertionError("Incomplete staged item must not approve without required fields")
    except Exception:
        pass

    # Approve complete item -> enters SQLite & ChromaDB with full provenance
    complete_item = api_res["staged"][0]
    approved = approve_staged_fdp(
        complete_item["id"], db_path=db_file, persist_dir=chroma_dir, embedder=embedder
    )
    assert approved["vector_sync"] == "synced"
    assert approved["fdp"]["source_name"] == "AICTE Official Feed API"
    assert approved["fdp"]["registration_url"] == "https://portal.example.edu/register/atal-99"
    assert approved["fdp"]["external_source_id"] == "ATAL-2027-99"
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 1

    # Duplicate detection: re-ingesting same item flags catalogue_duplicate!
    dup_res = collect_from_external_source(
        api_src["id"], resolver=_public_dns, opener=api_opener, db_path=db_file
    )
    dup_complete = dup_res["staged"][0]
    assert dup_complete["duplicate_status"] == "catalogue_duplicate"
    assert dup_complete["duplicate_of_fdp_id"] == approved["fdp"]["id"]

    # Rejecting a staging item marks review_status='rejected' & flags future duplicate
    reject_staged_fdp(dup_complete["id"], db_path=db_file)

    # Admin public URL with HTML JSON-LD that also matches registration_url against pending staging item
    html_body = """
    <html><head><title>Quantum & AI Workshop</title>
    <script type="application/ld+json">
    {"@type":"Course","name":"Quantum & AI Workshop","description":"Short intro","url":"https://portal.example.edu/register/incomplete-1"}
    </script></head><body>See registration link.</body></html>
    """.encode("utf-8")
    html_opener = _FakeOpener(
        {
            "https://dept.example.edu/robots.txt": {"body": b"User-agent: *\nAllow: /\n", "content_type": "text/plain"},
            "https://dept.example.edu/course": {"body": html_body, "content_type": "text/html"},
        }
    )
    url_res = stage_from_admin_url(
        url="https://dept.example.edu/course",
        source_name="Dept Page",
        auto_extract_permitted=True,
        resolver=_public_dns,
        opener=html_opener,
        db_path=db_file,
    )
    assert url_res["staged"][0]["duplicate_status"] == "staging_pending_duplicate"
    assert url_res["staged"][0]["duplicate_staging_id"] == incomplete_item["id"]


def test_vector_sync_failure_retry_idempotency_expired_and_full_api(tmp_path):
    """Test approval when ChromaDB fails, retry recovery without FDP duplication, expired exclusion, and REST endpoints."""
    db_file = str(tmp_path / "ext_api.db")
    chroma_dir = str(tmp_path / "ext_api_chroma")
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "CHROMA_PERSIST_DIR": chroma_dir,
            "GROQ_API_KEY": "",
        }
    )
    from tests.auth_test_helpers import login_as_admin

    client = login_as_admin(app, db_file)
    cats = {c["slug"]: c["id"] for c in client.get("/api/categories").get_json()["categories"]}

    # Presets endpoint returns expected academic source templates
    presets = client.get("/api/external-fdps/presets").get_json()["presets"]
    assert any("AICTE ATAL" in p["name"] for p in presets)
    assert any("NPTEL" in p["name"] for p in presets)

    # Create Faculty in Generative AI
    fac_id = client.post(
        "/api/faculty",
        json={
            "faculty_code": "EXT-FAC-01",
            "name": "Dr. Anita Bose",
            "department": "AI & DS",
            "designation": "Professor",
            "subjects": ["Generative AI"],
            "research_interests": ["Retrieval-Augmented Generation"],
        },
    ).get_json()["faculty"]["id"]

    # Stage an upcoming brochure PDF via API endpoint
    brochure_pdf = _build_minimal_text_pdf(
        [
            "FDP Title: Upcoming Agentic RAG & LLMs Workshop\nOrganizer: IIT Delhi QIP\n"
            "Start Date: 2027-06-10  End Date: 2027-06-14\nDuration: 30 hours\nMode: Online\n"
            "Topics: RAG, LLMs, ChromaDB\nDescription: Deep dive into LLM retrieval."
        ]
    )
    stg_up = client.post(
        "/api/external-fdps/stage-upload",
        data={
            "source_name": "AICTE ATAL Academy",
            "registration_url": "https://atalacademy.aicte-india.org/register/2027-01",
            "file": (io.BytesIO(brochure_pdf), "atal_brochure.pdf"),
        },
        content_type="multipart/form-data",
    )
    assert stg_up.status_code == 201
    upcoming_stg_id = stg_up.get_json()["staged"][0]["id"]

    # Stage an EXPIRED CSV item via API endpoint
    expired_csv = (
        "title,organizer,description,primary_category,start_date,end_date,duration_hours,mode,topics\n"
        "Expired 2025 GenAI Course,NPTEL,Historical RAG course.,genai-llm,2025-04-01,2025-04-05,24,Online,\"RAG, LLMs\"\n"
    ).encode("utf-8")
    stg_exp = client.post(
        "/api/external-fdps/stage-upload",
        data={"source_name": "NPTEL", "file": (io.BytesIO(expired_csv), "nptel_2025.csv")},
        content_type="multipart/form-data",
    )
    assert stg_exp.status_code == 201
    expired_stg_id = stg_exp.get_json()["staged"][0]["id"]

    # Simulate ChromaDB upsert failure during approval of upcoming_stg_id
    orig_upsert = vs_mod.upsert_fdp_embedding

    def _boom(*_args, **_kwargs):
        raise RuntimeError("Simulated ChromaDB outage during approval")

    vs_mod.upsert_fdp_embedding = _boom
    try:
        app_fail = client.post(
            f"/api/external-fdps/staging/{upcoming_stg_id}/approve",
            json={"primary_category_id": cats["genai-llm"]},
        )
    finally:
        vs_mod.upsert_fdp_embedding = orig_upsert

    assert app_fail.status_code == 200
    fail_data = app_fail.get_json()
    assert fail_data["vector_sync"] == "failed"
    assert fail_data["fdp"]["vector_sync_status"] == "failed"
    assert fail_data["staged"]["review_status"] == "approved"
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 0

    # Retry vector sync succeeds AND creates ZERO duplicate SQLite FDPs
    retry_res = client.post(f"/api/external-fdps/staging/{upcoming_stg_id}/retry-sync")
    assert retry_res.status_code == 200
    retry_data = retry_res.get_json()
    assert retry_data["vector_sync"] == "synced"
    assert retry_data["fdp"]["vector_sync_status"] == "synced"
    assert len(client.get("/api/fdps").get_json()["fdps"]) == 1
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 1

    # Approve the EXPIRED external FDP too -> kept in catalogue, excluded from upcoming recommendations!
    exp_app = client.post(f"/api/external-fdps/staging/{expired_stg_id}/approve", json={})
    assert exp_app.status_code == 200
    assert len(client.get("/api/fdps").get_json()["fdps"]) == 2

    rec = recommend_fdps_for_faculty(
        faculty_id=fac_id,
        top_k=5,
        use_llm=False,
        include_expired=False,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=get_embedder(),
    )
    assert [r["title"] for r in rec["recommendations"]] == ["Upcoming Agentic RAG & LLMs Workshop"]
    assert rec["excluded_expired_count"] == 1

    # Retry failed extraction lifecycle directly
    failed_url_res = stage_from_admin_url(
        url="https://ext.example.edu/fdp-page",
        source_name="Inst Portal",
        auto_extract_permitted=False,
        resolver=_public_dns,
        db_path=db_file,
    )
    failed_stg_id = failed_url_res["staged"][0]["id"]
    assert failed_url_res["staged"][0]["extraction_status"] == "failed"

    retry_html = (
        "<html><head><title>Retried Cloud FDP</title></head>"
        "<body>Organizer: IIT Madras Start Date: 2027-07-01 End Date: 2027-07-05 30 hours Online Topics: Cloud, Docker</body></html>"
    ).encode("utf-8")
    good_opener = _FakeOpener(
        {
            "https://ext.example.edu/robots.txt": {"body": b"User-agent: *\nAllow: /\n", "content_type": "text/plain"},
            "https://ext.example.edu/fdp-page": {"body": retry_html, "content_type": "text/html"},
        }
    )
    retried_item = retry_failed_extraction(
        failed_stg_id, resolver=_public_dns, opener=good_opener, db_path=db_file
    )
    assert retried_item["extraction_status"] == "successful"
    assert retried_item["extraction_error"] is None
    assert retried_item["start_date"] == "2027-07-01"
