"""Tests for MLOps Stage 3: local MLflow experiment tracking and artifact retrieval."""

from pathlib import Path
from mlflow.tracking import MlflowClient

from app.mlops.mlflow_tracking import (
    EXPERIMENT_NAME,
    fetch_experiment_runs,
    log_stage2_experiment,
    resolve_local_tracking_uri,
)


def _sample_stage2_report(model_dir: Path) -> dict:
    return {
        "mode": "taxonomy_pilot_only",
        "production_ready_data": False,
        "train_items_count": 28,
        "train_pairs_count": 28,
        "val_queries_count": 9,
        "training_metadata": {
            "base_model": "sentence-transformers/all-MiniLM-L6-v2",
            "dataset_label": "taxonomy_pilot_v1",
            "epochs": 4,
            "batch_size": 8,
            "learning_rate": 2e-5,
            "loss_type": "mnr",
            "seed": 42,
            "epoch_history": [
                {"epoch": 1, "avg_loss": 0.42},
                {"epoch": 4, "avg_loss": 0.11},
            ],
        },
        "evaluation": {
            "baseline": {
                "metrics": {
                    "precision_at_1": 0.8889,
                    "precision_at_3": 0.3333,
                    "recall_at_1": 0.8889,
                    "recall_at_3": 1.0,
                    "mrr": 0.9444,
                },
                "embedding_dimension": 384,
                "unit_l2_norm_check": 1.0,
                "encode_time_ms": 210.0,
            },
            "fine_tuned": {
                "metrics": {
                    "precision_at_1": 1.0,
                    "precision_at_3": 0.3333,
                    "recall_at_1": 1.0,
                    "recall_at_3": 1.0,
                    "mrr": 1.0,
                },
                "embedding_dimension": 384,
                "unit_l2_norm_check": 1.0,
                "encode_time_ms": 215.0,
            },
            "metric_deltas": {
                "precision_at_1": 0.1111,
                "recall_at_1": 0.1111,
                "mrr": 0.0556,
            },
        },
        "fine_tuned_artifact_dir": str(model_dir),
    }


def test_mlflow_stage3_logs_separate_runs_metrics_and_artifacts(tmp_path):
    mlruns_dir = tmp_path / "mlruns"
    model_dir = tmp_path / "all-MiniLM-L6-v2-fdp-taxonomy-pilot"
    model_dir.mkdir(parents=True, exist_ok=True)
    (model_dir / "training_metadata.json").write_text('{"pilot_only": true}', encoding="utf-8")
    (model_dir / "config.json").write_text('{"hidden_size": 384}', encoding="utf-8")

    stage2_report = _sample_stage2_report(model_dir)
    summary = log_stage2_experiment(
        stage2_report=stage2_report,
        model_artifact_dir=model_dir,
        mlruns_dir=mlruns_dir,
    )

    assert summary["experiment_name"] == EXPERIMENT_NAME
    assert summary["baseline_run_id"] != summary["fine_tuned_run_id"]
    tracking_uri, _ = resolve_local_tracking_uri(mlruns_dir)
    assert tracking_uri.startswith("file:///")

    fetched = fetch_experiment_runs(mlruns_dir=mlruns_dir)
    assert fetched["experiment_name"] == "Skill-Gap-FDP-Recommender"
    assert len(fetched["runs"]) == 2

    by_type = {r["tags"]["run_type"]: r for r in fetched["runs"]}
    assert "baseline" in by_type
    assert "fine_tuned_pilot" in by_type

    base_run = by_type["baseline"]
    assert base_run["tags"]["pilot_only"] == "true"
    assert base_run["tags"]["production_ready_data"] == "false"
    assert base_run["params"]["base_model_name"] == "sentence-transformers/all-MiniLM-L6-v2"
    assert base_run["metrics"]["precision_at_1"] == 0.8889
    assert base_run["metrics"]["mrr"] == 0.9444
    assert "reports" in base_run["top_level_artifacts"]

    ft_run = by_type["fine_tuned_pilot"]
    assert ft_run["tags"]["pilot_only"] == "true"
    assert ft_run["tags"]["production_ready_data"] == "false"
    assert ft_run["params"]["fine_tuned_model_name"] == model_dir.name
    assert ft_run["params"]["epochs"] == "4"
    assert ft_run["params"]["batch_size"] == "8"
    assert ft_run["params"]["learning_rate"] == "2e-05"
    assert ft_run["params"]["loss_function"] == "mnr"
    assert ft_run["params"]["random_seed"] == "42"
    assert "training_dataset" in ft_run["params"]
    assert "split_details" in ft_run["params"]
    assert ft_run["metrics"]["training_loss"] == 0.11
    assert ft_run["metrics"]["precision_at_1"] == 1.0
    assert ft_run["metrics"]["precision_at_3"] == 0.3333
    assert ft_run["metrics"]["recall_at_1"] == 1.0
    assert ft_run["metrics"]["recall_at_3"] == 1.0
    assert ft_run["metrics"]["mrr"] == 1.0
    assert "reports" in ft_run["top_level_artifacts"]
    assert "model_artifact" in ft_run["top_level_artifacts"]

    client = MlflowClient(tracking_uri=tracking_uri)
    dl_dir = tmp_path / "downloaded"
    dl_dir.mkdir(parents=True, exist_ok=True)
    downloaded_report = client.download_artifacts(
        ft_run["run_id"], "reports/stage2_comparison_report.json", str(dl_dir)
    )
    downloaded_meta = client.download_artifacts(
        ft_run["run_id"], "model_artifact/training_metadata.json", str(dl_dir)
    )
    assert Path(downloaded_report).exists()
    assert Path(downloaded_meta).exists()
