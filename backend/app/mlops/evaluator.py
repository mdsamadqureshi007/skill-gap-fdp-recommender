"""Offline ranking metrics (Precision@K, Recall@K, MRR) and baseline vs fine-tuned comparison."""

import math
import time
from typing import Any

import numpy as np

from app.ai.embeddings import HuggingFaceEmbedder


def compute_ranking_metrics(
    ranked_doc_ids: list[str],
    relevant_docs: dict[str, int],
    k_values: tuple[int, ...] = (1, 3, 5),
) -> dict[str, float]:
    """Compute exact Precision@K, Recall@K, and MRR for a single query's ranked document list."""
    positive_ids = {doc_id for doc_id, grade in relevant_docs.items() if grade > 0}
    metrics: dict[str, float] = {}

    if not positive_ids:
        for k in k_values:
            metrics[f"precision_at_{k}"] = 0.0
            metrics[f"recall_at_{k}"] = 0.0
        metrics["mrr"] = 0.0
        return metrics

    for k in k_values:
        top_k = ranked_doc_ids[:k]
        hits = sum(1 for doc_id in top_k if doc_id in positive_ids)
        metrics[f"precision_at_{k}"] = hits / max(1, min(k, len(ranked_doc_ids)))
        metrics[f"recall_at_{k}"] = hits / len(positive_ids)

    rr = 0.0
    for rank, doc_id in enumerate(ranked_doc_ids, start=1):
        if doc_id in positive_ids:
            rr = 1.0 / rank
            break
    metrics["mrr"] = rr
    return metrics


def evaluate_embedding_model(
    model_name_or_path: str,
    queries: dict[str, str],
    corpus: dict[str, str],
    qrels: dict[str, dict[str, int]],
    k_values: tuple[int, ...] = (1, 3, 5),
) -> dict[str, Any]:
    """Evaluate a bi-encoder embedding model over a corpus using cosine similarity."""
    if not queries or not corpus:
        raise ValueError("Non-empty queries and corpus are required for evaluation.")

    embedder = HuggingFaceEmbedder(model_name=model_name_or_path)
    doc_ids = list(corpus.keys())
    doc_texts = [corpus[did] for did in doc_ids]
    q_ids = list(queries.keys())
    q_texts = [queries[qid] for qid in q_ids]

    t0 = time.perf_counter()
    doc_vecs = np.asarray(embedder.embed_texts(doc_texts), dtype=np.float32)
    q_vecs = np.asarray(embedder.embed_texts(q_texts), dtype=np.float32)
    elapsed_ms = (time.perf_counter() - t0) * 1000.0

    emb_dim = int(doc_vecs.shape[1])
    sample_norm = float(math.sqrt(float(np.dot(doc_vecs[0], doc_vecs[0]))))

    sim_matrix = np.matmul(q_vecs, doc_vecs.T)

    agg: dict[str, float] = {f"precision_at_{k}": 0.0 for k in k_values}
    agg.update({f"recall_at_{k}": 0.0 for k in k_values})
    agg["mrr"] = 0.0

    per_query: list[dict[str, Any]] = []
    valid_q = 0
    for i, qid in enumerate(q_ids):
        rel_map = qrels.get(qid, {})
        if not any(g > 0 for g in rel_map.values()):
            continue
        valid_q += 1
        scores = sim_matrix[i]
        order = np.argsort(-scores)
        ranked_ids = [doc_ids[idx] for idx in order]
        qm = compute_ranking_metrics(ranked_ids, rel_map, k_values=k_values)
        for key, val in qm.items():
            agg[key] += val
        per_query.append(
            {
                "query_id": qid,
                "top_doc_id": ranked_ids[0],
                "top_score": round(float(scores[order[0]]), 4),
                "mrr": round(qm["mrr"], 4),
            }
        )

    averaged = {
        key: round(val / max(1, valid_q), 4) for key, val in agg.items()
    }
    return {
        "model": str(model_name_or_path),
        "num_queries_evaluated": valid_q,
        "corpus_size": len(doc_ids),
        "embedding_dimension": emb_dim,
        "unit_l2_norm_check": round(sample_norm, 6),
        "encode_time_ms": round(elapsed_ms, 2),
        "metrics": averaged,
        "sample_predictions": per_query[:5],
    }


def compare_baseline_vs_candidate(
    baseline_model: str,
    candidate_model_path: str,
    queries: dict[str, str],
    corpus: dict[str, str],
    qrels: dict[str, dict[str, int]],
    k_values: tuple[int, ...] = (1, 3, 5),
) -> dict[str, Any]:
    """Run identical held-out evaluation on base model and fine-tuned candidate artifact."""
    base_res = evaluate_embedding_model(
        baseline_model, queries, corpus, qrels, k_values=k_values
    )
    ft_res = evaluate_embedding_model(
        candidate_model_path, queries, corpus, qrels, k_values=k_values
    )
    deltas = {
        key: round(ft_res["metrics"][key] - base_res["metrics"][key], 4)
        for key in base_res["metrics"]
    }
    return {
        "baseline": base_res,
        "fine_tuned": ft_res,
        "metric_deltas": deltas,
    }
