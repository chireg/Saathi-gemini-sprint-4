# Saathi Deployment & Operations Runbook

> **Safety Rule**: Never commit secrets, API keys, bearer tokens, `.env` files, or production Android signing keystores to the repository. Never generate production signing keys locally on a developer or CI sandbox.

---

## 1. Prerequisites & `[UNRESOLVED]` Configuration Checklist

Required local/CI tooling:
- `gcloud` CLI authenticated against the target GCP project with Cloud Run, Artifact Registry, Secret Manager, and Cloud Build permissions
- Docker (for local container verification)
- Python 3.12 + `uv` (or `server/.venv/bin/python`)
- Node.js 22+ & `npm`
- JDK 17/21 + Android SDK (`compileSdk=36`, `minSdk=26`)
- `curl`, `jq`, `shasum`

Before deploying to staging or production, confirm every `[UNRESOLVED]` item below with the release owner:

| Parameter | Status | Example / Format | Where Used |
|---|---|---|---|
| GCP Project ID (`PROJECT_ID`) | `[UNRESOLVED]` | `saathi-prod-123456` | `deploy/cloudrun.sh`, Secret Manager, Artifact Registry |
| GCP Region (`REGION`) | `[UNRESOLVED]` | `asia-south1` | Cloud Run service & Docker registry URI |
| Custom Domain | `[UNRESOLVED]` | `https://saathi.example.com` | `ALLOWED_ORIGINS`, Android `-PsaathiWsUrl` |
| `ALLOWED_ORIGINS` | `[UNRESOLVED]` | `https://saathi.example.com` (no `*`, no `localhost` in prod) | Cloud Run env var, WS origin check |
| `AUTH_SECRET` Secret Manager ref | `[UNRESOLVED]` | `saathi-auth-secret` (random `>= 32` chars) | Cloud Run secret when `AUTH_REQUIRED=true` |
| `SAATHI_TOKEN_ISSUER_KEY` Secret Manager ref | `[UNRESOLVED]` | `saathi-token-issuer-key` (random `>= 24` chars) | Cloud Run secret when `AUTH_REQUIRED=true` (`X-Saathi-Issuer-Key` for `POST /api/auth/token`) |
| `GEMINI_API_KEY` Secret Manager ref | `[UNRESOLVED]` | `saathi-gemini-api-key` | Cloud Run secret when `SAATHI_AGENT_MODE=gemini_live` |
| Approved Android release keystore, alias & passwords | `[UNRESOLVED]` | External vault / CI secrets (`SAATHI_KEYSTORE_PATH`, etc.) | Signed `assembleRelease` |
| Cloud Run staging URL | `[UNRESOLVED]` | `https://saathi-staging-xxxx.a.run.app` | Android staging `-PsaathiWsUrl=wss://.../ws`, smoke tests |
| Previous compatible backend revision tag | `[UNRESOLVED]` | `saathi-00012-abc` | Rollback target (`./deploy/cloudrun.sh rollback`) |

---

## 2. Fail-Closed Backend Configuration Rules

`server/app/config.py` runs `validate_deployment_config()` on startup. Misconfigured staging or production deployments fail fast instead of starting insecurely:

| Rule | `staging` | `production` |
|---|---|---|
| `ALLOW_FIXTURE_MODE=true` | Startup error | Startup error |
| `AUTH_REQUIRED=true` without explicit `AUTH_SECRET` (`>= 32` chars) | Startup error | Startup error |
| `AUTH_REQUIRED=true` without explicit `SAATHI_TOKEN_ISSUER_KEY` (`>= 24` chars) | Startup error | Startup error |
| `AUTH_REQUIRED=false` | Allowed (staging test only) | Startup error |
| `SAATHI_AGENT_MODE=gemini_live` without real `GEMINI_API_KEY` | Startup error | Startup error |
| Empty `ALLOWED_ORIGINS` or wildcard `*` | Startup error | Startup error |
| `localhost` or `127.0.0.1` in `ALLOWED_ORIGINS` | Allowed | Startup error |

