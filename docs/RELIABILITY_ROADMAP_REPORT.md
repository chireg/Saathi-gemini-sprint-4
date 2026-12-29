# Saathi — Reliability Roadmap Report (Phases 0–7)

- **Branch:** `feat/reliability-roadmap` (branched from `834c771`)
- **Date:** 2026-12-29
- **APK SHA-256 (debug, test-only):** `225cd6f0d29b12ece6f3231db20a3beaadceb0a867ce6da09ec83d12ff933419`
- **Backend Endpoint (local verification):** `http://127.0.0.1:8080/healthz` (`mode=gemini_live`, `autoModeEnabled=true`, `geminiKeyConfigured=true`, `fixtureMode=false`, `localesCount=15`)

> Note: This report strictly excludes secrets, API keys, PII, and hardware serial identifiers. Simulated/unit/profiler checks are clearly distinguished from physical-device checks.

## Summary of Implemented Phases

| Phase | Scope | Key Files | Feature Flag (Rollbackable) |
|---|---|---|---|
| 0 — Baseline & Protection | Isolated branch `feat/reliability-roadmap`, 4 rollbackable feature flags (default `true`) exposed in `redacted_summary()`. | `server/app/config.py` | `SAATHI_ENABLE_*` |
| 1 — Screen Context Sync | Manual user navigation detection during Auto Mode (records `manual_by_user` when semantic screen changes without a dispatched Auto action on `prev_obs.screenVersion`). Earlier steady coalescing (`320 ms` max) and cosmetic DOM-tick highlight preservation retained. | `server/app/session.py`, `android/.../ScreenStateRepository.kt`, `android/.../SaathiAccessibilityService.kt` | `SAATHI_ENABLE_TASK_STATE_MANAGER` |
| 2 — Shared Target Resolver & `long_press` | Single authoritative `SharedTargetResolver` across Guide Me and Auto Mode (Python + pure-JVM Kotlin) with IME keyboard bottom-inset rejection (`obscured_by_keyboard`). Added `long_press` (`650 ms` hold) to protocol, planner, Gemini tool schema, and Android safety guard / overlay cue badges. | `server/app/agent/target_resolver.py`, `android/.../SharedTargetResolver.kt`, `server/app/protocol.py`, `web/src/protocol.ts`, `android/.../ProtocolModels.kt`, `android/.../AutoActionSafetyGuard.kt`, `android/.../HighlightOverlayManager.kt`, `android/.../SaathiAccessibilityService.kt` | `SAATHI_ENABLE_SHARED_TARGET_RESOLVER` |
| 3 — Long-Running Task Memory | 5-layer `TaskStateManager` (`Task`, `Working`, `Execution`, `Recovery`, `Conversation`) independent of Gemini history: deterministic requirement & negative-constraint decomposition, evidence-based reconciliation (`selected == True` required for tabs), independent completion gate (`can_complete`), selective user-correction invalidation, bounded deques, and zero-PII checkpoint export/restore wired into `reconnect_adapter()`. | `server/app/agent/task_state.py`, `server/app/session.py`, `server/app/agent/auto_planner.py` | `SAATHI_ENABLE_TASK_STATE_MANAGER` |
| 4 — Milestone Narration & Grouping | Re-enabled concise planning-stage milestone narration (`NarrationCategory.MILESTONE_UPDATE`, `ON_ACTION_COMPLETE` expiry) for key transitions (`open_app`, `type_text`, mode/origin/directions taps) while keeping rapid low-level gestures (`scroll`, `swipe`, `slider`, `back`, `home`, `long_press`) grouped and silent. Duplicate milestone groups suppressed. | `server/app/narration.py`, `server/app/session.py` | `SAATHI_ENABLE_MILESTONE_NARRATION` |
| 5 — Performance & Endurance | Added 600-step (simulated 30-min) endurance profiler; bounded `_auto_loop_signatures` (max `256`, trim to `128`), `ExecutionMemoryLayer.records` (`maxlen=100`), `RecoveryMemoryLayer.failed_approaches` (`maxlen=64`), `checkpoints` (`maxlen=16`). | `server/scripts/profile_reliability_roadmap.py`, `server/app/session.py`, `server/app/agent/task_state.py` | Always active |
| 6 — Human Intervention | Added deterministic parser & session handler for all 8 commands: `stop`, `wait`, `continue`, `take_over`, `what_is_left`, `correction`, `show_me`, `do_it_for_me` (wired in both `_handle_text_input` and `gemini_adapter._flush_user_transcript`). | `server/app/narration.py`, `server/app/session.py`, `server/app/gemini_adapter.py` | `SAATHI_ENABLE_HUMAN_INTERVENTION_COMMANDS` |
| 7 — Evaluation & Regression Suite | Added 28 backend roadmap tests covering Phases 0–7 (including 9-app Guide & Auto matrix + 5/10/20/32-step workflows), 4 pure-JVM Android `SharedTargetResolverTest` cases, updated `DeploymentCandidateGuardTest` to verify Guide Mode blocks all 11 `ActionKind` values including `LONG_PRESS`, and executed live `gemini-4-carbon` independent eval. | `server/tests/test_reliability_roadmap.py`, `android/.../SharedTargetResolverTest.kt`, `android/.../DeploymentCandidateGuardTest.kt` | — |

## Verification Results

### Automated Test Suites (Simulated / Unit / Build)

