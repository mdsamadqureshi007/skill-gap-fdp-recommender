#!/usr/bin/env bash
set -euo pipefail

# Required environment variables before running:
#   PROJECT_ID=<your-gcp-project-id>
#   REGION=us-central1 (optional)
#   CORS_ORIGINS=https://your-frontend.vercel.app

: "${PROJECT_ID:?Set PROJECT_ID to your Google Cloud project ID}"
REGION="${REGION:-us-central1}"
AR_REPO="${AR_REPO:-skill-gap-fdp}"
SERVICE_NAME="${SERVICE_NAME:-skill-gap-fdp-backend}"
DATA_BUCKET="${DATA_BUCKET:-${PROJECT_ID}-skillgap-data}"
CORS_ORIGINS="${CORS_ORIGINS:-http://localhost:5173}"
IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/${AR_REPO}/backend:latest"

echo "1. Enabling required Google Cloud services..."
gcloud services enable \
  run.googleapis.com \
  artifactregistry.googleapis.com \
  secretmanager.googleapis.com \
  cloudbuild.googleapis.com \
  --project "${PROJECT_ID}"

echo "2. Ensuring Artifact Registry repository exists..."
gcloud artifacts repositories describe "${AR_REPO}" \
  --location="${REGION}" --project="${PROJECT_ID}" >/dev/null 2>&1 \
  || gcloud artifacts repositories create "${AR_REPO}" \
      --repository-format=docker \
      --location="${REGION}" \
      --description="Skill Gap and FDP Recommender images" \
      --project="${PROJECT_ID}"

echo "3. Ensuring Cloud Storage bucket exists for /app/data persistence..."
gcloud storage buckets describe "gs://${DATA_BUCKET}" --project="${PROJECT_ID}" >/dev/null 2>&1 \
  || gcloud storage buckets create "gs://${DATA_BUCKET}" \
      --location="${REGION}" \
      --uniform-bucket-level-access \
      --project="${PROJECT_ID}"

echo "4. Building and pushing backend container via Artifact Registry..."
gcloud auth configure-docker "${REGION}-docker.pkg.dev" --quiet
docker build -f backend/Dockerfile -t "${IMAGE_URI}" .
docker push "${IMAGE_URI}"

echo "5. Deploying Cloud Run gen2 service with persistent /app/data mount and Secret Manager..."
gcloud run deploy "${SERVICE_NAME}" \
  --project "${PROJECT_ID}" \
  --region "${REGION}" \
  --image "${IMAGE_URI}" \
  --platform managed \
  --execution-environment gen2 \
  --allow-unauthenticated \
  --port 8080 \
  --cpu 1 \
  --memory 2Gi \
  --concurrency 16 \
  --max-instances 1 \
  --timeout 300 \
  --set-env-vars "FLASK_ENV=production,BACKEND_FRAMEWORK=fastapi,DATABASE_PATH=/app/data/skill_gap_fdp.db,CHROMA_PERSIST_DIR=/app/data/chroma_db,EMBEDDING_MODEL_NAME=sentence-transformers/all-MiniLM-L6-v2,CORS_ORIGINS=${CORS_ORIGINS}" \
  --set-secrets "GROQ_API_KEY=groq-api-key:latest" \
  --add-volume "name=persistent-app-data,type=cloud-storage,bucket=${DATA_BUCKET}" \
  --add-volume-mount "volume=persistent-app-data,mount-path=/app/data"
