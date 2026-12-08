"""Contrastive fine-tuning pipeline for sentence-transformers/all-MiniLM-L6-v2.

Saves adapted weights ONLY to a separate artifact directory and never overwrites
the original Hugging Face cache or model name.
"""

from datetime import datetime, timezone
import json
from pathlib import Path
import random
from typing import Any

import numpy as np
import torch
from sentence_transformers import SentenceTransformer, losses

BASE_MODEL_NAME = "sentence-transformers/all-MiniLM-L6-v2"


def _set_deterministic_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)


def _collate_sentence_pairs(
    model: SentenceTransformer,
    batch_pairs: list[tuple[str, str]],
) -> list[dict[str, torch.Tensor]]:
    anchors = [a for a, _ in batch_pairs]
    positives = [p for _, p in batch_pairs]
    feat_a = model.tokenize(anchors)
    feat_b = model.tokenize(positives)
    return [feat_a, feat_b]


def finetune_contrastive_biencoder(
    train_pairs: list[dict[str, Any]],
    output_dir: str,
    *,
    base_model: str = BASE_MODEL_NAME,
    loss_type: str = "mnr",
    epochs: int = 3,
    batch_size: int = 8,
    learning_rate: float = 2e-5,
    seed: int = 42,
    dataset_label: str = "custom",
) -> dict[str, Any]:
    """Fine-tune base all-MiniLM-L6-v2 with MultipleNegativesRankingLoss or CosineSimilarityLoss.

    Always writes to a distinct local ``output_dir`` and records ``training_metadata.json``.
    """
    out_path = Path(output_dir).resolve()
    if str(out_path) == base_model or "sentence-transformers/" in str(output_dir):
        raise ValueError(
            "output_dir must be a separate local artifact folder, never a Hugging Face model ID."
        )
    if not train_pairs:
        raise ValueError("Cannot fine-tune with zero training pairs.")
    if loss_type not in {"mnr", "cosine"}:
        raise ValueError("loss_type must be 'mnr' (MultipleNegativesRankingLoss) or 'cosine' (CosineSimilarityLoss).")

    _set_deterministic_seed(seed)
    try:
        model = SentenceTransformer(base_model, local_files_only=True)
    except OSError:
        model = SentenceTransformer(base_model)

    device = torch.device("cpu")
    model.to(device)

    if loss_type == "mnr":
        positive_pairs = [
            (str(p["query_text"]), str(p["doc_text"]))
            for p in train_pairs
            if int(p.get("relevance_label", 1)) > 0
        ]
        if len(positive_pairs) < 2:
            raise ValueError(
                "MultipleNegativesRankingLoss requires at least 2 positive (query, document) pairs."
            )
        loss_fn = losses.MultipleNegativesRankingLoss(model=model)
        samples: list[tuple[str, str, float]] = [
            (a, b, 1.0) for a, b in positive_pairs
        ]
    else:
        loss_fn = losses.CosineSimilarityLoss(model=model)
        samples = [
            (
                str(p["query_text"]),
                str(p["doc_text"]),
                1.0 if int(p.get("relevance_label", 0)) >= 2 else (0.7 if int(p.get("relevance_label", 0)) == 1 else 0.0),
            )
            for p in train_pairs
        ]

    optimizer = torch.optim.AdamW(model.parameters(), lr=learning_rate, weight_decay=0.01)
    epoch_history: list[dict[str, float]] = []

    model.train()
    for epoch in range(1, epochs + 1):
        rng = random.Random(seed + epoch)
        shuffled = list(samples)
        rng.shuffle(shuffled)

        total_loss = 0.0
        steps = 0
        for start in range(0, len(shuffled), batch_size):
            batch = shuffled[start : start + batch_size]
            if loss_type == "mnr" and len(batch) < 2:
                # MNR uses in-batch negatives; avoid degenerate size-1 batch
                continue
            pair_texts = [(a, b) for a, b, _ in batch]
            features = _collate_sentence_pairs(model, pair_texts)
            features = [{k: v.to(device) for k, v in f.items()} for f in features]
            labels_tensor = (
                None
                if loss_type == "mnr"
                else torch.tensor([lbl for _, _, lbl in batch], dtype=torch.float32, device=device)
            )

            optimizer.zero_grad()
            loss_val = loss_fn(features, labels_tensor)
            loss_val.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), max_norm=1.0)
            optimizer.step()

            total_loss += float(loss_val.item())
            steps += 1

        avg_loss = round(total_loss / max(1, steps), 6)
        epoch_history.append({"epoch": epoch, "steps": steps, "avg_loss": avg_loss})

    model.eval()
    out_path.mkdir(parents=True, exist_ok=True)
    model.save(str(out_path))

    metadata = {
        "base_model": base_model,
        "artifact_dir": str(out_path),
        "dataset_label": dataset_label,
        "loss_type": "MultipleNegativesRankingLoss" if loss_type == "mnr" else "CosineSimilarityLoss",
        "epochs": epochs,
        "batch_size": batch_size,
        "learning_rate": learning_rate,
        "seed": seed,
        "num_training_samples": len(samples),
        "epoch_history": epoch_history,
        "trained_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S"),
    }
    (out_path / "training_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    return metadata
