"""Comprehensive tests for real-world datasets, document parsing, security, and empty DB startup."""

import io
import json
from types import SimpleNamespace

from docx import Document
from openpyxl import Workbook
from pypdf import PdfWriter
import pytest

from app import create_app
from app.ai.embeddings import get_embedder
from app.ai.extractor import (
    extract_faculty_profile_preview,
    extract_fdp_document_preview,
)
from app.ai.recommender import recommend_fdps_for_faculty
from app.ai.vector_store import get_vector_store_status


def _build_minimal_text_pdf(pages_text: list[str]) -> bytes:
    """Create a valid multi-page PDF with selectable text streams (pure Python)."""
    objects: list[bytes] = []

    # 1: Catalog, 2: Pages, 3: Font
    objects.append(b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n")

    page_obj_nums = []
    next_id = 4
    page_entries = []
    for text in pages_text:
        content_id = next_id
        page_id = next_id + 1
        next_id += 2
        page_obj_nums.append(page_id)

        escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
        stream = f"BT /F1 12 Tf 50 720 Td ({escaped}) Tj ET".encode("latin-1")
        page_entries.append((content_id, stream, page_id))

    kids = " ".join(f"{pid} 0 R" for pid in page_obj_nums)
    objects.append(
        f"2 0 obj\n<< /Type /Pages /Kids [{kids}] /Count {len(page_obj_nums)} >>\nendobj\n".encode("ascii")
    )
    objects.append(
        b"3 0 obj\n<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>\nendobj\n"
    )

    for content_id, stream, page_id in page_entries:
        objects.append(
            f"{content_id} 0 obj\n<< /Length {len(stream)} >>\nstream\n".encode("ascii")
            + stream
            + b"\nendstream\nendobj\n"
        )
        objects.append(
            f"{page_id} 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] "
            f"/Resources << /Font << /F1 3 0 R >> >> /Contents {content_id} 0 R >>\nendobj\n".encode("ascii")
        )

    out = bytearray(b"%PDF-1.4\n")
    offsets = [0]
    for obj in objects:
        offsets.append(len(out))
        out.extend(obj)
    xref_pos = len(out)
    out.extend(f"xref\n0 {len(offsets)}\n0000000000 65535 f \n".encode("ascii"))
    for off in offsets[1:]:
        out.extend(f"{off:010d} 00000 n \n".encode("ascii"))
    out.extend(
        f"trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{xref_pos}\n%%EOF\n".encode("ascii")
    )
    return bytes(out)


def _build_scanned_blank_pdf() -> bytes:
    writer = PdfWriter()
    writer.add_blank_page(width=612, height=792)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def _build_docx_bytes(paragraphs: list[str], table_rows: list[list[str]] | None = None) -> bytes:
    doc = Document()
    for p in paragraphs:
        doc.add_paragraph(p)
    if table_rows:
        tbl = doc.add_table(rows=len(table_rows), cols=len(table_rows[0]))
        for r_idx, row in enumerate(table_rows):
            for c_idx, val in enumerate(row):
                tbl.cell(r_idx, c_idx).text = val
    buf = io.BytesIO()
    doc.save(buf)
    return buf.getvalue()


def _build_xlsx_bytes(headers: list[str], rows: list[list]) -> bytes:
    wb = Workbook()
    ws = wb.active
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


class _MockGroqExtractorClient:
    def __init__(self, payload: dict):
        self._payload = payload
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **_kwargs):
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=json.dumps(self._payload)))]
        )


@pytest.fixture()
def empty_app(tmp_path):
    db_file = str(tmp_path / "real_app.db")
    chroma_dir = str(tmp_path / "real_chroma")
    app = create_app(
        {
            "TESTING": True,
            "DATABASE_PATH": db_file,
            "CHROMA_PERSIST_DIR": chroma_dir,
            "GROQ_API_KEY": "",
        }
    )
    return app, db_file, chroma_dir


