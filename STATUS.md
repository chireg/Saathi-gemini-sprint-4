# Saathi — Project Status & Handoff

> **Last updated:** 2026-12-28 (pre-Phase 4 handoff).  
> All test counts and metrics below are from verified runs; unrun or blocked checks are explicitly labelled.

---

## 1. Current Verified Baseline (Phases 1–3 Complete)

### Backend (`server/`) — PASS
- **Unit & Protocol Tests**: `cd server && uv run pytest -v` → **38 passed, 1 warning in 1.13s** (Python 3.12 pinned via `server/pyproject.toml` + `server/uv.lock`).
- **Real `gemini-4-live` Probe (`v1beta`)**: `cd server && uv run python scripts/probe_live.py` → **PASS** (`CONNECTED in 733 ms`, `first_response_ms=301`, `got_audio=True audio_bytes=38402`, `got_tool=True`).
- **Live Multi-Turn `T0 → T4` Verification (`ws://127.0.0.1:8080/ws`, `gemini-4-live`)**: **PASS** (greeting 31 audio chunks → silent `[SCREEN_CONTEXT]` → `Weekdays` highlight 14 chunks → `Time picker` highlight 21 chunks → `"What is the next step?"` advances to `Done` highlight 14 chunks).
- **Key Verified Fixes**:
  - Multi-Clock allowlist (`saathi.web.sim_clock`, `com.google.android.deskclock`, `com.oneplus.deskclock`, `com.coloros.alarmclock`, `com.android.deskclock`).
  - Domain-grounded `_ground_and_highlight` with `NON_BLOCKING` tools (`scheduling="WHEN_IDLE"`), always-on silent `[SCREEN_CONTEXT]` (`turn_complete=False`), `input_transcription` fallback, full-sentence caption buffering, sticky `completed_for_goal_rev`, wrong saved time detection on `alarm_list`, and OnePlus repeat chip / custom wheel progression.
  - Free-Tier `MAX_LIVE_SESSIONS_PER_DAY=50` + `429` auto-fallback to `DeterministicGuideAdapter`.
  - Clean `try...finally` cancellation of `sender`/`receiver` tasks in `GeminiLiveAdapter._run_loop` on disconnect.

### Web Client (`web/`) — PASS
- **Unit Tests**: `cd web && npm test` → **7 files / 32 passed**.
- **Production Build**: `cd web && npm run build` → **PASS** (`tsc --noEmit && vite build`).
- **Playwright E2E**: `cd web && npx playwright test` → **3 passed** (3-step voice-assisted onboarding, draggable edge-snapping SVG mic `FloatingAssistant` with Pause/Resume/Repeat/Stop, non-overlapping highlight ring + cue pill, rendered-first handshake, stale revision rejection, WS auto-reconnect preserving goal, mic-denied fallback).
- **Visual Audit Screenshots**: Saved in `local artifact `saathi_ui_{onboarding,highlight,floating}_v2.png``.
- **Audio**: Synchronous `unlockPlayback()` on user click gesture + `VadSilenceGate` (`0.006` / `800 ms`).

### Android Client (`android/`) — PASS
- **JVM Unit Tests & APK Build**:
  - `JAVA_HOME=/opt/homebrew/Cellar/openjdk@21/21.0.13.1/libexec/openjdk.jdk/Contents/Home ANDROID_HOME=$ANDROID_HOME android/gradlew -p android testDebugUnitTest assembleDebug --offline --no-daemon`
  - **31 passed, 0 failed, 0 Kotlin compiler warnings**.
  - Built APK: `android/app/build/outputs/apk/debug/app-debug.apk` (**7,957,986 bytes / 7.6 MB**, **0 secret hits**).
- **Key Verified Fixes (Tested on Physical OnePlus `CPH2613`, serial `<device-serial>`)**:
  - `ClockNodeExtractor.kt`: Google + OnePlus (`com.oneplus.deskclock`) + ColorOS + AOSP Clock support, `isClickable` add-alarm guard, `oplusTimePicker`, `alarm_type_tab_item`, `alarm_list`, `save`/`cancel`.
  - `HighlightOverlayManager.kt`: Single-window `assistantAdded`/`ringAdded` enforcement (fixes duplicate floating orb), draggable edge-snapping Canvas mic orb, `FloatingPositionSolver.kt`, micro-scroll highlight retention, no highlight wipe on voice `barge_in`.
  - `SaathiMicrophoneService.kt`: Android 14/15 `foregroundServiceType="microphone"`, `USAGE_MEDIA` loudspeaker playback via dedicated async `Channel`, `4×` loudspeaker VAD echo guard, `pausedReason` cleared unconditionally on fresh Start.
  - `SaathiWsClient.kt`: Fixed infinite 1-second WS reconnect storm (`403 Forbidden`) by ignoring callbacks from stale sockets (`this@SaathiWsClient.webSocket !== webSocket`), detaching `webSocket = null` before `old?.close()`, and resetting `reconnectAttempts` on `SessionReadyMessage`.

