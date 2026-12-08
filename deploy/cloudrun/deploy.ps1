param(
    [Parameter(Mandatory = $true)][string]$ProjectId,
    [string]$Region = "us-central1",
    [string]$ArRepo = "skill-gap-fdp",
    [string]$ServiceName = "skill-gap-fdp-backend",
    [string]$DataBucket = "",
    [string]$CorsOrigins = "http://localhost:5173"
)

$ErrorActionPreference = "Stop"
if (-not $DataBucket) { $DataBucket = "$ProjectId-skillgap-data" }
$ImageUri = "$Region-docker.pkg.dev/$ProjectId/$ArRepo/backend:latest"

gcloud services enable run.googleapis.com artifactregistry.googleapis.com secretmanager.googleapis.com --project $ProjectId

gcloud artifacts repositories describe $ArRepo --location $Region --project $ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud artifacts repositories create $ArRepo --repository-format=docker --location=$Region --project=$ProjectId
}

gcloud storage buckets describe "gs://$DataBucket" --project $ProjectId 2>$null
if ($LASTEXITCODE -ne 0) {
    gcloud storage buckets create "gs://$DataBucket" --location=$Region --uniform-bucket-level-access --project=$ProjectId
}

gcloud auth configure-docker "$Region-docker.pkg.dev" --quiet
docker build -f backend/Dockerfile -t $ImageUri .
docker push $ImageUri

gcloud run deploy $ServiceName `
    --project $ProjectId `
    --region $Region `
    --image $ImageUri `
    --platform managed `
    --execution-environment gen2 `
    --allow-unauthenticated `
    --port 8080 `
    --cpu 1 `
    --memory 2Gi `
    --concurrency 16 `
    --max-instances 1 `
    --timeout 300 `
    --set-env-vars "FLASK_ENV=production,BACKEND_FRAMEWORK=fastapi,DATABASE_PATH=/app/data/skill_gap_fdp.db,CHROMA_PERSIST_DIR=/app/data/chroma_db,EMBEDDING_MODEL_NAME=sentence-transformers/all-MiniLM-L6-v2,CORS_ORIGINS=$CorsOrigins" `
    --set-secrets "GROQ_API_KEY=groq-api-key:latest" `
    --add-volume "name=persistent-app-data,type=cloud-storage,bucket=$DataBucket" `
    --add-volume-mount "volume=persistent-app-data,mount-path=/app/data"
