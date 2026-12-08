"""Leak-free dataset inspection, annotation validation, and taxonomy pilot extraction."""

import csv
from pathlib import Path
import random
import sqlite3
from typing import Any

from app.database.db import get_db_connection

REQUIRED_ANNOTATION_COLUMNS = [
    "pair_id",
    "query_group_id",
    "faculty_id",
    "faculty_query_text",
    "fdp_id",
    "fdp_document_text",
    "relevance_label",
    "label_source",
    "reviewer_initials",
    "reviewed_at",
]
ALLOWED_LABEL_SOURCES = {
    "human_expert_review",
    "confirmed_faculty_feedback",
    "curriculum_committee",
    "verified_taxonomy_mapping",
}
DEFAULT_TEMPLATE_PATH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "annotations"
    / "faculty_fdp_annotations_template.csv"
)
DEFAULT_ANNOTATIONS_PATH = (
    Path(__file__).resolve().parents[3]
    / "data"
    / "annotations"
    / "faculty_fdp_annotations.csv"
)


def inspect_available_training_sources(
    db_path: str | None = None,
    annotations_csv_path: str | None = None,
) -> dict[str, Any]:
    """Inspect real database tables and annotation CSV without touching existing records."""
    conn = get_db_connection(db_path)
    try:
        counts = {
            "skill_categories": conn.execute("SELECT COUNT(*) FROM skill_categories").fetchone()[0],
            "subjects_mapped": conn.execute("SELECT COUNT(*) FROM subjects WHERE category_id IS NOT NULL").fetchone()[0],
            "subjects_total": conn.execute("SELECT COUNT(*) FROM subjects").fetchone()[0],
            "research_interests_mapped": conn.execute("SELECT COUNT(*) FROM research_interests WHERE category_id IS NOT NULL").fetchone()[0],
            "research_interests_total": conn.execute("SELECT COUNT(*) FROM research_interests").fetchone()[0],
            "real_faculty": conn.execute("SELECT COUNT(*) FROM faculty WHERE is_synthetic = 0").fetchone()[0],
            "real_fdps": conn.execute("SELECT COUNT(*) FROM fdps WHERE is_synthetic = 0").fetchone()[0],
            "real_attendance": conn.execute(
                """
                SELECT COUNT(*) FROM attendance a
                JOIN faculty f ON f.id = a.faculty_id
                JOIN fdps d ON d.id = a.fdp_id
                WHERE f.is_synthetic = 0 AND d.is_synthetic = 0
                """
            ).fetchone()[0],
        }
    finally:
        conn.close()

    ann_path = Path(annotations_csv_path) if annotations_csv_path else DEFAULT_ANNOTATIONS_PATH
    human_annotated_pairs = 0
    if ann_path.exists():
        human_annotated_pairs = len(load_human_annotated_pairs(str(ann_path)))

    sufficient_for_production_ft = (
        counts["real_faculty"] >= 30
        and counts["real_fdps"] >= 25
        and human_annotated_pairs >= 150
    )

    missing_requirements: list[str] = []
    if counts["real_faculty"] < 30:
        missing_requirements.append(
            f"Real faculty profiles ({counts['real_faculty']} found, >=30 recommended)"
        )
    if counts["real_fdps"] < 25:
        missing_requirements.append(
            f"Real approved FDP descriptions ({counts['real_fdps']} found, >=25 recommended)"
        )
    if human_annotated_pairs < 150:
        missing_requirements.append(
            f"Human-reviewed faculty-FDP pairs ({human_annotated_pairs} found, >=150 recommended)"
        )

    return {
        **counts,
        "human_annotated_pairs": human_annotated_pairs,
        "annotations_file_exists": ann_path.exists(),
        "annotations_path": str(ann_path),
        "missing_attendance_treated_as_negative": False,
        "sufficient_for_production_finetuning": sufficient_for_production_ft,
        "missing_requirements": missing_requirements,
    }


def load_human_annotated_pairs(csv_path: str) -> list[dict[str, Any]]:
    """Load and strictly validate human-reviewed faculty–FDP pairs.

    Never accepts 'missing_attendance' as a negative label source.
    """
    path = Path(csv_path)
    if not path.exists():
        raise FileNotFoundError(f"Annotation file not found: {csv_path}")

    records: list[dict[str, Any]] = []
    with path.open("r", encoding="utf-8-sig", newline="") as fh:
        reader = csv.DictReader(fh)
        cols = set(reader.fieldnames or [])
        missing_cols = [c for c in REQUIRED_ANNOTATION_COLUMNS if c not in cols]
        if missing_cols:
            raise ValueError(
                f"Annotation CSV missing required columns: {', '.join(missing_cols)}"
            )
        for idx, row in enumerate(reader, start=1):
            label_source = (row.get("label_source") or "").strip().lower()
            if label_source == "missing_attendance":
                raise ValueError(
                    f"Row {idx}: missing attendance must never be used as an automatic negative label."
                )
            if label_source not in ALLOWED_LABEL_SOURCES:
                raise ValueError(
                    f"Row {idx}: unsupported label_source '{label_source}'."
                )
            try:
                rel = int(str(row.get("relevance_label", "")).strip())
            except ValueError as exc:
                raise ValueError(f"Row {idx}: relevance_label must be 0, 1, or 2.") from exc
            if rel not in {0, 1, 2}:
                raise ValueError(f"Row {idx}: relevance_label must be 0, 1, or 2.")

            q_text = (row.get("faculty_query_text") or "").strip()
            d_text = (row.get("fdp_document_text") or "").strip()
            q_gid = (row.get("query_group_id") or "").strip()
            fdp_id = (row.get("fdp_id") or "").strip()
            if not (q_text and d_text and q_gid and fdp_id):
                raise ValueError(
                    f"Row {idx}: query_group_id, faculty_query_text, fdp_id, and fdp_document_text are required."
                )
            records.append(
                {
                    "pair_id": (row.get("pair_id") or f"ROW-{idx}").strip(),
                    "query_group_id": q_gid,
                    "query_text": q_text,
                    "doc_id": fdp_id,
                    "doc_text": d_text,
                    "relevance_label": rel,
                    "label_source": label_source,
                    "reviewer_initials": (row.get("reviewer_initials") or "").strip(),
                    "reviewed_at": (row.get("reviewed_at") or "").strip(),
                    "notes": (row.get("notes") or "").strip(),
                }
            )
    return records


