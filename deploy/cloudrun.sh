#!/usr/bin/env bash
# Saathi — Cloud Run deployment, canary rollout, kill-switch & rollback script.
# Does NOT run automatically; review and replace placeholder values before executing.
#
# Usage:
#   PROJECT_ID=my-gcp-project REGION=asia-south1 SAATHI_ENV=staging \
#     ALLOWED_ORIGINS=https://staging.saathi.example.com ./deploy/cloudrun.sh deploy
#
#   # Zero-key fallback (Local Voice / deterministic mode, no GEMINI_API_KEY secret):
#   PROJECT_ID=my-gcp-project REGION=asia-south1 SAATHI_ENV=staging \
#     ALLOWED_ORIGINS=https://staging.saathi.example.com ./deploy/cloudrun.sh deploy-deterministic
#
#   # Tagged canary deployment (0% traffic, tag=candidate):
#   PROJECT_ID=my-gcp-project REGION=asia-south1 SAATHI_ENV=production \
#     ALLOWED_ORIGINS=https://saathi.example.com IMAGE_TAG=v0.3.0 ./deploy/cloudrun.sh deploy-canary
#
#   # Gradual traffic promotion (e.g., 10, 50, 100):
#   PROJECT_ID=my-gcp-project REGION=asia-south1 ./deploy/cloudrun.sh promote 10
#
#   # Instant server-side Auto Mode kill switch:
#   PROJECT_ID=my-gcp-project REGION=asia-south1 ./deploy/cloudrun.sh disable-auto
#
#   # Rollback 100% traffic to a known-good revision:
#   PROJECT_ID=my-gcp-project REGION=asia-south1 ./deploy/cloudrun.sh rollback saathi-00012-abc
#
#   # Teardown:
#   PROJECT_ID=my-gcp-project REGION=asia-south1 ./deploy/cloudrun.sh teardown

set -euo pipefail

PROJECT_ID="${PROJECT_ID:-YOUR_GCP_PROJECT_ID}"
REGION="${REGION:-asia-south1}"
SERVICE_NAME="${SERVICE_NAME:-saathi}"
REPO_NAME="${REPO_NAME:-saathi-repo}"
IMAGE_TAG="${IMAGE_TAG:-latest}"
SECRET_NAME="${SECRET_NAME:-saathi-gemini-api-key}"
AUTH_SECRET_NAME="${AUTH_SECRET_NAME:-saathi-auth-secret}"
SAATHI_ENV="${SAATHI_ENV:-staging}"
ALLOW_AUTO_MODE="${ALLOW_AUTO_MODE:-true}"
AUTH_REQUIRED="${AUTH_REQUIRED:-true}"
SAATHI_AGENT_MODE="${SAATHI_AGENT_MODE:-gemini_live}"
ALLOWED_ORIGINS="${ALLOWED_ORIGINS:-https://YOUR_DOMAIN}"
GEMINI_LIVE_MODEL="${GEMINI_LIVE_MODEL:-gemini-4-live}"

IMAGE_URI="${REGION}-docker.pkg.dev/${PROJECT_ID}/${REPO_NAME}/${SERVICE_NAME}:${IMAGE_TAG}"

require_configured() {
  if [[ "${PROJECT_ID}" == "YOUR_GCP_PROJECT_ID" ]]; then
    echo "Error: Set PROJECT_ID to your actual GCP project ID before running." >&2
    exit 1
  fi
}

validate_deploy_env() {
  case "${SAATHI_ENV}" in
    staging|production) ;;
    *)
      echo "Error: SAATHI_ENV must be 'staging' or 'production' (got '${SAATHI_ENV}')." >&2
      exit 1
      ;;
  esac
  if [[ "${SAATHI_ENV}" == "production" && "${AUTH_REQUIRED}" != "true" ]]; then
    echo "Error: AUTH_REQUIRED must be 'true' in production." >&2
    exit 1
  fi
  if [[ "${ALLOWED_ORIGINS}" == "https://YOUR_DOMAIN" ]]; then
    echo "Warning: ALLOWED_ORIGINS is still set to placeholder 'https://YOUR_DOMAIN'." >&2
  fi
}

