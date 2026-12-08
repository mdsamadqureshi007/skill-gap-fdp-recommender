"""Tests for MLOps Stage 2: inspection, leak-free split, metrics, training guard, and ChromaDB compatibility."""

import math
from pathlib import Path
import pytest

from app.ai.embeddings import HuggingFaceEmbedder, get_embedder
from app.ai.recommender import recommend_fdps_for_faculty
from app.ai.vector_store import get_vector_store_status, reindex_all_fdps
from app.database.db import get_db_connection, init_db
from app.mlops.dataset_prep import (
    build_taxonomy_pilot_benchmark,
    inspect_available_training_sources,
    load_human_annotated_pairs,
    split_records_by_group,
)
from app.mlops.evaluator import compute_ranking_metrics
from app.mlops.run_stage2 import DEFAULT_PILOT_ARTIFACT_DIR
from app.mlops.trainer import BASE_MODEL_NAME, finetune_contrastive_biencoder
from app.models.faculty_model import create_faculty
from app.models.fdp_model import create_fdp


def test_data_inspection_and_missing_attendance_never_negative(tmp_path):
    db_file = str(tmp_path / "stage2_inspect.db")
    init_db(db_file)

    inv = inspect_available_training_sources(
        db_path=db_file,
        annotations_csv_path=str(tmp_path / "nonexistent_annotations.csv"),
    )
    assert inv["real_faculty"] == 0
    assert inv["real_fdps"] == 0
    assert inv["skill_categories"] == 10
    assert inv["subjects_mapped"] == 0
    assert inv["missing_attendance_treated_as_negative"] is False
    assert inv["sufficient_for_production_finetuning"] is False
    assert len(inv["missing_requirements"]) == 3

    # Reject any annotation row attempting to use missing_attendance as a label
    bad_csv = tmp_path / "bad_ann.csv"
    bad_csv.write_text(
        "pair_id,query_group_id,faculty_id,faculty_query_text,fdp_id,fdp_document_text,relevance_label,label_source,reviewer_initials,reviewed_at,notes\n"
        "P1,fac_1,F1,CSE DBMS,FDP1,RAG FDP,0,missing_attendance,AK,2026-12-08,Invalid assumption\n",
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="missing attendance must never be used"):
        load_human_annotated_pairs(str(bad_csv))


def test_leak_free_group_split_and_exact_ranking_metrics():
    records = [
        {"query_group_id": "fac_a", "doc_id": "d1", "relevance_label": 2},
        {"query_group_id": "fac_a", "doc_id": "d2", "relevance_label": 0},
        {"query_group_id": "fac_b", "doc_id": "d1", "relevance_label": 1},
        {"query_group_id": "fac_c", "doc_id": "d3", "relevance_label": 2},
        {"query_group_id": "fac_d", "doc_id": "d4", "relevance_label": 2},
    ]
    train, val = split_records_by_group(records, group_key="query_group_id", val_ratio=0.25, seed=42)
    train_groups = {r["query_group_id"] for r in train}
    val_groups = {r["query_group_id"] for r in val}
    assert len(train) >= 1 and len(val) >= 1
    assert train_groups.isdisjoint(val_groups)

    # Hand-verified Precision@K, Recall@K, MRR on known ranked list
    qm = compute_ranking_metrics(["d2", "d1", "d3"], {"d1": 2, "d3": 1}, k_values=(1, 2, 3))
    assert qm["precision_at_1"] == 0.0
    assert qm["recall_at_1"] == 0.0
    assert qm["precision_at_2"] == 0.5
    assert qm["recall_at_2"] == 0.5
    assert qm["precision_at_3"] == pytest.approx(2 / 3)
    assert qm["recall_at_3"] == 1.0
    assert qm["mrr"] == 0.5


