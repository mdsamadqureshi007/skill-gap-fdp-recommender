"""Lightweight, thread-safe embedding service supporting ONNX Runtime and SentenceTransformers.

In ``auto`` mode (default), standard Hugging Face models that publish ``onnx/model.onnx``
(such as ``sentence-transformers/all-MiniLM-L6-v2``) run via ``onnxruntime`` + ``tokenizers``
without importing PyTorch/Transformers in production web workers (~300+ MB lower peak RAM),
while local PyTorch-only artifacts (e.g. MLOps Stage 2 fine-tuned folders) transparently
use ``SentenceTransformer``.
"""

from functools import lru_cache
import gc
import json
import logging
import os
from pathlib import Path
import threading
from typing import Any, Protocol

# Clamp native BLAS / OpenMP / Rust tokenizer thread pools before heavy imports.
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

import numpy as np

from app.config import Config
from app.runtime_config import get_runtime_config

logger = logging.getLogger(__name__)

DEFAULT_MAX_SEQ_LENGTH = 256
DEFAULT_EMBED_BATCH_SIZE = 4
_ALLOWED_BACKENDS = {"auto", "onnx", "sentence_transformers"}

# Serialize model loads and forward passes across threads so concurrent requests
# cannot duplicate ~90-350 MB of model weights or stack activation allocations.
_GLOBAL_MODEL_LOCK = threading.Lock()