ensure_repo() {
  if ! gcloud artifacts repositories describe "${REPO_NAME}" \
      --location="${REGION}" >/dev/null 2>&1; then
    gcloud artifacts repositories create "${REPO_NAME}" \
      --repository-format=docker \
      --location="${REGION}" \
      --description="Saathi container repository"
  fi
}

ensure_secret() {
  local name="$1"
  local description="$2"
  if ! gcloud secrets describe "${name}" >/dev/null 2>&1; then
    echo "Creating Secret Manager secret '${name}' (${description})..."
    echo "Paste the secret value followed by Ctrl-D (or pipe it in):"
    gcloud secrets create "${name}" --replication-policy="automatic"
    gcloud secrets versions add "${name}" --data-file=-
  else
    echo "Secret '${name}' already exists."
  fi
}

enable_apis_and_secret() {
  require_configured
  gcloud config set project "${PROJECT_ID}"

  gcloud services enable \
    run.googleapis.com \
    artifactregistry.googleapis.com \
    secretmanager.googleapis.com \
    cloudbuild.googleapis.com

  ensure_repo
  if [[ "${AUTH_REQUIRED}" == "true" ]]; then
    ensure_secret "${AUTH_SECRET_NAME}" "HMAC AUTH_SECRET (>= 32 chars)"
  fi
  if [[ "${SAATHI_AGENT_MODE}" == "gemini_live" ]]; then
    ensure_secret "${SECRET_NAME}" "GEMINI_API_KEY"
  fi
}

build_and_push() {
  require_configured
  gcloud builds submit --tag "${IMAGE_URI}" .
}

_build_secrets_arg() {
  local parts=()
  if [[ "${1}" == "gemini_live" ]]; then
    parts+=("GEMINI_API_KEY=${SECRET_NAME}:latest")
  fi
  if [[ "${AUTH_REQUIRED}" == "true" ]]; then
    parts+=("AUTH_SECRET=${AUTH_SECRET_NAME}:latest")
  fi
  local IFS=","
  echo "${parts[*]}"
}

deploy_gemini_live() {
  require_configured
  validate_deploy_env
  local secrets_arg
  secrets_arg="$(_build_secrets_arg gemini_live)"

  gcloud run deploy "${SERVICE_NAME}" \
    --image="${IMAGE_URI}" \
    --region="${REGION}" \
    --platform=managed \
    --allow-unauthenticated \
    --port=8080 \
    --timeout=900 \
    --concurrency=20 \
    --max-instances=5 \
    --min-instances=0 \
    --memory=512Mi \
    --cpu=1 \
    ${secrets_arg:+--set-secrets="${secrets_arg}"} \
    --set-env-vars="SAATHI_ENV=${SAATHI_ENV},ALLOW_AUTO_MODE=${ALLOW_AUTO_MODE},AUTH_REQUIRED=${AUTH_REQUIRED},GEMINI_LIVE_MODEL=${GEMINI_LIVE_MODEL},SAATHI_AGENT_MODE=gemini_live,ALLOW_FIXTURE_MODE=false,ALLOWED_ORIGINS=${ALLOWED_ORIGINS}"
}

deploy_deterministic() {
  # Zero-key deployment: runs Local Voice (deterministic) mode without GEMINI_API_KEY.
  require_configured
  validate_deploy_env
  local secrets_arg
  secrets_arg="$(_build_secrets_arg deterministic)"

  gcloud run deploy "${SERVICE_NAME}" \
    --image="${IMAGE_URI}" \
    --region="${REGION}" \
    --platform=managed \
    --allow-unauthenticated \
    --port=8080 \
    --timeout=900 \
    --concurrency=20 \
    --max-instances=5 \
    --min-instances=0 \
    --memory=512Mi \
    --cpu=1 \
    ${secrets_arg:+--set-secrets="${secrets_arg}"} \
    --set-env-vars="SAATHI_ENV=${SAATHI_ENV},ALLOW_AUTO_MODE=${ALLOW_AUTO_MODE},AUTH_REQUIRED=${AUTH_REQUIRED},GEMINI_LIVE_MODEL=${GEMINI_LIVE_MODEL},SAATHI_AGENT_MODE=deterministic,ALLOW_FIXTURE_MODE=false,ALLOWED_ORIGINS=${ALLOWED_ORIGINS}"
}

