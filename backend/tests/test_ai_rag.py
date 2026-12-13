"""Tests for Hugging Face embeddings, ChromaDB persistence, RAG ranking, and Groq validation."""

import json
from types import SimpleNamespace
import numpy as np
import pytest

from app import create_app
from app.ai.embeddings import get_embedder
from app.ai.recommender import recommend_fdps_for_faculty
from app.ai.vector_store import (
    delete_fdp_embedding,
    get_vector_store_status,
    query_similar_fdps,
    reindex_all_fdps,
)
from app.database.db import get_db_connection
from app.database.seed import seed_database
from app.models.fdp_model import get_fdp_by_id, update_fdp


class _FakeGroqClient:
    """Deterministic fake Groq client for testing JSON grounding & error fallback."""

    def __init__(self, payload: dict | None = None, raise_exc: Exception | None = None):
        self._payload = payload
        self._raise_exc = raise_exc
        self.chat = SimpleNamespace(
            completions=SimpleNamespace(create=self._create)
        )

    def _create(self, **_kwargs):
        if self._raise_exc:
            raise self._raise_exc
        content = json.dumps(self._payload)
        return SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content=content))]
        )


@pytest.fixture()
def rag_env(tmp_path):
    db_file = str(tmp_path / "rag_test.db")
    chroma_dir = str(tmp_path / "chroma_test")
    seed_database(db_file)
    return db_file, chroma_dir


def _faculty_id(db_file: str, code: str) -> int:
    conn = get_db_connection(db_file)
    try:
        return conn.execute(
            "SELECT id FROM faculty WHERE faculty_code = ?", (code,)
        ).fetchone()["id"]
    finally:
        conn.close()


def test_huggingface_all_minilm_l6_v2_embeddings():
    embedder = get_embedder()
    vecs = embedder.embed_texts(
        [
            "Generative AI, Retrieval-Augmented Generation and Large Language Models",
            "RAG pipelines with vector databases and prompt engineering for LLMs",
            "Microcontroller firmware and ESP32 industrial sensor telemetry",
        ]
    )
    assert len(vecs) == 3
    assert len(vecs[0]) == 384
    sim_related = float(np.dot(vecs[0], vecs[1]))
    sim_unrelated = float(np.dot(vecs[0], vecs[2]))
    assert sim_related > sim_unrelated


def test_chromadb_persistence_no_duplicates_and_reindex_on_update(rag_env):
    db_file, chroma_dir = rag_env
    embedder = get_embedder()

    first = reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)
    assert first["total_fdps_in_db"] == 24
    assert first["indexed_or_updated"] == 24
    assert first["total_vectors_in_chroma"] == 24

    # Second run skips unchanged FDPs and avoids duplicate vectors
    second = reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)
    assert second["indexed_or_updated"] == 0
    assert second["unchanged_skipped"] == 24
    assert second["total_vectors_in_chroma"] == 24

    # Updating an FDP triggers re-index of only that FDP
    fdp = get_fdp_by_id(1, db_path=db_file)
    update_fdp(
        1,
        {
            "fdp_code": fdp["fdp_code"],
            "title": fdp["title"] + " (Revised)",
            "description": fdp["description"],
            "primary_category_id": fdp["primary_category_id"],
            "secondary_category_ids": [],
            "organizer": fdp["organizer"],
            "start_date": fdp["start_date"],
            "end_date": fdp["end_date"],
            "duration_hours": fdp["duration_hours"],
            "mode": fdp["mode"],
            "topics": fdp["topics"],
        },
        db_path=db_file,
    )
    third = reindex_all_fdps(db_path=db_file, persist_dir=chroma_dir, embedder=embedder)
    assert third["indexed_or_updated"] == 1
    assert third["total_vectors_in_chroma"] == 24

    # Delete removes vector cleanly
    delete_fdp_embedding(1, persist_dir=chroma_dir)
    assert get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"] == 23

    # Query returns semantic results
    hits = query_similar_fdps(
        "Retrieval Augmented Generation ChromaDB LLMs",
        top_k=5,
        persist_dir=chroma_dir,
        embedder=embedder,
    )
    assert len(hits) == 5
    assert hits[0]["semantic_similarity"] > 0.2