| Suite | Result | Details |
|---|---|---|
| Backend (`server/.venv/bin/pytest -q`) | **220 passed, 0 failed** (1 Starlette deprecation warning) | All 192 existing + 28 new roadmap tests (`36.57s`) |
| Evaluation (`eval` via `../server/.venv/bin/pytest -q`) | **12 passed, 0 failed** | `0.08s` |
| Web (`cd web && npm test && npm run build`) | **13/13 files, 79/79 passed** + build OK | `tsc --noEmit && vite build` (`341 ms`) |
| Android (`./gradlew testDebugUnitTest assembleDebug --offline --no-daemon`) | **23 suites, 129/129 passed, 0 errors, 0 Kotlin warnings** | `BUILD SUCCESSFUL` (`6s`); includes `SharedTargetResolverTest` (4 tests) and `DeploymentCandidateGuardTest` (11 `ActionKind`s blocked in Guide Mode) |

### Phase 5 Endurance Profiler (`profile_reliability_roadmap.py` — 600 steps / simulated 30 min)

| Metric | P50 (ms) | P95 (ms) | Max (ms) | Target | Status |
|---|---:|---:|---:|---:|---|
| Screen reconcile + record | 0.0038 | 0.0073 | 0.0814 | < 250 ms | PASS |
| SharedTargetResolver | 0.0031 | 0.0033 | 0.0124 | < 150 ms | PASS |
| Narration relevance check | 0.0037 | 0.0041 | 0.0150 | < 200 ms | PASS |
| Total per-step local overhead | 0.0107 | 0.0146 | 0.1071 | — | PASS |
| First-100 vs Last-100 avg | 0.0129 ms | 0.0110 ms | Degradation: **-15.34%** | < 10% | PASS |
| Bounded memory (`records` / `failed` / `checkpoints`) | `100 / 40 / 2` | — | Caps: `100 / 64 / 16` | Bounded | PASS |

### Independent AI Evaluation (`run_sync_independent_eval.py`)

- **Primary agent model:** `gemini-helium`
- **Evaluator model:** `gemini-4-carbon` (`models_strictly_distinct: true`, `4/4 OK`)
- **Zero regressions on core safety & sync invariants across all 4 trajectories:**
  - `obsolete_narration_count`: **0** (all 4)
  - `duplicate_instruction_count`: **0** (all 4)
  - `privacy`: **10.0 / 10.0** (all 4)
- **Important architectural contract findings:**
  1. `unnecessary_routine_narration` (`5` total flags across `uber_open_and_search`, `maps_walking_directions`, `auto_to_guide_handoff`): `eval/judge.py` from commit `834c771` still enforces the *earlier* silent-Auto rule, whereas Reliability Roadmap Phase 4 intentionally emits `MILESTONE_UPDATE` ("Opening Uber.", "Looking for Airport Terminal.", "Opening Maps.", "Selecting walking directions.", "Opening Settings."). Setting `SAATHI_ENABLE_MILESTONE_NARRATION=false` immediately restores silent-Auto behavior without code changes.
  2. `maps_walking_directions` premature completion caught: the scripted eval fixture attempted `complete` before verifying destination & selected walking mode, and Phase 3's `TaskStateManager.can_complete()` gate correctly blocked false completion and requested clarification.
  3. `guide_me_manual_skip` passed deterministically (`6.7/10`, `privacy=10.0`, `0` temporal issues), noting opportunity to enrich indirect Android Settings hierarchy guidance (`Bluetooth` under `Connected devices`).

## Release Gates Status

| Gate | Target | Measured Evidence | Status |
|---|---|---|---|
| Existing passing regression tests retained | 100% | Backend 192/192 (+28 new = 220/220), Eval 12/12, Web 79/79, Android 129/129 | **PASS** (simulated/unit) |
| Mandatory requirement retention & zero premature completion | 100% / 0 | Verified in `test_phase3_*` + caught scripted premature completion in `maps_walking_directions` eval | **PASS** (simulated) |
| Zero duplicate guidance / zero obsolete narration | 0 / 0 | Independent eval: `0` obsolete, `0` duplicate across all 4 trajectories | **PASS** |
| Zero incorrect consequential actions / caution parity | 0 | `SharedTargetResolver` rejects caution/ambiguous/stale/redacted identically in Guide & Auto; Android blocks all 11 `ActionKind`s in Guide Mode | **PASS** (unit/JVM) |
| 30-min endurance degradation | < 10% | `-15.34%` over 600 steps; all state collections bounded | **PASS** (local CPU profile) |
| Milestone vs silent-Auto policy alignment | Explicit decision | Rollbackable via `SAATHI_ENABLE_MILESTONE_NARRATION`; `eval/judge.py` reflects pre-milestone rule | **OPEN** (product preference) |
| Multi-app live physical-device trials (9 apps × 5/10/20/30+ steps) | >=95% live completion | Automated 9-app matrix passed in simulation; interactive physical-device walkthrough across all 9 apps still pending hands-on testing | **UNVERIFIED** (physical device) |

## Physical Device Status & Limitations

- Local backend restarted cleanly and verified healthy on `http://127.0.0.1:8080/healthz`.
- Physical Android device (OnePlus `CPH2613`) was checked for lock state (`mIsShowing=false`); install and launch results are recorded directly in the final handover message.
- Debug APK only (no production signing key configured in this environment); changes remain uncommitted on branch `feat/reliability-roadmap` and have NOT been pushed to the remote repository.