def build_taxonomy_pilot_benchmark(
    db_path: str | None = None,
    val_ratio: float = 0.25,
    seed: int = 42,
) -> dict[str, Any]:
    """Construct a leak-free pilot dataset from SQLite's existing curated taxonomy tables only.

    Uses real SQLite subjects (with department) + research interests mapped to their verified
    skill_categories (NO invented faculty records and NO synthetic attendance).
    Splits strictly by unique item (`query_group_id`) so validation queries never appear in train.
    """
    conn = get_db_connection(db_path)
    try:
        cat_rows = conn.execute(
            "SELECT id, slug, name, parent_domain, description, keywords FROM skill_categories ORDER BY id"
        ).fetchall()
        subj_rows = conn.execute(
            "SELECT id, name, department, category_id FROM subjects WHERE category_id IS NOT NULL ORDER BY id"
        ).fetchall()
        int_rows = conn.execute(
            "SELECT id, name, category_id FROM research_interests WHERE category_id IS NOT NULL ORDER BY id"
        ).fetchall()
    finally:
        conn.close()

    corpus: dict[str, str] = {}
    cat_meta: dict[str, dict[str, Any]] = {}
    for c in cat_rows:
        cid = f"cat_{c['id']}"
        doc_text = (
            f"Skill Domain: {c['name']}\n"
            f"Parent Area: {c['parent_domain']}\n"
            f"Description: {c['description']}\n"
            f"Keywords: {c['keywords']}"
        )
        corpus[cid] = doc_text
        cat_meta[cid] = dict(c)

    items: list[dict[str, Any]] = []
    for s in subj_rows:
        items.append(
            {
                "query_group_id": f"subj_{s['id']}",
                "query_text": f"Academic subject taught in {s['department']}: {s['name']}",
                "positive_doc_id": f"cat_{s['category_id']}",
                "item_type": "subject",
            }
        )
    for r in int_rows:
        items.append(
            {
                "query_group_id": f"res_{r['id']}",
                "query_text": f"Faculty academic research area: {r['name']}",
                "positive_doc_id": f"cat_{r['category_id']}",
                "item_type": "research_interest",
            }
        )

    train_items, val_items = split_records_by_group(
        items, group_key="query_group_id", val_ratio=val_ratio, seed=seed
    )

    # Build positive pairs + explicit cross-domain negative pairs (different parent_domain)
    def _expand_pairs(item_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
        pairs: list[dict[str, Any]] = []
        for it in item_list:
            pos_id = it["positive_doc_id"]
            pos_domain = cat_meta[pos_id]["parent_domain"]
            pairs.append(
                {
                    "query_group_id": it["query_group_id"],
                    "query_text": it["query_text"],
                    "doc_id": pos_id,
                    "doc_text": corpus[pos_id],
                    "relevance_label": 1,
                    "label_source": "verified_taxonomy_mapping",
                }
            )
            # Pick deterministic cross-domain unrelated category as explicit negative
            unrelated_ids = [
                cid for cid, meta in cat_meta.items() if meta["parent_domain"] != pos_domain
            ]
            if unrelated_ids:
                neg_id = unrelated_ids[hash(it["query_group_id"]) % len(unrelated_ids)]
                pairs.append(
                    {
                        "query_group_id": it["query_group_id"],
                        "query_text": it["query_text"],
                        "doc_id": neg_id,
                        "doc_text": corpus[neg_id],
                        "relevance_label": 0,
                        "label_source": "verified_taxonomy_mapping",
                    }
                )
        return pairs

    val_queries = {it["query_group_id"]: it["query_text"] for it in val_items}
    val_qrels = {it["query_group_id"]: {it["positive_doc_id"]: 1} for it in val_items}

    return {
        "corpus": corpus,
        "train_items": train_items,
        "val_items": val_items,
        "train_pairs": _expand_pairs(train_items),
        "val_pairs": _expand_pairs(val_items),
        "val_queries": val_queries,
        "val_qrels": val_qrels,
    }


def split_records_by_group(
    records: list[dict[str, Any]],
    group_key: str = "query_group_id",
    val_ratio: float = 0.25,
    seed: int = 42,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Split records strictly by group_key so no query/faculty leaks across train & validation."""
    if not records:
        return [], []

    unique_groups = sorted({str(r[group_key]) for r in records})
    rng = random.Random(seed)
    rng.shuffle(unique_groups)

    if len(unique_groups) <= 1:
        return list(records), []

    val_count = max(1, min(len(unique_groups) - 1, round(len(unique_groups) * val_ratio)))
    val_groups = set(unique_groups[:val_count])
    train_groups = set(unique_groups[val_count:])

    # Assert zero group leakage explicitly
    assert train_groups.isdisjoint(val_groups)

    train_split = [r for r in records if str(r[group_key]) in train_groups]
    val_split = [r for r in records if str(r[group_key]) in val_groups]
    return train_split, val_split
