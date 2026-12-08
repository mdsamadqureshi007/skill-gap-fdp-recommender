"""Local MLflow experiment tracking for Skill-Gap-FDP-Recommender (Stage 3)."""

import json
from pathlib import Path
from typing import Any

import mlflow
from mlflow.tracking import MlflowClient

EXPERIMENT_NAME = "Skill-Gap-FDP-Recommender"
DEFAULT_MLRUNS_DIR = Path(__file__).resolve().parents[2] / "mlruns"


def resolve_local_tracking_uri(mlruns_dir: str | Path | None = None) -> tuple[str, str]:
    """Return local MLflow FileStore tracking URI and experiment root without cloud credentials."""
    root = Path(mlruns_dir).resolve() if mlruns_dir else DEFAULT_MLRUNS_DIR.resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root.as_uri(), root.as_uri()


def _ensure_experiment(
    experiment_name: str = EXPERIMENT_NAME,
    mlruns_dir: str | Path | None = None,
) -> tuple[str, str]:
    tracking_uri, _ = resolve_local_tracking_uri(mlruns_dir)
    mlflow.set_tracking_uri(tracking_uri)
    client = MlflowClient(tracking_uri=tracking_uri)
    existing = client.get_experiment_by_name(experiment_name)
    if existing is None:
        exp_id = client.create_experiment(name=experiment_name)
    else:
        exp_id = existing.experiment_id
    mlflow.set_experiment(experiment_name)
    return tracking_uri, str(exp_id)


