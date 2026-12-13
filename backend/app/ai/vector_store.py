"""Persistent ChromaDB vector store for FDP embeddings (ChromaDB only)."""

import gc
import hashlib
import logging
import os
from pathlib import Path
import threading
from typing import Any

import chromadb
from chromadb.config import Settings

from app.ai.embeddings import EmbedderProtocol, build_fdp_document, get_embedder
from app.config import Config
from app.database.db import get_db_connection
from app.models.fdp_model import list_fdps

logger = logging.getLogger(__name__)
COLLECTION_NAME = "fdp_catalogue"

_LOCK_REGISTRY_GUARD = threading.Lock()
_PERSIST_DIR_LOCKS: dict[str, threading.RLock] = {}
_CLIENT_CACHE: dict[str, Any] = {}


def _normalize_persist_key(persist_dir: str | None = None) -> tuple[str, str]:
    raw = str(Path(resolve_chroma_dir(persist_dir)).resolve())
    return os.path.normcase(raw), raw


def get_persist_dir_lock(persist_dir: str | None = None) -> threading.RLock:
    """Return an independent re-entrant synchronization lock per ChromaDB directory."""
    resolved_key, _ = _normalize_persist_key(persist_dir)
    with _LOCK_REGISTRY_GUARD:
        lock = _PERSIST_DIR_LOCKS.get(resolved_key)
        if lock is None:
            lock = threading.RLock()
            _PERSIST_DIR_LOCKS[resolved_key] = lock
        return lock


def clear_vector_client_cache(persist_dir: str | None = None) -> None:
    """Clear cached ChromaDB PersistentClient instances (primarily for test cleanup)."""
    with _LOCK_REGISTRY_GUARD:
        if persist_dir is None:
            _CLIENT_CACHE.clear()
        else:
            key, _ = _normalize_persist_key(persist_dir)
            _CLIENT_CACHE.pop(key, None)


def resolve_chroma_dir(persist_dir: str | None = None) -> str:
    """Resolve ChromaDB persistence path from arg, runtime/Flask config, or Config."""
    if persist_dir:
        return persist_dir
    from app.runtime_config import get_runtime_config

    runtime_cfg = get_runtime_config()
    if runtime_cfg.get("CHROMA_PERSIST_DIR"):
        return str(runtime_cfg["CHROMA_PERSIST_DIR"])
    try:
        from flask import current_app, has_app_context

        if has_app_context() and "CHROMA_PERSIST_DIR" in current_app.config:
            return str(current_app.config["CHROMA_PERSIST_DIR"])
    except ImportError:
        pass
    return Config.CHROMA_PERSIST_DIR


def fdp_vector_id(fdp_id: int) -> str:
    """Deterministic ChromaDB document ID preventing duplicate embeddings."""
    return f"fdp_{fdp_id}"


def _content_hash(doc_text: str) -> str:
    return hashlib.sha256(doc_text.encode("utf-8")).hexdigest()


def _get_client(persist_dir: str | None = None):
    resolved_key, resolved_path = _normalize_persist_key(persist_dir)
    Path(resolved_path).mkdir(parents=True, exist_ok=True)
    with _LOCK_REGISTRY_GUARD:
        client = _CLIENT_CACHE.get(resolved_key)
        if client is None:
            client = chromadb.PersistentClient(
                path=resolved_path,
                settings=Settings(anonymized_telemetry=False),
            )
            _CLIENT_CACHE[resolved_key] = client
        return client


def _get_collection(persist_dir: str | None = None):
    client = _get_client(persist_dir)
    # Pass embedding_function=None because we explicitly compute normalized 384-d embeddings
    # ourselves; prevents ChromaDB from initializing a redundant default ONNX embedder.
    return client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"hnsw:space": "cosine"},
        embedding_function=None,
    )


def upsert_fdp_embedding(
    fdp_record: dict,
    persist_dir: str | None = None,
    embedder: EmbedderProtocol | None = None,
) -> dict[str, Any]:
    """Generate and upsert a single FDP embedding in ChromaDB."""
    active_embedder = embedder or get_embedder()
    doc_text = build_fdp_document(fdp_record)
    vec_id = fdp_vector_id(fdp_record["id"])
    embedding = active_embedder.embed_texts([doc_text])[0]
    metadata = {
        "fdp_id": int(fdp_record["id"]),
        "fdp_code": str(fdp_record["fdp_code"]),
        "primary_category_id": int(fdp_record["primary_category_id"]),
        "content_hash": _content_hash(doc_text),
    }
    with get_persist_dir_lock(persist_dir):
        collection = _get_collection(persist_dir)
        collection.upsert(
            ids=[vec_id],
            embeddings=[embedding],
            documents=[doc_text],
            metadatas=[metadata],
        )
    return {"vector_id": vec_id, "status": "upserted"}


def delete_fdp_embedding(fdp_id: int, persist_dir: str | None = None) -> None:
    """Remove an FDP vector from ChromaDB when deleted from SQLite."""
    with get_persist_dir_lock(persist_dir):
        collection = _get_collection(persist_dir)
        collection.delete(ids=[fdp_vector_id(fdp_id)])