def test_taxonomy_pilot_split_zero_leakage_and_overwrite_guard(tmp_path):
    db_file = str(tmp_path / "pilot.db")
    init_db(db_file)
    # Seed independent curated subject & research taxonomy mappings into temp DB
    create_faculty(
        {
            "faculty_code": "TAX-CHECK-01",
            "name": "Prof. Taxonomy",
            "department": "CSE",
            "designation": "Professor",
            "subjects": [
                "Machine Learning",
                "Natural Language Processing",
                "Database Management Systems",
                "Cloud Computing",
                "Computer Networks",
                "Software Engineering",
            ],
            "research_interests": [
                "Retrieval-Augmented Generation",
                "Zero Trust Network Security",
            ],
        },
        db_path=db_file,
    )
    pilot = build_taxonomy_pilot_benchmark(db_path=db_file, val_ratio=0.25, seed=42)
    train_groups = {r["query_group_id"] for r in pilot["train_items"]}
    val_groups = set(pilot["val_queries"].keys())
    assert len(train_groups) >= 5
    assert len(val_groups) >= 1
    assert train_groups.isdisjoint(val_groups)

    # Guard must refuse overwriting base HuggingFace model path
    with pytest.raises(ValueError, match="separate local artifact folder"):
        finetune_contrastive_biencoder(
            pilot["train_pairs"],
            output_dir=BASE_MODEL_NAME,
            epochs=1,
        )


def test_saved_finetuned_model_dimensions_chromadb_and_recommender(tmp_path):
    """Verify saved separate fine-tuned artifact works end-to-end with ChromaDB & recommender."""
    artifact_dir = DEFAULT_PILOT_ARTIFACT_DIR
    if not artifact_dir.exists():
        pytest.skip("Stage 2 pilot artifact is generated only when training data is available.")

    assert (artifact_dir / "training_metadata.json").exists()

    # Original pretrained baseline remains completely intact and distinct
    base_embedder = get_embedder(BASE_MODEL_NAME)
    ft_embedder = HuggingFaceEmbedder(model_name=str(artifact_dir))
    assert base_embedder.model_name != ft_embedder.model_name

    # Verify 384-d unit-normalized vectors
    vec = ft_embedder.embed_query("Generative AI, Retrieval-Augmented Generation and LLMs")
    assert len(vec) == 384
    assert math.sqrt(sum(x * x for x in vec)) == pytest.approx(1.0, abs=1e-4)

    # Verify ChromaDB indexing & full recommendation workflow using fine-tuned artifact
    db_file = str(tmp_path / "ft_rec.db")
    chroma_dir = str(tmp_path / "ft_chroma")
    init_db(db_file)

    conn = get_db_connection(db_file)
    try:
        cats = {r["slug"]: r["id"] for r in conn.execute("SELECT id, slug FROM skill_categories").fetchall()}
    finally:
        conn.close()

    fac = create_faculty(
        {
            "faculty_code": "MLOPS-FAC-01",
            "name": "Dr. FT Test",
            "department": "AI & DS",
            "designation": "Associate Professor",
            "subjects": ["Natural Language Processing"],
            "research_interests": ["Retrieval-Augmented Generation"],
        },
        db_path=db_file,
    )
    create_fdp(
        {
            "fdp_code": "MLOPS-FDP-01",
            "title": "Applied RAG and ChromaDB Systems",
            "description": "Hands-on FDP on semantic embeddings and vector databases.",
            "primary_category_id": cats["genai-llm"],
            "secondary_category_ids": [cats["ai-ml"]],
            "organizer": "IIT Academy",
            "start_date": "2027-07-10",
            "end_date": "2027-07-14",
            "duration_hours": 30,
            "mode": "Online",
            "topics": "RAG, Embeddings, ChromaDB, LLMs",
        },
        db_path=db_file,
    )
    create_fdp(
        {
            "fdp_code": "MLOPS-FDP-02",
            "title": "Microcontroller Firmware & Sensors",
            "description": "Embedded C telemetry and hardware interfacing.",
            "primary_category_id": cats["iot-embedded"],
            "secondary_category_ids": [],
            "organizer": "Hardware Cell",
            "start_date": "2027-08-01",
            "end_date": "2027-08-05",
            "duration_hours": 24,
            "mode": "Offline",
            "topics": "ESP32, Firmware, Hardware",
        },
        db_path=db_file,
    )

    sync_res = reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=ft_embedder)
    assert sync_res["total_vectors_in_chroma"] == 2
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["is_synced"] is True

    rec_res = recommend_fdps_for_faculty(
        faculty_id=fac["id"],
        top_k=2,
        use_llm=False,
        reference_date="2026-12-08",
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=ft_embedder,
    )
    assert len(rec_res["recommendations"]) >= 1
    assert rec_res["recommendations"][0]["fdp_code"] == "MLOPS-FDP-01"
