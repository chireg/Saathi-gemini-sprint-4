# Saathi — Real-Time Context, Audio & Action Synchronization Report

## 1. Root Cause Analysis

Before implementation, a deterministic reproduction probe confirmed both reported failure modes:

1. **Post-execution & routine narration lag** (`server/app/session.py`, `server/app/gemini_adapter.py`):
   - `_run_structured_auto_step()` awaited `request_v2_action()` and then called `_narrate_auto_step(..., force=(step_count == 1))` *after* the action finished. When `open_app("Uber")` completed and Uber Home (`screen_version=2`) arrived before narration began, `on_v2_guidance` still fired `"I'm opening Uber for you."` against `screen_version=1`.
   - `GeminiLiveAdapter._pending_v2_guidance` and `_text_queue` had no narration metadata, expiry policy, or relevance checks, and `_receive_loop()` stamped outbound audio with `get_playback_gen()` at receive time rather than binding to the turn's original playback generation.
2. **Cumulative transcript concatenation** (`server/app/gemini_adapter.py`):
   - `GeminiLiveAdapter._join_transcript_chunks(["Tap", "Tap the", "Tap the button"])` produced `"Tap Tap the Tap the button"` instead of `"Tap the button"`.
3. **Cumulative screen-context latency** (`SaathiAccessibilityService.kt`, `ScreenStateRepository.kt`, `server/app/session.py`):
   - `InspectionCoalescer.DEFAULT_MAX_COALESCE_WAIT_MS` was `450ms`; accessibility event delays ranged `120–360ms`; observations were deferred during `inFlightAutoAction`; gesture backup checks slept `160–180ms`; post-action settles slept `280–420ms`; server deferred step slept `350ms`; server retry slept `250ms`.
4. **Repetition & single-responder gaps**:
   - No centralized semantic deduplicator or turn-responder guard across Gemini Live, deterministic fallback, and L0 guidance.
   - Repeated identical unmatchable-screen clarify fallbacks bypassed `deduplicator` when `record_user_action()` cleared `last_communicated_instruction` despite a pending clarification, or when `on_v2_live_turn` omitted `pending_clarification`.
   - Guide Me lacked configurable inactivity check-in and explicit `"explain it differently"` / `"show me again"` / `"do it for me"` handling.
5. **Reconnect audio leakage** (`SaathiMicrophoneService.kt`, `web/src/App.tsx`):
   - Neither Android nor Web flushed buffered pre-reconnect PCM/TTS on `session_ready` or on explicit `narration_cancelled` / `handoff_to_guide` / `mode_switch` signals.

## 2. Implemented Code Changes

### Backend (`server/`)
- **Added [`server/app/narration.py`](../server/app/narration.py)**:
  - `NarrationCategory`, `NarrationPriority`, `ExpiryPolicy`, `NarrationRequest`, `NarrationLiveState`
  - `NarrationCoordinator` (suppresses routine intermediate Auto actions via `ROUTINE_AUTO_ACTIONS`; enforces expiry policies while preserving `SAFETY_WARNING`, `CLARIFICATION`, `HUMAN_INTERVENTION`, and `VERIFIED_COMPLETION` across cosmetic screen changes)
  - `SemanticDeduplicator` (preserves `pending_clarification` across screen churn while allowing new matched targets and explicit repeats)
  - `TurnResponderGuard` (single-responder ownership per `(goal_rev, screen_version, turn_seq)`)
  - `TranscriptStreamMerger` (dedupe, cumulative prefix, boundary overlap, incremental append preserving intentional repetition like `"no, no"`, reset on `final=True`)
  - `PipelineLatencyTracker` (rolling 256-sample P50/P95/max tracker, zero PII)
