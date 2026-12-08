"""Phase 1 regression tests for RAG retrieval, sync repair, expiry, taxonomy, CSV, PII, and security."""

import csv
import io
import json
import logging
import threading
from types import SimpleNamespace

import app.ai.recommender as rec_mod
from app import create_app
from app.ai.embeddings import get_embedder
from app.ai.extractor import extract_faculty_profile_preview
from app.ai.groq_client import build_groq_prompt_payload
from app.ai.recommender import recommend_fdps_for_faculty
from app.ai.vector_store import (
    delete_fdp_embedding,
    get_persist_dir_lock,
    get_vector_store_status,
    reindex_all_fdps,
)
from app.database.db import get_db_connection, init_db
from app.models.attendance_model import create_attendance
from app.models.faculty_model import backfill_missing_item_categories, create_faculty
from app.models.fdp_model import create_fdp, list_fdps
from app.services.dataset_service import _sanitize_csv_cell


class _CapturingGroqClient:
    def __init__(self, payload: dict):
        self.payload = payload
        self.captured_prompts: list[str] = []
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **kwargs):
        self.captured_prompts.append(json.dumps(kwargs.get("messages", [])))
        return SimpleNamespace(
            choices=[
                SimpleNamespace(message=SimpleNamespace(content=json.dumps(self.payload)))
            ]
        )


def _cat_map(db_path: str) -> dict[str, int]:
    conn = get_db_connection(db_path)
    try:
        return {
            r["slug"]: r["id"]
            for r in conn.execute("SELECT id, slug FROM skill_categories").fetchall()
        }
    finally:
        conn.close()


def test_attended_fdps_do_not_hide_unattended_recommendations(tmp_path):
    """Regression: >12 attended top-matching FDPs must not exhaust top_k before unattended FDPs."""
    db_file = str(tmp_path / "attended_window.db")
    chroma_dir = str(tmp_path / "chroma_window")
    init_db(db_file)
    cats = _cat_map(db_file)
    embedder = get_embedder()

    fac = create_faculty(
        {
            "faculty_code": "FAC-WIN-01",
            "name": "Dr. Window Check",
            "department": "CSE",
            "designation": "Professor",
            "subjects": ["Generative AI"],
            "research_interests": ["Retrieval-Augmented Generation"],
        },
        db_path=db_file,
    )

    # Create 14 closely matching GenAI FDPs (all attended) + 1 unattended upcoming GenAI FDP
    attended_ids = []
    for i in range(1, 15):
        fdp = create_fdp(
            {
                "fdp_code": f"ATT-FDP-{i:02d}",
                "title": f"Generative AI and RAG Systems Series {i}",
                "description": "Deep training in Retrieval-Augmented Generation and LLM prompts.",
                "primary_category_id": cats["genai-llm"],
                "secondary_category_ids": [],
                "organizer": "IIT Academy",
                "start_date": "2027-01-10",
                "end_date": "2027-01-14",
                "duration_hours": 30,
                "mode": "Online",
                "topics": "Generative AI, RAG, LLMs, prompts",
            },
            db_path=db_file,
        )
        attended_ids.append(fdp["id"])
        create_attendance(
            {
                "faculty_id": fac["id"],
                "fdp_id": fdp["id"],
                "attended_date": "2026-01-15",
                "completion_status": "Certified",
            },
            db_path=db_file,
        )

    target = create_fdp(
        {
            "fdp_code": "UNATTENDED-FDP-15",
            "title": "Applied Embeddings and Vector Search for Academic Courses",
            "description": "Workshop covering dense vector search and course integration.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [cats["ai-ml"]],
            "organizer": "NIT Academy",
            "start_date": "2027-03-01",
            "end_date": "2027-03-05",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "Embeddings, vector search, LLM teaching",
        },
        db_path=db_file,
    )

    reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)

    res = recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=3,
        use_llm=False,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
    )
    rec_ids = [r["fdp_id"] for r in res["recommendations"]]
    assert target["id"] in rec_ids
    assert all(fid not in attended_ids for fid in rec_ids)


