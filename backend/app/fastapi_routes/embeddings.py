"""FastAPI REST routes for ChromaDB embedding status and re-indexing."""

from fastapi import APIRouter, Request
from app.ai.vector_store import get_vector_store_status, reindex_all_fdps
from app.fastapi_routes._helpers import read_json_object

router = APIRouter(prefix="/api/embeddings", tags=["embeddings"])


@router.get("/status")
def embeddings_status():
    return get_vector_store_status()


@router.post("/reindex")
async def embeddings_reindex(request: Request):
    payload = await read_json_object(request, allow_empty=True)
    force = bool(payload.get("force", False))
    summary = reindex_all_fdps(force=force)
    return {"message": "FDP embeddings synchronized with ChromaDB.", **summary}
