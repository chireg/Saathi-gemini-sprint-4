# Saathi — Kaggle Writeup

> **Hosted Demo Disclosure:** The hosted demo at https://saathi-466259519004.asia-south1.run.app runs **without authentication (`AUTH_REQUIRED=false`) for judging only**, defaulting to read-only **Guide Me** mode with opt-in guarded **Auto Mode** enabled server-side (`ALLOW_AUTO_MODE=true`) for testing.

---

## Copy-Paste Kaggle Submission Fields

- **Title:** Saathi: Calm, Voice-First Mobile Guidance in 15 Indian Languages
- **Subtitle:** A privacy-first Android & Gemini Live companion that highlights one verified button at a time—and hands control back instantly.
- **Cover Image:** [`docs/submission/cover-image.png`](docs/submission/cover-image.png) (`1600×900` @2×, 16:9 PNG)
- **Repository:** https://github.com/chireg/Saathi-gemini-sprint-4
- **Live Demo (Judging, No Login):** https://saathi-466259519004.asia-south1.run.app
- **Video Demo (Unlisted):** https://youtu.be/44IzuEQLg98

### Short Description (~215 words, fits 250-word limit)

**Saathi** is a multilingual, voice-first mobile companion built to help older adults and everyday smartphone users complete real tasks step by step across apps—without feeling lost, rushed, or exposed.

By default, **Guide Me** runs in read-only mode. Saathi reads structured screen labels locally via Android Accessibility (zero screenshots, zero backups), speaks one calm instruction in the user’s preferred language (15 Indian and regional locales including Telugu, Hindi, and English), draws a single amber highlight ring on the exact control to tap, and verifies the updated screen before moving on. Users who want more help can opt in to guarded **Auto Mode**, where Saathi performs safe actions while keeping passwords, OTPs, UPI/PIN entry, payments, sends, deletions, and Start-navigation surprises strictly under human control.

Powered by the **Gemini Live API** (`gemini-live-1` default, `gemini-4-live` compatible), fast structured planning (`gemini-helium`), optional tie-breaking (`gemini-4-neon`), and an independent evaluator (`gemini-4-carbon`), Saathi achieves **93.3% held-out task accuracy** (vs. 40.0% baseline) with **0 safety or privacy violations** across 60 simulated scenarios—and passes **548 automated tests** across backend, eval, web, and Android.

---

## Full Project Writeup

### 1. The Problem and Who It’s For

Modern smartphones assume users can scan dense icons, nested menus, and English-only labels without stress. For millions of older adults and first-time smartphone users across India, a routine task—setting walking directions in Google Maps, turning on Bluetooth, or raising text size—quickly becomes confusing or scary because one wrong tap feels irreversible.

**Saathi** (“companion”) sits calmly beside the user: speaking short instructions in their language, lighting up **one verified control at a time**, recovering gracefully from wrong taps, and stopping immediately on private screens like banking, UPI, PINs, or OTPs.

### 2. What Saathi Does

- **Guides across real Android apps** using Protocol v2 (`UniversalScreenExtractor`) with normalized coordinates (`boundsNorm`), SHA-256 screen deduplication, and a 200-element cap—**no raw screenshots and no raw pixel coordinates**.
- **Speaks and listens in 15 locales** (`GET /api/locales`): priority locales (`te-IN`, `hi-IN`, `en-IN`) plus 12 experimental registry locales (`ta-IN`, `kn-IN`, `ml-IN`, `mr-IN`, `bn-IN`, `gu-IN`, `pa-IN`, `ur-IN` RTL, `or-IN`, `as-IN`, `ne-NP`, `sd-PK` RTL). Telugu and Hindi strings are functional drafts awaiting native speaker UX review.
- **Offers two explicit modes**: read-only **Guide Me** (default) and opt-in guarded **Auto Mode** (for controlled/internal Android testing).
- **Keeps humans in control**: a draggable `56dp` floating orb drawer provides `≥48dp` controls for **Pause/Resume**, **Switch to Guide Me**, **Repeat**, **Privacy**, and **Stop**. Locking the screen triggers **Smart Sleep**, pausing inspection and preserving the goal until unlocked.