def test_partial_chromadb_desync_detected_and_repaired(tmp_path):
    """Regression: partial SQLite-Chroma mismatch is flagged and auto-healed before RAG."""
    db_file = str(tmp_path / "sync_repair.db")
    chroma_dir = str(tmp_path / "chroma_sync")
    init_db(db_file)
    cats = _cat_map(db_file)
    embedder = get_embedder()

    fac = create_faculty(
        {
            "faculty_code": "FAC-SYNC-01",
            "name": "Prof. Sync Test",
            "department": "CSE",
            "designation": "Assistant Professor",
            "subjects": ["Cloud Computing"],
            "research_interests": ["Kubernetes"],
        },
        db_path=db_file,
    )

    fdp1 = create_fdp(
        {
            "fdp_code": "SYNC-01",
            "title": "Docker Foundations",
            "description": "Containers in academic labs.",
            "primary_category_id": cats["cloud-devops"],
            "secondary_category_ids": [],
            "organizer": "AICTE",
            "start_date": "2027-04-01",
            "end_date": "2027-04-05",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "Docker, Linux containers",
        },
        db_path=db_file,
    )
    fdp2 = create_fdp(
        {
            "fdp_code": "SYNC-02",
            "title": "Kubernetes Production Clusters",
            "description": "Container orchestration and cloud-native deployments.",
            "primary_category_id": cats["cloud-devops"],
            "secondary_category_ids": [],
            "organizer": "IIT Madras",
            "start_date": "2027-05-10",
            "end_date": "2027-05-14",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "Kubernetes, cloud orchestration",
        },
        db_path=db_file,
    )

    reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)
    # Simulate partial vector loss: delete only fdp2's vector while SQLite still has 2 rows
    delete_fdp_embedding(fdp2["id"], persist_dir=chroma_dir)

    mid_status = get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)
    assert mid_status["sql_fdp_count"] == 2
    assert mid_status["vector_count"] == 1
    assert mid_status["missing_count"] == 1
    assert mid_status["is_synced"] is False

    # Recommender auto-heals partial desync and recovers fdp2 cleanly
    res = recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=5,
        use_llm=False,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
    )
    repaired_status = get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)
    assert repaired_status["is_synced"] is True
    assert repaired_status["vector_count"] == 2
    assert repaired_status["missing_count"] == 0
    returned_codes = {r["fdp_code"] for r in res["recommendations"]}
    assert {"SYNC-01", "SYNC-02"} == returned_codes


def test_expired_primary_secondary_attended_and_profile_fields(tmp_path):
    """Regression: expired exclusion, historical preservation, primary vs secondary, & qualifications/publications."""
    db_file = str(tmp_path / "expiry_and_fields.db")
    chroma_dir = str(tmp_path / "chroma_expiry")
    init_db(db_file)
    cats = _cat_map(db_file)
    embedder = get_embedder()

    fac = create_faculty(
        {
            "faculty_code": "FAC-PROF-01",
            "name": "Dr. Academic Fields",
            "department": "AI & DS",
            "designation": "Associate Professor",
            "qualifications": "Ph.D. in Federated Transformer Systems",
            "publications_summary": "IEEE papers on GraphRAG ontologies and vector retrieval",
            "subjects": ["Database Management Systems"],
            "research_interests": ["Retrieval-Augmented Generation"],
        },
        db_path=db_file,
    )

    # 1. Expired GenAI FDP -> excluded by default, preserved in catalogue
    create_fdp(
        {
            "fdp_code": "EXP-GENAI-01",
            "title": "Past Generative AI Workshop 2025",
            "description": "Completed RAG and LLM program.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [],
            "organizer": "Past Org",
            "start_date": "2025-10-01",
            "end_date": "2025-10-05",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "RAG, LLMs",
        },
        db_path=db_file,
    )

    # 2. Attended upcoming FDP -> excluded even when upcoming
    att_fdp = create_fdp(
        {
            "fdp_code": "ATT-UPCOMING-01",
            "title": "Database Optimization Sprint",
            "description": "DBMS indexing and SQL query plans.",
            "primary_category_id": cats["data-eng"],
            "secondary_category_ids": [],
            "organizer": "SQL Lab",
            "start_date": "2027-02-01",
            "end_date": "2027-02-05",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "SQL, DBMS",
        },
        db_path=db_file,
    )
    create_attendance(
        {
            "faculty_id": fac["id"],
            "fdp_id": att_fdp["id"],
            "attended_date": "2026-11-20",
            "completion_status": "Certified",
        },
        db_path=db_file,
    )

    # 3. Upcoming primary GenAI FDP (full primary gap coverage)
    create_fdp(
        {
            "fdp_code": "UP-PRIMARY-01",
            "title": "Federated Transformer Systems and RAG",
            "description": "Federated transformers and RAG pipelines.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [],
            "organizer": "AI Cell",
            "start_date": "2027-03-10",
            "end_date": "2027-03-14",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "Federated Transformer Systems, RAG, LLM",
        },
        db_path=db_file,
    )

    # 4. Upcoming secondary-only GenAI FDP (primary is data-eng, secondary is genai-llm)
    create_fdp(
        {
            "fdp_code": "UP-SECONDARY-01",
            "title": "GraphRAG Ontologies in Big Data Platforms",
            "description": "Big data graphs paired with GraphRAG.",
            "primary_category_id": cats["data-eng"],
            "secondary_category_ids": [cats["genai-llm"]],
            "organizer": "Data Cell",
            "start_date": "2027-04-10",
            "end_date": "2027-04-14",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "GraphRAG, ontologies, Spark",
        },
        db_path=db_file,
    )

    reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)

    # Historical record stays in catalogue
    all_catalogue = list_fdps(db_path=db_file)
    assert len(all_catalogue) == 4
    assert any(f["fdp_code"] == "EXP-GENAI-01" and f["is_expired"] for f in all_catalogue)

    upcoming_res = recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=5,
        use_llm=False,
        include_expired=False,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
    )
    assert "Ph.D. in Federated Transformer Systems" in upcoming_res["retrieval_query"]
    assert "GraphRAG ontologies" in upcoming_res["retrieval_query"]
    assert upcoming_res["excluded_expired_count"] == 1

    rec_codes = [r["fdp_code"] for r in upcoming_res["recommendations"]]
    assert rec_codes == ["UP-PRIMARY-01", "UP-SECONDARY-01"]
    assert "EXP-GENAI-01" not in rec_codes
    assert "ATT-UPCOMING-01" not in rec_codes

    # Verify primary vs secondary distinction
    prim_rec, sec_rec = upcoming_res["recommendations"]
    assert prim_rec["primary_matched_gaps"] == ["Generative AI & Large Language Models"]
    assert sec_rec["primary_matched_gaps"] == []
    assert sec_rec["secondary_matched_gaps"] == ["Generative AI & Large Language Models"]
    assert "federated" in prim_rec["matched_profile_terms"]
    assert "graphrag" in sec_rec["matched_profile_terms"]

    # When explicitly requested, historical expired FDP becomes visible too
    hist_res = recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=5,
        use_llm=False,
        include_expired=True,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
    )
    hist_codes = {r["fdp_code"] for r in hist_res["recommendations"]}
    assert "EXP-GENAI-01" in hist_codes


