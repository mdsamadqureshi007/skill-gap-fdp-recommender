# Skill Gap & FDP Recommender

An academic web application that helps colleges and faculty members manage teaching and research profiles, track Faculty Development Programme (FDP) attendance, identify potential FDP coverage gaps, and discover relevant FDPs from a shared institutional catalogue using rule-based analysis, semantic vector search (Hugging Face + ChromaDB), and optional LLM explanations (Groq).

> **Important Note:** Not attending an FDP in a topic does **not** mean a faculty member lacks that skill. This system only highlights **potential FDP coverage gaps** by comparing recorded teaching subjects and research interests against logged FDP attendance.
>
> **Real-Data First:** By default, the database starts **empty** (with only the 10 built-in skill categories). Synthetic demo data is never added automatically unless an administrator explicitly enables it from the Import Dataset or Dashboard page.

---

## About the Project

Universities and engineering colleges encourage faculty members to attend Faculty Development Programmes (FDPs) regularly to stay updated with new subjects, tools, and research areas. In practice, three common problems make this difficult:

1. Faculty training records are scattered across resumes, spreadsheets, and individual folders.
2. It is hard to see which subjects or research areas already have supporting FDP attendance and which ones do not.
3. Finding suitable upcoming FDPs manually from brochures and websites takes time.

We built **Skill Gap & FDP Recommender** to bring this workflow into one simple web app. Each faculty member can register, upload their resume or LinkedIn PDF, review their extracted details before saving, check their potential training coverage gaps, log attended FDPs, and view personalized FDP recommendations. Administrators maintain the central FDP catalogue, import institutional CSV/Excel datasets, and review external FDP submissions.

---

## Technologies Used

| Area | Technologies | Purpose in This Project |
| :--- | :--- | :--- |
| **Frontend** | React 19, Vite 8, Tailwind CSS v4 | Responsive web interface, role-aware navigation, charts, forms, and CSV exports |
| **Backend API** | Python 3.12, FastAPI, Uvicorn, Gunicorn (with optional Flask rollback) | REST API, request validation, file uploads, OpenAPI docs (`/docs`), and ASGI middleware |
| **Database** | SQLite3 (`PRAGMA foreign_keys = ON`) | Normalized 15-table relational database for users, faculty, FDPs, attendance, and staging |
| **Embeddings & Vector DB** | Hugging Face `sentence-transformers/all-MiniLM-L6-v2`, ChromaDB | Encodes faculty queries and FDP descriptions into 384-dimensional vectors for cosine similarity search |
| **Generative AI** | Groq Cloud API (`openai/gpt-oss-120b` default) + Python fallback | Optional resume/FDP extraction assistance and grounded recommendation explanations |
| **Authentication & Security** | `bcrypt`, `PyJWT`, HttpOnly Cookies, CSRF double-submit tokens | Password hashing, JWT sessions, token revocation, role-based access, and CSRF protection |
| **Document & Data Parsing** | `pypdf`, `python-docx`, `openpyxl` | Text extraction from `.pdf`, `.docx`, `.doc`, `.txt` files and CSV/Excel dataset import/export |
| **MLOps & Tracking** | PyTorch (`sentence-transformers`), MLflow | Contrastive fine-tuning pipeline, retrieval evaluation, and local experiment tracking |
| **Monitoring & DevOps** | Prometheus, Grafana, Docker, Docker Compose, GitHub Actions | `/metrics` instrumentation, dashboards, container builds, CI checks, Vercel/Render/Cloud Run configs |

---

## Features

### Faculty Features
- **Self-Registration & Login:** Any faculty member can create an account, sign in securely, and sign out.
- **Resume / LinkedIn Document Upload:** Upload `.pdf`, `.docx`, `.doc`, `.txt`, or LinkedIn PDF exports (or paste profile text) to extract structured details such as name, department, subjects, research interests, qualifications, and skills.
- **Preview Before Saving:** Extracted fields are shown in an editable preview first so the faculty member can correct mistakes or choose specific fields to merge before saving.
- **Personal Profile Management:** Create and update a single linked faculty profile pre-filled with the user's registered name and email.
- **Shared FDP Catalogue:** Browse and search all FDPs maintained by administrators.
- **Skill-Gap Coverage Analysis:** View direct matches, moderate domain-adjacent gaps, covered categories, and coverage percentages with visual charts.
- **Personalized FDP Recommendations:** Get ranked FDP suggestions based on profile similarity, gap alignment, and keyword overlap, along with readable explanations.
- **Attendance Tracking & Dashboard:** Log attended FDPs (without duplicates) and view personal stats on the dashboard.