Key runtime variables (see [`.env.example`](../.env.example)):
- `SAATHI_ENV`: `local` | `staging` | `production`
- `ALLOW_AUTO_MODE`: `false` (default) | `true` (explicit opt-in after release gates pass; flip to `false` as an instant server kill switch for Auto Mode)
- `SAATHI_AGENT_MODE`: `deterministic` | `gemini_live` | `auto`
- `GEMINI_LIVE_MODEL`: `gemini-live-1`
- `PRIMARY_AGENT_MODEL`: `gemini-helium` (default; emitted explicitly by `deploy/cloudrun.sh`)
- `ENABLE_SESSION_RESUMPTION`: `true` (default) | `false` (set `false` for Zero Data Retention / ZDR projects)
- `TRUST_PROXY_HEADERS`: `true` (default behind Cloud Run reverse proxy; parses first IP from `X-Forwarded-For` for per-IP rate limiting)
- `MAX_LIVE_SESSIONS_PER_DAY`: `50` (default; emitted explicitly by `deploy/cloudrun.sh`)
- `MAX_CONCURRENT_SESSIONS`: `20` (default; emitted explicitly by `deploy/cloudrun.sh`)
- `MAX_CONN_PER_IP_PER_MIN`: `30`
- `MAX_SESSION_SECONDS`: `900`
- `IDLE_TIMEOUT_SECONDS`: `120`

---

## 3. Pre-Deploy Local Verification

```bash
# 1. Server tests & eval harness
cd server
uv run pytest -q
uv run pytest ../eval/tests/test_eval_harness.py -q
cd ..

# 2. Web tests & production bundle
cd web
npm ci
npm test -- --run
npm run build
cd ..

# 3. Android tests & lint
cd android
./gradlew testDebugUnitTest testReleaseUnitTest lintDebug --no-daemon
cd ..
```

---

## 4. Docker Build & Local Container Check

The [`Dockerfile`](../Dockerfile) respects Cloud Run's dynamic `$PORT` (`sh -c "exec uvicorn app.main:app --host 0.0.0.0 --port ${PORT:-8080} --proxy-headers --forwarded-allow-ips='*' --ws-ping-interval 30 --ws-ping-timeout 20"`), runs as non-root user `saathi`, and defaults to `SAATHI_ENV=local`, `SAATHI_AGENT_MODE=deterministic`, `ALLOW_FIXTURE_MODE=false`, and `ALLOW_AUTO_MODE=false`.

```bash
docker build -t saathi:candidate .

# Run locally in deterministic mode (no API key)
docker run --rm -p 8080:8080 -e PORT=8080 saathi:candidate

# Verify health & readiness
curl -fsS http://127.0.0.1:8080/healthz
curl -fsS http://127.0.0.1:8080/readyz
```

---

## 5. Cloud Run Deployment (`deploy/cloudrun.sh`)

> Always verify `PROJECT_ID`, `REGION`, `ALLOWED_ORIGINS`, `SAATHI_ENV`, and Secret Manager references before running.

### A. One-Time Setup & Secret Provisioning
```bash
PROJECT_ID="<PROJECT_ID>" \
REGION="<REGION>" \
ALLOWED_ORIGINS="<ALLOWED_ORIGINS>" \
  ./deploy/cloudrun.sh setup
```
Ensure Secret Manager holds:
- `saathi-gemini-api-key` (for `SAATHI_AGENT_MODE=gemini_live`)
- `saathi-auth-secret` (random `>= 32`-character secret when `AUTH_REQUIRED=true`)
- `saathi-token-issuer-key` (random `>= 24`-character secret when `AUTH_REQUIRED=true`)

**Automatic Secret Manager IAM binding & runtime service account:**
- `deploy/cloudrun.sh` automatically grants `roles/secretmanager.secretAccessor` on each required secret during `setup` / `ensure_secret()` so Cloud Run can mount secrets on first deploy without manual IAM steps.
- By default, it resolves the project's default Compute Engine service account (`${PROJECT_NUMBER}-compute@developer.gserviceaccount.com` via `gcloud projects describe`).
- For least-privilege production isolation, set optional `CLOUD_RUN_SERVICE_ACCOUNT="saathi-runner@<PROJECT_ID>.iam.gserviceaccount.com"`. The script both grants `roles/secretmanager.secretAccessor` to that service account and passes `--service-account="${CLOUD_RUN_SERVICE_ACCOUNT}"` on `deploy`, `deploy-deterministic`, and `deploy-canary`.