def test_stale_null_category_backfill_preserves_existing_mappings(tmp_path):
    """Regression: backfill repairs NULL categories without altering existing mapped rows."""
    db_file = str(tmp_path / "backfill.db")
    init_db(db_file)
    cats = _cat_map(db_file)

    conn = get_db_connection(db_file)
    try:
        # Legacy NULL subject + existing explicitly mapped subject
        conn.execute(
            "INSERT INTO subjects (name, department, category_id) VALUES (?, ?, NULL)",
            ("Python Programming", "CSE"),
        )
        conn.execute(
            "INSERT INTO subjects (name, department, category_id) VALUES (?, ?, ?)",
            ("Custom Quantum Seminar", "Physics", cats["pedagogy-obe"]),
        )
        conn.execute(
            "INSERT INTO research_interests (name, category_id) VALUES (?, NULL)",
            ("Natural Language Processing",),
        )
        conn.commit()
    finally:
        conn.close()

    summary = backfill_missing_item_categories(db_path=db_file)
    assert summary["updated_subjects"] == 1
    assert summary["updated_research_interests"] == 1

    conn = get_db_connection(db_file)
    try:
        py_cat = conn.execute(
            "SELECT category_id FROM subjects WHERE name = 'Python Programming'"
        ).fetchone()["category_id"]
        custom_cat = conn.execute(
            "SELECT category_id FROM subjects WHERE name = 'Custom Quantum Seminar'"
        ).fetchone()["category_id"]
        nlp_cat = conn.execute(
            "SELECT category_id FROM research_interests WHERE name = 'Natural Language Processing'"
        ).fetchone()["category_id"]
        assert py_cat == cats["data-eng"]
        assert custom_cat == cats["pedagogy-obe"]
        assert nlp_cat == cats["genai-llm"]
    finally:
        conn.close()