### Admin Features
- **Full FDP Catalogue Management:** Create, edit, and delete FDP programs, including primary and secondary skill categories.
- **Bulk CSV / Excel Import & Export:** Import faculty, FDP, and attendance sheets with duplicate checks, detailed row-level error reporting, and CSV export.
- **External FDP Review Queue:** Add official/RSS/webpage sources or upload FDP brochures/URLs to a staging table, check duplicates, and approve or reject candidates before they enter the live catalogue.
- **ChromaDB Sync Control:** View vector store sync status and manually trigger a full embedding re-index (`/api/embeddings/reindex`).
- **Workspace & Demo Controls:** View institution-wide dashboard summaries and toggle or clear demo sample data when needed.

### Role-Based Access & Data Isolation
- Every public signup creates a `faculty` account only—never an `admin`.
- A faculty user can only view and edit **their own** linked faculty profile, attendance records, skill-gap report, and recommendations.
- One faculty user cannot create multiple profiles, overwrite another user's profile link, or view/modify another faculty member's data.
- Administrative endpoints (`POST/PUT/DELETE /api/fdps`, dataset imports, external queue management, and embedding re-indexing) strictly require `admin` role permissions on the backend.

---

## How Our Project Works

1. **Account Creation & Login:** A faculty member registers via `/api/auth/register` or logs in via `/api/auth/login`. The backend sets an `HttpOnly` JWT cookie and a CSRF token.
2. **Document Upload or Manual Profile Entry:** The faculty member either opens **Upload Resume / Docs** (supporting `.pdf`, `.docx`, `.doc`, `.txt`, LinkedIn PDF, or pasted text) or fills out **My Profile** manually.
3. **Extraction & User Review:** For uploaded documents or pasted text, the backend extracts text safely from a temporary file and parses candidate fields (without auto-saving) using Groq LLM (on PII-scrubbed text) when `GROQ_API_KEY` is configured, or deterministic parser rules otherwise. The user reviews, edits, and confirms what should be saved.
4. **Atomic Profile Creation & Linking:** When a new faculty user saves their profile, the backend creates the `faculty` row and binds `users.faculty_id` inside a single SQLite transaction, ensuring no duplicate profiles or email takeovers occur.
5. **Rule-Based Skill-Gap Analysis:** The analyzer maps the faculty member's subjects and research interests to the 10 curated `skill_categories`, compares them against attended FDPs, and classifies uncovered categories into **high-priority direct gaps** and **moderate adjacent gaps**.
6. **Semantic Retrieval with ChromaDB:** The recommender builds a query string from the faculty profile and identified skill gaps, embeds it into a 384-dimensional vector using `all-MiniLM-L6-v2`, and queries ChromaDB for top matching FDPs (excluding expired or already attended FDPs by default).
7. **Hybrid Ranking & Explanations:** Candidates are ranked using a hybrid formula combining semantic similarity (`55%`), gap alignment (`30%`), and keyword overlap (`15%`). If `GROQ_API_KEY` is configured, PII-scrubbed candidate context is sent to Groq to generate readable explanations; otherwise, the app uses a built-in deterministic Python explanation generator.
8. **Dashboard & Admin Catalogue Updates:** Faculty members view their results and log attendance from the React UI, while administrators keep the shared FDP catalogue updated through manual entry, CSV/Excel imports, or the External FDP Queue (each update automatically syncs ChromaDB vectors).

---

## System Architecture

The React frontend sends requests to `/api/*` using `credentials: 'include'` and the `X-CSRF-Token` header on state-changing calls. In local development, Vite proxies `/api` and `/metrics` to the FastAPI backend (`http://127.0.0.1:5000`). On the backend, FastAPI handles authentication, validation, SQLite persistence, ChromaDB synchronization, Prometheus `/metrics`, and optional Groq calls.

