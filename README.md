# Saathi

**Saathi** is a multilingual, voice-first Android and Web UI companion that helps users complete tasks step by step across apps. By default, **Guide Me** runs in read-only mode—listening, speaking concise instructions in the user's preferred language, highlighting one verified UI control at a time, and confirming screen progress without touching the device. Users can explicitly opt in to **SkyLive Auto Mode**, which executes guarded actions (tap, scroll, swipe, slider adjustment, safe text input, back/home, and app launch) while keeping sensitive screens, credentials, payments, bookings, messages, deletions, and permission/security changes under strict user control.

> **Naming & Model Note**
> - **SkyLive** is Saathi's integration name for the **Gemini Live API** (`google-genai` SDK on `v1beta` streaming `gemini-live-1` by default, with `gemini-4-live` compatibility)—it is **not** a separate third-party service.
> - **Gemini Nano** is **not** used, bundled, or required anywhere in this repository.

---

## Key Capabilities

- **Universal App-Agnostic Guidance (Protocol v2)**: Works across safe foreground Android apps via `UniversalScreenExtractor` (normalized `boundsNorm`, semantic SHA-256 deduplication, 200-element cap, zero raw pixel coordinates transmitted). Retains `ClockNodeExtractor` as a regression helper for Clock apps (`com.google.android.deskclock`, OnePlus/ColorOS/AOSP desk clocks).
- **Dual Execution Modes**:
  - **Guide Me (default)**: Read-only screen observation + non-touchable `TYPE_ACCESSIBILITY_OVERLAY` highlight ring. Never dispatches gestures or performs node actions.
  - **SkyLive Auto Mode (opt-in)**: Requires explicit `ExecutionMode.AUTO` selection and server-side `ALLOW_AUTO_MODE=true`. Guarded locally by `AutoActionSafetyGuard` (including duplicate `requestId` tracking and caution handbacks), `LocalPrivacyGuard`, and server-side `ActionLedger`.