def test_app_starts_empty_without_automatic_synthetic_seeding(empty_app):
    from tests.auth_test_helpers import login_as_admin

    app, db_file, _ = empty_app
    client = login_as_admin(app, db_file)

    dash = client.get("/api/dashboard").get_json()
    assert dash["totals"]["total_faculty"] == 0
    assert dash["totals"]["total_fdps"] == 0
    assert dash["totals"]["total_attendance"] == 0
    assert dash["totals"]["is_empty"] is True
    assert dash["totals"]["demo_mode_active"] is False

    # Predefined skill taxonomy IS present without any synthetic faculty/FDPs
    cats = client.get("/api/categories").get_json()
    assert cats["count"] == 10


def test_pdf_docx_doc_and_text_extraction_without_auto_saving(empty_app):
    from tests.auth_test_helpers import login_as_admin

    app, db_file, _ = empty_app
    client = login_as_admin(app, db_file)

    # 1. Multi-page PDF extraction -> preview only, DB stays empty
    pdf_bytes = _build_minimal_text_pdf(
        [
            "Name: Dr. Meenakshi Rao  Email: meenakshi@realcollege.edu  Department: CSE",
            "Designation: Associate Professor  Qualifications: Ph.D. Computer Science  Subjects Taught: Cloud Computing, Operating Systems  Research Interests: Edge AI",
        ]
    )
    res_pdf = client.post(
        "/api/documents/extract-faculty",
        data={"file": (io.BytesIO(pdf_bytes), "../../resume.pdf")},
        content_type="multipart/form-data",
    )
    assert res_pdf.status_code == 200
    pdf_data = res_pdf.get_json()
    assert pdf_data["saved"] is False
    assert pdf_data["requires_confirmation"] is True
    assert "Meenakshi" in (pdf_data["extracted"]["name"] or "")
    # Path traversal sanitized
    assert pdf_data["source_filename"] == "resume.pdf"
    # DB still has 0 faculty until human confirmation
    assert client.get("/api/faculty").get_json()["count"] == 0

    # 2. Scanned/image-only PDF detection
    scanned_bytes = _build_scanned_blank_pdf()
    res_scan = client.post(
        "/api/documents/extract-faculty",
        data={"file": (io.BytesIO(scanned_bytes), "scanned.pdf")},
        content_type="multipart/form-data",
    )
    assert res_scan.status_code == 400
    scan_err = res_scan.get_json()
    assert "OCR is required" in scan_err["message"]
    assert scan_err["details"]["ocr_required"] is True

    # 3. DOCX extraction (paragraphs + table cells)
    docx_bytes = _build_docx_bytes(
        paragraphs=["Name: Prof. Vikram Sen", "Department: IT"],
        table_rows=[
            ["Designation", "Assistant Professor"],
            ["Subjects Taught", "Full-Stack Web Technologies, Software Engineering"],
            ["Research Interests", "Automated Software Testing"],
        ],
    )
    res_docx = client.post(
        "/api/documents/extract-faculty",
        data={"file": (io.BytesIO(docx_bytes), "faculty_cv.docx")},
        content_type="multipart/form-data",
    )
    assert res_docx.status_code == 200
    docx_data = res_docx.get_json()
    assert docx_data["extracted"]["name"] == "Prof. Vikram Sen"
    assert docx_data["extracted"]["department"] == "IT"

    # 4. Legacy binary .doc returns clear unsupported message
    ole_doc = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + b"\x00" * 100
    res_doc = client.post(
        "/api/documents/extract-faculty",
        data={"file": (io.BytesIO(ole_doc), "legacy_cv.doc")},
        content_type="multipart/form-data",
    )
    assert res_doc.status_code == 400
    assert "Legacy binary .doc" in res_doc.get_json()["message"]

    # 5. Text-based faculty entry & unsupported extension rejection
    res_txt = client.post(
        "/api/documents/extract-faculty",
        json={
            "text": "Name: Dr. Kabir Anand\nDepartment: AI & DS\nDesignation: Professor\nSubjects Taught: Machine Learning\nResearch Interests: Retrieval-Augmented Generation"
        },
    )
    assert res_txt.status_code == 200
    assert res_txt.get_json()["extracted"]["name"] == "Dr. Kabir Anand"

    res_exe = client.post(
        "/api/documents/extract-faculty",
        data={"file": (io.BytesIO(b"MZ..."), "payload.exe")},
        content_type="multipart/form-data",
    )
    assert res_exe.status_code == 400