deploy_canary() {
  require_configured
  validate_deploy_env
  local secrets_arg
  secrets_arg="$(_build_secrets_arg "${SAATHI_AGENT_MODE}")"

  gcloud run deploy "${SERVICE_NAME}" \
    --image="${IMAGE_URI}" \
    --region="${REGION}" \
    --platform=managed \
    --allow-unauthenticated \
    --no-traffic \
    --tag=candidate \
    --port=8080 \
    --timeout=900 \
    --concurrency=20 \
    --max-instances=5 \
    --min-instances=0 \
    --memory=512Mi \
    --cpu=1 \
    ${secrets_arg:+--set-secrets="${secrets_arg}"} \
    --set-env-vars="SAATHI_ENV=${SAATHI_ENV},ALLOW_AUTO_MODE=${ALLOW_AUTO_MODE},AUTH_REQUIRED=${AUTH_REQUIRED},GEMINI_LIVE_MODEL=${GEMINI_LIVE_MODEL},SAATHI_AGENT_MODE=${SAATHI_AGENT_MODE},ALLOW_FIXTURE_MODE=false,ALLOWED_ORIGINS=${ALLOWED_ORIGINS}"
}

promote_canary() {
  require_configured
  local pct="${1:-}"
  if [[ -z "${pct}" || ! "${pct}" =~ ^[0-9]+$ || "${pct}" -lt 0 || "${pct}" -gt 100 ]]; then
    echo "Usage: $0 promote <0-100>" >&2
    exit 1
  fi
  gcloud run services update-traffic "${SERVICE_NAME}" \
    --region="${REGION}" \
    --to-tags="candidate=${pct}"
}

disable_auto_mode() {
  require_configured
  gcloud run services update "${SERVICE_NAME}" \
    --region="${REGION}" \
    --update-env-vars="ALLOW_AUTO_MODE=false"
}

rollback_revision() {
  require_configured
  local revision="${1:-}"
  if [[ -z "${revision}" ]]; then
    echo "Usage: $0 rollback <REVISION_NAME>" >&2
    exit 1
  fi
  gcloud run services update-traffic "${SERVICE_NAME}" \
    --region="${REGION}" \
    --to-revisions="${revision}=100"
}

teardown() {
  require_configured
  gcloud run services delete "${SERVICE_NAME}" --region="${REGION}" --quiet || true
  gcloud secrets delete "${SECRET_NAME}" --quiet || true
  gcloud secrets delete "${AUTH_SECRET_NAME}" --quiet || true
  gcloud artifacts docker images delete "${IMAGE_URI}" --delete-tags --quiet || true
  # To remove the entire repository if desired:
  # gcloud artifacts repositories delete "${REPO_NAME}" --location="${REGION}" --quiet
}

case "${1:-}" in
  setup)
    enable_apis_and_secret
    ;;
  build)
    build_and_push
    ;;
  deploy)
    enable_apis_and_secret
    build_and_push
    deploy_gemini_live
    ;;
  deploy-deterministic)
    require_configured
    SAATHI_AGENT_MODE=deterministic enable_apis_and_secret
    build_and_push
    deploy_deterministic
    ;;
  deploy-canary)
    enable_apis_and_secret
    build_and_push
    deploy_canary
    ;;
  promote)
    promote_canary "${2:-}"
    ;;
  disable-auto)
    disable_auto_mode
    ;;
  rollback)
    rollback_revision "${2:-}"
    ;;
  teardown)
    teardown
    ;;
  *)
    echo "Usage: $0 {setup|build|deploy|deploy-deterministic|deploy-canary|promote <pct>|disable-auto|rollback <revision>|teardown}" >&2
    exit 1
    ;;
esac