### Privacy & Security — PASS
- Secret scan across workspace and APK: `NO_SECRETS_FOUND` (`0` hits).
- `.env` is `chmod 600`, gitignored, and dockerignored; `.env.example` contains placeholders only.
- `ALLOW_FIXTURE_MODE=false` default across config, Dockerfile, and `deploy/cloudrun.sh`.

---

## 2. Verified Gemini Models on Current API Key (`v1beta`)

Verified directly against the user's `GEMINI_API_KEY` (zero invented IDs):

| Role | Model ID | Notes |
| --- | --- | --- |
| `PRIMARY_AGENT_MODEL` (Live / L3) | `gemini-4-live` | Verified live (`bidiGenerateContent`, audio + tools) |
| Other Live models available | `gemini-live-1`, `gemini-live-duplex-1`, `gemini-4-live-translate` | Available on `v1beta` |
| `ROUTING_L1_MODEL` (Lightweight) | `gemini-2.5-flash-lite` | Fast `generateContent` |
| `ROUTING_L2_MODEL` (Advanced Cloud) | `gemini-3.8-flash` | Strong multimodal/reasoning `generateContent` |
| `EVALUATOR_MODEL` (Independent Judge) | `gemini-2.5-pro` | Runtime-enforced `!= PRIMARY_AGENT_MODEL` (no self-eval) |
| `OPTIONAL_TIEBREAKER_MODEL` | `gemini-3.8-flash` | Secondary independent judge |

---

## 3. Phase 4 Backlog — Approved, Ready to Execute (0 Files Edited Yet)

The user approved the `/plan /swarm` transformation (**"SAATHI — PRODUCT REFINEMENT, ENGINEERING AND AI EVALUATION"**) to turn Saathi into a polished, general-purpose, app-agnostic mobile AI assistant. No Phase 4 code edits have been made yet; pick up from Wave 1 in a fresh chat.

### Known Constraints & Architectural Decisions
- **Skills**: `gemini-live-api-dev`, `native_swarm`, `swarm_pane` are installed. `UI/UX Pro Max` and standalone Android/Frontend/Security/Performance/Testing skills are **not installed** in this environment; apply equivalent Material 3 Expressive + WCAG AA/AAA engineering practices.
- **SkyLive**: No prior spec existed in repo; define and implement SkyLive as Saathi's real-time Gemini Live assistance runtime.
- **Android UI Stack**: Keep Material Components `1.12.0` (`Theme.Material3.DayNight.NoActionBar`) + reusable XML design tokens/drawables (instead of adding Jetpack Compose) so offline Gradle builds stay fast (~10s).
- **Regression Preservation**: Keep Clock as a non-privileged regression suite; preserve existing Web demo and Android integration.

### Disjoint Swarm Ownership & Execution Waves

