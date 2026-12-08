# Skill Gap and FDP Recommender — AI-Powered Application

An academic GenAI application that maintains real faculty profiles, tracks Faculty Development Program (FDP) attendance, imports CSV/Excel datasets and PDF/DOCX resumes, performs transparent Python rule-based FDP coverage gap analysis, and recommends relevant FDPs from the stored catalogue using Hugging Face embeddings, ChromaDB, and the Groq Cloud API.

> **Responsible Framing:** Not attending an FDP does **not** prove a faculty member lacks a skill. This system identifies **potential training / FDP coverage gaps** based on recorded teaching subjects, research interests, and logged attendance.  
> **Real-Data Default:** The application starts with an **empty** SQLite database (with only the 10 reference skill categories initialized). Synthetic demonstration records are **never** seeded automatically—import your own datasets, upload resumes/documents, or explicitly toggle Demo Mode from the **Import Dataset** or **Dashboard** page.

---

## Technology Stack

- **Frontend:** React.js 19, Vite 8, Tailwind CSS v4, HTML5, CSS, JavaScript
- **Backend:** Python 3.12, Flask 3.1, Flask-CORS, Gunicorn (Linux deployment)
- **Relational Database:** SQLite3 (normalized 9-table schema, foreign keys enforced)
- **Embeddings:** Hugging Face `sentence-transformers/all-MiniLM-L6-v2` (384-dim)
- **Vector Database:** ChromaDB (persistent local vector store, cosine similarity)
- **Generative AI:** Groq Cloud API (`llama-3.3-70b-versatile` or configured `GROQ_MODEL`) with deterministic Python fallback
- **Deployment:** Vercel (frontend) + Linux Python host with Gunicorn (backend)

---

## Project Structure

```text
skill-gap-fdp-recommender/
├── frontend/
│   ├── src/
│   │   ├── components/         # Layout, ConfirmModal, StatusBanner, CoverageCharts, Form Modals
│   │   ├── pages/              # Dashboard, Faculty, FDP Catalogue, Attendance, Skill Gaps, Recommendations, About
│   │   ├── services/api.js     # Centralized REST client
│   │   ├── App.jsx
│   │   └── index.css
│   ├── .env.example
│   ├── vercel.json
│   └── package.json
├── backend/
│   ├── app/
│   │   ├── ai/                 # embeddings.py, vector_store.py (ChromaDB), groq_client.py, recommender.py
│   │   ├── database/           # schema.sql, db.py, seed.py
│   │   ├── models/             # faculty_model.py, fdp_model.py, attendance_model.py, taxonomy_model.py
│   │   ├── routes/             # health, faculty, fdps, attendance, taxonomy, dashboard, skill_gaps, recommendations, embeddings
│   │   ├── services/           # skill_gap_service.py, dashboard_service.py
│   │   ├── utils/              # validators.py
│   │   ├── config.py
│   │   └── __init__.py
│   ├── tests/                  # test_health.py, test_database.py, test_api.py, test_skill_gaps.py, test_ai_rag.py
│   ├── .env.example
│   ├── gunicorn.conf.py
│   ├── Procfile
│   ├── pytest.ini
│   ├── requirements.txt
│   └── run.py
├── data/                       # Local SQLite DB & ChromaDB persistence (gitignored)
├── docs/
│   ├── database_schema.md
│   ├── architecture_and_rag.md
│   └── project_plan.md
├── .gitignore
└── README.md
```

---

## Local Setup & Startup (Windows PowerShell)

### 1. Backend Setup
```powershell
cd backend
# Create .env from .env.example and optionally add your GROQ_API_KEY
Copy-Item .env.example .env

# Activate Python 3.12 virtual environment
.\.venv\Scripts\Activate.ps1

# Start Flask development server (starts clean with empty faculty/FDP tables)
python run.py

# Optional (only if you want sample demo data from CLI):
# python -m app.database.seed
```
Backend runs at `http://127.0.0.1:5000` (Health check: `GET http://127.0.0.1:5000/api/health`).  
*(Note: If `GROQ_API_KEY` is omitted in `backend/.env`, recommendations automatically use the deterministic Python fallback mode.)*

### 2. Frontend Setup (New Terminal)
```powershell
cd frontend
Copy-Item .env.example .env
npm install
npm run dev
```
Frontend runs at `http://localhost:5173`.

### 3. Running Backend Tests
```powershell
cd backend
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Deployment Guide

### Frontend (Vercel)
1. Import the repository in Vercel and set **Root Directory** to `frontend`.
2. Set environment variable `VITE_API_BASE_URL` to your deployed backend URL (e.g. `https://your-api.onrender.com`).
3. `frontend/vercel.json` handles Vite build (`npm run build` -> `dist`) and SPA routing.

### Backend (Linux Host with Gunicorn)
1. Set Root Directory to `backend`, Build Command to `pip install -r requirements.txt`, and Start Command to:
   ```bash
   gunicorn run:app --config gunicorn.conf.py
   ```
2. Configure environment variables:
   - `FLASK_ENV=production`
   - `FLASK_DEBUG=false`
   - `CORS_ORIGINS=https://your-frontend.vercel.app`
   - `GROQ_API_KEY=<your-secret-key>`
   - `DATABASE_PATH=/var/data/skill_gap_fdp.db` (persistent disk path recommended)
   - `CHROMA_PERSIST_DIR=/var/data/chroma_db` (persistent disk path recommended)
3. **Persistence Warning:** Free-tier hosts with ephemeral disks wipe SQLite and ChromaDB files on container restart/redeploy. Attach a persistent volume or re-run `python -m app.database.seed` and `POST /api/embeddings/reindex` on startup for stateless demos.
