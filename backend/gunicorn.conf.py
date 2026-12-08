"""Gunicorn production configuration for Linux cloud deployment."""

import os

bind = f"0.0.0.0:{os.getenv('PORT', '5000')}"
# Keep default workers=1 with UvicornWorker (or gthread for Flask rollback) to avoid
# loading multiple PyTorch embedding model copies in memory and SQLite/ChromaDB lock contention.
workers = int(os.getenv("WEB_CONCURRENCY", "1"))
worker_class = os.getenv("GUNICORN_WORKER_CLASS", "uvicorn.workers.UvicornWorker")
threads = int(os.getenv("GUNICORN_THREADS", "4"))
# Allow sufficient timeout for initial sentence-transformers model warm-up
timeout = int(os.getenv("GUNICORN_TIMEOUT", "120"))
accesslog = "-"
errorlog = "-"
loglevel = os.getenv("LOG_LEVEL", "info")