def test_csv_formula_injection_and_fdp_secondary_roundtrip(tmp_path):
    """Regression: CSV export sanitizes formulas and preserves secondary_categories across export/re-import."""
    from tests.auth_test_helpers import login_as_admin

    db_src = str(tmp_path / "src.db")
    app_src = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_src,
            "DISABLE_VECTOR_AUTO_SYNC": True,
        }
    )
    c_src = login_as_admin(app_src, db_src)
    cats = _cat_map(db_src)

    # Create faculty with formula injection strings
    c_src.post(
        "/api/faculty",
        json={
            "faculty_code": "FAC-INJ-01",
            "name": "=CMD|' /C calc'!A0",
            "department": "+CSE",
            "designation": "-Professor",
            "skills_summary": "@SQL",
        },
    )
    # Create FDP with primary + secondary categories
    c_src.post(
        "/api/fdps",
        json={
            "fdp_code": "RT-FDP-01",
            "title": "Roundtrip AI Security Workshop",
            "description": "Combining GenAI and Cybersecurity.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [cats["cybersecurity"]],
            "organizer": "AICTE Lab",
            "start_date": "2027-06-01",
            "end_date": "2027-06-05",
            "duration_hours": 30,
            "mode": "Hybrid",
            "topics": "LLMs, Zero Trust",
        },
    )

    # Verify faculty CSV export escapes formula triggers
    fac_csv_res = c_src.get("/api/datasets/export/faculty")
    assert fac_csv_res.status_code == 200
    fac_rows = list(csv.DictReader(io.StringIO(fac_csv_res.get_data(as_text=True))))
    assert fac_rows[0]["name"].startswith("'=")
    assert fac_rows[0]["department"].startswith("'+")
    assert fac_rows[0]["designation"].startswith("'-")
    assert fac_rows[0]["skills_summary"].startswith("'@")

    # Export FDPs CSV and re-import into a brand-new DB
    fdp_csv_bytes = c_src.get("/api/datasets/export/fdps").get_data()

    db_dst = str(tmp_path / "dst.db")
    app_dst = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_dst,
            "DISABLE_VECTOR_AUTO_SYNC": True,
        }
    )
    c_dst = login_as_admin(app_dst, db_dst)
    prev = c_dst.post(
        "/api/datasets/preview",
        data={"dataset_type": "fdps", "file": (io.BytesIO(fdp_csv_bytes), "exported_fdps.csv")},
        content_type="multipart/form-data",
    ).get_json()
    assert "secondary_categories" in prev["columns"]
    assert prev["suggested_mapping"].get("secondary_categories") == "secondary_categories"

    imp = c_dst.post(
        "/api/datasets/import",
        json={
            "dataset_type": "fdps",
            "rows": prev["rows"],
            "column_mapping": prev["suggested_mapping"],
            "filename": "exported_fdps.csv",
            "file_format": "csv",
        },
    ).get_json()
    assert imp["imported_count"] == 1

    reimported = c_dst.get("/api/fdps").get_json()["fdps"][0]
    assert reimported["fdp_code"] == "RT-FDP-01"
    assert reimported["primary_category_slug"] == "genai-llm"
    assert [c["slug"] for c in reimported["categories"]] == ["genai-llm", "cybersecurity"]