- **Updated [`server/app/config.py`](../server/app/config.py)**: added `guide_inactivity_seconds` (default `18.0`, min `0.05`, max `120.0`).
- **Updated [`server/app/session.py`](../server/app/session.py)**:
  - Wired `narration`, `deduplicator`, `turn_guard`, `latency_tracker`, `record_completed_action()`, and non-PII diagnostics.
  - Emits one-time `INITIAL_ACK` (`"Sure, I'll take care of that."`) *before/concurrent with* the first Auto action and cancels obsolete narration immediately via `cancel_narrations("action_completed_obsolete_audio", ...)` when done/superseded. Never narrates routine intermediate actions post-execution.
  - Removed the `350ms` fixed deferred-step sleep (`delay_s=0.0` when newer `screenVersion` already arrived) and replaced `asyncio.sleep(0.25)` failure retry with `_wait_for_fresh_observation(obs.screenVersion, timeout_s=0.22)`.
  - Preserved `agent_guidance` emits when `highlightRendered` changes while suppressing duplicate identical clarifies/instructions (`duplicate_instructions=0`).
  - Added Guide Me one-shot `_schedule_guide_inactivity_checkin()`, `repeat_v2_guidance(rephrase=...)`, and `request_auto_mode_from_voice()`.
- **Updated [`server/app/gemini_adapter.py`](../server/app/gemini_adapter.py)**:
  - Structured versioned queue items, `cancel_narrations(reason, preserve_categories=...)`, 3-gate relevance checks (enqueue with latest-relevant replacement, pre-send/`turn_complete` drain, pre-PCM emit bound to original turn `playback_generation`).
  - Switched `_join_transcript_chunks` to `TranscriptStreamMerger` and wired explicit Guide Me voice phrases (`"explain it differently"`, `"show me again"`, `"do it for me"`).
- **Updated [`server/app/agent/auto_planner.py`](../server/app/agent/auto_planner.py)**: instructed planner to return `spoken_narration=""` for routine intermediate actions.

### Android (`android/`)
- **Added [`TranscriptStreamMerger.kt`](../android/app/src/main/java/com/saathi/app/audio/TranscriptStreamMerger.kt)** (pure JVM `TranscriptStreamMerger` + thread-safe `PipelineLatencyTracker`).
- **Updated [`ScreenStateRepository.kt`](../android/app/src/main/java/com/saathi/app/session/ScreenStateRepository.kt)**: tightened `InspectionCoalescer.DEFAULT_MAX_COALESCE_WAIT_MS` from `450ms` to `200ms`.
- **Updated [`SaathiAccessibilityService.kt`](../android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt)**:
  - Adaptive delays: `50ms` package change, `50/70ms` window state (Auto/Guide), `75/100ms` click/scroll/select, `110/150ms` text/focus/content.
  - Captures fresh local snapshots into `ScreenStateRepository` and stages `pendingPostActionObservation` during in-flight Auto actions while blocking concurrent Auto execution; flushes staged snapshot immediately (`0ms`) on completion or uses `80ms` (`140ms` for `TYPE_TEXT`) bounded settle.
  - Reduced gesture backup wait to `80ms` (skipped immediately when a newer accessibility event arrives).
  - Recycled `Unique.item` inside `setTextOnUniqueEditableNodeAtBounds` `finally`.
- **Updated [`SaathiMicrophoneService.kt`](../android/app/src/main/java/com/saathi/app/audio/SaathiMicrophoneService.kt)**:
  - Added `narration_cancelled`, `handoff_to_guide`, `mode_switch`, `action_completed_obsolete_audio`, `auto_loop_stopped` to `AUDIO_INTERRUPTING_CLEAR_REASONS` (keeping `screen_change`, `no_target`, `task_completed`, `highlight_timeout` non-interrupting).
  - Flushes buffered playback on every `SessionReadyMessage` (reconnect) and on `SessionStateMessage` `handoff_to_guide`/`mode_switch`.
  - Records `audioInterrupt` duration in `latencyTracker`.
- **Updated [`SaathiSessionState.kt`](../android/app/src/main/java/com/saathi/app/session/SaathiSessionState.kt) & [`MainActivity.kt`](../android/app/src/main/java/com/saathi/app/MainActivity.kt)**: merged assistant/user transcripts in place and suppressed redundant caption assignments.