- **Smart Sleep**: Automatically pauses inspection and cancels in-flight actions when the screen locks (`ACTION_SCREEN_OFF`), hides overlays while the lockscreen is visible, and preserves the user's active goal until unlocked.
- **Compact Floating Assistant (`56dp` Orb + Drawer)**: Draggable, edge-snapping `56dp` overlay orb on Android that expands a vertical `>= 48dp` action drawer (`Resume`/`Pause`, `Switch to Guide Me` when Auto Mode is active, `Repeat`, `Privacy`, `Stop`).
- **15 Locales (`GET /api/locales`)**: Priority locales (`te-IN`, `hi-IN`, `en-IN`) plus 12 experimental registry locales (`ta-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `bn-IN`, `gu-IN`, `pa-IN`, `ur-IN` RTL, `or-IN`, `as-IN`, `ne-NP`, `sd-PK` RTL). Telugu/Hindi copy are functional drafts awaiting native UX review.

---

## Client Surfaces: Web Simulated Clock vs. Native Android

| Surface | Target App | How Controls Are Observed | Overlay & Controls | Capabilities |
|---|---|---|---|---|
| **Web Client (`web/`)** | **Simulated Clock** (`saathi.web.sim_clock`) built into the web app | React state (`clockReducer`) emits allowlisted `controls` JSON snapshots directly | DOM-anchored animated highlight ring + draggable `60px` floating assistant orb & `>= 48px` drawer | Browsers cannot inspect or control other OS apps. The Simulated Clock provides an interactive sandbox for demos, E2E testing, and voice/recovery verification. |
| **Android Client (`android/`)** | **Any safe foreground app** (plus Clock regression support) | `SaathiAccessibilityService` runs `LocalPrivacyGuard` before `UniversalScreenExtractor` (or `ClockNodeExtractor`) during active sessions | Non-touchable `TYPE_ACCESSIBILITY_OVERLAY` highlight ring + draggable `56dp` orb expanding a vertical `>= 48dp` menu drawer | Default **Guide Me** is read-only. Opt-in **SkyLive Auto Mode** (`canPerformGestures="true"`) executes guarded actions; `canTakeScreenshot="false"`. See [`PLAY_ACCESSIBILITY_AUDIT.md`](docs/PLAY_ACCESSIBILITY_AUDIT.md) before any Google Play submission. |

---

## Architecture

```mermaid
flowchart LR
    subgraph Web["Web Client (web/)"]
        SimClock["Simulated Clock"]
        WebAudio["AudioWorklet 16k/24k PCM / Speech API"]
        WebRing["DOM HighlightOverlay + Orb"]
    end

    subgraph Android["Android Client (android/)"]
        Apps["Safe Foreground Android Apps"]
        Guard["LocalPrivacyGuard + AutoActionSafetyGuard"]
        A11y["SaathiAccessibilityService (Protocol v2)"]
        FGS["SaathiMicrophoneService (Android 14/15 FGS)"]
        Overlay["TYPE_ACCESSIBILITY_OVERLAY Ring + 56dp Orb Drawer"]
        Apps --> Guard --> A11y
    end

    subgraph Server["FastAPI Backend (server/)"]
        API["WS /ws + /healthz + /readyz + /api/auth/* + /api/metrics + /api/locales + /api/voices"]
        Session["SessionController + ActionLedger + DailyLiveQuotaTracker"]
        Grounding["grounding.py (Safety & Injection Defense)"]
        Adapter{"LiveAgentAdapter"}
        Gemini["GeminiLiveAdapter / SkyLive (google-genai v1beta)"]
        Local["DeterministicGuideAdapter (Local Voice Mode)"]
        API <--> Session
        Session <--> Grounding
        Session <--> Adapter
        Adapter --> Gemini
        Adapter --> Local
    end

    Gemini <-->|"16k/24k PCM + Tools"| LiveAPI["Gemini Live API (gemini-live-1 / gemini-4-live, v1beta)"]

    SimClock & WebAudio <-->|"WS JSON + Binary PCM"| API
    A11y & FGS <-->|"WS JSON + Binary PCM"| API
    API -->|"highlight / perform_action / session_state"| WebRing
    API -->|"highlight / perform_action / session_state"| Overlay
```

---

## Model & Agent Modes

| Mode | Env Config | Model ID | Behaviour |
|---|---|---|---|
| **SkyLive (Gemini Live)** | `SAATHI_AGENT_MODE=gemini_live` + `GEMINI_API_KEY` | `gemini-live-1` default (`gemini-4-live` compatible, `v1beta`, via `GEMINI_LIVE_MODEL`) | Streams 16 kHz / 24 kHz PCM with `google-genai`, Protocol v2 screen/action tools, context compression, and session resumption. |
| **Structured Planner (L1)** | `PRIMARY_AGENT_MODEL` | `gemini-helium` | Fast structured UI reasoning for `auto_planner.py` and L1 adaptive routing. |
| **Tiebreaker (L2)** | `OPTIONAL_TIEBREAKER_MODEL` | `gemini-4-neon` | Escalated reasoning for ambiguous multi-step flows and tie-breaking. |
| **Independent Evaluator** | `EVALUATOR_MODEL` (`eval/judge.py`) | `gemini-4-carbon` | Strictly separated offline judge model (enforced by `validate_distinct_models`). |
| **Local Voice Mode (Deterministic)** | `SAATHI_AGENT_MODE=deterministic` (default without API key & default in container) | `deterministic-local` | Zero-key fallback using multilingual intent parsing + `domain.py` recovery engine + browser/Android speech APIs. Labelled transparently as Local Voice Mode. |
| **Fixture Mode** | `ALLOW_FIXTURE_MODE=true` (strictly disabled by default) | `fixture` | Test-only mode. Rejected at startup in `staging` and `production` (`SAATHI_ENV`). |

Free-tier resilience includes client-side VAD silence gating (`VadSilenceGate`), semantic duplicate-snapshot suppression, `MAX_LIVE_SESSIONS_PER_DAY=50` fallback (`live_quota_fallback`), and exponential-backoff WebSocket reconnects (`1s -> 2s -> 4s`).

---

## Documentation

- [`docs/DEPLOYMENT_RUNBOOK.md`](docs/DEPLOYMENT_RUNBOOK.md) — Environment variables, `[UNRESOLVED]` checklist, Docker/Cloud Run canary deploys, smoke tests, traffic promotion, monitoring, and rollback.
- [`docs/SECURITY_PRIVACY.md`](docs/SECURITY_PRIVACY.md) — Dual-mode privacy architecture, `LocalPrivacyGuard`, `AutoActionSafetyGuard`, wire allowlist, `ALLOW_AUTO_MODE` kill switch, `ActionLedger`, and logging hygiene.
- [`docs/PLAY_ACCESSIBILITY_AUDIT.md`](docs/PLAY_ACCESSIBILITY_AUDIT.md) — Google Play AccessibilityService policy audit, restricted code paths, and recommended `play` build-flavor architecture.
- [`docs/CANDIDATE_HANDOVER.md`](docs/CANDIDATE_HANDOVER.md) — Release-candidate handover notes and verification summary.

---

## Setup, Build & Test Commands

### Prerequisites
- Python 3.12 + [`uv`](https://docs.astral.sh/uv/)
- Node.js 22+ & `npm`
- Optional for SkyLive calls: `GEMINI_API_KEY`
- Optional for Android: JDK 17/21, Android SDK (`compileSdk=36`, `minSdk=26`)

### 1. Environment Configuration
```bash
cp .env.example .env
# Review values; set GEMINI_API_KEY only when enabling SAATHI_AGENT_MODE=gemini_live
```

### 2. Backend (`server/`)
```bash
cd server
uv sync --dev
uv run pytest -q
uv run pytest ../eval/tests/test_eval_harness.py -q

# Local Voice Mode (no API key required)
SAATHI_ENV=local SAATHI_AGENT_MODE=deterministic ALLOW_FIXTURE_MODE=false \
  uv run uvicorn app.main:app --host 0.0.0.0 --port 8080

# Optional: Live Gemini probe (requires GEMINI_API_KEY)
GEMINI_API_KEY="$GEMINI_API_KEY" uv run python scripts/probe_live.py
```

### 3. Web (`web/`)
```bash
cd web
npm ci
npm test -- --run
npm run build

# Development server (proxies /ws and /healthz to localhost:8080)
npm run dev

# Playwright E2E
npx playwright test
```

### 4. Android (`android/`)
```bash
cd android
./gradlew testDebugUnitTest assembleDebug lintDebug

# Staging/release build pointing at a Cloud Run wss:// endpoint (unsigned unless external signing env vars are supplied)
./gradlew testReleaseUnitTest assembleRelease -PsaathiWsUrl=wss://your-staging-url.a.run.app/ws
```

### 5. Docker
The multi-stage [`Dockerfile`](Dockerfile) builds `web/dist`, installs locked Python deps via `uv`, runs as non-root user `saathi`, respects `$PORT` (default `8080`), defaults to `SAATHI_ENV=local`, `SAATHI_AGENT_MODE=deterministic`, `ALLOW_FIXTURE_MODE=false`, and includes a `/healthz` `HEALTHCHECK`.

```bash
docker build -t saathi:local .
docker run --rm -p 8080:8080 saathi:local

# With SkyLive (Gemini Live) at runtime — never bake API keys into the image
docker run --rm -p 8080:8080 \
  -e SAATHI_AGENT_MODE=gemini_live \
  -e GEMINI_LIVE_MODEL=gemini-live-1 \
  -e GEMINI_API_KEY="$GEMINI_API_KEY" \
  saathi:local

curl -fsS http://127.0.0.1:8080/healthz
```

For staging/production Cloud Run canary deployments, traffic promotion, instant `ALLOW_AUTO_MODE=false` kill-switch, and rollback, see [`docs/DEPLOYMENT_RUNBOOK.md`](docs/DEPLOYMENT_RUNBOOK.md).

---

## Known Limits

- **Google Play Policy for Auto Mode**: The current Android configuration declares `android:canPerformGestures="true"` for opt-in SkyLive Auto Mode. Internal/controlled testing is distinct from Google Play Store eligibility—see [`docs/PLAY_ACCESSIBILITY_AUDIT.md`](docs/PLAY_ACCESSIBILITY_AUDIT.md) for the recommended read-only `play` flavor prior to Play submission.
- **Android 14/15 Foreground Service**: `SaathiMicrophoneService` (`foregroundServiceType="microphone"`) is started strictly from visible `MainActivity` after user consent and runtime `RECORD_AUDIO` grant.
- **No Screenshots / No On-Device LLM**: `canTakeScreenshot="false"`. Gemini Nano is not used or required.
- **Web Sandbox**: The Web client uses the explicitly labelled Simulated Clock and cannot inspect other OS apps.
- **Fluent Copy Review**: `te-IN` and `hi-IN` strings are functional drafts pending native speaker UX review.