def test_pii_minimization_security_headers_max_size_and_logging(tmp_path, caplog):
    """Regression: Groq payloads scrub PII, Flask sets security headers + 413, & deferred sync logs warning."""
    # 1. Groq recommendation payload omits faculty personal name & email
    payload = build_groq_prompt_payload(
        faculty={
            "id": 7,
            "faculty_code": "FAC-ANON-07",
            "name": "Dr. Secret Person Name",
            "email": "secret.person@college.edu",
            "department": "CSE",
            "designation": "Professor",
            "qualifications": "Ph.D. CSE",
            "skills_summary": "Python",
            "experience_summary": "10 yrs",
            "publications_summary": "5 papers",
            "subjects": [],
            "research_interests": [],
            "attended_fdps": [],
        },
        potential_gaps=[],
        candidates=[],
    )
    assert "Dr. Secret Person Name" not in payload
    assert "secret.person@college.edu" not in payload
    assert "FAC-ANON-07" not in payload
    assert '"anonymous_profile_ref": "req-faculty-' in payload

    # 2. Resume extraction scrubs email & phone before sending to Groq while extracting email locally
    db_file = str(tmp_path / "pii_sec.db")
    init_db(db_file)
    mock_groq = _CapturingGroqClient(
        {
            "name": "Dr. Sample",
            "email": None,
            "department": "CSE",
            "designation": "Professor",
            "qualifications": None,
            "subjects_taught": ["Machine Learning"],
            "technical_skills": ["Python"],
            "research_interests": [],
            "experience_summary": None,
            "publications_summary": None,
            "previous_fdps_attended": [],
        }
    )
    preview = extract_faculty_profile_preview(
        text="Name: Dr. Sample\nEmail: faculty.private@college.edu\nPhone: +91-9876543210\nDept: CSE",
        db_path=db_file,
        groq_client=mock_groq,
    )
    sent = mock_groq.captured_prompts[0]
    assert "faculty.private@college.edu" not in sent
    assert "9876543210" not in sent
    assert "[REDACTED_EMAIL]" in sent
    assert "[REDACTED_PHONE]" in sent
    assert preview["extracted"]["email"] == "faculty.private@college.edu"

    from tests.auth_test_helpers import login_as_admin

    # 3. Flask security headers + 413 Payload Too Large + structured warning on deferred sync
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "MAX_CONTENT_LENGTH": 200,
        }
    )
    client = login_as_admin(app, db_file)

    health_res = client.get("/api/health")
    assert health_res.headers.get("X-Content-Type-Options") == "nosniff"
    assert health_res.headers.get("X-Frame-Options") == "DENY"
    assert health_res.headers.get("Cache-Control") == "no-store"

    big_res = client.post("/api/faculty", json={"faculty_code": "X", "name": "A" * 500})
    assert big_res.status_code == 413
    assert big_res.get_json()["error"] == "Payload Too Large"

    # Force chroma upsert failure to verify structured warning log instead of silent swallow
    from app.routes import fdps as fdps_route

    cats = _cat_map(db_file)
    with caplog.at_level(logging.WARNING):
        # Monkeypatch vector store upsert inside module import path via tiny app check
        import app.ai.vector_store as vs

        orig_upsert = vs.upsert_fdp_embedding

        def _boom(_rec):
            raise RuntimeError("Simulated Chroma write error")

        vs.upsert_fdp_embedding = _boom
        try:
            with app.app_context():
                sync_state = fdps_route._sync_vector_upsert_safe(
                    {"id": 99, "fdp_code": "ERR-01", "primary_category_id": cats["ai-ml"]}
                )
        finally:
            vs.upsert_fdp_embedding = orig_upsert

    assert sync_state == "deferred"
    assert "Deferred ChromaDB vector upsert" in caplog.text


