"""Application entry point for Uvicorn (FastAPI default) and Flask rollback (`BACKEND_FRAMEWORK=flask`)."""

import os

# Prevent multi-thread BLAS/OpenMP/tokenizer memory bloat on constrained hosts (e.g. Render 512 MB).
os.environ.setdefault("OMP_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("TOKENIZERS_PARALLELISM", "false")

from app import create_app
from app.config import Config

# ASGI callable used by Uvicorn on Linux/Cloud Run: uvicorn run:app --host 0.0.0.0 --port $PORT
# Rollback: BACKEND_FRAMEWORK=flask gunicorn run:app --config gunicorn.conf.py
app = create_app()

if __name__ == "__main__":
    framework = os.getenv("BACKEND_FRAMEWORK", "fastapi").strip().lower()
    if framework == "flask":
        app.run(
            host=app.config["HOST"],
            port=app.config["PORT"],
            debug=app.config["DEBUG"],
        )
    else:
        import uvicorn

        uvicorn.run(
            "run:app",
            host=Config.HOST,
            port=Config.PORT,
            reload=Config.DEBUG,
        )