def test_rag_recommendation_fallback_and_groq_grounding_validation(rag_env):
    db_file, chroma_dir = rag_env
    embedder = get_embedder()
    fid = _faculty_id(db_file, "SYN-FAC-006")

    # 1. Deterministic fallback when Groq fails / unavailable
    fallback_res = recommend_fdps_for_faculty(
        faculty_id=fid,
        top_k=4,
        use_llm=True,
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
        groq_client=_FakeGroqClient(raise_exc=RuntimeError("Simulated Groq outage")),
    )
    assert fallback_res["explanation_mode"] == "deterministic_fallback"
    recs = fallback_res["recommendations"]
    assert len(recs) >= 1
    # SYN-FAC-006 already attended SYN-FDP-006 and SYN-FDP-014 -> must NOT be recommended
    rec_codes = {r["fdp_code"] for r in recs}
    assert "SYN-FDP-006" not in rec_codes
    assert "SYN-FDP-014" not in rec_codes
    # Should surface Generative AI FDP(s) ahead of secondary-only matches
    assert any("Generative AI" in r["primary_category"] for r in recs)
    assert recs[0]["primary_category"] == "Generative AI & Large Language Models"
    assert recs[0]["fdp_code"] == "SYN-FDP-004"
    assert recs[0]["scores"]["gap_alignment_score"] == 1.0

    fdp_008 = next((r for r in recs if r["fdp_code"] == "SYN-FDP-008"), None)
    if fdp_008 is not None:
        assert fdp_008["scores"]["gap_alignment_score"] == 0.5
        assert fdp_008["primary_matched_gaps"] == []
        assert "Generative AI & Large Language Models" in fdp_008["secondary_matched_gaps"]
        assert "partially overlaps" in fdp_008["why_recommended"]

    # 2. Groq validation rejects hallucinated fdp_id=999999 and preserves real SQLite record
    valid_id = recs[0]["fdp_id"]
    fake_groq = _FakeGroqClient(
        payload={
            "recommendations": [
                {
                    "fdp_id": valid_id,
                    "why_recommended": "Directly bridges the faculty's RAG & LLM research interest.",
                    "alignment_highlights": ["Covers Generative AI gap"],
                },
                {
                    "fdp_id": 999999,
                    "why_recommended": "Fabricated FDP that must be filtered out.",
                    "alignment_highlights": ["Hallucinated"],
                },
            ]
        }
    )
    llm_res = recommend_fdps_for_faculty(
        faculty_id=fid,
        top_k=4,
        use_llm=True,
        db_path=db_file,
        persist_dir=chroma_dir,
        embedder=embedder,
        groq_client=fake_groq,
    )
    assert llm_res["explanation_mode"] == "groq_llm_grounded"
    returned_ids = {r["fdp_id"] for r in llm_res["recommendations"]}
    assert 999999 not in returned_ids
    assert llm_res["recommendations"][0]["explanation_source"] == "groq"


def test_embeddings_and_recommendations_api_endpoints(rag_env):
    db_file, chroma_dir = rag_env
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

    reindex_res = client.post("/api/embeddings/reindex", json={"force": False})
    assert reindex_res.status_code == 200
    assert reindex_res.get_json()["total_vectors_in_chroma"] == 24

    status_res = client.get("/api/embeddings/status")
    assert status_res.status_code == 200
    assert status_res.get_json()["vector_database"] == "ChromaDB"
    assert status_res.get_json()["vector_count"] == 24

    fid = _faculty_id(db_file, "SYN-FAC-004")
    rec_res = client.get(f"/api/recommendations/{fid}?top_k=3")
    assert rec_res.status_code == 200
    data = rec_res.get_json()
    assert len(data["recommendations"]) == 3
    assert data["explanation_mode"] == "deterministic_fallback"