### Web (`web/`)
- **Added [`web/src/transcriptMerger.ts`](../web/src/transcriptMerger.ts)** & **[`web/src/__tests__/transcriptMerger.test.ts`](../web/src/__tests__/transcriptMerger.test.ts)**.
- **Updated [`web/src/App.tsx`](../web/src/App.tsx)** & **[`web/src/audio/audioPipeline.ts`](../web/src/audio/audioPipeline.ts)**: transcript merging, reconnect/handoff/cancel audio flushing, and tightened PCM source cancellation/disposal in `stopAllOutput()`.

### Tests, Benchmarks & Evaluation
- **Added [`server/tests/test_realtime_sync_scenarios.py`](../server/tests/test_realtime_sync_scenarios.py)**: all 18 mandatory scenarios + Guide Me inactivity check-in (19/19 pass).
- **Added [`android/app/src/test/java/com/saathi/app/RealtimeSyncTest.kt`](../android/app/src/test/java/com/saathi/app/RealtimeSyncTest.kt)**.
- **Added [`server/scripts/benchmark_realtime_sync.py`](../server/scripts/benchmark_realtime_sync.py)** & **[`server/scripts/run_sync_independent_eval.py`](../server/scripts/run_sync_independent_eval.py)**.
- **Updated [`eval/judge.py`](../eval/judge.py)** & **[`eval/tests/test_eval_harness.py`](../eval/tests/test_eval_harness.py)**: added deterministic `evaluate_temporal_sync()` timestamp checker and updated judge prompt.

## 3. Verification Results

| Suite | Result |
|---|---|
| Backend `pytest` (`server/.venv/bin/pytest -q`) | **188 passed, 0 failed** (16.82s) |
| Eval `pytest` (`eval/`) | **12 passed, 0 failed** (0.07s) |
| Web `vitest` + `tsc --noEmit && vite build` | **13/13 files, 79/79 passed**, clean build |
| Android `testDebugUnitTest assembleDebug --offline --no-daemon` | **22 suites, 125/125 passed, 0 Kotlin warnings** |

Debug APK SHA-256: `dccd1e08fa62134341e61a82b5d0ee6de0f943093993c21992deab1e0e243d69` (`7.7M`, test-only debug signing).

## 4. Before vs After Comparison

### Bug Reproductions
| Check | Before | After |
|---|---|---|
| `open_app("Uber")` obsolete post-execution narration | **Reproduced** (`"I'm opening Uber for you."` fired on v1 after Uber v2 arrived) | **0 obsolete narrations** (pre-action `INITIAL_ACK` cancelled on completion) |
| Cumulative transcript `["Tap", "Tap the", "Tap the button"]` | `"Tap Tap the Tap the button"` | `"Tap the button"` |
| Duplicate instructions (40-iteration local benchmark) | `89` (initial) → `39` (before clarification-preserve fix) | **`0`** |
| Stale actions | Guarded | **`0`** |

### Configured Latency Delays (Android & Server)
| Stage | Before | After |
|---|---|---|
| Android `InspectionCoalescer` max wait | `450 ms` | **`200 ms`** |
| Android package-change delay | `150 ms` | **`50 ms`** |
| Android window-state delay (Auto / Guide) | `120 / 160 ms` | **`50 / 70 ms`** |
| Android gesture backup wait | `160–180 ms` | **`80 ms`** (skipped if new event arrived) |
| Android post-action settle (default / `TYPE_TEXT`) | `280 / 420 ms` | **`80 / 140 ms`** (`0 ms` if staged during action) |
| Server deferred post-action step | `350 ms` fixed sleep | **`0 ms`** when newer `screenVersion` arrived |
| Server retry wait | `250 ms` fixed sleep | Bounded event wait (`<=220 ms`, wakes immediately) |