def log_stage2_experiment(
    *,
    stage2_report: dict[str, Any],
    model_artifact_dir: str | Path,
    experiment_name: str = EXPERIMENT_NAME,
    mlruns_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Log baseline and fine-tuned Stage 2 runs separately into local MLflow tracking."""
    tracking_uri, exp_id = _ensure_experiment(
        experiment_name=experiment_name, mlruns_dir=mlruns_dir
    )

    eval_data = stage2_report["evaluation"]
    base = eval_data["baseline"]
    ft = eval_data["fine_tuned"]
    deltas = eval_data["metric_deltas"]
    train_meta = stage2_report["training_metadata"]
    is_pilot = stage2_report.get("mode") == "taxonomy_pilot_only"

    dataset_name = train_meta.get("dataset_label", "unknown")
    split_details = (
        f"train_items={stage2_report.get('train_items_count', stage2_report.get('train_pairs_count', 0))}, "
        f"train_pairs={stage2_report.get('train_pairs_count', 0)}, "
        f"val_queries={stage2_report.get('val_queries_count', 0)}, "
        f"corpus_size={stage2_report.get('corpus_size', base.get('corpus_size', 0))}"
    )

    # 1. Baseline pretrained run
    baseline_run_name = (
        "baseline_pretrained_taxonomy_pilot" if is_pilot else "baseline_pretrained"
    )
    with mlflow.start_run(run_name=baseline_run_name) as base_run:
        mlflow.set_tags(
            {
                "stage": "stage2_evaluation",
                "run_type": "baseline",
                "pilot_only": str(is_pilot).lower(),
                "production_ready_data": str(
                    stage2_report.get("production_ready_data", False)
                ).lower(),
            }
        )
        mlflow.log_params(
            {
                "base_model_name": train_meta["base_model"],
                "fine_tuned_model_name": "none (pretrained baseline)",
                "training_dataset": dataset_name,
                "split_details": split_details,
                "epochs": 0,
                "batch_size": 0,
                "learning_rate": 0.0,
                "loss_function": "none",
                "random_seed": train_meta["seed"],
            }
        )
        mlflow.log_metrics(
            {
                "precision_at_1": float(base["metrics"]["precision_at_1"]),
                "precision_at_3": float(base["metrics"]["precision_at_3"]),
                "recall_at_1": float(base["metrics"]["recall_at_1"]),
                "recall_at_3": float(base["metrics"]["recall_at_3"]),
                "mrr": float(base["metrics"]["mrr"]),
                "embedding_dimension": float(base["embedding_dimension"]),
                "unit_l2_norm": float(base["unit_l2_norm_check"]),
                "encode_time_ms": float(base["encode_time_ms"]),
            }
        )
        mlflow.log_dict(base, "reports/baseline_evaluation_report.json")
        base_run_id = base_run.info.run_id

    # 2. Fine-tuned run
    ft_artifact_path = Path(model_artifact_dir).resolve()
    ft_run_name = (
        "finetuned_taxonomy_pilot" if is_pilot else "finetuned_production_candidate"
    )
    with mlflow.start_run(run_name=ft_run_name) as ft_run:
        mlflow.set_tags(
            {
                "stage": "stage2_finetuning",
                "run_type": "fine_tuned_pilot" if is_pilot else "fine_tuned",
                "pilot_only": str(is_pilot).lower(),
                "production_ready_data": str(
                    stage2_report.get("production_ready_data", False)
                ).lower(),
            }
        )
        mlflow.log_params(
            {
                "base_model_name": train_meta["base_model"],
                "fine_tuned_model_name": ft_artifact_path.name,
                "fine_tuned_artifact_path": str(ft_artifact_path),
                "training_dataset": dataset_name,
                "split_details": split_details,
                "epochs": int(train_meta["epochs"]),
                "batch_size": int(train_meta["batch_size"]),
                "learning_rate": float(train_meta["learning_rate"]),
                "loss_function": train_meta["loss_type"],
                "random_seed": int(train_meta["seed"]),
            }
        )
        epoch_hist = train_meta.get("epoch_history", [])
        for ep in epoch_hist:
            mlflow.log_metric(
                "training_loss", float(ep["avg_loss"]), step=int(ep["epoch"])
            )
        final_loss = float(epoch_hist[-1]["avg_loss"]) if epoch_hist else 0.0
        mlflow.log_metrics(
            {
                "final_training_loss": final_loss,
                "precision_at_1": float(ft["metrics"]["precision_at_1"]),
                "precision_at_3": float(ft["metrics"]["precision_at_3"]),
                "recall_at_1": float(ft["metrics"]["recall_at_1"]),
                "recall_at_3": float(ft["metrics"]["recall_at_3"]),
                "mrr": float(ft["metrics"]["mrr"]),
                "delta_precision_at_1": float(deltas["precision_at_1"]),
                "delta_recall_at_1": float(deltas["recall_at_1"]),
                "delta_mrr": float(deltas["mrr"]),
                "embedding_dimension": float(ft["embedding_dimension"]),
                "unit_l2_norm": float(ft["unit_l2_norm_check"]),
                "encode_time_ms": float(ft["encode_time_ms"]),
            }
        )
        mlflow.log_dict(ft, "reports/finetuned_evaluation_report.json")
        mlflow.log_dict(stage2_report, "reports/stage2_comparison_report.json")
        if ft_artifact_path.exists():
            mlflow.log_artifacts(str(ft_artifact_path), artifact_path="model_artifact")
        ft_run_id = ft_run.info.run_id
        ft_artifact_uri = ft_run.info.artifact_uri

    return {
        "tracking_uri": tracking_uri,
        "experiment_name": experiment_name,
        "experiment_id": exp_id,
        "baseline_run_id": base_run_id,
        "fine_tuned_run_id": ft_run_id,
        "fine_tuned_artifact_uri": ft_artifact_uri,
    }


def fetch_experiment_runs(
    *,
    experiment_name: str = EXPERIMENT_NAME,
    mlruns_dir: str | Path | None = None,
) -> dict[str, Any]:
    """Retrieve experiment metadata, runs, metrics, and artifact paths from local MLflow."""
    tracking_uri, _ = resolve_local_tracking_uri(mlruns_dir)
    client = MlflowClient(tracking_uri=tracking_uri)
    exp = client.get_experiment_by_name(experiment_name)
    if exp is None:
        return {"experiment": None, "runs": []}

    runs = client.search_runs(
        experiment_ids=[exp.experiment_id],
        order_by=["attribute.start_time DESC"],
    )
    out_runs: list[dict[str, Any]] = []
    for r in runs:
        artifacts = [a.path for a in client.list_artifacts(r.info.run_id)]
        out_runs.append(
            {
                "run_id": r.info.run_id,
                "run_name": r.info.run_name,
                "status": r.info.status,
                "tags": dict(r.data.tags),
                "params": dict(r.data.params),
                "metrics": dict(r.data.metrics),
                "artifact_uri": r.info.artifact_uri,
                "top_level_artifacts": artifacts,
            }
        )
    return {
        "tracking_uri": tracking_uri,
        "experiment_id": exp.experiment_id,
        "experiment_name": exp.name,
        "runs": out_runs,
    }