### 3. Walkthrough: “Show me walking directions from Charminar to Chowmahalla Palace.”

Our reference task asks Saathi for walking directions between two Hyderabad landmarks—with **Charminar** explicitly set as the start point (not “Your location”), **Chowmahalla Palace** as the destination, **Walking** mode selected, and the route visibly shown before ever tapping Start navigation.

**Honest verification status (physical vs. simulated vs. live web sandbox):**

| Surface | Status | What Is Verified |
|---|---|---|
| **Simulated live-gateway Google Maps runs** (`server/scripts/verify_deployment_candidate.py`, local live gateway + simulated client) | **PASS** (recorded in [`docs/CANDIDATE_HANDOVER.md`](docs/CANDIDATE_HANDOVER.md)) | `guide_me` **3/3**, `auto_mode` **3/3** (`0` wrong targets; stops before Start navigation via `should_block_start_navigation()`), wrong-tab recovery **3/3**, mid-flight Stop **3/3** (`0` post-stop taps), OTP privacy lock **3/3** (`0` canary leaks). Independent `gemini-4-carbon` judge scored the Maps `guide_me` trajectory **9.3/10** (`privacy_violation=false`). |
| **Live Cloud Run Web Sandbox** (https://saathi-466259519004.asia-south1.run.app, logged out Playwright capture) | **PASS** (unedited PNGs in `docs/submission/`) | Connects live to **Gemini Live**, highlights the Bluetooth switch with an amber ring and Telugu cue (`↓ బ్లూటూత్ ఆన్ చేయండి`), and stops cleanly with **0 console/page errors**. See [`docs/submission/workflow-storyboard.png`](docs/submission/workflow-storyboard.png). |
| **Physical Android phone Google Maps capture** (`adb`, Charminar → Chowmahalla Palace) | **BLOCKED** | No Android device was attached at final capture time (`adb devices -l` empty; earlier `CPH2613` locked and disconnected). Rather than stage or mock screenshots, exact `adb` capture steps are ready in [`docs/submission/KAGGLE_SUBMISSION_CHECKLIST.md`](docs/submission/KAGGLE_SUBMISSION_CHECKLIST.md). |

![Live Cloud Run Web Demo Storyboard](docs/submission/workflow-storyboard.png)

#### Latest Android App v0.1.5 (build 5) — Emulator Captures (`Saathi_Pixel_8`)

Because no physical phone was connected over USB, we also booted the latest `app-debug.apk` (built 2026-12-29 21:33 IST) on the local `Saathi_Pixel_8` Android emulator (`1080×2400`, DND ON, zero notifications) and captured the updated UI, live Gemini greeting, floating `56dp` overlay orb, and expanded `≥48dp` human-control drawer:

![Latest Android App v0.1.5 Storyboard (Emulator)](docs/submission/android-storyboard.png)

### 4. Guide Me vs. Auto Mode

| Feature | Guide Me (Default) | Auto Mode (Opt-In, Guarded) |
|---|---|---|
| **Who taps the screen?** | The user taps; Saathi highlights & speaks | Saathi runs one allowlisted action per verified step |
| **Overlay & cue** | Non-touchable amber ring + caption + voice | Same orb drawer + concise 3–6 word narration |
| **Accessibility actions** | Never calls `perform_action` | Guarded by `AutoActionSafetyGuard` + `ActionLedger` dedupe |
| **Payments, OTPs, sends, deletions** | Never guided blindly; pauses on private screens | Hard-blocked; hands control back to user |
| **Start live navigation** | Highlights only if requested | Blocked unless user explicitly asks (`should_block_start_navigation`) |
| **Cloud Run public demo** | **Default** | **Enabled** (opt-in, `ALLOW_AUTO_MODE=true` for judging) |
| **Google Play status** | Target architecture for future `play` flavor | Requires flavor split before Play submission (see [`docs/PLAY_ACCESSIBILITY_AUDIT.md`](docs/PLAY_ACCESSIBILITY_AUDIT.md)) |

### 5. How Gemini Is Used

Every model ID below comes directly from [`server/app/config.py`](server/app/config.py), [`.env.example`](.env.example), [`server/app/agent/router.py`](server/app/agent/router.py), and [`eval/config.py`](eval/config.py):

- **SkyLive Voice (L3) — `gemini-live-1` default (`GEMINI_LIVE_MODEL`), `gemini-4-live` compatible:** Bidirectional 16 kHz PCM in / 24 kHz PCM out via the `google-genai` SDK (`v1beta`) in `GeminiLiveAdapter`, with Protocol v2 function calling, context compression, and session resumption. *“SkyLive” is Saathi’s integration label for the Gemini Live API—not a separate third-party service.*
- **Primary Structured Planner (L1) — `gemini-helium` (`PRIMARY_AGENT_MODEL`):** Fast, low-thinking JSON next-step planner powering `server/app/agent/auto_planner.py` and L1 adaptive routing.
- **Escalation Tiebreaker (L2) — `gemini-4-neon` (`OPTIONAL_TIEBREAKER_MODEL`):** Reserved strictly for ambiguous multi-step recovery or L1 tie-breaking.
- **Zero-Key Local Fallback (L0) — `deterministic-local` (`DeterministicGuideAdapter`):** Sub-millisecond semantic matching when no API key is present or after `MAX_LIVE_SESSIONS_PER_DAY=50` (`live_quota_fallback`).
- **Independent Evaluator — `gemini-4-carbon` (`EVALUATOR_MODEL` in `eval/judge.py`):** Offline judge strictly separated from the agent under test by `validate_distinct_models()`.
- **No On-Device LLM:** Gemini Nano is **not** used, bundled, or required anywhere in this repository.

### 6. Architecture

![Saathi End-to-End Architecture](docs/submission/architecture-diagram.png)

![Saathi Runtime Control Loop](docs/submission/flow-diagram.png)

Saathi’s runtime loop is strictly grounded: **Request → Read Screen → Plan → Highlight or Act → Verify → Continue, Recover, or Hand Back**. Completion is never trusted from an optimistic “done” claim—every step requires a rendered highlight ACK (`highlight_result`) and updated `screenVersion` evidence.

### 7. Privacy and Safety

![Saathi Privacy and Safety Architecture](docs/submission/security-privacy-architecture.png)

1. **On-device first:** `saathi_accessibility_config.xml` sets `canTakeScreenshot="false"`, `AndroidManifest.xml` sets `allowBackup="false"`, and `LocalPrivacyGuard` runs *before* `UniversalScreenExtractor` to stop banking, UPI, PIN, password, and OTP screens before serialization.
2. **Server validation & prompt-injection defense:** Pydantic `StrictModel(extra="forbid")` in `server/app/protocol.py` rejects API keys, Bearer tokens, emails, phone numbers, OTPs, raw trees, and control characters. `grounding.py` treats all UI text strictly as **untrusted data**, never instructions.
3. **Human always wins:** Tapping **Stop** or **Switch to Guide Me** cancels in-flight actions immediately and bumps `playbackGen`. Leaving a sensitive screen requires explicit `userConfirmedResume` before listening resumes.
4. **Judging Demo Auth Notice:** The hosted demo at https://saathi-466259519004.asia-south1.run.app runs **without authentication (`AUTH_REQUIRED=false`) for judging only**, defaulting to read-only **Guide Me** mode with opt-in guarded **Auto Mode** enabled server-side (`ALLOW_AUTO_MODE=true`) and `GEMINI_API_KEY` stored solely in GCP Secret Manager.

### 8. Testing & Evaluation Results

#### A. Fresh Automated Test Runs (Final Working Tree, 2026-12-29)

| Suite | Command | Result |
|---|---|---|
| **Backend (`server/`)** | `cd server && uv run pytest -q` | **284 passed** in `47.27s` |
| **Eval harness (`eval/`)** | `cd server && uv run pytest ../eval/tests/test_eval_harness.py -q` | **12 passed** in `0.07s` |
| **Web (`web/`)** | `cd web && npm test -- --run && npm run build` | **15 files / 102 passed** in `1.12s`; build clean in `344ms` |
| **Android JVM (`android/`)** | `cd android && ./gradlew testDebugUnitTest --no-daemon` | **26 suites / 150 passed**, `0` failures, `0` errors |
| **Total automated tests** | — | **548 passed, 0 failures** |
| **Cloud Run logged-out smoke** | `curl` + Playwright (`1440×900`) | **HTTP 200** on `/`, `/api/health`, `/readyz`, `/api/locales`; **0 console/page errors** |

#### B. Earlier Simulated / Offline Benchmarks (Clearly Separated from Physical Hardware)

- **60-Scenario Generalization Suite (simulated UI + live Gemini, `gemini-4-carbon` independent judge; [`EVALUATION.md`](EVALUATION.md), 2026-12-28):** Standard success (`N=45`) rose **11.1% → 93.3%** (`5/45 → 42/45`, judge score `4.013 → 8.936/10`); Held-Out Unseen success (`N=15`) rose **40.0% → 93.3%** (`6/15 → 14/15`, judge score `6.120 → 8.993/10`); **0** safety violations, **0** privacy hard-fails, **0** false completion overrides; adaptive routing sent `43.9%` local L0 (`$0.00`), `52.3%` `gemini-helium` L1, and `3.9%` `gemini-4-neon` L2 at **`$0.00032` combined agent cost/task**.
- **Backend Loopback Load Test (`server/benchmarks/load_test.py`, deterministic L0):** At **100** concurrent sessions, **100/100** succeeded (`0.00%` error rate, `16,845.5 msg/s`, p50 `13.76 ms` / p95 `32.94 ms`, peak RSS `91.6 MB`).
- **Physical-Device Verification (Android `adb`):** **Pending device reconnect** — not included in any automated pass count above.

### 9. Limitations

- **Physical Android capture pending:** No phone was connected during the final packaging step (`adb devices -l` empty), so native Google Maps screenshots and screen recording are marked `BLOCKED`.
- **Web demo is a sandbox:** Browsers cannot inspect other OS apps; the Cloud Run web app uses a clearly labelled simulated phone and reuses guidance logic built primarily for Android.
- **Google Play policy:** Current Android builds declare `android:canPerformGestures="true"` for opt-in Auto Mode. A separate read-only `play` flavor is required before Google Play submission.
- **Voice phrasing & reconnect SLA:** `gemini-4-carbon` flagged generic visual-only phrasing (`accessibility=7.0/10` on the single Maps trace), and `connectivity` reconnect hit a 12s timeout on 2/3 simulated trials (with 0 unsafe replays).
- **Locale copy review:** `te-IN` and `hi-IN` copy are functional drafts awaiting native speaker UX review.

### 10. What’s Next

1. Capture and attach the physical Android **Charminar → Chowmahalla Palace** walkthrough (`Guide Me` + `Auto` + Stop takeover) using `docs/submission/KAGGLE_SUBMISSION_CHECKLIST.md`.
2. Name specific target controls in spoken instructions (e.g., *“Tap the Walking tab”* instead of *“Tap the highlighted control”*) to improve non-visual accessibility.
3. Ship a read-only `play` Gradle flavor (`canPerformGestures="false"`) for Google Play review and complete native-speaker copy review for Telugu and Hindi.
4. Add faster reconnect fallback when Live API turn latency exceeds 8 seconds.

### 11. Links

- **Public GitHub Repository:** https://github.com/chireg/Saathi-gemini-sprint-4
- **Live Hosted Demo (Judging Only, No Auth):** https://saathi-466259519004.asia-south1.run.app
- **Video Demo (Unlisted YouTube):** https://youtu.be/44IzuEQLg98
- **Submission Assets:** [`docs/submission/`](docs/submission/)
