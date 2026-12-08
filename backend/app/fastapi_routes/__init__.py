"""FastAPI route package aggregating all Skill Gap & FDP Recommender API routers."""

from app.fastapi_routes.attendance import router as attendance_router
from app.fastapi_routes.auth import router as auth_router
from app.fastapi_routes.dashboard import router as dashboard_router
from app.fastapi_routes.datasets import router as datasets_router
from app.fastapi_routes.documents import router as documents_router
from app.fastapi_routes.embeddings import router as embeddings_router
from app.fastapi_routes.external_fdps import router as external_fdps_router
from app.fastapi_routes.faculty import router as faculty_router
from app.fastapi_routes.fdps import router as fdps_router
from app.fastapi_routes.health import router as health_router
from app.fastapi_routes.recommendations import router as recommendations_router
from app.fastapi_routes.skill_gaps import router as skill_gaps_router
from app.fastapi_routes.taxonomy import router as taxonomy_router

ALL_ROUTERS = (
    health_router,
    auth_router,
    faculty_router,
    fdps_router,
    attendance_router,
    taxonomy_router,
    dashboard_router,
    skill_gaps_router,
    recommendations_router,
    embeddings_router,
    documents_router,
    datasets_router,
    external_fdps_router,
)

__all__ = ["ALL_ROUTERS"]