def test_groq_extraction_mock_and_no_fabrication(empty_app):
    _, db_file, _ = empty_app
    mock_groq = _MockGroqExtractorClient(
        {
            "name": "Dr. Kavya Menon",
            "email": "kavya@inst.edu",
            "department": "CSE",
            "designation": "Associate Professor",
            "qualifications": "Ph.D. in Computer Science",
            "subjects_taught": ["Database Management Systems"],
            "technical_skills": ["Python", "SQL", "ChromaDB"],
            "research_interests": ["Retrieval-Augmented Generation"],
            "experience_summary": "8 years teaching DBMS and guiding AI projects",
            "publications_summary": None,
            "previous_fdps_attended": [],
        }
    )
    preview = extract_faculty_profile_preview(
        text="Dr. Kavya Menon, CSE, teaches DBMS, researches RAG.",
        db_path=db_file,
        groq_client=mock_groq,
    )
    assert preview["extraction_mode"] == "groq_llm"
    assert preview["extracted"]["publications_summary"] is None
    assert preview["extracted"]["previous_fdps_attended"] == []
    assert "publications" not in preview["extracted"] or preview["extracted"]["publications_summary"] is None
    assert any("No prior FDP attendance" in w for w in preview["extraction_warnings"])

    fdp_preview = extract_fdp_document_preview(
        text="FDP Title: Practical RAG Systems\nOrganizer: IIT Madras\nHours: 30 hours\nTopics: RAG, Embeddings",
        db_path=db_file,
    )
    assert fdp_preview["saved"] is False
    assert fdp_preview["extracted"]["duration_hours"] == 30
    assert fdp_preview["extracted"]["start_date"] is None