def test_strict_groq_payload_pii_sanitization_extraction_and_recommendation(tmp_path):
    """Verify exact Groq messages scrub PII across extraction & recommendations while preserving ISO dates and SQLite."""
    db_file = str(tmp_path / "strict_pii.db")
    chroma_dir = str(tmp_path / "strict_chroma")
    init_db(db_file)
    cats = _cat_map(db_file)
    embedder = get_embedder()

    # 1. Exact resume-extraction spy test
    spy_extract = _CapturingGroqClient(
        {
            "name": "[REDACTED_NAME]",
            "email": None,
            "department": "Computer Science",
            "designation": "Associate Professor",
            "qualifications": "Ph.D. Artificial Intelligence",
            "subjects_taught": ["Machine Learning", "Deep Learning"],
            "technical_skills": ["Python", "PyTorch"],
            "research_interests": ["RAG"],
            "experience_summary": "Joined 2018-07-01, 8 years teaching ML",
            "publications_summary": "IEEE papers on embeddings (2025-05-12)",
            "previous_fdps_attended": [],
        }
    )
    cv_text = (
        "Faculty Name: Dr. Ramesh Kulkarni\n"
        "Residential Address: Flat 402, Lotus Residency, Indiranagar, Bengaluru 560038\n"
        "DOB: 1982-04-19\n"
        "Email: ramesh.k@univ.edu.in\n"
        "Indian Mobile: +91-98450-12345\n"
        "US Office: +1 (415) 555-0199\n"
        "UK Alt: +44 20 7946 0958\n"
        "LinkedIn: https://www.linkedin.com/in/ramesh-kulkarni\n"
        "Department: Computer Science\n"
        "Designation: Associate Professor\n"
        "Qualifications: Ph.D. Artificial Intelligence\n"
        "Joined: 2018-07-01 (FDP project active through 2027-03-15)\n"
        "Subjects Taught: Machine Learning, Deep Learning"
    )
    preview = extract_faculty_profile_preview(
        text=cv_text, db_path=db_file, groq_client=spy_extract
    )
    sent_extract = spy_extract.captured_prompts[0]
    for secret_val in [
        "Dr. Ramesh Kulkarni",
        "Flat 402",
        "Lotus Residency",
        "560038",
        "1982-04-19",
        "ramesh.k@univ.edu.in",
        "98450",
        "555-0199",
        "7946 0958",
        "linkedin.com/in/ramesh-kulkarni",
    ]:
        assert secret_val not in sent_extract

    # Non-DOB ISO dates and academic facts MUST NOT be classified as phone numbers
    assert "2018-07-01" in sent_extract
    assert "2027-03-15" in sent_extract
    assert "Ph.D. Artificial Intelligence" in sent_extract
    assert "Machine Learning, Deep Learning" in sent_extract

    # Local preview keeps real identity locally for human confirmation
    assert preview["extracted"]["name"] == "Dr. Ramesh Kulkarni"
    assert preview["extracted"]["email"] == "ramesh.k@univ.edu.in"

    # 2. Exact recommendation explanation spy test with embedded free-text PII
    fac = create_faculty(
        {
            "faculty_code": "PRIV-FAC-99",
            "name": "Dr. Kavita Iyer",
            "email": "kavita.iyer@college.edu",
            "department": "CSE",
            "designation": "Professor",
            "qualifications": "Ph.D. AI (call +91 98765 43210, https://linkedin.com/in/kavita-iyer)",
            "skills_summary": "Python, ChromaDB; personal mail kavita.iyer@college.edu",
            "experience_summary": "12 yrs teaching ML; lives at House 22 MG Road Bengaluru 560001; office +1 (415) 555-0199",
            "publications_summary": "Published on RAG 2025-11-20 by Dr. Kavita Iyer",
            "subjects": ["Machine Learning"],
            "research_interests": ["Generative AI"],
        },
        db_path=db_file,
    )
    fdp = create_fdp(
        {
            "fdp_code": "PRIV-FDP-01",
            "title": "Applied RAG and LLMs for Faculty",
            "description": "Hands-on LLM and RAG training.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [],
            "organizer": "NIT Academy",
            "start_date": "2027-04-10",
            "end_date": "2027-04-14",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "RAG, LLMs, Python, ChromaDB",
        },
        db_path=db_file,
    )
    reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)

    spy_rec = _CapturingGroqClient(
        {
            "recommendations": [
                {
                    "fdp_id": fdp["id"],
                    "why_recommended": "Aligns with the faculty member's Generative AI research.",
                    "alignment_highlights": ["Covers GenAI gap"],
                }
            ]
        }
    )
    recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=3,
        use_llm=True,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
        groq_client=spy_rec,
    )
    sent_rec = spy_rec.captured_prompts[0]
    for sensitive in [
        "Dr. Kavita Iyer",
        "kavita.iyer@college.edu",
        "PRIV-FAC-99",
        "98765 43210",
        "555-0199",
        "linkedin.com/in/kavita-iyer",
        "560001",
        "MG Road",
    ]:
        assert sensitive not in sent_rec
    assert "req-faculty-" in sent_rec
    assert "Ph.D. AI" in sent_rec
    assert "2025-11-20" in sent_rec
    assert "12 yrs teaching ML" in sent_rec
    assert "Python, ChromaDB" in sent_rec