class EmbedderProtocol(Protocol):
    """Protocol allowing lightweight test doubles in unit tests."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


def _resolve_embedding_setting(key: str, default: Any) -> Any:
    runtime_cfg = get_runtime_config()
    if key in runtime_cfg and runtime_cfg[key] not in (None, ""):
        return runtime_cfg[key]
    return getattr(Config, key, default)


def _read_max_seq_length(model_dir: Path | None, default: int = DEFAULT_MAX_SEQ_LENGTH) -> int:
    if model_dir is not None:
        cfg_file = model_dir / "sentence_bert_config.json"
        if cfg_file.exists():
            try:
                data = json.loads(cfg_file.read_text(encoding="utf-8"))
                val = int(data.get("max_seq_length", default))
                if val > 0:
                    return val
            except Exception:
                pass
    return default


class HuggingFaceEmbedder:
    """Thread-safe micro-batched embedder preserving 384-d unit-normalized all-MiniLM-L6-v2 vectors."""

    def __init__(
        self,
        model_name: str | None = None,
        *,
        backend: str | None = None,
        batch_size: int | None = None,
    ):
        self.model_name = model_name or str(
            _resolve_embedding_setting("EMBEDDING_MODEL_NAME", Config.EMBEDDING_MODEL_NAME)
        )
        raw_backend = (
            backend
            or str(_resolve_embedding_setting("EMBEDDING_BACKEND", Config.EMBEDDING_BACKEND))
        ).strip().lower()
        self.requested_backend = (
            raw_backend if raw_backend in _ALLOWED_BACKENDS else "auto"
        )
        raw_bs = (
            batch_size
            if batch_size is not None
            else int(_resolve_embedding_setting("EMBEDDING_BATCH_SIZE", DEFAULT_EMBED_BATCH_SIZE))
        )
        self.batch_size = max(1, min(32, int(raw_bs)))
        self.max_seq_length = DEFAULT_MAX_SEQ_LENGTH

        self._load_lock = threading.Lock()
        self._encode_lock = threading.Lock()
        self._loaded_backend: str | None = None
        self._model: Any = None  # SentenceTransformer instance when backend == 'sentence_transformers'
        self._ort_session: Any = None
        self._ort_input_names: set[str] = set()
        self._tokenizer: Any = None

    @property
    def active_backend(self) -> str | None:
        """Return currently initialized runtime backend ('onnx' or 'sentence_transformers')."""
        return self._loaded_backend

    def _is_local_path(self) -> Path | None:
        p = Path(self.model_name)
        return p if p.exists() else None

    def _can_import_onnx(self) -> bool:
        try:
            import huggingface_hub  # noqa: F401
            import onnxruntime  # noqa: F401
            import tokenizers  # noqa: F401

            return True
        except ImportError:
            return False

    def _load_onnx_artifacts(self) -> bool:
        """Load ONNX Runtime session + Rust tokenizer without importing PyTorch."""
        import onnxruntime as ort
        from tokenizers import Tokenizer

        local_dir = self._is_local_path()
        if local_dir is not None:
            onnx_file = local_dir / "onnx" / "model.onnx"
            if not onnx_file.exists():
                onnx_file = local_dir / "model.onnx"
            tok_file = local_dir / "tokenizer.json"
            if not (onnx_file.exists() and tok_file.exists()):
                return False
            self.max_seq_length = _read_max_seq_length(local_dir)
            tok_path = str(tok_file)
            onnx_path = str(onnx_file)
        else:
            from huggingface_hub import hf_hub_download

            def _download(filename: str) -> str:
                try:
                    return hf_hub_download(
                        repo_id=self.model_name,
                        filename=filename,
                        local_files_only=True,
                    )
                except Exception:
                    return hf_hub_download(
                        repo_id=self.model_name,
                        filename=filename,
                    )

            try:
                tok_path = _download("tokenizer.json")
                onnx_path = _download("onnx/model.onnx")
            except Exception as exc:
                logger.info(
                    "ONNX artifacts unavailable for %s (%s); will check SentenceTransformer fallback.",
                    self.model_name,
                    type(exc).__name__,
                )
                return False

            try:
                sbert_cfg = _download("sentence_bert_config.json")
                self.max_seq_length = _read_max_seq_length(Path(sbert_cfg).parent)
            except Exception:
                self.max_seq_length = DEFAULT_MAX_SEQ_LENGTH

        tok = Tokenizer.from_file(tok_path)
        tok.enable_truncation(max_length=self.max_seq_length)
        pad_id = tok.token_to_id("[PAD]")
        tok.enable_padding(
            pad_id=pad_id if pad_id is not None else 0,
            pad_token="[PAD]",
        )

        sess_opts = ort.SessionOptions()
        sess_opts.intra_op_num_threads = 1
        sess_opts.inter_op_num_threads = 1
        sess_opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        # Disable non-shrinking CPU mem arena so peak batch buffers return cleanly to OS/Python.
        sess_opts.enable_cpu_mem_arena = False

        sess = ort.InferenceSession(
            onnx_path,
            sess_options=sess_opts,
            providers=["CPUExecutionProvider"],
        )
        self._tokenizer = tok
        self._ort_session = sess
        self._ort_input_names = {inp.name for inp in sess.get_inputs()}
        self._loaded_backend = "onnx"
        logger.info(
            "Initialized ONNX Runtime embedder for %s (max_seq_length=%d, batch_size=%d).",
            self.model_name,
            self.max_seq_length,
            self.batch_size,
        )
        return True

    def _load_sentence_transformer(self) -> None:
        """Load PyTorch SentenceTransformer with single-thread limits."""
        import torch
        from sentence_transformers import SentenceTransformer

        torch.set_num_threads(1)
        try:
            torch.set_num_interop_threads(1)
        except RuntimeError:
            pass

        try:
            model = SentenceTransformer(self.model_name, local_files_only=True)
        except OSError:
            model = SentenceTransformer(self.model_name)

        self._model = model
        self._loaded_backend = "sentence_transformers"
        logger.info(
            "Initialized SentenceTransformer embedder for %s (batch_size=%d).",
            self.model_name,
            self.batch_size,
        )

    def _load_model(self):
        """Thread-safe lazy loader selecting ONNX Runtime or SentenceTransformer."""
        if self._loaded_backend is not None:
            return self._ort_session if self._loaded_backend == "onnx" else self._model

        with self._load_lock:
            if self._loaded_backend is not None:
                return self._ort_session if self._loaded_backend == "onnx" else self._model

            with _GLOBAL_MODEL_LOCK:
                if self._loaded_backend is not None:
                    return (
                        self._ort_session
                        if self._loaded_backend == "onnx"
                        else self._model
                    )

                if self.requested_backend == "onnx":
                    if not self._load_onnx_artifacts():
                        raise RuntimeError(
                            f"ONNX artifacts could not be loaded for model '{self.model_name}'."
                        )
                    return self._ort_session

                if self.requested_backend == "sentence_transformers":
                    self._load_sentence_transformer()
                    return self._model

                # 'auto' mode: prefer lightweight ONNX Runtime when supported to stay under low RAM limits
                local_dir = self._is_local_path()
                prefer_onnx = self._can_import_onnx() and (
                    local_dir is None
                    or (local_dir / "onnx" / "model.onnx").exists()
                    or (local_dir / "model.onnx").exists()
                )
                if prefer_onnx and self._load_onnx_artifacts():
                    return self._ort_session

                self._load_sentence_transformer()
                return self._model

    def _encode_onnx_batch(self, batch: list[str]) -> list[list[float]]:
        encs = self._tokenizer.encode_batch(batch)
        input_ids = np.array([e.ids for e in encs], dtype=np.int64)
        attention_mask = np.array([e.attention_mask for e in encs], dtype=np.int64)
        feed: dict[str, np.ndarray] = {}
        if "input_ids" in self._ort_input_names:
            feed["input_ids"] = input_ids
        if "attention_mask" in self._ort_input_names:
            feed["attention_mask"] = attention_mask
        if "token_type_ids" in self._ort_input_names:
            feed["token_type_ids"] = np.array([e.type_ids for e in encs], dtype=np.int64)

        outputs = self._ort_session.run(None, feed)
        token_embeddings = outputs[0]
        mask = attention_mask.astype(np.float32)[..., None]
        summed = np.sum(token_embeddings * mask, axis=1)
        counts = np.clip(np.sum(mask, axis=1), a_min=1e-9, a_max=None)
        pooled = summed / counts
        norms = np.clip(
            np.linalg.norm(pooled, axis=1, keepdims=True), a_min=1e-12, a_max=None
        )
        normalized = (pooled / norms).astype(np.float32)
        rows = normalized.tolist()
        del encs, input_ids, attention_mask, feed, outputs, token_embeddings, mask, summed, counts, pooled, norms, normalized
        return rows

    def _encode_st_batch(self, batch: list[str]) -> list[list[float]]:
        import torch

        with torch.inference_mode():
            vectors = self._model.encode(
                batch,
                batch_size=len(batch),
                normalize_embeddings=True,
                show_progress_bar=False,
            )
            rows = [vec.tolist() for vec in vectors]
        del vectors
        return rows

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        self._load_model()
        results: list[list[float]] = []
        bs = self.batch_size
        with self._encode_lock:
            for start in range(0, len(texts), bs):
                batch = texts[start : start + bs]
                if self._loaded_backend == "onnx":
                    results.extend(self._encode_onnx_batch(batch))
                else:
                    results.extend(self._encode_st_batch(batch))
        if len(texts) > bs:
            gc.collect()
        return results

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]


@lru_cache(maxsize=4)
def _get_cached_embedder(resolved_model: str, resolved_backend: str) -> HuggingFaceEmbedder:
    return HuggingFaceEmbedder(
        model_name=resolved_model,
        backend=resolved_backend,
    )


def get_embedder(
    model_name: str | None = None,
    backend: str | None = None,
) -> HuggingFaceEmbedder:
    """Return cached HuggingFaceEmbedder instance."""
    resolved_model = model_name or str(
        _resolve_embedding_setting("EMBEDDING_MODEL_NAME", Config.EMBEDDING_MODEL_NAME)
    )
    resolved_backend = backend or str(
        _resolve_embedding_setting("EMBEDDING_BACKEND", Config.EMBEDDING_BACKEND)
    )
    return _get_cached_embedder(resolved_model, resolved_backend)


def build_fdp_document(fdp: dict) -> str:
    """Construct rich semantic text for embedding an FDP program."""
    category_names = ", ".join(
        c["name"] for c in fdp.get("categories", []) if c.get("name")
    )
    if not category_names and fdp.get("primary_category_name"):
        category_names = fdp["primary_category_name"]
    return (
        f"Title: {fdp['title']}\n"
        f"Categories: {category_names}\n"
        f"Topics: {fdp.get('topics', '')}\n"
        f"Description: {fdp.get('description', '')}\n"
        f"Organizer: {fdp.get('organizer', '')} ({fdp.get('mode', 'Online')})"
    )