def test_csv_excel_import_duplicates_export_and_real_recommendations(empty_app):
    from tests.auth_test_helpers import login_as_admin

    app, db_file, chroma_dir = empty_app
    client = login_as_admin(app, db_file)

    # 1. Upload & preview Faculty XLSX
    xlsx_bytes = _build_xlsx_bytes(
        ["Faculty ID", "Full Name", "Mail", "Dept", "Role", "Subjects Taught", "Research"],
        [
            ["REAL-F-01", "Dr. Real Faculty One", "real1@univ.edu", "CSE", "Professor", "Database Management Systems", "Generative AI; RAG"],
            ["REAL-F-01", "Dr. Real Faculty Duplicate", "real1@univ.edu", "CSE", "Professor", "DBMS", "AI"],
            ["", "Missing Code Row", "bad@univ.edu", "CSE", "Lecturer", "", ""],
        ],
    )
    prev_res = client.post(
        "/api/datasets/preview",
        data={
            "dataset_type": "faculty",
            "file": (io.BytesIO(xlsx_bytes), "faculty.xlsx"),
        },
        content_type="multipart/form-data",
    )
    assert prev_res.status_code == 200
    prev = prev_res.get_json()
    assert prev["total_rows"] == 3
    assert prev["suggested_mapping"]["faculty_code"] == "Faculty ID"
    assert prev["suggested_mapping"]["name"] == "Full Name"

    # 2. Import Faculty XLSX (1 imported, 1 duplicate skipped, 1 validation failed)
    imp_res = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "faculty",
            "rows": prev["rows"],
            "column_mapping": prev["suggested_mapping"],
            "filename": "faculty.xlsx",
            "file_format": "xlsx",
            "dry_run": False,
        },
    )
    assert imp_res.status_code == 201
    imp = imp_res.get_json()
    assert imp["imported_count"] == 1
    assert imp["skipped_duplicates"] == 1
    assert imp["failed_count"] == 1

    # Download import error CSV report
    err_csv = client.get(f"/api/datasets/history/{imp['import_id']}/errors.csv")
    assert err_csv.status_code == 200
    assert "Duplicate faculty_code" in err_csv.get_data(as_text=True)

    # 3. Import Real FDP CSV & verify ChromaDB sync
    fdp_csv = (
        "fdp_code,title,description,primary_category,organizer,start_date,end_date,duration_hours,mode,topics\n"
        "REAL-FDP-01,Generative AI and RAG Systems for Faculty,Hands-on FDP on ChromaDB and LLMs.,genai-llm,NIT Delhi,2027-06-10,2027-06-14,30,Online,\"RAG, ChromaDB, LLMs\"\n"
        "REAL-FDP-02,Database Query Tuning Workshop,SQL optimization and relational indexing.,data-eng,IIT Delhi,2026-07-01,2026-07-05,24,Online,\"SQL, Indexes\"\n"
    ).encode("utf-8")
    fdp_prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "fdps", "file": (io.BytesIO(fdp_csv), "fdps.csv")},
        content_type="multipart/form-data",
    ).get_json()
    fdp_imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "fdps",
            "rows": fdp_prev["rows"],
            "column_mapping": fdp_prev["suggested_mapping"],
            "filename": "fdps.csv",
            "file_format": "csv",
        },
    )
    assert fdp_imp.status_code == 201
    assert fdp_imp.get_json()["imported_count"] == 2
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 2

    # 4. Import Real Attendance CSV (Dr. Real Faculty One attended REAL-FDP-02)
    att_csv = (
        "faculty_code,fdp_code,attended_date,completion_status\n"
        "REAL-F-01,REAL-FDP-02,2026-07-05,Certified\n"
    ).encode("utf-8")
    att_prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "attendance", "file": (io.BytesIO(att_csv), "att.csv")},
        content_type="multipart/form-data",
    ).get_json()
    att_imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "attendance",
            "rows": att_prev["rows"],
            "column_mapping": att_prev["suggested_mapping"],
            "filename": "att.csv",
            "file_format": "csv",
        },
    )
    assert att_imp.status_code == 201
    assert att_imp.get_json()["imported_count"] == 1

    # 5. Recommendations use ONLY the real imported data (recommends REAL-FDP-01, excludes attended REAL-FDP-02)
    fac_id = client.get("/api/faculty").get_json()["faculty"][0]["id"]
    rec = recommend_fdps_for_faculty(
        faculty_id=fac_id,
        top_k=5,
        use_llm=False,
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=get_embedder(),
    )
    rec_codes = [r["fdp_code"] for r in rec["recommendations"]]
    assert rec_codes == ["REAL-FDP-01"]
    assert rec["recommendations"][0]["is_synthetic"] is False

    # 6. Export CSV works cleanly
    exp = client.get("/api/datasets/export/faculty")
    assert exp.status_code == 200
    assert "REAL-F-01" in exp.get_data(as_text=True)

    # 7. Explicitly loading & clearing synthetic demo preserves real faculty & creates backup
    load_demo = client.post("/api/datasets/demo/load")
    assert load_demo.status_code == 201
    assert client.get("/api/faculty").get_json()["count"] == 13

    clear_demo = client.post("/api/datasets/demo/clear")
    assert clear_demo.status_code == 200
    clr_data = clear_demo.get_json()
    assert clr_data["backup_path"] is not None
    assert clr_data["remaining_real_faculty"] == 1
    assert clr_data["remaining_real_fdps"] == 2
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 2