| Wave | Worker | Scope & Ownership |
| --- | --- | --- |
| **Wave 1** | `agent-core` | Generic `ScreenObservation`, `GenericAgentRuntime` (app-agnostic intent → screen → semantic plan → target → verify → replan), `TaskMemory`, validated `StructuredGuidanceDecision`, 14-state authoritative session state machine, 9-category typed `SaathiError`, independent server-side `PrivacyEnforcer`, and 4-level `AdaptiveRouter` (L0 deterministic / L1 `gemini-2.5-flash-lite` / L2 `gemini-3.8-flash` / L3 `gemini-4-live`). |
| **Wave 1** | `backend` | SkyLive streaming upgrades, WS heartbeat/liveness, graceful shutdown, `/healthz` + `/readyz`, per-user rate/concurrency/cost guards, bounded queues & backpressure, and controlled 10 / 50 / 100 concurrent-session load benchmark (`server/scripts/load_benchmark.py`, mocked upstream). |
| **Wave 1** | `android` | Complete Material 3 Expressive Light & Dark redesign with reusable design tokens across all 13 screens (Splash, Onboarding, Permission Education, Caregiver Setup, Home `"How can I help you today?"`, Live Assistant, Floating Overlay, Language & Voice, Settings, Connectivity Recovery, Privacy Mode, Session Completion, Error/Empty — 200% font scale, >=48dp touch targets, reduced-motion, zero dev diagnostics). Generalize `GenericScreenExtractor` beyond Clock, add local `PrivacyGuard` (PIN/OTP/secure-window mic mute + capture stop + overlay removal), `NetworkCallback` + `AudioFocus` + Bluetooth transitions, and 14-state + `SaathiError` wiring. |
| **Wave 1** | `web` | Matching Light/Dark design tokens, clean `"How can I help you today?"` Home, multi-app interactive simulator (Clock + Settings + Contacts + Gallery + Unfamiliar App) with real state transitions, 14-state animation indicator, privacy-mode simulation, and Playwright tests. |
| **Wave 2** | `eval-bench` | 55+ reproducible task scenarios across 11 app categories (Clock, Settings, Contacts, Calendar, Gallery, Maps, Browser, Files, Messaging, Shopping, Unfamiliar apps) with >=20–25% held-out unseen apps/tasks; independent evaluation harness (`EVALUATOR_MODEL=gemini-2.5-pro`, runtime check `!= PRIMARY_AGENT_MODEL`, 12-dimension 0–10 rubric + hard-fail safety/privacy check + structured JSON output); automated improvement loop (up to 5 iterations) comparing against baseline without tuning on held-out cases. |
| **Wave 3** | `verifier` | Full regression suite (backend, web, Playwright, Android JVM + APK), before/after UI screenshot capture & critique, 10/50/100 load benchmark verification, privacy/secret audit, and acceptance-target verification (90% standard / 80% unseen / 95% target accuracy / 0 sensitive leaks / 0 stale highlights / 0 uncontrolled retry loops). |
| **Wave 3** | `infra-docs` | `docs/` architecture, security & privacy, performance & load report, model comparison report, known limitations, reproducible commands, and final `| Area | Before | After | Evidence | Remaining issues |` table. |

---

## 4. Remaining Blockers & External Dependencies
1. **Latest Reconnect-Fixed APK Not Yet Installed on OnePlus (`<device-serial>`)**: The `7.6 MB` APK with the `SaathiWsClient.kt` reconnect-storm fix is built on disk, but `adb install -r` timed out waiting for OxygenOS's on-screen `Install` confirmation popup. Re-run the install command below and tap **Install** on the phone (and re-enable Saathi in Accessibility Settings if OxygenOS resets it).
2. **Local FastAPI Server Stopped**: Background tasks stopped on session restart; start `uvicorn` before testing Web or Android.
3. **Docker / OrbStack Daemon Stopped**: `OrbStack.app` is installed, but `~/.orbstack/run/docker.sock` is absent until started on the host. `docker build -t saathi:local .` and container smoke test have not run yet.
4. **Cloud Run Deployment**: `deploy/cloudrun.sh` is ready with placeholders; requires explicit user authorisation and GCP project/region before running.

---

## 5. Exact Commands to Resume

### Start Backend (Real Gemini Live)
```bash
cd server && SAATHI_AGENT_MODE=gemini_live uv run uvicorn app.main:app --host 0.0.0.0 --port 8080
```

### Install Latest Reconnect-Fixed APK on Physical OnePlus (`<device-serial>`)
```bash
adb -s <device-serial> reverse tcp:8080 tcp:8080
adb -s <device-serial> install -r android/app/build/outputs/apk/debug/app-debug.apk
adb -s <device-serial> shell am start -n com.saathi.app/.MainActivity
```

### Run All Verification Suites
```bash
# Backend
cd server && uv run pytest -v
cd server && uv run python scripts/probe_live.py

# Web
cd web && npm test && npm run build && npx playwright test

# Android (JVM tests + Debug APK)
JAVA_HOME=/opt/homebrew/Cellar/openjdk@21/21.0.13.1/libexec/openjdk.jdk/Contents/Home \
  ANDROID_HOME=$ANDROID_HOME \
  android/gradlew -p android testDebugUnitTest assembleDebug --offline --no-daemon
```

### Docker & Cloud Run (When Host Daemon Started / Authorised)
```bash
docker build -t saathi:local .
docker run --rm -p 8080:8080 saathi:local
curl -fsS http://127.0.0.1:8080/healthz

PROJECT_ID=your-gcp-project REGION=asia-south1 ALLOWED_ORIGINS=https://your-service.a.run.app \
  ./deploy/cloudrun.sh deploy
```
