"""REST API routes for ChromaDB embedding status and re-indexing."""

from flask import Blueprint, jsonify, request
from app.ai.vector_store import get_vector_store_status, reindex_all_fdps

embeddings_bp = Blueprint("embeddings", __name__, url_prefix="/api/embeddings")


@embeddings_bp.get("/status")
def embeddings_status():
    return jsonify(get_vector_store_status()), 200


@embeddings_bp.post("/reindex")
def embeddings_reindex():
    payload = request.get_json(silent=True) or {}
    force = bool(payload.get("force", False)) if isinstance(payload, dict) else False
    summary = reindex_all_fdps(force=force)
    return jsonify({"message": "FDP embeddings synchronized with ChromaDB.", **summary}), 200