### B. Cloud Run Runtime Flags, Probes & Scaling Architecture
`deploy/cloudrun.sh` configures every deployment with:
- `--session-affinity` (keeps reconnecting WebSocket clients pinned to the same container when possible)
- `--cpu-boost` (reduces cold-start latency for Python/FastAPI + `google-genai` startup)
- `--memory=1Gi --cpu=2 --concurrency=15` (headroom for concurrent audio/WebSocket sessions)
- `--min-instances=1 --max-instances=1` (single-instance canary default: keeps in-memory `ConnectionGuard`, `UserQuotaGuard`, `DailyLiveQuotaTracker`, and `active_registry` consistent)
- Explicit model & quota env vars in `--set-env-vars`: `PRIMARY_AGENT_MODEL` (default `gemini-helium`), `MAX_CONCURRENT_SESSIONS` (default `20`), and `MAX_LIVE_SESSIONS_PER_DAY` (default `50`)
- Placeholder origin protection: `validate_deploy_env()` exits non-zero if `SAATHI_ENV=production` and `ALLOWED_ORIGINS` is still `https://YOUR_DOMAIN`
- **Free vs Paid tier concurrency warning**: `gemini-live-1` **Free tier caps at 5 concurrent sessions / 20 RPD**, whereas **Paid Tier 1 supports 100 concurrent sessions / 5,000 RPD**. `deploy/cloudrun.sh` logs a warning whenever `SAATHI_AGENT_MODE=gemini_live` and `CONCURRENCY > 5`—either set `CONCURRENCY=5` for Free-tier testing or confirm billing is upgraded to Paid Tier 1 before promoting.
- **Scaling past 1 instance**: before raising `--max-instances > 1`, move shared session registry, per-user/IP rate limits, and daily Live quota counters to an external store (e.g., Memorystore for Redis).
- **HTTP startup, liveness & readiness probes**: **Cloud Run ignores Docker `HEALTHCHECK` instructions.** Configure native Cloud Run HTTP probes on the service template (or via `gcloud run services replace` / Console):
  - Startup probe: HTTP `GET /healthz` on port `8080` (e.g., `initialDelaySeconds: 0`, `periodSeconds: 5`, `timeoutSeconds: 3`, `failureThreshold: 6`)
  - Liveness probe: HTTP `GET /healthz` on port `8080` (e.g., `periodSeconds: 30`, `timeoutSeconds: 3`, `failureThreshold: 3`)
  - Readiness probe (optional/recommended when supported by your ingress/controller): HTTP `GET /readyz` on port `8080` (returns `503` when draining or at `maxConcurrentSessions`)

> **Public production auth bootstrap (`AUTH_REQUIRED=true`)**: Never embed `SAATHI_TOKEN_ISSUER_KEY` inside web or Android clients. Public production deployments require a server-side auth bootstrap endpoint that verifies an end-user identity token (e.g., Firebase Auth ID token or Google ID token) and then mints a short-lived Saathi session token via `POST /api/auth/token` using `X-Saathi-Issuer-Key`.

### C. Build & Deploy Tagged Staging / Canary Revision (`0%` Traffic)
```bash
PROJECT_ID="<PROJECT_ID>" \
REGION="<REGION>" \
SAATHI_ENV="staging" \
AUTH_REQUIRED="true" \
ALLOW_AUTO_MODE="false" \
ALLOWED_ORIGINS="<ALLOWED_ORIGINS>" \
IMAGE_TAG="rc-$(date +%Y%m%d%H%M)" \
  ./deploy/cloudrun.sh deploy-canary
```
This builds/pushes the container image and deploys with `--no-traffic --tag=candidate`, leaving live traffic untouched until smoke tests pass.

To capture the current stable revision name for rollback **before** promoting:
```bash
gcloud run revisions list \
  --service=saathi \
  --region="<REGION>" \
  --project="<PROJECT_ID>" \
  --format="table(metadata.name,status.conditions[0].status,metadata.creationTimestamp)"
```
Record the active revision name in `[UNRESOLVED]` table above.

