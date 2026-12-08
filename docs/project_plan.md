# Project Implementation Plan

## Locked Technology Decisions
1. **Vector Database:** ChromaDB (FAISS will not be used).
2. **Relational Database:** SQLite3 (normalized schema with foreign key enforcement).
3. **Production WSGI Server (Linux Deployment):** Gunicorn (mandatory).
4. **Local Development Server (Windows):** Flask's built-in development server.
5. **Required Stack Preservation:** React.js, Vite, Tailwind CSS, Python, Flask, SQLite3, Groq Cloud API, Hugging Face `sentence-transformers` (`all-MiniLM-L6-v2`), ChromaDB, Git/GitHub, Vercel + Linux Gunicorn host.

## Milestones
- **Milestone 0 — Environment & Scaffold:** Python 3.12 via `uv`, `backend/.venv`, Git + `.gitignore`, directory layout, Flask backend with `/api/health`, Gunicorn in `requirements.txt`, React + Vite + Tailwind CSS frontend scaffold, separate verification of backend & frontend.
- **Milestone 1 — Relational Database & Synthetic Seeding:** 9+ normalized SQLite tables, indexes, foreign keys, repeatable seeder (10+ synthetic faculty, 20+ synthetic FDPs, varied attendance), database unit tests.
- **Milestone 2 — Core Backend CRUD APIs:** Modular Flask Blueprints & services for Faculty, Subjects, Research Interests, FDPs, Attendance (duplicate prevention), Dashboard statistics, validation, and consistent JSON errors + API tests.
- **Milestone 3 — Rule-Based Skill Gap Engine:** Transparent Python taxonomy & mapping logic distinguishing directly relevant, partially relevant, and unrelated categories, framing gaps strictly as potential FDP coverage gaps + unit/API tests.
- **Milestone 4 — AI & RAG Pipeline:** `sentence-transformers/all-MiniLM-L6-v2` embeddings, persistent ChromaDB store (deterministic IDs, update/delete re-indexing), hybrid retrieval + ranking, Groq structured JSON explanation + validation against SQLite records, deterministic non-LLM fallback + tests.
- **Milestone 5 — Frontend Application:** Complete React UI (Dashboard with charts, Faculty CRUD, FDP Catalogue CRUD, Attendance Management, Skill Gap Analysis, AI Recommendations, About Project, optional Admin access with demo security caveats) wired to real backend APIs.
- **Milestone 6 — Documentation, Viva Prep & Deployment:** Complete `docs/` suite (architecture, ER diagram, DFD, RAG workflow, API docs, viva Q&A), Vercel + Linux Gunicorn deployment config, persistence guidance, and full end-to-end test run.