def test_onnx_and_sentence_transformer_parity_and_concurrent_init():
    """Verify ONNX backend matches SentenceTransformer 384-d vectors and initializes once under concurrency."""
    import math
    import threading
    from app.ai.embeddings import HuggingFaceEmbedder

    sample_texts = [
        "Generative AI, Retrieval-Augmented Generation and Large Language Models",
        "Cloud-native microservices with Docker and Kubernetes orchestration",
        "Zero-trust network security and cryptography",
        "Embedded IoT sensor firmware and TinyML",
        "Outcome-based education and engineering pedagogy",
    ]

    onnx_emb = HuggingFaceEmbedder(backend="onnx", batch_size=2)
    st_emb = HuggingFaceEmbedder(backend="sentence_transformers", batch_size=2)

    onnx_vecs = onnx_emb.embed_texts(sample_texts)
    st_vecs = st_emb.embed_texts(sample_texts)

    assert onnx_emb.active_backend == "onnx"
    assert st_emb.active_backend == "sentence_transformers"
    assert len(onnx_vecs) == len(st_vecs) == 5
    for v_onnx, v_st in zip(onnx_vecs, st_vecs):
        assert len(v_onnx) == 384
        assert math.sqrt(sum(x * x for x in v_onnx)) == pytest.approx(1.0, abs=1e-4)
        max_diff = max(abs(a - b) for a, b in zip(v_onnx, v_st))
        cos_sim = float(np.dot(v_onnx, v_st))
        assert max_diff < 1e-4
        assert cos_sim > 0.9999

    # Concurrent lazy initialization on a fresh embedder must execute loader exactly once
    conc_emb = HuggingFaceEmbedder(backend="onnx", batch_size=4)
    load_calls = 0
    orig_loader = conc_emb._load_onnx_artifacts

    def _counting_loader():
        nonlocal load_calls
        load_calls += 1
        return orig_loader()

    conc_emb._load_onnx_artifacts = _counting_loader
    barrier = threading.Barrier(4)
    out: list[list[float]] = []

    def _worker():
        barrier.wait()
        out.append(conc_emb.embed_query("Distributed consensus and edge computing"))

    threads = [threading.Thread(target=_worker) for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert load_calls == 1
    assert len(out) == 4
    assert all(len(v) == 384 for v in out)


def test_vector_store_client_reuse_micro_batching_and_partial_resume(rag_env):
    """Verify PersistentClient reuse, micro-batched reindex, and safe resume after partial sync."""
    from app.ai.embeddings import HuggingFaceEmbedder
    from app.ai.vector_store import _get_client, clear_vector_client_cache

    db_file, chroma_dir = rag_env
    clear_vector_client_cache(chroma_dir)
    try:
        c1 = _get_client(chroma_dir)
        c2 = _get_client(chroma_dir)
        assert c1 is c2

        embedder = HuggingFaceEmbedder(backend="onnx", batch_size=4)
        full = reindex_all_fdps(
            db_path=db_file, persist_dir=chroma_dir, embedder=embedder, batch_size=4
        )
        assert full["total_fdps_in_db"] == 24
        assert full["indexed_or_updated"] == 24
        assert full["batch_size"] == 4
        assert full["embedding_backend"] == "onnx"
        assert full["total_vectors_in_chroma"] == 24

        # Simulate interrupted run where 16 vectors were not yet written
        for fdp_id in range(9, 25):
            delete_fdp_embedding(fdp_id, persist_dir=chroma_dir)
        assert (
            get_vector_store_status(db_path=db_file, persist_dir=chroma_dir)["vector_count"]
            == 8
        )

        resumed = reindex_all_fdps(
            db_path=db_file, persist_dir=chroma_dir, embedder=embedder, batch_size=4
        )
        assert resumed["indexed_or_updated"] == 16
        assert resumed["unchanged_skipped"] == 8
        assert resumed["total_vectors_in_chroma"] == 24
    finally:
        clear_vector_client_cache(chroma_dir)