def test_fdp_csv_import_aliases_optional_fields_and_exact_errors(empty_app):
    from tests.auth_test_helpers import login_as_admin

    app, db_file, chroma_dir = empty_app
    client = login_as_admin(app, db_file)

    # CSV using common aliases (fdp_id, fdp_title, skill_categories, duration) & empty optional columns
    alias_csv = (
        "fdp_id,fdp_title,description,skill_categories,organizer,start_date,end_date,duration,mode,secondary_categories,topics\n"
        "FDP-ALIAS-01,Applied RAG and LLMs,Hands-on RAG workshop.,\"Generative AI & Large Language Models; Artificial Intelligence & Machine Learning\",AICTE Cell,2026-06-10,2026-06-14,30 hours,,,\"RAG, ChromaDB, LLMs\"\n"
        "FDP-ALIAS-02,Cloud Native DevOps,Containers and CI/CD pipelines.,cloud-devops,IIT Bombay,2026-07-01,2026-07-05,24,Hybrid,,\"Docker, Kubernetes\"\n"
        "FDP-ALIAS-03,Zero Trust Security,Network security fundamentals.,Cybersecurity,NIT Trichy,2026-08-03,2026-08-07,30 hrs,,,\"Zero Trust, IAM\"\n"
        "FDP-ALIAS-04,Modern SQL & Indexing,Query optimization workshop.,Data Engineering & Big Data Analytics,NIT Warangal,2026-09-14,2026-09-18,18,Online,,\"SQL, B-Tree\"\n"
    ).encode("utf-8")

    prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "fdps", "file": (io.BytesIO(alias_csv), "sample_fdp_catalogue.csv")},
        content_type="multipart/form-data",
    )
    assert prev.status_code == 200
    prev_data = prev.get_json()
    assert prev_data["suggested_mapping"]["fdp_code"] == "fdp_id"
    assert prev_data["suggested_mapping"]["title"] == "fdp_title"
    assert prev_data["suggested_mapping"]["primary_category"] == "skill_categories"
    assert prev_data["suggested_mapping"]["duration_hours"] == "duration"

    imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "fdps",
            "rows": prev_data["rows"],
            "column_mapping": prev_data["suggested_mapping"],
            "filename": "sample_fdp_catalogue.csv",
            "file_format": "csv",
        },
    )
    assert imp.status_code == 201
    imp_data = imp.get_json()
    assert imp_data["imported_count"] == 4
    assert imp_data["failed_count"] == 0
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir) ["vector_count"] == 4

    fdps = client.get("/api/fdps").get_json()["fdps"]
    fdp_01 = next(f for f in fdps if f["fdp_code"] == "FDP-ALIAS-01")
    assert fdp_01["duration_hours"] == 30
    assert fdp_01["mode"] == "Online"
    assert len(fdp_01["categories"]) == 2

    # Missing required field shows exact field name(s) instead of generic error
    missing_csv = (
        "code,title,description,skill_categories,organizer,start_date,end_date,duration,topics\n"
        "FDP-BAD-01,Missing Organizer FDP,Desc here,ai-ml,,2026-10-01,2026-10-05,20,ML\n"
        "FDP-BAD-02,Missing Dates FDP,Desc here,ai-ml,IIT Madras,,,20,ML\n"
    ).encode("utf-8")
    bad_prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "fdps", "file": (io.BytesIO(missing_csv), "missing_fields.csv")},
        content_type="multipart/form-data",
    ).get_json()
    bad_imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "fdps",
            "rows": bad_prev["rows"],
            "column_mapping": bad_prev["suggested_mapping"],
            "filename": "missing_fields.csv",
            "file_format": "csv",
        },
    ).get_json()
    assert bad_imp["imported_count"] == 0
    assert bad_imp["failed_count"] == 2
    assert "organizer" in bad_imp["errors"][0]["reason"]
    assert "start_date, end_date" in bad_imp["errors"][1]["reason"]


