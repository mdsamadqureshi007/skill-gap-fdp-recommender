# System Architecture, RAG Workflow & Viva Guide

## 1. Architecture Overview

- **Frontend (React.js + Vite + Tailwind CSS):** Single-page academic dashboard communicating exclusively via JSON over HTTP (`VITE_API_BASE_URL`). Contains zero database logic and zero API secrets.
- **Backend (Python 3.12 + Flask REST API):** Validates inputs, executes parameterized SQLite queries, runs deterministic skill-gap rules, orchestrates embeddings/ChromaDB search, invokes Groq, and validates LLM responses.
- **Relational Store (SQLite3):** Authoritative source of truth for faculty, subjects, research interests, FDP catalogue, and attendance.
- **Embeddings + Vector Store (`sentence-transformers/all-MiniLM-L6-v2` + ChromaDB):** Converts FDP text and faculty gap queries into 384-dimensional unit vectors persisted in `data/chroma_db` using deterministic IDs (`fdp_<id>`) to prevent duplicates.
- **LLM Explainer (Groq Cloud API):** Generates readable explanations strictly grounded in retrieved SQLite FDPs, with automatic Python fallback when `GROQ_API_KEY` is missing or an API error occurs.

## 2. Transparent RAG Pipeline (13 Steps)

1. Retrieve faculty profile from SQLite.
2. Retrieve faculty's FDP attendance history.
3. Run deterministic Python rule-based coverage analysis.
4. Identify uncovered directly relevant (`High`) and domain-adjacent (`Moderate`) potential coverage gaps.
5. Build retrieval query combining department, subjects, research interests, and uncovered gap categories.
6. Encode query via `sentence-transformers/all-MiniLM-L6-v2`.
7. Search persistent ChromaDB collection (`fdp_catalogue`, cosine space).
8. Hydrate candidate FDPs from SQLite and exclude already-attended FDPs.
9. Score and rank candidates (`0.55 * semantic_similarity + 0.30 * gap_alignment + 0.15 * keyword_overlap`), filtering below `0.25`.
10. Send profile, gaps, and real retrieved SQLite candidates to Groq requesting structured JSON.
11. Validate returned `fdp_id`s against the retrieved candidate set (discard any fabricated IDs).
12. Populate FDP metadata (`title`, `organizer`, `start_date`, `end_date`, `duration_hours`) exclusively from SQLite.
13. Return validated recommendations (or deterministic Python fallback explanations).

## 3. Deployment & Persistence Considerations

- **Frontend (Vercel):** Set Root Directory to `frontend` and configure `VITE_API_BASE_URL` pointing to your deployed Flask API URL.
- **Backend (Linux + Gunicorn):** Run `gunicorn run:app --config gunicorn.conf.py`. Set `GROQ_API_KEY`, `CORS_ORIGINS`, `DATABASE_PATH`, and `CHROMA_PERSIST_DIR` as environment variables.
- **Storage Limitation:** Ephemeral containers (such as free-tier PaaS dynos without attached disks) reset local filesystem storage on restart/redeploy, which erases SQLite `.db` and ChromaDB files. For production persistence, attach a persistent disk volume pointing `DATABASE_PATH` and `CHROMA_PERSIST_DIR` to the mounted path (or re-run `python -m app.database.seed` + `/api/embeddings/reindex` for demo deployments).

## 4. Likely Viva Questions & Key Answers

- **Q: Why combine SQLite3 AND ChromaDB instead of using only one database?**
  - *A:* SQLite3 handles exact relational facts, constraints, joins, and duplicate-attendance prevention; ChromaDB handles semantic vector similarity search over unstructured descriptions and topics.
- **Q: Does not attending an FDP mean a faculty member lacks that skill?**
  - *A:* No. Uncovered categories represent **potential FDP coverage gaps** in recorded formal training, not lack of competence.
- **Q: How do you prevent LLM hallucinations?**
  - *A:* Retrieval is restricted to our SQLite catalogue via ChromaDB, Groq receives only retrieved candidate records with strict JSON instructions, and the backend discards any `fdp_id` not present in the retrieved set while populating all FDP metadata from SQLite.
- **Q: Why use `gunicorn` on Linux but Flask's dev server on Windows?**
  - *A:* Gunicorn depends on Unix/POSIX `fcntl` and process forking, which are unavailable natively on Windows; Flask's built-in server is used for Windows local development while Gunicorn serves production traffic on Linux.
