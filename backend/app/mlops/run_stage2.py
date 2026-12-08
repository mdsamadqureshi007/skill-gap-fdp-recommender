"""CLI runner for MLOps Stage 2: inspection, leak-free split, contrastive fine-tuning, and evaluation."""

import argparse
import json
from pathlib import Path
from typing import Any

from app.mlops.dataset_prep import (
    DEFAULT_ANNOTATIONS_PATH,
    build_taxonomy_pilot_benchmark,
    inspect_available_training_sources,
    load_human_annotated_pairs,
    split_records_by_group,
)
from app.mlops.evaluator import compare_baseline_vs_candidate
from app.mlops.mlflow_tracking import EXPERIMENT_NAME, log_stage2_experiment
from app.mlops.trainer import BASE_MODEL_NAME, finetune_contrastive_biencoder

DEFAULT_PILOT_ARTIFACT_DIR = (
    Path(__file__).resolve().parents[2]
    / "models"
    / "all-MiniLM-L6-v2-fdp-taxonomy-pilot"
)
DEFAULT_FT_ARTIFACT_DIR = (
    Path(__file__).resolve().parents[2]
    / "models"
    / "all-MiniLM-L6-v2-fdp-ft"
)


def execute_stage2_pipeline(
    *,
    db_path: str | None = None,
    annotations_csv: str | None = None,
    output_dir: str | None = None,
    loss_type: str = "mnr",
    epochs: int = 4,
    batch_size: int = 8,
    learning_rate: float = 2e-5,
    seed: int = 42,
    allow_taxonomy_pilot: bool = True,
    log_mlflow: bool = True,
    mlflow_experiment_name: str = EXPERIMENT_NAME,
    mlruns_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Execute Stage 2 honestly: prefer real human annotations; otherwise run taxonomy pilot if allowed."""
    inventory = inspect_available_training_sources(
        db_path=db_path, annotations_csv_path=annotations_csv
    )

    ann_path = Path(annotations_csv) if annotations_csv else DEFAULT_ANNOTATIONS_PATH
    if ann_path.exists():
        human_pairs = load_human_annotated_pairs(str(ann_path))
    else:
        human_pairs = []

    if len(human_pairs) >= 10:
        train_pairs, val_pairs = split_records_by_group(
            human_pairs, group_key="query_group_id", val_ratio=0.25, seed=seed
        )
        # Build held-out retrieval queries, corpus, and qrels from validation split
        val_queries: dict[str, str] = {}
        val_qrels: dict[str, dict[str, int]] = {}
        corpus: dict[str, str] = {}
        for row in human_pairs:
            corpus[row["doc_id"]] = row["doc_text"]
        for row in val_pairs:
            qid = row["query_group_id"]
            val_queries[qid] = row["query_text"]
            val_qrels.setdefault(qid, {})[row["doc_id"]] = row["relevance_label"]

        target_dir = str(Path(output_dir) if output_dir else DEFAULT_FT_ARTIFACT_DIR)
        train_meta = finetune_contrastive_biencoder(
            train_pairs,
            output_dir=target_dir,
            loss_type=loss_type,
            epochs=epochs,
            batch_size=batch_size,
            learning_rate=learning_rate,
            seed=seed,
            dataset_label="human_annotated_faculty_fdp_pairs",
        )
        eval_report = compare_baseline_vs_candidate(
            BASE_MODEL_NAME, target_dir, val_queries, corpus, val_qrels, k_values=(1, 3, 5)
        )
        report = {
            "mode": "human_annotated_dataset",
            "production_ready_data": inventory["sufficient_for_production_finetuning"],
            "inventory": inventory,
            "train_pairs_count": len(train_pairs),
            "val_queries_count": len(val_queries),
            "corpus_size": len(corpus),
            "training_metadata": train_meta,
            "evaluation": eval_report,
        }
        if log_mlflow:
            report["mlflow"] = log_stage2_experiment(
                stage2_report=report,
                model_artifact_dir=target_dir,
                experiment_name=mlflow_experiment_name,
                mlruns_dir=mlruns_dir,
            )
        return report

    if not allow_taxonomy_pilot:
        return {
            "mode": "blocked_insufficient_labels",
            "production_ready_data": False,
            "inventory": inventory,
            "message": "Insufficient human-annotated faculty–FDP pairs; see data/annotations/ANNOTATION_GUIDE.md.",
        }

    # Explicit non-fabricated SQLite taxonomy pilot (real 18 subjects + 19 research interests -> 10 categories)
    pilot = build_taxonomy_pilot_benchmark(db_path=db_path, val_ratio=0.25, seed=seed)
    target_dir = str(Path(output_dir) if output_dir else DEFAULT_PILOT_ARTIFACT_DIR)
    train_meta = finetune_contrastive_biencoder(
        pilot["train_pairs"],
        output_dir=target_dir,
        loss_type=loss_type,
        epochs=epochs,
        batch_size=batch_size,
        learning_rate=learning_rate,
        seed=seed,
        dataset_label="sqlite_taxonomy_pilot_only_not_for_prod",
    )
    eval_report = compare_baseline_vs_candidate(
        BASE_MODEL_NAME,
        target_dir,
        pilot["val_queries"],
        pilot["corpus"],
        pilot["val_qrels"],
        k_values=(1, 3, 5),
    )
    report = {
        "mode": "taxonomy_pilot_only",
        "production_ready_data": False,
        "blocker": (
            "Real faculty=0, real fdps=0, human_annotated_pairs=0. "
            "Model trained ONLY on 28 real SQLite taxonomy train items (9 validation items held out) "
            "as a pipeline pilot; annotate faculty_fdp_annotations.csv before production promotion."
        ),
        "inventory": inventory,
        "train_items_count": len(pilot["train_items"]),
        "train_pairs_count": len(pilot["train_pairs"]),
        "val_queries_count": len(pilot["val_queries"]),
        "corpus_size": len(pilot["corpus"]),
        "training_metadata": train_meta,
        "evaluation": eval_report,
    }
    if log_mlflow:
        report["mlflow"] = log_stage2_experiment(
            stage2_report=report,
            model_artifact_dir=target_dir,
            experiment_name=mlflow_experiment_name,
            mlruns_dir=mlruns_dir,
        )
    return report


def main() -> None:
    parser = argparse.ArgumentParser(description="Run MLOps Stage 2 training & Stage 3 MLflow tracking.")
    parser.add_argument("--loss", choices=["mnr", "cosine"], default="mnr")
    parser.add_argument("--epochs", type=int, default=4)
    parser.add_argument("--batch-size", type=int, default=8)
    parser.add_argument("--lr", type=float, default=2e-5)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--no-mlflow", action="store_true")
    args = parser.parse_args()
    report = execute_stage2_pipeline(
        loss_type=args.loss,
        epochs=args.epochs,
        batch_size=args.batch_size,
        learning_rate=args.lr,
        seed=args.seed,
        log_mlflow=not args.no_mlflow,
    )
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