### D. Zero-Key Fallback Deployment
```bash
PROJECT_ID="<PROJECT_ID>" \
REGION="<REGION>" \
ALLOWED_ORIGINS="<ALLOWED_ORIGINS>" \
  ./deploy/cloudrun.sh deploy-deterministic
```

---

## 6. Android Staging & Release Builds

> **Never generate production signing keys locally.** When `SAATHI_KEYSTORE_PATH` is absent or does not exist, `assembleRelease` intentionally produces an **unsigned** release APK—it never falls back to debug signing. Release builds enable R8 (`isMinifyEnabled = true`, `isShrinkResources = true`).

### A. Staging APK (Unsigned verification build against staging `wss://`)
```bash
cd android
./gradlew testReleaseUnitTest assembleRelease \
  -PsaathiWsUrl="wss://<CLOUD_RUN_STAGING_HOST>/ws" \
  --no-daemon
```
Confirm `BuildConfig.HAS_CUSTOM_WS_URL` overrides localhost/emulator defaults inside the compiled staging APK.

### B. Signed Release Build (Using Externally Provisioned Signing Material)
```bash
cd android
SAATHI_KEYSTORE_PATH="/path/to/approved-release.jks" \
SAATHI_KEYSTORE_PASSWORD="<FROM_VAULT>" \
SAATHI_KEY_ALIAS="<APPROVED_ALIAS>" \
SAATHI_KEY_PASSWORD="<FROM_VAULT>" \
./gradlew assembleRelease \
  -PsaathiWsUrl="wss://<PRODUCTION_HOST>/ws" \
  --no-daemon

# Record SHA-256 checksum for release notes & handover
shasum -a 256 app/build/outputs/apk/release/app-release*.apk
```

---

## 7. Smoke Tests (Against Candidate Tag URL)

Set `BASE_URL` to the Cloud Run `--tag=candidate` HTTPS URL (e.g., `https://candidate---saathi-xxxx.a.run.app`).

```bash
export BASE_URL="https://candidate---<SERVICE_HOST>"
export WSS_URL="wss://candidate---<SERVICE_HOST>/ws"

# 1. Liveness & config summary (expect env, autoModeEnabled, status=ok, fixtureMode=false)
# Note: Cloud Run's Google Front End reserves /healthz on external URLs, so external
# smoke tests use /api/health (internal container probes and local Docker continue using /healthz).
curl -fsS "$BASE_URL/api/health" | jq .

# 2. Readiness (expect 200, ready=true)
curl -fsS "$BASE_URL/readyz" | jq .

# 3. Locales catalog (expect 15 locales)
curl -fsS "$BASE_URL/api/locales" | jq '.locales | length'

# 4. Auth token issuance (when AUTH_REQUIRED=true; never print or log ISSUER_KEY)
ISSUER_KEY="$(gcloud secrets versions access latest --secret=saathi-token-issuer-key)"
TOKEN="$(curl -fsS -X POST "$BASE_URL/api/auth/token" \
  -H 'Content-Type: application/json' \
  -H "X-Saathi-Issuer-Key: $ISSUER_KEY" \
  -d '{"userId":"smoke-test-user","scope":"session"}' | jq -r '.token')"

# 5. Metrics check (requires Bearer token when AUTH_REQUIRED=true)
curl -fsS "$BASE_URL/api/metrics" \
  -H "Authorization: Bearer $TOKEN" | jq .

# 6. WebSocket handshake probe (zero PII; uses existing server venv)
server/.venv/bin/python - "$WSS_URL" "$TOKEN" <<'PY'
import asyncio, json, sys, websockets

async def main():
    ws_url, token = sys.argv[1], sys.argv[2]
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    async with websockets.connect(ws_url, additional_headers=headers) as ws:
        await ws.send(json.dumps({
            "type": "start",
            "clientKind": "android_clock",
            "locale": "en-IN",
            "mode": "deterministic"
        }))
        reply = await asyncio.wait_for(ws.recv(), timeout=10)
        print("WS_OK:", reply[:200])

asyncio.run(main())
PY
```

For `SAATHI_AGENT_MODE=gemini_live`, repeat step 6 with `"mode": "auto"` and confirm no `400`/`1007` API errors and clean `session_state` response.

---

## 8. Gradual Traffic Promotion

Promote the `candidate` revision incrementally, verifying `/api/metrics` and logs between every step:

