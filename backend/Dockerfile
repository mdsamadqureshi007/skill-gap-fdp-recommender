FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PORT=8080 \
    HOST=0.0.0.0 \
    DATABASE_PATH=/app/data/skill_gap_fdp.db \
    CHROMA_PERSIST_DIR=/app/data/chroma_db \
    EMBEDDING_MODEL_NAME=sentence-transformers/all-MiniLM-L6-v2 \
    HF_HOME=/app/.cache/huggingface \
    BACKEND_FRAMEWORK=fastapi

WORKDIR /app/backend

RUN apt-get update && apt-get install -y --no-install-recommends \
    build-essential \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt /app/backend/requirements.txt
RUN pip install --upgrade pip && pip install -r /app/backend/requirements.txt

COPY backend/ /app/backend/

RUN mkdir -p /app/data/chroma_db /app/.cache/huggingface \
    && adduser --disabled-password --gecos "" appuser \
    && chown -R appuser:appuser /app

USER appuser

EXPOSE 8080

HEALTHCHECK --interval=30s --timeout=5s --start-period=30s --retries=3 \
    CMD python -c "import os, urllib.request; urllib.request.urlopen(f'http://127.0.0.1:{os.getenv(\"PORT\", \"8080\")}/api/health', timeout=3)" || exit 1

# Single Uvicorn worker prevents duplicate PyTorch embedding copies and SQLite/Chroma lock contention.
# Rollback to Flask if needed: BACKEND_FRAMEWORK=flask gunicorn run:app --config gunicorn.conf.py
CMD ["sh", "-c", "uvicorn run:app --host 0.0.0.0 --port ${PORT:-8080} --workers 1"]