def test_real_world_dates_duration_days_semicolon_csv_and_nlp_inference(empty_app):
    from tests.auth_test_helpers import login_as_admin

    app, db_file, _ = empty_app
    client = login_as_admin(app, db_file)

    # 1. Semicolon-delimited Faculty CSV + NLP research interest inference
    fac_csv = (
        "faculty_id;faculty_name;dept;role;subjects_taught;research_areas\n"
        "RF-101;Dr. Real NLP;CSE;Associate Professor;Python Programming;Natural Language Processing\n"
    ).encode("utf-8")
    fac_prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "faculty", "file": (io.BytesIO(fac_csv), "fac_semi.csv")},
        content_type="multipart/form-data",
    ).get_json()
    assert fac_prev["total_rows"] == 1
    fac_imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "faculty",
            "rows": fac_prev["rows"],
            "column_mapping": fac_prev["suggested_mapping"],
            "filename": "fac_semi.csv",
            "file_format": "csv",
        },
    ).get_json()
    assert fac_imp["imported_count"] == 1

    fac = client.get("/api/faculty").get_json()["faculty"][0]
    assert fac["research_interests"][0]["category_slug"] == "genai-llm"

    # 2. FDP CSV with duration_days and '5 days' / '1 week' + diverse dates
    fdp_csv = (
        "fdp_id,title,description,skill_categories,organizer,start_date,end_date,duration_days,topics\n"
        "FDP-D1,NLP & RAG Bootcamp,Hands-on NLP and RAG.,genai-llm,IIT Madras,15-Jan-2026,19-Jan-2026,5,\"NLP, RAG\"\n"
        "FDP-D2,Cloud Bootcamp,Containers.,cloud-devops,NIT Calicut,02/20/2026,02/24/2026,5 days,\"Docker\"\n"
        "FDP-D3,Security Bootcamp,Zero trust.,cybersecurity,C-DAC,10.03.2026,14.03.2026,1 week,\"Zero Trust\"\n"
    ).encode("utf-8")
    fdp_prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "fdps", "file": (io.BytesIO(fdp_csv), "fdp_days.csv")},
        content_type="multipart/form-data",
    ).get_json()
    assert fdp_prev["suggested_mapping"]["duration_hours"] == "duration_days"
    fdp_imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "fdps",
            "rows": fdp_prev["rows"],
            "column_mapping": fdp_prev["suggested_mapping"],
            "filename": "fdp_days.csv",
            "file_format": "csv",
        },
    ).get_json()
    assert fdp_imp["imported_count"] == 3
    fdp_items = client.get("/api/fdps").get_json()["fdps"]
    assert all(item["duration_hours"] == 30 for item in fdp_items)

    # 3. Attendance CSV with attendance_date alias + diverse dates + bad date error details
    att_csv = (
        "faculty_id,fdp_id,attendance_date,completion_status\n"
        "RF-101,FDP-D1,19-Jan-2026,Certified\n"
        "RF-101,FDP-D2,02/24/2026 00:00:00,Completed\n"
        "RF-101,FDP-D3,not-a-date,Completed\n"
    ).encode("utf-8")
    att_prev = client.post(
        "/api/datasets/preview",
        data={"dataset_type": "attendance", "file": (io.BytesIO(att_csv), "att_dates.csv")},
        content_type="multipart/form-data",
    ).get_json()
    assert att_prev["suggested_mapping"]["attended_date"] == "attendance_date"
    att_imp = client.post(
        "/api/datasets/import",
        json={
            "dataset_type": "attendance",
            "rows": att_prev["rows"],
            "column_mapping": att_prev["suggested_mapping"],
            "filename": "att_dates.csv",
            "file_format": "csv",
        },
    ).get_json()
    assert att_imp["imported_count"] == 2
    assert att_imp["failed_count"] == 1
    assert "not-a-date" in att_imp["errors"][0]["reason"]