| Step | Candidate Traffic | Hold Window | Promotion Command |
|---|---|---|---|
| 1 | `0%` (tagged URL only) | Smoke tests pass | (already deployed via `deploy-canary`) |
| 2 | `10%` | 15–30 min | `PROJECT_ID="<PROJECT_ID>" REGION="<REGION>" ./deploy/cloudrun.sh promote 10` |
| 3 | `50%` | 30–60 min | `PROJECT_ID="<PROJECT_ID>" REGION="<REGION>" ./deploy/cloudrun.sh promote 50` |
| 4 | `100%` | Ongoing monitoring | `PROJECT_ID="<PROJECT_ID>" REGION="<REGION>" ./deploy/cloudrun.sh promote 100` |

**Stop promotion immediately** if any hold window shows:
- Unplanned WebSocket disconnect spike or `/readyz` returning `503`
- Unexpected `PRIVACY_PIN_OTP` lockout spike on non-sensitive screens
- `AUTH_INVALID` / `RATE_LIMITED` surge
- Action failure or `unknown` outcome rate exceeding baseline
- `live_quota_fallback` triggering unexpectedly early

---

## 9. Monitoring (`GET /api/metrics` & Cloud Run Logs)

Poll `GET /api/metrics` (with Bearer token when `AUTH_REQUIRED=true`). The registry contains **zero PII**.

| Signal | Source | What to Watch |
|---|---|---|
| Active & total sessions | `activeSessions`, `totalSessions` | Saturation vs `maxConcurrentSessions` (`20`) |
| Error codes & disconnects | `errorCounts`, Cloud Run logs | `AUTH_INVALID`, `RATE_LIMITED`, `MAX_SESSIONS`, WS close codes (`1001`/`1008`/`1013`) |
| Daily Live quota | Cloud Run logs (`live_quota_fallback`) | Approaching `MAX_LIVE_SESSIONS_PER_DAY` (`50`) |
| Privacy pause rate | `privacyPauses`, Android `PRIVACY_PIN_OTP` events | Sudden spikes indicating false positives from new app layouts |
| Action outcomes | `ActionLedger` (`status`: `verified` / `failed` / `unknown`), server `action_result` logs | Elevated `failed` or `unknown` (timeouts/disconnects/screen locks) |
| Latency | `stepLatencyMs.p50`, `stepLatencyMs.p95` | Regressions in turn latency |
| Abuse / replay defense | `rateLimitRejections`, `duplicateRejections` | Credential stuffing, client loops, or reconnect storms |

---

## 10. Rollback & Incident Response

### A. Instant Auto Mode Kill Switch (No App Update Required)
If Auto Mode exhibits unsafe or buggy behavior, immediately force all sessions into read-only **Guide Me**:
```bash
PROJECT_ID="<PROJECT_ID>" \
REGION="<REGION>" \
  ./deploy/cloudrun.sh disable-auto
```
This sets `ALLOW_AUTO_MODE=false` on Cloud Run. Existing/new sessions immediately receive `auto_mode_disabled_by_server` on any `auto` request. Confirm via:
```bash
curl -fsS "https://<PRODUCTION_HOST>/api/health" | jq '.autoModeEnabled'
# Expected: false
```

### B. Cloud Run Revision Rollback
Route 100% of traffic back to the previously verified compatible backend revision:
```bash
PROJECT_ID="<PROJECT_ID>" \
REGION="<REGION>" \
  ./deploy/cloudrun.sh rollback "<PREVIOUS_REVISION_NAME>"
```
Verify `/api/health`, `/readyz`, and WS handshake immediately after rollback.

### C. Android Forward-Fix Strategy
Installed Android APKs cannot be silently downgraded by version code on Play or managed devices. For client-side regressions:
1. Mitigate server-side first (`disable-auto` or backend revision rollback).
2. Fix the defect on Android, increment `versionCode` and `versionName`, re-run full unit tests + `lintDebug` + smoke tests, sign with the approved release keystore, and roll out as a staged forward-fix release.

### D. Teardown (Non-Production Cleanup Only)
```bash
PROJECT_ID="<PROJECT_ID>" REGION="<REGION>" ./deploy/cloudrun.sh teardown
```