```mermaid
flowchart LR
    UI["React + Vite Frontend"] -->|"/api/* (HttpOnly JWT + CSRF)"| API["FastAPI Backend (Uvicorn)"]
    API --> AUTH["Auth & RBAC Layer (bcrypt + PyJWT)"]
    API --> SQL[("SQLite3 Database (15 Tables)")]
    API --> DOC["Document Extractor (pypdf / python-docx)"]
    API --> GAP["Python Skill-Gap Analyzer"]
    API --> RAG["Hybrid Recommender"]
    RAG --> EMB["Hugging Face all-MiniLM-L6-v2"]
    EMB <--> VDB[("ChromaDB Vector Store")]
    DOC -->|"(Optional, PII-scrubbed)"| GROQ["Groq Cloud API"]
    DOC -->|"Fallback if key missing"| FB["Deterministic Python Fallback"]
    RAG -->|"When GROQ_API_KEY is set (PII-scrubbed)"| GROQ
    RAG -->|"When key missing or unavailable"| FB
    API -->|"/metrics"| PROM["Prometheus & Grafana"]
```

---

## Authentication and Security

- **Password Hashing:** Passwords are validated for strength (minimum length 8 with uppercase, lowercase, and digit) and hashed with `bcrypt` before storing in `users`.
- **Stateless + Revocable JWT Sessions:** Tokens are signed with `HS256` (`JWT_SECRET_KEY`, enforced `>= 32` characters in production) and stored in `HttpOnly` cookies rather than `localStorage`. On logout, the token `jti` is recorded in `auth_revoked_tokens` so logged-out tokens cannot be reused.
- **CSRF Protection:** State-changing requests (`POST`, `PUT`, `PATCH`, `DELETE`) verify the `X-CSRF-Token` header against the CSRF cookie in both FastAPI and the Flask rollback mode.
- **Secure Admin Provisioning:** Public signup cannot create admins. Administrators are bootstrapped securely via environment variables (`ADMIN_BOOTSTRAP_EMAIL`, `ADMIN_BOOTSTRAP_NAME`, `ADMIN_BOOTSTRAP_PASSWORD`) or via the CLI tool (`python -m app.database.create_admin`) using `getpass`.
- **Data Isolation & Atomic Linking:** Non-admin routes filter faculty, attendance, skill-gap, and recommendation queries to `user["faculty_id"]`. Conditional SQL updates prevent overwriting an existing user-to-faculty link.
- **Upload & Privacy Protections:** Uploaded documents are capped (`10 MB` for documents, `16 MB` global payload limit), checked by extension and magic bytes, and cleaned up after extraction. Personally identifiable information (emails, phone numbers, URLs) is scrubbed before sending prompts to Groq.
- **Security Headers:** Responses automatically include `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, and `Cache-Control: no-store` on `/api/*`.

---

## Machine Learning and AI

### 1. Transparent Rule-Based Skill-Gap Analysis
The backend seeds 10 academic `skill_categories` (such as Generative AI & LLMs, Machine Learning & Deep Learning, Cloud & MLOps, Cybersecurity, etc.). Subjects and research interests are mapped to categories by foreign key or whole-word keyword matching. Comparing those mapped categories with attended FDPs produces:
- **Covered Categories** (already supported by logged FDPs)
- **Direct Potential Gaps** (relevant to the faculty member's subjects/research with no attended FDP)
- **Moderate Adjacent Gaps** (other categories within the same `parent_domain`)

### 2. Semantic Retrieval & Hybrid Recommendation
- **Embedding Model:** `sentence-transformers/all-MiniLM-L6-v2` (384 dimensions, L2-normalized CPU inference, 256-token max sequence length).
- **Vector Store:** Persistent ChromaDB (`fdp_catalogue` collection, `cosine` distance). Each SQLite FDP is stored under deterministic ID `fdp_<id>` with a SHA-256 `content_hash` so unchanged FDPs are skipped during re-indexing and deleted FDPs are pruned automatically.
- **Scoring Formula:**
  - `0.55 * semantic_similarity + 0.30 * gap_alignment_score + 0.15 * keyword_overlap_score`
  - Candidates below `0.25` relevance, expired FDPs (`end_date < today` by default), and already-attended FDPs are filtered out.

### 3. Role of Groq & Fallback Behaviour
Groq (`Config.GROQ_MODEL`, default `openai/gpt-oss-120b`) is optional. When `GROQ_API_KEY` is configured, it enriches document extraction and generates natural-language explanations strictly grounded in retrieved catalogue FDPs. If `GROQ_API_KEY` is unset or an external request fails, the application cleanly falls back to deterministic rule-based extraction and template explanations without crashing.

### 4. Fine-Tuning & MLflow Experiment Tracking (Honest Status)
The repository includes a modular contrastive training and evaluation pipeline under `backend/app/mlops/` (`dataset_prep.py`, `trainer.py`, `evaluator.py`, `mlflow_tracking.py`, `run_stage2.py`) integrated with local MLflow (`backend/mlruns/`).

- **Important Transparency Note:** Because the project database ships empty (`0` real institutional faculty profiles, `0` real FDPs, and `0` human-annotated pairs in `data/annotations/faculty_fdp_annotations.csv`), the fine-tuning model has **not** been trained or validated on real institutional faculty/FDP datasets yet.
- To verify the pipeline end-to-end without inventing data, we ran a clearly tagged **SQLite Taxonomy Pilot** (`sqlite_taxonomy_pilot_only_not_for_prod`) using only the 37 curated `subjects` and `research_interests` category mappings (`28` train / `9` held-out validation queries across `10` category documents). Production embedding inference continues to use the pretrained `sentence-transformers/all-MiniLM-L6-v2` model until real annotated institutional data is collected (`data/annotations/ANNOTATION_GUIDE.md`).

---

## Project Folder Structure

```text
skill-gap-fdp-recommender/
├── backend/
│   ├── app/
│   │   ├── ai/                  # Embeddings, ChromaDB store, recommender, Groq client, extractor, PII sanitizer
│   │   ├── database/            # schema.sql, db.py, seed.py, create_admin.py CLI
│   │   ├── fastapi_routes/      # Active FastAPI APIRouter modules (auth, faculty, fdps, etc.)
│   │   ├── mlops/               # Dataset prep, trainer, evaluator, MLflow tracking, Stage 2 runner
│   │   ├── models/              # SQLite data access modules (users, faculty, fdps, attendance, taxonomy)
│   │   ├── routes/              # Legacy Flask blueprints kept for BACKEND_FRAMEWORK=flask rollback
│   │   ├── services/            # Auth, skill-gap, dashboard, dataset import/export, document, external FDP logic
│   │   ├── utils/               # Input validators and structured ApiError exceptions
│   │   ├── config.py            # Environment-driven configuration
│   │   ├── fastapi_app.py       # Default FastAPI ASGI factory, security/metrics middleware
│   │   ├── metrics.py           # Prometheus counters, histograms, and gauges (/metrics)
│   │   └── __init__.py          # Framework switcher (fastapi default / flask rollback)
│   ├── tests/                   # 13 pytest modules covering auth, RAG, documents, MLOps, FastAPI, security
│   ├── .env.example             # Safe template for backend environment variables
│   ├── Dockerfile               # Production container image (Python 3.12 + Uvicorn)
│   ├── gunicorn.conf.py         # Gunicorn + UvicornWorker settings
│   ├── Procfile                 # Process command for PaaS hosts like Render
│   ├── requirements-prod.txt    # Lightweight production dependencies (ONNX inference, no PyTorch/MLflow)
│   ├── requirements.txt         # Full pinned Python dependencies (includes training/MLOps & tests)
│   └── run.py                   # Application entry point
├── frontend/
│   ├── src/
│   │   ├── components/          # Layout, navigation, charts, ConfirmModal, FacultyFormModal, FdpFormModal
│   │   ├── context/             # AuthContext (session refresh, CSRF clearing, login/register/logout)
│   │   ├── pages/               # Dashboard, Login, Register, Faculty, FDP Catalogue, Attendance, Skill Gaps, Recommendations, Document Upload, Import Dataset, External Queue, About
│   │   ├── services/api.js      # Fetch wrapper with credentials: 'include' & X-CSRF-Token handling
│   │   ├── App.jsx
│   │   └── index.css
│   ├── .env.example
│   ├── Dockerfile               # Multi-stage Vite + Nginx container
│   ├── nginx.conf               # Reverse proxy for /api/ in containerized setup
│   ├── package.json
│   ├── vercel.json              # Vercel SPA routing and Vite build settings
│   └── vite.config.js           # Local dev /api and /metrics proxy
├── data/
│   └── annotations/             # Annotation guide and CSV template for future real-pair fine-tuning
├── deploy/cloudrun/             # Google Cloud Run YAML + deploy scripts (.sh / .ps1)
├── docs/                        # Architecture, database schema, and planning docs
├── monitoring/                  # Prometheus scrape config and pre-provisioned Grafana dashboard
├── .github/workflows/           # CI tests/builds + manual Cloud Run CD workflow
├── docker-compose.yml           # Local/container full stack (backend + frontend)
├── docker-compose.monitoring.yml# Prometheus + Grafana compose override
├── MLOPS_IMPLEMENTATION.md      # Detailed MLOps stages 1–8 notes
└── README.md
```

---

## Installation and Local Setup

### Prerequisites
- Python 3.12+
- Node.js 20+ (CI uses Node 22) and `npm`
- Git

### 1. Clone the Repository
```powershell
git clone <your-repository-url>
cd skill-gap-fdp-recommender
```

### 2. Backend Setup (Windows PowerShell)
```powershell
cd backend

# Create virtual environment and install dependencies
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt

# Copy environment template
Copy-Item .env.example .env
```

Review `backend/.env` and set values as needed:
- `JWT_SECRET_KEY`: optional in local dev (ephemeral secret generated automatically), **required (>= 32 chars)** in production.
- `GROQ_API_KEY`: optional; leave blank to run with deterministic Python fallback mode.
- `DATABASE_PATH`: defaults to `../data/skill_gap_fdp.db`.
- `CHROMA_PERSIST_DIR`: defaults to `../data/chroma_db`.

Start the FastAPI backend server from the `backend/` folder (`backend/run.py` exports `app = create_app()` and runs Uvicorn for FastAPI by default, or Flask if `BACKEND_FRAMEWORK=flask` is set):
```powershell
python run.py
# Equivalent direct ASGI command from backend/:
# .\.venv\Scripts\python.exe -m uvicorn run:app --host 127.0.0.1 --port 5000
```
The API runs at `http://127.0.0.1:5000` (health check: `GET http://127.0.0.1:5000/api/health`, Swagger UI: `http://127.0.0.1:5000/docs`).

*(Optional)* Create your first administrator account interactively from the terminal without hardcoding passwords:
```powershell
.\.venv\Scripts\python.exe -m app.database.create_admin --email admin@college.edu --name "FDP Coordinator"
```

### 3. Frontend Setup (New Terminal)
```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```
By default, `VITE_API_BASE_URL` in `frontend/.env.example` is empty so Vite's dev proxy forwards `/api` requests to `http://127.0.0.1:5000` with same-origin `HttpOnly` cookies. Open `http://localhost:5173` in your browser.

---

## Deployment

Live deployment URLs depend on each environment's Vercel/Render configuration and are intentionally not hardcoded in this repository.

### Frontend (Vercel)
- Import the repository in Vercel with **Root Directory** set to `frontend`.
- [frontend/vercel.json](frontend/vercel.json) runs `npm run build` (`dist/`) and rewrites frontend routes to `/index.html` for SPA navigation (no `/api` proxy rewrites are configured in `vercel.json`).
- Set `VITE_API_BASE_URL` in Vercel environment variables to your deployed Render backend URL (for example `https://<your-service>.onrender.com`), because `frontend/src/services/api.js` prefixes API requests with `VITE_API_BASE_URL`.

### Backend (Render / Linux Host)
- Set **Root Directory** to `backend` and **Build Command** to `pip install -r requirements-prod.txt` (lightweight ONNX Runtime serving dependencies; use `pip install -r requirements.txt` only if running MLOps Stage 2/3 training or `pytest` inside the same environment).
- **Start Command:** `backend/Procfile` starts FastAPI on Render via:
  ```bash
  uvicorn run:app --host 0.0.0.0 --port ${PORT:-5000} --workers 1
  ```
  (Alternatively, `gunicorn run:app --config gunicorn.conf.py` uses `uvicorn.workers.UvicornWorker` with `workers = 1`; `backend/Dockerfile` binds port `8080` with the same `uvicorn run:app --workers 1` pattern. Single-worker mode prevents duplicate model copies and SQLite/ChromaDB lock contention.)
- Configure required & recommended memory-tuning environment variables on Render:
  - `FLASK_ENV=production`
  - `WEB_CONCURRENCY=1`
  - `JWT_SECRET_KEY=<32+-char-random-secret>`
  - `CORS_ORIGINS=https://<your-vercel-domain>`
  - `AUTH_COOKIE_SAMESITE=none` and `AUTH_COOKIE_SECURE=true` (when frontend and backend are on different domains)
  - `EMBEDDING_BACKEND=auto` and `EMBEDDING_BATCH_SIZE=4` (uses lightweight ONNX Runtime inference for `all-MiniLM-L6-v2` in bounded batches)
  - `OMP_NUM_THREADS=1`, `MKL_NUM_THREADS=1`, `TOKENIZERS_PARALLELISM=false`, `MALLOC_ARENA_MAX=2`
  - `DATABASE_PATH=/var/data/skill_gap_fdp.db` and `CHROMA_PERSIST_DIR=/var/data/chroma_db` (mount a persistent disk if you want data to survive container restarts)
  - Optional: `GROQ_API_KEY`, `ADMIN_BOOTSTRAP_EMAIL`, `ADMIN_BOOTSTRAP_NAME`, `ADMIN_BOOTSTRAP_PASSWORD`

### Docker & Additional Included Configs
- Run backend + frontend containers locally with [docker-compose.yml](docker-compose.yml):
  ```bash
  docker compose up --build
  ```
- Add Prometheus (`:9090`) and Grafana (`:3000`) observability with [docker-compose.monitoring.yml](docker-compose.monitoring.yml):
  ```bash
  docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
  ```
- Optional Google Cloud Run manifests and GitHub Actions CI/CD workflows are also available under `deploy/cloudrun/` and `.github/workflows/`.

---

## Testing

- **Backend Test Suite (`backend/tests/` — Verified):**
  ```powershell
  cd backend
  .\.venv\Scripts\python.exe -m pytest -v
  ```
  Verified **55 passed, 0 failed, 0 skipped** across 13 test modules covering authentication, RBAC, faculty isolation, SQLite transactions, document extraction, dataset imports, external FDP staging/SSRF guards, ChromaDB/RAG retrieval, ONNX/SentenceTransformer parity & concurrency, skill-gap rules, FastAPI parity + Flask rollback, Stage 2 MLOps, and MLflow tracking.

- **Frontend Production Build (`frontend/` — Verified):**
  ```powershell
  cd frontend
  npm run build
  ```
  Verified `vite build` succeeded cleanly (`dist/` bundle generated).

- **Frontend Linter (`frontend/` — Runs in Linux CI):**
  ```powershell
  cd frontend
  npm run lint
  ```
  Runs `oxlint` in GitHub Actions Linux CI (`.github/workflows/ci.yml`). On Windows hosts with Windows Application Control enabled, the native `oxlint` `.node` binary may be blocked locally and therefore was not run locally on Windows.

---

## Future Improvements

- **Real Institutional Fine-Tuning Dataset:** Collect anonymized institutional faculty profiles and human-annotated `(faculty_query, fdp_document, relevance_label)` pairs (`data/annotations/faculty_fdp_annotations.csv`) to fine-tune and benchmark the embedding model beyond the current taxonomy pilot.
- **Managed Database & Vector Infrastructure:** Replace single-instance SQLite + embedded ChromaDB with managed PostgreSQL and a dedicated vector service when scaling to multiple concurrent backend replicas.
- **Institutional SSO / OAuth Login:** Add college Google Workspace or Microsoft Entra ID SSO alongside email/password authentication.
- **Automated Reminders & Calendar Integration:** Notify faculty members of upcoming approved FDPs that match their high-priority coverage gaps.

---

## Conclusion

Through this project, we built a practical end-to-end academic platform combining structured SQLite data modeling, role-based security, document parsing, transparent Python gap analysis, ChromaDB semantic retrieval, optional Groq LLM explanations, and modern DevOps practices (FastAPI, Docker, CI/CD, MLflow, Prometheus/Grafana). The biggest lesson during development was designing honest, reproducible AI workflows—keeping user data isolated, keeping synthetic demo data separate from real data, validating extracted documents through human review before saving, and clearly documenting where real-world data annotation is still needed before promoting custom fine-tuned embeddings.
