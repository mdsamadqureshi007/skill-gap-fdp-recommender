"""Hugging Face sentence-transformers embedding service."""

from functools import lru_cache
from typing import Protocol

from app.config import Config


class EmbedderProtocol(Protocol):
    """Protocol allowing lightweight test doubles in unit tests."""

    def embed_texts(self, texts: list[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class HuggingFaceEmbedder:
    """Wrapper around sentence-transformers/all-MiniLM-L6-v2."""

    def __init__(self, model_name: str | None = None):
        self.model_name = model_name or Config.EMBEDDING_MODEL_NAME
        self._model = None

    def _load_model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            try:
                # Prefer local cache first to avoid unnecessary Hugging Face Hub HTTP retries
                self._model = SentenceTransformer(
                    self.model_name, local_files_only=True
                )
            except OSError:
                self._model = SentenceTransformer(self.model_name)
        return self._model

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        model = self._load_model()
        vectors = model.encode(texts, normalize_embeddings=True)
        return [vec.tolist() for vec in vectors]

    def embed_query(self, text: str) -> list[float]:
        return self.embed_texts([text])[0]


@lru_cache(maxsize=2)
def get_embedder(model_name: str | None = None) -> HuggingFaceEmbedder:
    """Return cached HuggingFaceEmbedder instance."""
    return HuggingFaceEmbedder(model_name=model_name or Config.EMBEDDING_MODEL_NAME)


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