def test_chromadb_concurrency_independent_locks_and_failure_recovery(tmp_path, caplog):
    """Verify per-dir locks, 4-thread single-repair concurrency, idempotency, and graceful failure/retry."""
    db_file = str(tmp_path / "conc.db")
    chroma_a = str(tmp_path / "chroma_a")
    chroma_b = str(tmp_path / "chroma_b")
    init_db(db_file)
    cats = _cat_map(db_file)
    embedder = get_embedder()

    # Independent locks for distinct persistent directories
    lock_a = get_persist_dir_lock(chroma_a)
    lock_b = get_persist_dir_lock(chroma_b)
    assert lock_a is not lock_b
    with lock_a:
        acquired_b = lock_b.acquire(blocking=False)
        assert acquired_b is True
        lock_b.release()

    fac = create_faculty(
        {
            "faculty_code": "CONC-01",
            "name": "Prof. Concurrency",
            "department": "CSE",
            "designation": "Professor",
            "subjects": ["Cloud Computing"],
            "research_interests": ["Kubernetes"],
        },
        db_path=db_file,
    )
    f1 = create_fdp(
        {
            "fdp_code": "CONC-F1",
            "title": "Cloud Native Kubernetes",
            "description": "Containers and Kubernetes orchestration.",
            "primary_category_id": cats["cloud-devops"],
            "secondary_category_ids": [],
            "organizer": "IIT",
            "start_date": "2027-05-01",
            "end_date": "2027-05-05",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "Docker, Kubernetes",
        },
        db_path=db_file,
    )
    f2 = create_fdp(
        {
            "fdp_code": "CONC-F2",
            "title": "DevOps CI/CD Automation",
            "description": "Pipelines and observability.",
            "primary_category_id": cats["cloud-devops"],
            "secondary_category_ids": [],
            "organizer": "NIT",
            "start_date": "2027-06-01",
            "end_date": "2027-06-05",
            "duration_hours": 24,
            "mode": "Online",
            "topics": "CI/CD, GitHub Actions",
        },
        db_path=db_file,
    )

    # Idempotent consecutive re-indexes
    r1 = reindex_all_fdps(db_path=db_file, persist_dir=chroma_a, embedder=embedder)
    r2 = reindex_all_fdps(db_path=db_file, persist_dir=chroma_a, embedder=embedder)
    assert r1["indexed_or_updated"] == 2
    assert r2["indexed_or_updated"] == 0
    assert r2["unchanged_skipped"] == 2

    # Delete 1 vector, then fire 4 concurrent threads -> repair runs ONCE
    delete_fdp_embedding(f2["id"], persist_dir=chroma_a)
    repair_calls = 0
    count_lock = threading.Lock()
    orig_reindex = rec_mod.reindex_all_fdps

    def _counting_reindex(**kwargs):
        nonlocal repair_calls
        with count_lock:
            repair_calls += 1
        return orig_reindex(**kwargs)

    rec_mod.reindex_all_fdps = _counting_reindex
    barrier = threading.Barrier(4)
    results = []
    try:
        def _run_concurrent():
            barrier.wait()
            results.append(
                recommend_fdps_for_faculty(
                    faculty_id=fac["id"],
                    top_k=5,
                    use_llm=False,
                    reference_date="2026-12-08",
                    db_path=db_file,
                    persist_dir=chroma_a,
                    embedder=embedder,
                )
            )

        threads = [threading.Thread(target=_run_concurrent) for _ in range(4)]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
    finally:
        rec_mod.reindex_all_fdps = orig_reindex

    assert repair_calls == 1
    assert len(results) == 4
    assert all(len(r["recommendations"]) == 2 for r in results)
    assert sum(1 for r in results if r["vector_sync_status"] == "repaired") == 1
    assert all(r["vector_is_synced"] is True for r in results)

    # Simulate failed ChromaDB repair when index is empty -> structured warning, no crash 500
    delete_fdp_embedding(f1["id"], persist_dir=chroma_a)
    delete_fdp_embedding(f2["id"], persist_dir=chroma_a)

    def _failing_reindex(**_kwargs):
        raise RuntimeError("Simulated ChromaDB disk write failure")

    rec_mod.reindex_all_fdps = _failing_reindex
    try:
        with caplog.at_level(logging.WARNING):
            failed_res = recommend_fdps_for_faculty(
                faculty_id=fac["id"],
                top_k=5,
                use_llm=False,
                reference_date="2026-12-08",
                db_path=db_file,
                persist_dir=chroma_a,
                embedder=embedder,
            )
    finally:
        rec_mod.reindex_all_fdps = orig_reindex

    assert failed_res["vector_sync_status"] == "failed"
    assert failed_res["vector_is_synced"] is False
    assert "repair failed" in (failed_res["vector_sync_warning"] or "").lower()
    assert failed_res["recommendations"] == []
    assert "synchronization failed" in failed_res["no_match_message"].lower()
    assert "ChromaDB vector synchronization repair failed" in caplog.text

    # Successful retry after recovery restores synced state & full recommendations
    retry_res = recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=5,
        use_llm=False,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_a,
        embedder=embedder,
    )
    assert retry_res["vector_sync_status"] == "repaired"
    assert retry_res["vector_is_synced"] is True
    assert retry_res["vector_sync_warning"] is None
    assert len(retry_res["recommendations"]) == 2


