#!/usr/bin/env bash
# Deploy MetroSaathi to Cloud Run in one command.
#
#   ./deploy.sh                 # Gemini on Vertex AI (recommended on Google Cloud)
#   ./deploy.sh --api-key       # Gemini API key stored in Secret Manager as "gemini-api-key"
#
# Needs: gcloud CLI, a project with billing, and `gcloud auth login`.
set -euo pipefail

PROJECT="${PROJECT:-$(gcloud config get-value project 2>/dev/null)}"
REGION="${REGION:-asia-south1}"            # Mumbai, closest to Pune
GEMINI_LOCATION="${GEMINI_LOCATION:-us-central1}"
SERVICE="${SERVICE:-metrosaathi}"
MODEL="${GEMINI_MODEL:-gemini-3.5-flash}"

if [[ -z "${PROJECT}" ]]; then
  echo "Set a project first: gcloud config set project YOUR_PROJECT_ID" >&2
  exit 1
fi

echo "Enabling services in ${PROJECT}..."
gcloud services enable run.googleapis.com cloudbuild.googleapis.com artifactregistry.googleapis.com \
  aiplatform.googleapis.com firestore.googleapis.com secretmanager.googleapis.com --project "${PROJECT}"

COMMON=(--source . --region "${REGION}" --project "${PROJECT}" --allow-unauthenticated
        --memory 512Mi --cpu 1 --min-instances 0 --max-instances 5)

if [[ "${1:-}" == "--api-key" ]]; then
  gcloud run deploy "${SERVICE}" "${COMMON[@]}" \
    --set-env-vars "GEMINI_MODEL=${MODEL},USE_FIRESTORE=true" \
    --set-secrets "GEMINI_API_KEY=gemini-api-key:latest"
else
  gcloud run deploy "${SERVICE}" "${COMMON[@]}" \
    --set-env-vars "GOOGLE_GENAI_USE_VERTEXAI=true,GOOGLE_CLOUD_PROJECT=${PROJECT},GOOGLE_CLOUD_LOCATION=${GEMINI_LOCATION},GEMINI_MODEL=${MODEL},USE_FIRESTORE=true"
fi

URL="$(gcloud run services describe "${SERVICE}" --region "${REGION}" --project "${PROJECT}" --format 'value(status.url)')"
echo "MetroSaathi is live at ${URL}"
curl -fsS "${URL}/api/health" && echo