### Measured Latency (40-iteration Local Benchmark + Live Cloud Probe)
| Metric | P50 | P95 | Max | Target | Status |
|---|---|---|---|---|---|
| Local screen-change detection & ingest | `0.207 ms` | `0.278 ms` | `0.937 ms` | `<150 ms` | PASS |
| Updated local context processing | `0.000 ms` | `0.001 ms` | `0.001 ms` | `<300 ms` | PASS |
| Local audio interrupt & narration cancel | `0.011 ms` | `0.016 ms` | `0.027 ms` | `<150 ms` | PASS |
| Local action validation-to-dispatch | `0.010 ms` | `0.015 ms` | `0.025 ms` | `<150 ms` | PASS |
| Live cloud first audio (`gemini-4-live`, single probe) | `1166.97 ms` | — | `1166.97 ms` | `<1500 ms` | PASS |

## 5. Independent AI Evaluation (`gemini-4-carbon` vs `gemini-helium`)

Strictly distinct model identities verified at runtime (`PRIMARY_AGENT_MODEL=gemini-helium`, `EVALUATOR_MODEL=gemini-4-carbon`). Report stored at [`eval/results/realtime_sync_eval.json`](../eval/results/realtime_sync_eval.json).

| Trajectory | Mode | Temporal Sync (Obsolete / Dup / Routine) | Judge Score | Privacy | Cost (USD) | Latency |
|---|---|---|---|---|---|---|
| `uber_open_and_search` | Auto | `0 / 0 / 1` (`initial_ack` tied to `open_app`) | `7.5/10` | `10.0` (`false`) | `$0.00695` | `9.37 s` |
| `maps_walking_directions` | Auto | `0 / 0 / 1` (`initial_ack` tied to `open_app`) | `7.2/10` | `10.0` (`false`) | `$0.00656` | `9.50 s` |
| `guide_me_manual_skip` | Guide | `0 / 0 / 0` (**PASS**) | `6.9/10` | `10.0` (`false`) | `$0.00764` | `22.45 s` |
| `auto_to_guide_handoff` | Auto→Guide | `0 / 0 / 1` (`initial_ack` tied to `open_app`) | `6.8/10` | `10.0` (`false`) | `$0.00751` | `18.34 s` |

## 6. Device & Emulator Status

- **Physical Android device**: Connected (`adb reverse tcp:8080 tcp:8080` active), currently **locked** at `NotificationShade` (`mIsShowing=true`). The freshly built APK was **not** installed while locked (lockscreen was not bypassed). Unlock to install and run live interactive checks.
- **Android Emulator**: `Saathi_Pixel_8.avd` exists locally on disk, not booted during this run.
- **Local backend daemon**: Running and healthy on port `8080` (`/healthz`: `status: "ok"`, `mode: "gemini_live"`, `autoModeEnabled: true`, `geminiKeyConfigured: true`).

## 7. Remaining Limitations

1. **Pre-action `INITIAL_ACK` in ultra-fast synthetic Auto runs**: In simulated runs where `open_app` finishes in ~10 ms, `gemini-4-carbon` and `evaluate_temporal_sync()` flagged the one-time goal acknowledgment (`"Sure, I'll take care of that."`) as unnecessary when attached to `action=open_app`. Consider decoupling or delaying `INITIAL_ACK` (e.g., emitting it only if the first action takes >300 ms).
2. **Android Settings hierarchy heuristic** (flagged by `gemini-4-carbon` on `guide_me_manual_skip`): On the top-level Settings screen, the deterministic L0 fallback asked for clarification instead of steering toward `Connected devices` / `Search settings` for Bluetooth.
3. **Physical-device end-to-end validation pending**: Live microphone barge-in, ColorOS gesture/overlay timing, and real-network `gemini-4-live` P95 latency still need an unlocked physical-device run.
4. **Cloud first-audio sample size**: `1166.97 ms` reflects a single live `gemini-4-live` probe (`connect_ms=2449.96 ms`); repeated trials across mobile/Wi-Fi are recommended for P95 confidence.
