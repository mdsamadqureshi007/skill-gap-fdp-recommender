# MLOps Implementation Plan & Baseline Specification — Skill Gap & FDP Recommender

**Document Scope:** Stage 1 (Base Model Identification and Documentation) completed; Stages 2–8 planned.
**Integrity Notice:** No model fine-tuning, MLflow tracking, FastAPI migration, or benchmark runs have been executed in Stage 1. All model specifications below are verified directly from source code and local model inspection; no training or evaluation metrics are fabricated.

---

## Stage 1: Base Model Identification and Documentation

### 1. Model Identity & Verified Loading Locations

- **Pretrained Embedding Model:** `sentence-transformers/all-MiniLM-L6-v2`
- **Observed Runtime Properties (verified via `HuggingFaceEmbedder`):**
  - **Embedding Dimension:** `384` floats per vector
  - **Normalization:** L2 unit length (`l2_norm = 1.0`, enforced by `normalize_embeddings=True`)
  - **Max Sequence Length:** `256` tokens (`model.max_seq_length = 256`)
  - **Execution Device:** CPU (`sentence_transformers`, offline-cache-first via `local_files_only=True` with Hub fallback)

**Exact Project Locations Where the Model Is Configured, Loaded, and Invoked:**

| Module | Symbol / Config | Responsibility |
| :--- | :--- | :--- |
| [config.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/config.py) | `Config.EMBEDDING_MODEL_NAME` | Reads `EMBEDDING_MODEL_NAME` from environment (defaults to `sentence-transformers/all-MiniLM-L6-v2`) and sets `Config.CHROMA_PERSIST_DIR` (`../data/chroma_db`). |
| [embeddings.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/ai/embeddings.py) | `HuggingFaceEmbedder`, `get_embedder()`, `build_fdp_document()` | Lazily instantiates `SentenceTransformer`, caches via `@lru_cache(maxsize=2)`, encodes batches/queries with `normalize_embeddings=True`, and formats structured FDP documents for embedding. |
| [vector_store.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/ai/vector_store.py) | `upsert_fdp_embedding()`, `reindex_all_fdps()`, `query_similar_fdps()`, `get_vector_store_status()` | Embeds SQLite FDP texts and queries ChromaDB (`COLLECTION_NAME = "fdp_catalogue"`, `hnsw:space = "cosine"`) under a per-directory `threading.RLock`. |
| [recommender.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/ai/recommender.py) | `_build_retrieval_query()`, `recommend_fdps_for_faculty()` | Builds the faculty + skill-gap query string, ensures ChromaDB sync, converts cosine distance to similarity (`1 - distance`), and computes hybrid rank. |
| [fdps.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/routes/fdps.py), [datasets.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/routes/datasets.py), [external_fdps.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/routes/external_fdps.py), [embeddings.py (route)](file:///c:/Project/skill-gap-fdp-recommender/backend/app/routes/embeddings.py) | CRUD, bulk CSV/XLSX import, external FDP approval, `/api/embeddings/reindex` | Trigger incremental ChromaDB vector upserts/deletions/re-indexing when FDP records change in SQLite. |

---

### 2. Embedding Dimension & Role in Faculty–Skill and FDP Matching

- **Vector Geometry:** Every FDP document and faculty profile query is encoded into a **384-dimensional unit-normalized vector** ($\|\mathbf{v}\|_2 = 1.0$). Because vectors are L2-normalized, cosine similarity equals the dot product ($\cos(\theta) = \mathbf{q} \cdot \mathbf{d} \in [-1, 1]$), which ChromaDB indexes as `cosine` distance $d = 1 - \cos(\theta)$ (clamped to $[0, 1]$ in `query_similar_fdps()`).
- **Document Side Representation (`build_fdp_document()`):** Combines `Title`, `Categories` (primary + weighted secondary skill categories), `Topics`, `Description`, `Organizer`, and `Mode`.
- **Query Side Representation (`_build_retrieval_query()`):** Combines `department`, `subjects`, `research_interests`, `qualifications`, `skills_summary`, `experience_summary` (up to 300 chars), `publications_summary` (up to 300 chars), high-priority potential FDP coverage gaps, and domain-adjacent moderate gaps.
- **Role in Hybrid Ranking:** Pure keyword matching misses paraphrased academic terminology (e.g., *"Retrieval-Augmented Generation"* vs *"dense vector search & grounded LLMs"*). Dense 384-d embeddings bridge lexical variance via semantic similarity ($55\%$), while transparent Python rules preserve interpretability via gap alignment ($30\%$) and profile term overlap ($15\%$).

---

### 3. Rationale for Selecting `sentence-transformers/all-MiniLM-L6-v2`

1. **CPU-Friendly Latency & Footprint:** The 6-layer distilled MiniLM architecture runs cleanly on standard CPU hardware in Flask/Gunicorn environments without requiring GPU acceleration.
2. **Short-Text Optimization:** Its `256`-token window matches compact academic metadata (FDP titles, topics, abstracts, faculty subjects, research interests) without diluting signal across long irrelevant tokens.
3. **Strong Zero-Shot Semantic Quality:** Trained on >1B sentence pairs across diverse technical and academic corpora, delivering reliable cosine discrimination between technical domains (verified in `tests/test_ai_rag.py`).
4. **Offline Resilience & Open Ecosystem:** Supports local-cache-first initialization (`local_files_only=True`), permissive open-source licensing, and zero external API latency/cost for embeddings (unlike proprietary embedding APIs).

---

### 4. Existing Recommendation Pipeline & ChromaDB Synchronization Flow

```mermaid
flowchart LR
    SQL[(SQLite fdps & categories)] -->|build_fdp_document| EMB[HuggingFaceEmbedder\nall-MiniLM-L6-v2, 384-d]
    EMB -->|upsert fdp_<id> + SHA-256 content_hash| CHROMA[(ChromaDB PersistentClient\nfdp_catalogue, cosine)]

    FAC[(SQLite faculty + attendance)] --> GAP[Python Skill-Gap Analyzer]
    FAC --> QRY[_build_retrieval_query]
    GAP --> QRY
    QRY -->|embed_query| EMBQ[384-d Normalized Query Vector]
    EMBQ -->|per-dir RLock + auto-repair check| CHROMA
    CHROMA -->|top_k widened similarity hits| FILT[Filter Attended & Expired FDPs]
    FILT -->|0.55*sim + 0.30*gap + 0.15*overlap >= 0.25| RANK[Hybrid Ranked Candidates]
    RANK -->|PII-scrubbed context| GROQ[Groq LLM or Python Fallback]
```

**How Embeddings Reach ChromaDB Without Duplicates:**
- Every SQLite `fdps` row maps to deterministic ChromaDB ID `fdp_<id>` (`fdp_vector_id()`).
- Before encoding/upserting in `reindex_all_fdps()`, a SHA-256 `content_hash` over `build_fdp_document(fdp)` is compared against existing metadata; unchanged records are skipped cleanly (`unchanged_skipped`), orphan vectors for deleted FDPs are pruned (`orphans_removed`), and concurrent access to a persistent directory is serialized by `get_persist_dir_lock()`.
- External FDP candidates stored in `external_fdp_staging` **never** enter ChromaDB until an administrator explicitly approves them into `fdps`.

---

### 5. Baseline Model & Pipeline Configuration

| Parameter | Baseline Value (Verified in Codebase) |
| :--- | :--- |
| Embedding Model ID | `sentence-transformers/all-MiniLM-L6-v2` |
| Vector Dimension | `384` |
| Max Sequence Length | `256` tokens |
| Embedding Normalization | `normalize_embeddings=True` (unit L2 norm) |
| Vector Store | ChromaDB (`PersistentClient`, `anonymized_telemetry=False`) |
| Collection & Metric | `fdp_catalogue`, `hnsw:space = "cosine"` |
| Deduplication Strategy | Deterministic ID `fdp_<id>` + SHA-256 `content_hash` |
| Hybrid Score Formula | `0.55 * semantic_similarity + 0.30 * gap_alignment_score + 0.15 * keyword_overlap_score` |
| Minimum Relevance Cutoff | `MIN_HYBRID_RELEVANCE = 0.25` |
| Expired FDP Handling | Excluded by default (`include_expired=False`, `end_date < today`) |
| Explanation LLM | Groq Cloud (`Config.GROQ_MODEL`, default `openai/gpt-oss-120b`, temperature `0.2`) + deterministic fallback |
| Pinned Package Versions | `sentence-transformers==4.1.0`, `transformers==4.57.6`, `huggingface-hub==0.36.2`, `chromadb==1.5.9` |

---

### 6. Baseline vs. Fine-Tuned Model Evaluation Approach

To compare `sentence-transformers/all-MiniLM-L6-v2` against future domain-adapted variants fairly **without fabricating metrics**:

1. **Frozen Curated Evaluation Split (No Synthetic Leakage):**
   - Assemble an anonymized gold evaluation set of `(faculty_query, fdp_document, relevance_grade)` tuples derived from validated institutional records and domain-expert faculty reviews (strictly keeping train/validation/test faculty profiles disjoint).
   - Include hard negatives: cross-domain FDPs sharing surface keywords (e.g., *"Python"* in Web vs Data Engineering), previously attended FDPs, and domain-adjacent vs primary-gap FDPs.
2. **Retrieval & Ranking Metrics (Evaluated Identically on Pretrained vs. Fine-Tuned Models):**
   - **Recall@3, Recall@5:** Fraction of truly relevant FDPs retrieved in top-$K$ (measuring embedding recall directly from ChromaDB cosine ranking and full hybrid scoring).
   - **MRR (Mean Reciprocal Rank) & NDCG@5:** Rank-position sensitivity distinguishing primary-gap matches (`grade=2`) over secondary-overlap matches (`grade=1`) and irrelevant FDPs (`grade=0`).
   - **Similarity Margin:** $\Delta = \overline{s}_{\text{pos}} - \overline{s}_{\text{neg}}$ and AUC separation between relevant and hard-negative pairs.
   - **Operational Metrics:** Mean encoding latency per batch/query (ms), index size, and memory footprint on CPU.
3. **Promotion Gate Criteria:** A fine-tuned candidate must outperform the baseline `all-MiniLM-L6-v2` on held-out `NDCG@5` and `Recall@5` without regressing zero-shot generalization on unseen departments or increasing CPU inference latency unacceptably.

*(No training or benchmark runs have been performed yet; baseline numbers will be recorded in Stage 2/4 only after constructing the curated evaluation dataset.)*

---

## Stage 2: Dataset Preparation and Contrastive Fine-Tuning

**Stage 2 Status:** **Completed with Transparent Data-Sufficiency Gate.** No MLflow tracking has been added yet, original `sentence-transformers/all-MiniLM-L6-v2` remains unmodified, and existing SQLite records were untouched.

### 1. Available Data Inspection & Honest Blocker Identification

Inspected via [dataset_prep.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops/dataset_prep.py) (`inspect_available_training_sources()`):

| Source in `data/skill_gap_fdp.db` | Observed Count | Suitability for Production Fine-Tuning |
| :--- | :--- | :--- |
| Real Faculty (`is_synthetic = 0`) | `0` | Insufficient (recommended $\ge 30$ profiles) |
| Real FDPs (`is_synthetic = 0`) | `0` | Insufficient (recommended $\ge 25$ FDP descriptions) |
| Real Attendance (`is_synthetic = 0`) | `0` | Missing attendance is **never** treated as negative (`label = 0`) |
| Human-Reviewed Faculty–FDP Pairs | `0` | File `data/annotations/faculty_fdp_annotations.csv` awaits expert annotation |
| Curated `skill_categories` | `10` | Active domain taxonomy with descriptions & keywords |
| Curated `subjects` (mapped) | `18` | Verified taxonomy mappings present |
| Curated `research_interests` (mapped) | `19` | Verified taxonomy mappings present |

### 2. Human Annotation Format & Labeling Requirements

Created [faculty_fdp_annotations_template.csv](file:///c:/Project/skill-gap-fdp-recommender/data/annotations/faculty_fdp_annotations_template.csv) and [ANNOTATION_GUIDE.md](file:///c:/Project/skill-gap-fdp-recommender/data/annotations/ANNOTATION_GUIDE.md):
- **Schema:** `pair_id`, `query_group_id`, `faculty_id` (anonymized), `faculty_query_text`, `fdp_id`, `fdp_document_text`, `relevance_label` (`2` direct primary fit, `1` adjacent useful, `0` expert-confirmed irrelevant), `label_source` (`human_expert_review`, `confirmed_faculty_feedback`, `curriculum_committee` — `missing_attendance` explicitly rejected by `load_human_annotated_pairs()`), `reviewer_initials`, `reviewed_at`, `notes`.
- **What Needs Human Labeling Before Production Promotion:** At least `150–300` human-verified positive & hard-negative pairs across $\ge 30$ real faculty profiles and $\ge 25$ real FDP programs spanning all 10 skill categories.

### 3. Stage 2 Pipeline Implementation & Taxonomy Pilot Execution

Implemented modular Stage 2 code under [backend/app/mlops/](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops):
- **[dataset_prep.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops/dataset_prep.py):** Group-isolated splitting (`split_records_by_group`) enforcing zero `query_group_id` leakage across `train`/`val`.
- **[trainer.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops/trainer.py):** Pure PyTorch Sentence Transformers contrastive training loop (`MultipleNegativesRankingLoss` and `CosineSimilarityLoss`) with safety guards refusing to overwrite `sentence-transformers/all-MiniLM-L6-v2` and writing a separate artifact + `training_metadata.json`.
- **[evaluator.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops/evaluator.py):** Exact `Precision@K`, `Recall@K`, `MRR`, vector dimension, L2 norm, and latency comparison on identical held-out splits.
- **[run_stage2.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops/run_stage2.py):** Automatically selects `faculty_fdp_annotations.csv` when populated ($\ge 10$ rows), or executes an explicitly labeled **SQLite Taxonomy Pilot** using only the 37 non-invented `subjects` + `research_interests` → `skill_categories` mappings (`28` train items / `9` held-out validation items across `10` category documents).

**Actual Observed Pilot Run Configuration (`sqlite_taxonomy_pilot_only_not_for_prod`):**
- **Base Model:** `sentence-transformers/all-MiniLM-L6-v2` (unmodified)
- **Saved Separate Artifact:** `backend/models/all-MiniLM-L6-v2-fdp-taxonomy-pilot`
- **Loss Objective:** `MultipleNegativesRankingLoss` (in-batch negatives across positive taxonomy pairs)
- **Hyperparameters:** `epochs = 4`, `batch_size = 8`, `learning_rate = 2e-5`, `weight_decay = 0.01`, `seed = 42`, CPU execution
- **Recorded Epoch Avg Losses:** Epoch 1: `0.640979`, Epoch 2: `0.592745`, Epoch 3: `0.483613`, Epoch 4: `0.409932`

**Actual Observed Held-Out Validation Metrics (`9` unseen validation queries over `10` category documents):**

| Metric | Pretrained Base (`all-MiniLM-L6-v2`) | Fine-Tuned Pilot Artifact | Delta |
| :--- | :---: | :---: | :---: |
| Embedding Dimension | `384` | `384` | `0` |
| Unit L2 Norm Check | `1.0` | `1.0` | `0.0` |
| Encode Time (ms) | `215.74` | `219.14` | `+3.40` |
| **Precision@1** | `0.8889` | `1.0000` | `+0.1111` |
| **Precision@3** | `0.3333` | `0.3333` | `0.0000` |
| **Recall@1** | `0.8889` | `1.0000` | `+0.1111` |
| **Recall@3** | `1.0000` | `1.0000` | `0.0000` |
| **MRR** | `0.9444` | `1.0000` | `+0.0556` |

**Interpretation & Production Gate:** On the 9-query held-out taxonomy split, the pilot improved rank-1 accuracy from `8/9` (`0.8889`) to `9/9` (`1.0000`). However, because `real_faculty = 0`, `real_fdps = 0`, and `human_annotated_pairs = 0`, **this pilot artifact is NOT approved for production replacement** until Stage 2 is re-run on populated `faculty_fdp_annotations.csv`. ChromaDB (`384`-d HNSW cosine) and `recommend_fdps_for_faculty()` compatibility with the saved artifact is verified in `tests/test_mlops_stage2.py`.

---

## Stage 3 — Fast Track: Local MLflow Experiment Tracking

Stage 3 integrates **local MLflow (`mlflow==2.22.0`)** experiment tracking directly into `app/mlops/run_stage2.py` via [mlflow_tracking.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/mlops/mlflow_tracking.py) without requiring cloud credentials or migrating away from Flask.

### Implementation Summary

- **Tracking Backend:** Local MLflow FileStore (`file:///C:/Project/skill-gap-fdp-recommender/backend/mlruns`), automatically initialized under git-ignored `backend/mlruns/`. (Avoids Windows SQLAlchemy C-extension DLL loading issues under Application Control while preserving full MLflow Tracking & Artifact APIs.)
- **Experiment Name:** `Skill-Gap-FDP-Recommender` (`experiment_id: 875687600300509922`).
- **Separate Baseline & Fine-Tuned Runs:** Every execution of `run_stage2.py` logs two distinct runs tagged with `pilot_only=true` and `production_ready_data=false`:
  1. `baseline_pretrained_taxonomy_pilot` — logs baseline model params, split details, evaluation metrics, and `reports/baseline_evaluation_report.json`.
  2. `finetuned_taxonomy_pilot` — logs `base_model_name`, `fine_tuned_model_name`, `training_dataset`, `split_details`, `epochs`, `batch_size`, `learning_rate`, `loss_function`, `random_seed`, per-epoch `training_loss`, ranking metrics (`precision_at_1`, `precision_at_3`, `recall_at_1`, `recall_at_3`, `mrr`), JSON reports (`reports/finetuned_evaluation_report.json`, `reports/stage2_comparison_report.json`), and the full fine-tuned folder under `model_artifact/`.

### Recorded Local MLflow Run (Taxonomy Pilot — NOT Production Validation)

| Field | Baseline Run | Fine-Tuned Pilot Run |
| :--- | :--- | :--- |
| **Run Name** | `baseline_pretrained_taxonomy_pilot` | `finetuned_taxonomy_pilot` |
| **Run ID** | `4fe204cf450b4211a46c3d266a1f15f2` | `1795b53f0e72428983508b28d8c6efd4` |
| **Model** | `sentence-transformers/all-MiniLM-L6-v2` | `all-MiniLM-L6-v2-fdp-taxonomy-pilot` |
| **Dataset / Split** | `sqlite_taxonomy_pilot_only_not_for_prod` (`train_items=28, train_pairs=56, val_queries=9, corpus_size=10`) | `sqlite_taxonomy_pilot_only_not_for_prod` (`train_items=28, train_pairs=56, val_queries=9, corpus_size=10`) |
| **Hyperparameters** | `epochs=0`, `batch_size=0`, `lr=0.0`, `loss=none`, `seed=42` | `epochs=4`, `batch_size=8`, `lr=2e-05`, `loss=MultipleNegativesRankingLoss`, `seed=42` |
| **Final `training_loss`** | `N/A` | `0.409932` (`0.640979 -> 0.592745 -> 0.483613 -> 0.409932`) |
| **`precision_at_1` / `precision_at_3`** | `0.8889` / `0.3333` | `1.0000` / `0.3333` |
| **`recall_at_1` / `recall_at_3`** | `0.8889` / `1.0000` | `1.0000` / `1.0000` |
| **`mrr`** | `0.9444` | `1.0000` |
| **Logged Artifacts** | `reports/` | `reports/`, `model_artifact/` |
| **Artifact URI** | `file:///C:/Project/skill-gap-fdp-recommender/backend/mlruns/875687600300509922/4fe204cf450b4211a46c3d266a1f15f2/artifacts` | `file:///C:/Project/skill-gap-fdp-recommender/backend/mlruns/875687600300509922/1795b53f0e72428983508b28d8c6efd4/artifacts` |

### Reproducible Local MLflow Commands

Run Stage 2 training + evaluation and log both runs to local MLflow (`backend/mlruns`):

```powershell
Set-Location c:\Project\skill-gap-fdp-recommender\backend
.\.venv\Scripts\python.exe -m app.mlops.run_stage2 --loss mnr --epochs 4 --batch-size 8 --lr 2e-5 --seed 42
```

Verify logged runs and artifacts via Python (or pass `--no-mlflow` to skip tracking):

```powershell
.\.venv\Scripts\python.exe -c "import json; from app.mlops.mlflow_tracking import fetch_experiment_runs; print(json.dumps(fetch_experiment_runs(), indent=2))"
```

Launch the local MLflow UI against `backend/mlruns`:

```powershell
Set-Location c:\Project\skill-gap-fdp-recommender\backend
.\.venv\Scripts\python.exe -m mlflow ui --backend-store-uri file:///C:/Project/skill-gap-fdp-recommender/backend/mlruns --port 5001
```

> **Pilot Disclaimer:** The runs logged under `baseline_pretrained_taxonomy_pilot` and `finetuned_taxonomy_pilot` measure taxonomy-level separation only (`real_faculty = 0`, `real_fdps = 0`, `human_annotated_pairs = 0`). Do not interpret these metrics as production recommendation validation until re-run on populated `faculty_fdp_annotations.csv`.

---

## Stage 4 — Fast Track: FastAPI Backend Migration & Flask Rollback

The backend API is migrated from Flask to **FastAPI (`fastapi==0.165.2`, `uvicorn==0.55.0`)** while preserving every endpoint, SQLite schema/data, ChromaDB vector sync, Groq PII scrubbing, LinkedIn workflows, external FDP staging queue, and React frontend compatibility.

- **Entrypoint & ASGI App:** [fastapi_app.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/fastapi_app.py) (`create_fastapi_app()`) mounts 12 modular `APIRouter` modules under [fastapi_routes/](file:///c:/Project/skill-gap-fdp-recommender/backend/app/fastapi_routes/__init__.py) with pure ASGI middleware enforcing `MAX_CONTENT_LENGTH` (`413 Payload Too Large`), `X-Content-Type-Options: nosniff`, `X-Frame-Options: DENY`, `Referrer-Policy: strict-origin-when-cross-origin`, `Cache-Control: no-store` on `/api/*`, CORS (`CORS_ORIGINS`), and `ContextVar`-isolated runtime configuration ([runtime_config.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/runtime_config.py)).
- **Interactive OpenAPI Docs:** Exposed automatically at `/docs` and `/openapi.json`.
- **Flask Rollback Path:** Legacy Flask blueprints ([app/routes/](file:///c:/Project/skill-gap-fdp-recommender/backend/app/routes/health.py)) and `create_flask_app()` ([app/__init__.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/__init__.py)) remain intact. Setting `BACKEND_FRAMEWORK=flask` immediately switches `create_app()` and `run.py` back to Flask/Gunicorn without data or schema changes.
- **Run Locally (FastAPI):**
  ```powershell
  Set-Location c:\Project\skill-gap-fdp-recommender\backend
  .\.venv\Scripts\python.exe -m uvicorn run:app --host 127.0.0.1 --port 5000
  ```

---

## Stage 5 — Docker & Containerization

Production container definitions and Compose orchestration are configured with zero secrets baked into images:

- **Backend Image:** [backend/Dockerfile](file:///c:/Project/skill-gap-fdp-recommender/backend/Dockerfile) + [backend/.dockerignore](file:///c:/Project/skill-gap-fdp-recommender/backend/.dockerignore) (`python:3.12-slim`, non-root `appuser`, single Uvicorn worker `--workers 1`, `/api/health` Docker `HEALTHCHECK`, excludes `.env`, `.venv`, `.db`, `mlruns`, and `models`).
- **Frontend Image:** [frontend/Dockerfile](file:///c:/Project/skill-gap-fdp-recommender/frontend/Dockerfile) + [frontend/.dockerignore](file:///c:/Project/skill-gap-fdp-recommender/frontend/.dockerignore) + [frontend/nginx.conf](file:///c:/Project/skill-gap-fdp-recommender/frontend/nginx.conf) (multi-stage Node 22 Vite build + Nginx reverse-proxying `/api/` to `backend:8080` with SPA fallback).
- **Compose:** [docker-compose.yml](file:///c:/Project/skill-gap-fdp-recommender/docker-compose.yml) wires `backend` + `frontend` using named persistent volumes (`skillgap_data:/app/data` and `huggingface_cache:/app/.cache/huggingface`) and environment passthrough for `GROQ_API_KEY` / `LINKEDIN_OIDC_ACCESS_TOKEN`.
- **Local Verification Status:** YAML syntax verified cleanly; live `docker compose build` / container runtime execution is **blocked locally** because the `docker` CLI/daemon is not installed in this Windows environment.

---

## Stage 6 — Google Cloud Run & Persistent Storage

Cloud Run deployment configuration and scripts are prepared under [deploy/cloudrun/](file:///c:/Project/skill-gap-fdp-recommender/deploy/cloudrun/service.yaml):

- **Service Definition:** [service.yaml](file:///c:/Project/skill-gap-fdp-recommender/deploy/cloudrun/service.yaml) (`execution-environment: gen2`, `2Gi` RAM, `1` vCPU, `concurrency: 16`, `maxScale: "1"`, startup & liveness probes on `/api/health`).
- **Artifact Registry & Deployment Scripts:** [deploy.sh](file:///c:/Project/skill-gap-fdp-recommender/deploy/cloudrun/deploy.sh) and [deploy.ps1](file:///c:/Project/skill-gap-fdp-recommender/deploy/cloudrun/deploy.ps1) enable Cloud Run, Artifact Registry, Secret Manager, and Cloud Build; create the Artifact Registry repo and GCS data bucket; inject `GROQ_API_KEY` via **Google Secret Manager** (`--set-secrets=GROQ_API_KEY=groq-api-key:latest`); and deploy to Cloud Run.
- **Persistent SQLite & ChromaDB Note:** Embedded SQLite + ChromaDB are mounted at `/app/data` via Cloud Storage FUSE (`type=cloud-storage`) with `maxScale: "1"` to avoid multi-instance file-lock conflicts. For heavy concurrent write workloads, migrate `/app/data` to Cloud Filestore (NFS) or externalize to Cloud SQL + managed vector storage.
- **Deployment Status:** YAML verified cleanly; live Cloud Run deployment was **not executed** because `gcloud` CLI and authenticated GCP credentials are not available locally.

Remaining deployment command once `gcloud` and Docker are authenticated:
```bash
export PROJECT_ID="<your-gcp-project-id>"
export CORS_ORIGINS="https://<your-frontend-domain>"
echo -n "$GROQ_API_KEY" | gcloud secrets create groq-api-key --data-file=- --project "$PROJECT_ID"
bash deploy/cloudrun/deploy.sh
```

---

## Stage 7 — GitHub Actions CI/CD

- **CI Workflow:** [.github/workflows/ci.yml](file:///c:/Project/skill-gap-fdp-recommender/.github/workflows/ci.yml) runs backend `pytest -v`, frontend `npm run lint` + `npm run build`, and Docker Buildx validation (`push: false`) on pushes/PRs to `main`.
- **CD Workflow:** [.github/workflows/deploy-cloudrun.yml](file:///c:/Project/skill-gap-fdp-recommender/.github/workflows/deploy-cloudrun.yml) uses Workload Identity Federation (`GCP_WORKLOAD_IDENTITY_PROVIDER`, `GCP_SERVICE_ACCOUNT`, `GCP_PROJECT_ID`, `GCP_DATA_BUCKET`, `CORS_ORIGINS` GitHub secrets) to push images to Artifact Registry, deploy Cloud Run, and smoke-check `/api/health`.
- **Execution Status:** Workflows YAML-validated locally; remote GitHub Actions execution happens upon pushing to GitHub with secrets configured.

---

## Stage 8 — Prometheus & Grafana Observability

- **Application Metrics:** [metrics.py](file:///c:/Project/skill-gap-fdp-recommender/backend/app/metrics.py) instruments FastAPI requests and exposes `/metrics` in Prometheus text format:
  - `http_requests_total{method,endpoint,status_code}`
  - `http_request_duration_seconds` (histogram buckets `5ms`–`10s`)
  - `http_errors_total{method,endpoint,status_code}` (4xx/5xx errors)
  - `http_requests_in_progress`
  - `skillgap_app_info{framework,version,environment}`
- **Prometheus & Grafana Provisioning:**
  - [prometheus.yml](file:///c:/Project/skill-gap-fdp-recommender/monitoring/prometheus/prometheus.yml) scrapes `/metrics` every `15s`.
  - [datasource.yml](file:///c:/Project/skill-gap-fdp-recommender/monitoring/grafana/provisioning/datasources/datasource.yml), [dashboard.yml](file:///c:/Project/skill-gap-fdp-recommender/monitoring/grafana/provisioning/dashboards/dashboard.yml), and [skill-gap-fdp-api.json](file:///c:/Project/skill-gap-fdp-recommender/monitoring/grafana/dashboards/skill-gap-fdp-api.json) auto-provision a ready dashboard (`RPS`, `p50`/`p95` latency, `4xx`/`5xx` error rates, in-flight requests).
  - [docker-compose.monitoring.yml](file:///c:/Project/skill-gap-fdp-recommender/docker-compose.monitoring.yml) launches Prometheus (`:9090`) and Grafana (`:3000`):
    ```bash
    docker compose -f docker-compose.yml -f docker-compose.monitoring.yml up -d
    ```

---

## Latest Verification Summary (Stages 1–8)

- **Backend FastAPI + MLOps + Security Suite (`pytest -v`):** `45 passed` in `33.93s` (including FastAPI OpenAPI/endpoint parity, Flask rollback via `BACKEND_FRAMEWORK=flask`, Prometheus `/metrics`, Stage 2 contrastive training/ChromaDB integration, and Stage 3 MLflow tracking).
- **Frontend Production Build (`npm run build`):** `vite build` succeeded in `233ms` (`33` modules transformed). (`npm run lint` failed locally because Windows Application Control blocked `oxlint.win32-x64-msvc.node`; runs on Linux CI.)