def test_demo_dataset_idempotent_reload_concurrent_lock_and_clear_preserves_real_data(
    empty_app,
):
    """Verify idempotent demo loading, concurrent load lock (409), Skill Gap/RAG compatibility, and safe clear."""
    import threading
    from app.services import dataset_service as ds_mod
    from tests.auth_test_helpers import login_as_admin

    app, db_file, chroma_dir = empty_app
    client = login_as_admin(app, db_file)

    cats = client.get("/api/categories").get_json()["categories"]
    genai_id = next(c["id"] for c in cats if c["slug"] == "genai-llm")

    # Seed one real faculty profile & one real FDP before loading synthetic demo data
    real_fac_res = client.post(
        "/api/faculty",
        json={
            "faculty_code": "REAL-FAC-01",
            "name": "Dr. Real Existing",
            "email": "real.existing@college.edu",
            "department": "CSE",
            "designation": "Professor",
            "subjects": ["Natural Language Processing"],
            "research_interests": ["Retrieval-Augmented Generation"],
        },
    )
    assert real_fac_res.status_code == 201
    real_fac_id = real_fac_res.get_json()["faculty"]["id"]

    real_fdp_res = client.post(
        "/api/fdps",
        json={
            "fdp_code": "REAL-FDP-01",
            "title": "Institutional GenAI Curriculum Design",
            "description": "Real institutional FDP for faculty.",
            "primary_category_id": genai_id,
            "secondary_category_ids": [],
            "organizer": "CSE Department",
            "start_date": "2027-07-01",
            "end_date": "2027-07-05",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "LLMs, RAG, Curriculum",
        },
    )
    assert real_fdp_res.status_code == 201

    # 1. Load synthetic demo dataset
    load1 = client.post("/api/datasets/demo/load")
    assert load1.status_code == 201
    body1 = load1.get_json()
    assert body1["counts"]["faculty"] == 13  # 1 real + 12 synthetic
    assert body1["counts"]["fdps"] == 25  # 1 real + 24 synthetic
    assert body1["vector_sync"]["status"] == "synced"
    assert body1["vector_sync"]["total_vectors_in_chroma"] == 25

    # 2. Sequential repeat load is strictly idempotent with 0 new vector writes
    load2 = client.post("/api/datasets/demo/load")
    assert load2.status_code == 201
    body2 = load2.get_json()
    assert body2["counts"]["faculty"] == 13
    assert body2["counts"]["fdps"] == 25
    assert body2["vector_sync"]["indexed_or_updated"] == 0
    assert body2["vector_sync"]["unchanged_skipped"] == 25
    assert body2["vector_sync"]["total_vectors_in_chroma"] == 25

    # 3. Simultaneous second demo-load request rejects cleanly with 409 instead of double-loading
    assert ds_mod._DEMO_OP_LOCK.acquire(blocking=False) is True
    try:
        busy_res = client.post("/api/datasets/demo/load")
        assert busy_res.status_code == 409
    finally:
        ds_mod._DEMO_OP_LOCK.release()

    # 4. Dashboard, Skill Gap Analysis & Recommendations work cleanly after demo load
    dash = client.get("/api/dashboard").get_json()
    assert dash["totals"]["demo_mode_active"] is True
    assert dash["totals"]["real_faculty"] == 1
    assert dash["totals"]["synthetic_faculty"] == 12

    gap_res = client.get(f"/api/skill-gaps/{real_fac_id}")
    assert gap_res.status_code == 200
    assert len(gap_res.get_json()["potential_coverage_gaps"]) >= 1

    rec_res = client.get(f"/api/recommendations/{real_fac_id}?top_k=3")
    assert rec_res.status_code == 200
    assert len(rec_res.get_json()["recommendations"]) == 3

    # 5. Clear removes ONLY synthetic records while preserving real faculty/FDPs & vector
    clear_res = client.post("/api/datasets/demo/clear")
    assert clear_res.status_code == 200
    clear_body = clear_res.get_json()
    assert clear_body["removed_synthetic_faculty"] == 12
    assert clear_body["removed_synthetic_fdps"] == 24
    assert clear_body["remaining_real_faculty"] == 1
    assert clear_body["remaining_real_fdps"] == 1
    assert clear_body["vector_sync"]["total_vectors_in_chroma"] == 1
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 1