def reindex_all_fdps(
    db_path: str | None = None,
    persist_dir: str | None = None,
    embedder: EmbedderProtocol | None = None,
    force: bool = False,
    batch_size: int | None = None,
) -> dict[str, Any]:
    """Synchronize ChromaDB vectors with all FDP records in SQLite in bounded micro-batches."""
    active_embedder = embedder or get_embedder()
    resolved_bs = max(
        1,
        min(
            32,
            int(
                batch_size
                if batch_size is not None
                else getattr(active_embedder, "batch_size", Config.EMBEDDING_BATCH_SIZE)
            ),
        ),
    )

    with get_persist_dir_lock(persist_dir):
        collection = _get_collection(persist_dir)
        fdps = list_fdps(db_path=db_path)

        existing = collection.get(include=["metadatas"])
        existing_hashes: dict[str, str] = {}
        for vec_id, meta in zip(
            existing.get("ids", []), existing.get("metadatas", []) or []
        ):
            if meta and "content_hash" in meta:
                existing_hashes[vec_id] = str(meta["content_hash"])

        expected_ids = {fdp_vector_id(f["id"]) for f in fdps}
        orphan_ids = [vid for vid in existing.get("ids", []) if vid not in expected_ids]
        if orphan_ids:
            collection.delete(ids=orphan_ids)

        to_upsert: list[tuple[str, str, dict]] = []
        skipped = 0
        for fdp in fdps:
            vid = fdp_vector_id(fdp["id"])
            doc_text = build_fdp_document(fdp)
            chash = _content_hash(doc_text)
            if not force and existing_hashes.get(vid) == chash:
                skipped += 1
                continue
            meta = {
                "fdp_id": int(fdp["id"]),
                "fdp_code": str(fdp["fdp_code"]),
                "primary_category_id": int(fdp["primary_category_id"]),
                "content_hash": chash,
            }
            to_upsert.append((vid, doc_text, meta))

        indexed_count = 0
        for start in range(0, len(to_upsert), resolved_bs):
            chunk = to_upsert[start : start + resolved_bs]
            chunk_texts = [item[1] for item in chunk]
            chunk_embeddings = active_embedder.embed_texts(chunk_texts)
            collection.upsert(
                ids=[item[0] for item in chunk],
                embeddings=chunk_embeddings,
                documents=chunk_texts,
                metadatas=[item[2] for item in chunk],
            )
            indexed_count += len(chunk)
            del chunk, chunk_texts, chunk_embeddings

        if to_upsert:
            gc.collect()

        total_vectors = collection.count()

    return {
        "total_fdps_in_db": len(fdps),
        "indexed_or_updated": indexed_count,
        "unchanged_skipped": skipped,
        "orphans_removed": len(orphan_ids),
        "total_vectors_in_chroma": total_vectors,
        "batch_size": resolved_bs,
        "embedding_backend": getattr(active_embedder, "active_backend", None) or "custom",
    }


def query_similar_fdps(
    query_text: str,
    top_k: int = 10,
    persist_dir: str | None = None,
    embedder: EmbedderProtocol | None = None,
) -> list[dict[str, Any]]:
    """Retrieve top semantically similar FDPs from ChromaDB using cosine distance."""
    active_embedder = embedder or get_embedder()
    query_vec = active_embedder.embed_query(query_text)

    with get_persist_dir_lock(persist_dir):
        collection = _get_collection(persist_dir)
        total = collection.count()
        if total == 0:
            return []
        result = collection.query(
            query_embeddings=[query_vec],
            n_results=min(top_k, total),
            include=["metadatas", "distances"],
        )

    metadatas = (result.get("metadatas") or [[]])[0]
    distances = (result.get("distances") or [[]])[0]

    matches: list[dict[str, Any]] = []
    for meta, dist in zip(metadatas, distances):
        if not meta or "fdp_id" not in meta:
            continue
        # Chroma cosine distance = 1 - cosine_similarity; clamp to [0, 1]
        similarity = max(0.0, min(1.0, 1.0 - float(dist)))
        matches.append(
            {
                "fdp_id": int(meta["fdp_id"]),
                "distance": round(float(dist), 4),
                "semantic_similarity": round(similarity, 4),
            }
        )
    return matches


def get_vector_store_status(
    db_path: str | None = None,
    persist_dir: str | None = None,
) -> dict[str, Any]:
    """Return ChromaDB collection statistics and SQLite-to-Chroma sync state."""
    resolved_dir = resolve_chroma_dir(persist_dir)
    conn = get_db_connection(db_path)
    try:
        sql_rows = conn.execute("SELECT id FROM fdps").fetchall()
    finally:
        conn.close()

    expected_ids = {fdp_vector_id(r["id"]) for r in sql_rows}
    with get_persist_dir_lock(resolved_dir):
        collection = _get_collection(resolved_dir)
        existing = collection.get(include=[])
        actual_ids = set(existing.get("ids", []))
        vec_count = collection.count()

    missing_ids = sorted(expected_ids - actual_ids)
    orphan_ids = sorted(actual_ids - expected_ids)

    return {
        "vector_database": "ChromaDB",
        "collection_name": COLLECTION_NAME,
        "persist_dir": resolved_dir,
        "embedding_model": Config.EMBEDDING_MODEL_NAME,
        "vector_count": vec_count,
        "sql_fdp_count": len(expected_ids),
        "missing_count": len(missing_ids),
        "orphan_count": len(orphan_ids),
        "is_synced": len(missing_ids) == 0 and len(orphan_ids) == 0,
    }
