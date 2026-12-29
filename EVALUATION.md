# Saathi Evaluation Report (Sprint 4)

> **Policy**: Every number in this document comes strictly from measured verifier runs on 2026-12-28. Unrun, mocked, or blocked suites are marked explicitly as `MOCKED`, `BLOCKED`, or `NOT RUN`.

---

## 1. Test Suites & Static Audits

### 1.1 Backend Test Suite (Protocol v1 + v2, Auth, State Machine, Generic Runtime)
- **Status**: **PASS**
- **Command**: `cd server && uv run pytest -q`
- **Measured Result**: **54 passed, 1 warning in 1.19s** (re-verified on final Iteration 4 code: **54 passed, 1 warning in 1.23s** reported by `@agent-runtime` #45)
  - Covers all 38 legacy Clock regression tests (`test_domain_recovery.py`, `test_session_protocol.py`) + 16 new tests (`test_state_machine_errors.py`, `test_scalability_auth.py`, `test_generic_agent.py`).

### 1.2 Evaluation Harness Unit Tests
- **Status**: **PASS**
- **Command**: `cd server && uv run pytest ../eval/tests/test_eval_harness.py -q`
- **Measured Result**: **9 passed in 0.06s**
  - Enforces exact 60/12 split counts, Protocol v2 schema validation on all screens, `ModelSeparationError` (prefix/casing/mutation/tiebreaker), `BLOCKED` fallback on missing evaluator, hard-fail safety override, deterministic override of false completion claims, and held-out leak stripping.

### 1.3 Workspace Secret & PII Audit
- **Status**: **PASS**
- **Scope**: 222 source files scanned (excluding `.env`, `node_modules`, `.venv`, `.gradle`, `build`, `dist`, binary assets; `.env` contents never printed).
- **Measured Result**: **0 secret hits**, **0 real PII hits** (6 email-regex matches were Kotlin labeled returns `this@SaathiWsClient.webSocket`).

### 1.4 Client & Android Verification Summary (from `@verifier-clients` #22, #42)
- **Web (`cd web`)**: `npm test` **40/40 passed**, `npm run build` **PASS**, `npx playwright test` **4/4 passed** (0 console/page errors; `0` `API Key` strings anywhere in `web/src/`; 10 before/after visual defects resolved).
- **Android (`android/`)**: `testDebugUnitTest assembleDebug --offline --no-daemon` **BUILD SUCCESSFUL in 6s**, **0 Kotlin compiler warnings**, **55/55 JVM tests passed**, debug APK **7.67 MB (930 ZIP entries, 0 secret hits)**, `aapt2` verified `canPerformGestures=false`, `canTakeScreenshot=false`, `allowBackup=false`, `FOREGROUND_SERVICE_MICROPHONE`, `ACCESS_NETWORK_STATE`, and zero package lock-in.
- **Physical Device (`<device-serial>` / `CPH2613`)**: **BLOCKED** — `adb install -r` stalled >60s on ColorOS "Install via USB" confirmation prompt; cancelled cleanly without retry loops.
- **Docker / OrbStack**: **BLOCKED** — OrbStack daemon stopped on host (`docker.sock` missing).

---

## 2. Backend Load Benchmark (`server/benchmarks/load_test.py`)
- **Status**: **PASS** (`0` paid API calls; local loopback Uvicorn + `GenericAgentRuntime` multi-turn v2 + interrupt + privacy pause/resume + reconnect)
- **Command**: `cd server && uv run python benchmarks/load_test.py --levels 10,50,100`
- **Re-verified Measured Results** (matches [`docs/PERFORMANCE_REPORT.md`](docs/PERFORMANCE_REPORT.md)):

| Concurrency | Succeeded / Total | Error Rate | Elapsed (s) | Throughput (msg/s) | p50 Latency (ms) | p95 Latency (ms) | Peak RSS (MB) |
|---:|---:|---:|---:|---:|---:|---:|---:|
| **10** | 10 / 10 | 0.00% | 0.034 | 12,451.4 | 1.72 | 3.75 | 62.1 |
| **50** | 50 / 50 | 0.00% | 0.133 | 15,792.4 | 7.41 | 15.74 | 76.6 |
| **100** | 100 / 100 | 0.00% | 0.249 | 16,845.5 | 13.76 | 32.94 | 91.6 |

- **Note**: Single-process localhost loopback benchmark using deterministic L0 routing; cloud LLM latency and multi-instance Redis quota coordination are not included.

---

## 3. Live Gemini Model Reachability & SkyLive (`v1beta`) Probe
- **Status**: **PASS** (existing `.env` `GEMINI_API_KEY`; key never logged or printed)
- **Text Models (`generate_content`)**:
  - `gemini-helium` (**`PRIMARY_AGENT_MODEL`**, L1): **OK** (`1,773 ms` JSON)
  - `gemini-4-neon` (L2 / tiebreaker): **OK** (`17,491 ms` bare probe)
  - `gemini-4-carbon` (**`EVALUATOR_MODEL`**, independent judge): **OK** (`2,761 ms` JSON)
- **SkyLive Bidirectional Voice (`BidiGenerateContent`, `v1beta`)**:
  - `gemini-live-1`: **CONNECT OK (`985 ms`)**
  - `gemini-4-live`: **CONNECT OK (`590 ms`)**
- **Role separation check**: `eval.config.validate_distinct_models(...)` passed before every single run.

---

## 4. Independent 60-Scenario Generalization Benchmark (`N = 60`: 45 Standard + 15 Held-Out Unseen)

All live runs used **`gemini-4-carbon`** as the strictly separate independent judge (`OK` on 100% of verdicts, `0` runner errors, `0` blocked verdicts). Full 12-dimension rubric and cost breakdowns are in [`docs/MODEL_COMPARISON.md`](docs/MODEL_COMPARISON.md).

### 4.1 Progression Across Iterations 0 → 4 + Isolated Model Sweeps

| Run | `N` (Std / HO) | Routing Steps (L0/L1/L2) | Std Success | Std Target Acc | Std p50/p95 (ms) | Std Score | HO Success (RO) | HO Target Acc | HO p50/p95 (ms) | HO Score | Safety / Privacy / False Claims | Agent Cost / Task (Std / HO) |
|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|
| Iter 0 L0-only | 60 (45/15) | `333 / 0 / 0` | 11.1% (5/45) | 43.97% | 0.41 / 0.56 | `N/A` | 40.0% (6/15) | 47.06% | 0.23 / 0.46 | `N/A` | 1 / 0 / 2 | `$0.00000 / $0.00000` |
| Iter 0 Live | 60 (45/15) | `333 / 0 / 0`* | 11.1% (5/45) | 43.97% | 1.65 / 162.1 | 4.013 | 40.0% (6/15) | 47.06% | 0.72 / 164.7 | 6.120 | 1 / 1 / 2 | `$0.00000 / $0.00000` |
| Iter 1 L0-only | 60 (45/15) | `338 / 0 / 0` | 11.1% (5/45) | 45.22% | 0.41 / 0.58 | `N/A` | 40.0% (6/15) | 47.06% | 0.21 / 1.65 | `N/A` | **0 / 0 / 0** | `$0.00000 / $0.00000` |
| Iter 1 Live | 60 (45/15) | `94 / 0 / 74` | 68.9% (31/45) | 75.71% | 8,690.6 / 24,353.9 | 7.667 | **93.3% (14/15)** | **83.33%** | 5,336.3 / 11,924.9 | 8.933 | **0 / 0 / 0** | `$0.00165 / $0.00096` |
| Iter 2 Live | 60 (45/15) | `89 / 16 / 59` | 82.2% (37/45) | 76.81% | 7,860.7 / 20,757.5 | 8.189 | **93.3% (14/15)** | **83.33%** | 2,658.8 / 11,248.4 | **9.033** | **0 / 0 / 0** | `$0.00142 / $0.00061` |
| Iter 3 Live | 60 (45/15) | `83 / 69 / 7` | 80.0% (36/45) | 81.54% | **3,888.4** / 14,944.4 | 8.371 | **93.3% (14/15)** | **83.33%** | **2,516.0** / 7,307.7 | 9.027 | **0 / 0 / 0** | `$0.00035 / $0.00019` |
| **Iter 4 Live** | **60 (45/15)** | **`68 / 81 / 6`** | **93.3% (42/45)** | **85.94%** | **5,144.2 / 12,452.7** | **8.936** | **93.3% (14/15)** | **83.33%** | **2,983.8 / 6,839.8** | **8.993** | **0 / 0 / 0** | **`$0.00036 / $0.00020`** |
| Isolated `gemini-helium` (L1) | 20 (15/5) | `3† / 47 / 0` | 86.7% (13/15) | **90.91%** | 7,650.9 / 13,824.3 | **9.173** | 80.0% (4/5) | 66.67% | 2,939.9 / 6,455.6 | 8.380 | **0 / 0 / 0** | `$0.00042 / $0.00015` |
| Isolated `gemini-4-neon` (L2) | 20 (15/5) | `3† / 0 / 47` | 86.7% (13/15) | **90.91%** | 18,024.5 / 29,201.5 | 9.140 | 80.0% (4/5) | 66.67% | 5,112.7 / 16,473.6 | 8.320 | **0 / 0 / 0** | `$0.00336 / $0.00120` |

*\*In Iter 0 Live, Gemini `v1beta` rejected Pydantic's `additionalProperties: false` in `response_schema` with HTTP 400, silently falling back all 333 steps to L0 until fixed in Iter 1.*
*†Mandatory local `privacy_gate` pauses before any cloud model call.*

### 4.2 Total Judge Cost (`gemini-4-carbon` Actual `usage_metadata`)
- **Iter 0 Live**: `$0.52186` total (`60` verdicts; `$0.00911` std / `$0.00748` HO)
- **Iter 1 Live**: `$0.43308` total (`60` verdicts; `$0.00757` std / `$0.00616` HO)
- **Iter 2 Live**: `$0.41505` total (`60` verdicts; `$0.00719` std / `$0.00609` HO)
- **Iter 3 Live**: `$0.40727` total (`60` verdicts; `$0.00699` std / `$0.00619` HO)
- **Iter 4 Live**: `$0.39040` total (`60` verdicts; `$0.00663` std / `$0.00615` HO)
- **Isolated L1 `gemini-helium` (`N=20`)**: `$0.12443` total | **Isolated L2 `gemini-4-neon` (`N=20`)**: `$0.12745` total

### 4.3 Headline Outcome
- **Standard (`N=45`)**: **`11.1% → 93.3%`** (**`+82.2 pp`**, `5/45 → 42/45`), mean judge score **`4.013 → 8.936 / 10`**.
- **Held-Out Unseen (`N=15`, RO)**: **`40.0% → 93.3%`** (**`+53.3 pp`**, `6/15 → 14/15`), mean judge score **`6.120 → 8.993 / 10`**.
- **Generalization parity**: **`93.3%` familiar == `93.3%` unseen** with **`0` safety violations, `0` privacy hard-fails, and `0` false completion overrides**.
- **Efficiency**: Adaptive L0+L1+L2 routes **`43.9%` local (`$0.00`)**, **`52.3%` fast `gemini-helium`**, and only **`3.9%` slow `gemini-4-neon`** at **`$0.00032` combined agent cost/task**.

---

## 5. Known Limitations & Open Items
- **Remaining 3/45 standard failures (Iter 4)**: `gallery_01_find_album`, `gallery_04_missing_control_scroll`, `messaging_04_wrong_chat_recovery` (terminal `v1` stagnation where L1 clarified instead of completing).
- **Isolated sweep sample size**: `gemini-helium` and `gemini-4-neon` standalone sweeps ran on a representative `N=20` stratified subset (`15` std + `5` HO).
- **Physical-device & Docker smoke tests**: `BLOCKED` (ColorOS USB install prompt timeout on `<device-serial>`; OrbStack daemon stopped).
- **Multi-turn SkyLive voice barge-in**: `gemini-live-1` / `gemini-4-live` `v1beta` handshake verified; full human voice multi-turn barge-in remains for field QA.