def test_csv_export_modes_negative_numbers_and_lossless_roundtrip(tmp_path):
    """Verify spreadsheet_safe formula protection vs lossless raw_roundtrip export/import."""
    # Direct cell sanitizer edge cases
    assert _sanitize_csv_cell("-42") == "-42"
    assert _sanitize_csv_cell("-3.14") == "-3.14"
    assert _sanitize_csv_cell(-42) == -42
    assert _sanitize_csv_cell("0.75") == "0.75"
    assert _sanitize_csv_cell("=CMD()") == "'=CMD()"
    assert _sanitize_csv_cell("+SUM(A1)") == "'+SUM(A1)"
    assert _sanitize_csv_cell("-CMD()") == "'-CMD()"
    assert _sanitize_csv_cell("@SUM(A1)") == "'@SUM(A1)"
    assert _sanitize_csv_cell("\tCMD") == "'\tCMD"
    assert _sanitize_csv_cell("\rCMD") == "'\rCMD"
    assert _sanitize_csv_cell(" =1+1") == "' =1+1"
    assert _sanitize_csv_cell("'Genuine Note") == "'Genuine Note"
    assert (
        _sanitize_csv_cell("- Intensive workshop on RAG and ChromaDB evaluation.")
        == "'- Intensive workshop on RAG and ChromaDB evaluation."
    )
    assert (
        _sanitize_csv_cell(
            "- Intensive workshop on RAG and ChromaDB evaluation.",
            export_mode="raw_roundtrip",
        )
        == "- Intensive workshop on RAG and ChromaDB evaluation."
    )

    from tests.auth_test_helpers import login_as_admin

    db_src = str(tmp_path / "rt_src.db")
    app_src = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_src,
            "DISABLE_VECTOR_AUTO_SYNC": True,
        }
    )
    c_src = login_as_admin(app_src, db_src)
    cats = _cat_map(db_src)

    # Negative-number-like text + hyphen-prefixed text + authentic leading apostrophe
    c_src.post(
        "/api/faculty",
        json={
            "faculty_code": "RT-FAC-01",
            "name": "'Dr. O'Neil",
            "department": "CSE",
            "designation": "Professor",
            "skills_summary": "-42 score calibration; -3.14 benchmark",
        },
    )
    c_src.post(
        "/api/fdps",
        json={
            "fdp_code": "RT-HYPHEN-01",
            "title": "RAG Evaluation Bootcamp",
            "description": "- Intensive workshop on RAG and ChromaDB evaluation.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [cats["software-qa"], cats["ai-ml"]],
            "organizer": "'Authentic Org Prefix",
            "start_date": "2027-08-01",
            "end_date": "2027-08-05",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "RAG, ChromaDB, Evaluation",
        },
    )

    # Default mode is spreadsheet_safe
    safe_fdp_res = c_src.get("/api/datasets/export/fdps")
    assert safe_fdp_res.status_code == 200
    assert safe_fdp_res.headers.get("X-CSV-Export-Mode") == "spreadsheet_safe"
    safe_rows = list(csv.DictReader(io.StringIO(safe_fdp_res.get_data(as_text=True))))
    assert safe_rows[0]["description"].startswith("'- ")
    assert safe_rows[0]["organizer"] == "'Authentic Org Prefix"

    # Invalid mode rejected cleanly
    assert c_src.get("/api/datasets/export/fdps?mode=invalid").status_code == 400

    # raw_roundtrip export preserves leading '-' and authentic leading "'" across fresh DB import
    rt_fdp_res = c_src.get("/api/datasets/export/fdps?mode=raw_roundtrip")
    assert rt_fdp_res.status_code == 200
    assert rt_fdp_res.headers.get("X-CSV-Export-Mode") == "raw_roundtrip"
    rt_bytes = rt_fdp_res.get_data()

    db_dst = str(tmp_path / "rt_dst.db")
    app_dst = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_dst,
            "DISABLE_VECTOR_AUTO_SYNC": True,
        }
    )
    c_dst = login_as_admin(app_dst, db_dst)
    prev = c_dst.post(
        "/api/datasets/preview",
        data={"dataset_type": "fdps", "file": (io.BytesIO(rt_bytes), "roundtrip.csv")},
        content_type="multipart/form-data",
    ).get_json()
    imp = c_dst.post(
        "/api/datasets/import",
        json={
            "dataset_type": "fdps",
            "rows": prev["rows"],
            "column_mapping": prev["suggested_mapping"],
            "filename": "roundtrip.csv",
            "file_format": "csv",
        },
    ).get_json()
    assert imp["imported_count"] == 1

    imported_fdp = c_dst.get("/api/fdps").get_json()["fdps"][0]
    assert imported_fdp["description"] == "- Intensive workshop on RAG and ChromaDB evaluation."
    assert imported_fdp["organizer"] == "'Authentic Org Prefix"
    assert [c["slug"] for c in imported_fdp["categories"]] == [
        "genai-llm",
        "ai-ml",
        "software-qa",
    ]

