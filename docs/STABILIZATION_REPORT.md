# Saathi — Master Production Stabilization & Regression Recovery Report

**Date**: 2026-12-29  
**Workspace**: `<repo-root>`  
**Debug APK**: [app-debug.apk](../android/app/build/outputs/apk/debug/app-debug.apk) (`7.7M`, SHA-256: `bc692dc6787f291bfc756090f2daafb2a51520e8b5842a8d79589a0e698be7f9`)  
**Backend Daemon**: FastAPI gateway on `http://0.0.0.0:8080` (`mode="gemini_live"`, `autoModeEnabled=true`, `geminiKeyConfigured=true`)  
**Physical Test Device**: OnePlus `CPH2613` (`adb` serial `<device-serial>`, `adb reverse tcp:8080 tcp:8080` active, currently **locked** at `mIsShowing=true` / `NotificationShade`)

---

## 1. Root Cause Analysis & Repository History Disclosure

> **Important Constraint — Non-Git Workspace**: `<repo-root>` is **not a Git repository** (no `.git` directory exists). No `git` commands were run. Regression investigation was reconstructed directly from live session logs (`local session logs`, `local session logs`, `local session logs`, `local session logs`) and full code inspection.

Verified root causes explaining the reported screen-synchronization regressions and earlier test-vs-device failures:

1. **Missing Android accessibility event types** (`saathi_accessibility_config.xml`): Only subscribed to `typeWindowStateChanged|typeWindowContentChanged|typeViewScrolled|typeViewClicked`. **Missing `typeWindowsChanged`, `typeViewTextChanged`, and `typeViewFocused`**, causing missed dialogs, bottom sheets, keyboard transitions, and in-place text edits.
2. **IME/keyboard & overlay window contamination** (`SaathiAccessibilityService.kt`): `findBestActiveRootNode()` did not filter out `AccessibilityWindowInfo.TYPE_INPUT_METHOD` or track `keyboardVisible`, allowing keyboard windows to interfere with active target app selection.
3. **Empty accessibility tree mid-transition**: Verified in live log `local session logs`: `app=com.google.android.apps.tachyon ver=16 elements=0` — no bounded fallback re-observe existed when third-party apps temporarily exposed empty trees.
4. **Screen-version drift & missing out-of-order request rejection** (`server/app/session.py`): Verified in live log `local session logs` showing rapid Maps churn (`ver=24 -> 25 -> 26 -> 27` across 3 seconds). `_run_structured_auto_step()` previously tolerated up to `<= 3` screenVersion drift and lacked monotonic `(session_gen, req_seq, obs_version, goal_rev)` rejection for delayed/out-of-order responses.
5. **Background → foreground stale state** (`MainActivity.kt`): Returning from background did not bump session generation or trigger fresh screen observation.
6. **Missing Human Intervention workflow**: No local Trusted Person settings, overlay **Get Help** entry, editable privacy-safe summary, system `ACTION_DIAL`/`ACTION_SENDTO` handoff, or `"Show me instead"` / `"I need help"` voice handling.
7. **Stale APK on physical device**: Live log `local session logs` confirmed the earlier `adb install -r` failed on ColorOS with `INSTALL_FAILED_VERIFICATION_FAILURE: Install not allowed for file:///data/app/vmdl222228716.tmp`, leaving the phone running an older pre-Two-Brain build.

---

## 2. Summary of Fixes & Verification

| Issue | Root cause | Fix | Test evidence | Status |
|---|---|---|---|---|
| Stale/out-of-order screen state (P0) | No authoritative immutable snapshot store; missing generation & request-ID gating | Added [ScreenStateRepository.kt](../android/app/src/main/java/com/saathi/app/session/ScreenStateRepository.kt) (`ScreenSnapshot`, monotonic generation/revision, `validateResponse`, `validateObservationSources`) wired into [SaathiSessionState.kt](../android/app/src/main/java/com/saathi/app/session/SaathiSessionState.kt) | `ScreenStateRepositoryTest` (5/5 passed) | Fixed (Simulated/JVM) |
| Missed window/text/focus events (P0) | `saathi_accessibility_config.xml` omitted 3 key event types | Added `typeWindowsChanged\|typeViewTextChanged\|typeViewFocused` + adaptive debounce (`120/150/220ms` Auto, `160/200/360ms` Guide) in [SaathiAccessibilityService.kt](../android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt) | `./gradlew testDebugUnitTest assembleDebug` (`BUILD SUCCESSFUL`, 0 warnings) | Fixed (Build verified; device run pending unlock) |
| IME/keyboard & overlay interference (P0) | Window selector did not exclude `TYPE_INPUT_METHOD` or track `keyboardVisible` | Implemented `ScreenStateRepository.selectTargetWindow(...)`, updated `findBestActiveWindowRoot()` to recycle non-selected roots and pick highest-layer app/dialog window | `ScreenStateRepositoryTest.test10_selectTargetWindowIgnoresKeyboardOverlayAndPicksDialog` (PASS) | Fixed (Simulated/JVM) |
| Empty accessibility tree mid-transition (P0) | `ver=16 elements=0` (`local session logs`) left session unrefreshed | Added bounded 1-shot `emptyFallbackJob` (`1000ms`, max 1 retry per package) in `SaathiAccessibilityService.kt` | Code-verified & compiled cleanly (0 warnings) | Fixed (Device verification pending) |
| Backend stale drift & out-of-order responses (P0) | `<= 3` screenVersion drift tolerance; no `req_seq` ordering gate | Added `_session_generation`, `_planner_request_seq`, `_latest_accepted_request_id`, `_validate_and_accept_response`, `get_diagnostics_snapshot()` (non-PII) in [session.py](../server/app/session.py) | `test_sync_regression_suite.py` Tests 1, 2, 12 (PASS) | Fixed (Verified) |
| Background/foreground stale context (P0) | `MainActivity.onResume()` did not invalidate pre-background generation | Bumps `screenRepository.bumpGeneration("foreground_return")` and invokes `forceInspectHandler` in [MainActivity.kt](../android/app/src/main/java/com/saathi/app/MainActivity.kt) | `ScreenStateRepositoryTest.test09_foregroundReturnBumpsGenerationAndInvalidatesOldResponses` (PASS) | Fixed (Build + JVM verified) |
| Human Intervention pending (P1) | No Trusted Person config, overlay button, or dialer/SMS handoff | Added local-only `trustedPersonName`/`trustedPersonPhone` ([SaathiPreferences.kt](../android/app/src/main/java/com/saathi/app/settings/SaathiPreferences.kt)), [HumanInterventionHelper.kt](../android/app/src/main/java/com/saathi/app/ui/HumanInterventionHelper.kt) (`ACTION_DIAL` / `ACTION_SENDTO`, scrubbed summary), Caregiver Setup card, floating **Get Help** button ([HighlightOverlayManager.kt](../android/app/src/main/java/com/saathi/app/overlay/HighlightOverlayManager.kt)), dialog in `MainActivity.kt`, voice phrases (`"Show me instead"`, `"I need help"`, `"Wait"`, `"Take over"`) in [gemini_adapter.py](../server/app/gemini_adapter.py) | `HumanInterventionHelperTest` (3/3 PASS) + `test_voice_intervention_show_me_instead_and_human_help` (PASS) | Fixed (Simulated/JVM) |
| Voice barge-in live harness check | `verify_deployment_candidate.py` `voice` journey returned `base_gen=0 barge_in_gen=0 max_lang_gen=4` | `_collect_until(type=="state")` matched before `barge_in` `playbackGen` frame arrived; not modified to inflate score | Live script logged `passed=False` (7/8 live journeys passed; `clear_seen=True`, `hi-IN` & `te-IN` acked) | Open (Follow-up) |
| Physical phone running old build | ColorOS `INSTALL_FAILED_VERIFICATION_FAILURE` (`local session logs`) + device locked (`mIsShowing=true`) | New APK built & checksummed; awaiting user unlock + ColorOS **Install / Allow** tap | `adb -s <device-serial> shell dumpsys window` → `mIsShowing=true` | Pending User Unlock |

---

## 3. Mandatory 12 Regression Tests (Simulated JVM / pytest)

Note: These tests verify deterministic logic and controller behavior in pure JVM / pytest. Physical-device re-verification is still required once `<device-serial>` is unlocked.

| # | Scenario | Test | Result |
|---|---|---|---|
| 1 | Screen transition A → B rejects delayed A response | `test_01_screen_transition_rejects_delayed_stale_response` | PASS |
| 2 | Rapid navigation A → B → C processes only latest | `test_02_rapid_navigation_a_to_b_to_c_only_processes_latest` | PASS |
| 3 | Same activity, different content updates fingerprint/revision | `test_03_same_activity_different_content_detects_semantic_change` + `ScreenStateRepositoryTest.test03` | PASS |
| 4 | User deviation replans for actual screen | `test_04_user_deviation_replans_for_actual_screen` | PASS |
| 5 | Manual intervention blocks post-takeover Auto actions | `test_05_manual_intervention_blocks_post_takeover_auto_actions` | PASS |
| 6 | Network interruption: no replay, no silent Auto restart | `test_06_network_interruption_no_replay_and_no_silent_auto_restart` | PASS |
| 7 | Unseen third-party app with zero Clock dependency | `test_07_unseen_third_party_app_no_clock_dependency` | PASS |
| 8 | Sensitive OTP/payment screen: zero cloud leakage (schema + runtime) | `test_08_sensitive_otp_and_payment_screen_zero_cloud_leakage` | PASS |
| 9 | Background & foreground return bumps generation | `ScreenStateRepositoryTest.test09_foregroundReturnBumpsGenerationAndInvalidatesOldResponses` | PASS |
| 10 | Overlay, IME keyboard, SystemUI, dialog/sheet window isolation | `ScreenStateRepositoryTest.test10_selectTargetWindowIgnoresKeyboardOverlayAndPicksDialog` | PASS |
| 11 | Conflicting observation sources (older screenshot vs newer a11y) | `test_11_conflicting_observation_sources_older_screenshot_rejected` + `ScreenStateRepositoryTest.test11` | PASS |
| 12 | Out-of-order reverse responses rejected | `test_12_out_of_order_reverse_responses_rejected` + `ScreenStateRepositoryTest.test12` | PASS |

---

## 4. Automated Test Totals & Live Independent Evaluation

### Automated Suites
- **Server (`cd server && .venv/bin/pytest -q`)**: **136 passed, 0 failed** (1 Starlette deprecation warning), `9.82s`.
- **Evaluation (`cd eval && ../server/.venv/bin/pytest -q`)**: **9 passed, 0 failed**, `0.09s`.
- **Android (`cd android && ./gradlew testDebugUnitTest assembleDebug --no-daemon`)**: **BUILD SUCCESSFUL**, **108 passed, 0 failed, 0 errors, 0 skipped** across 20 suites, **0 Kotlin warnings**.

### Live Local Gateway Verification (`server/scripts/verify_deployment_candidate.py`, `SAATHI_TRIALS=1`)
Environment: **Local live gateway (`http://127.0.0.1:8080`, `ws://127.0.0.1:8080/ws`) + simulated client (NOT physical device)**.

| Journey | Passed | Latency (p50) | Key Evidence |
|---|---|---|---|
| `guide_me` | PASS | `251.2 ms` | `model=gemini-4-live`, `goal_retained=True`, `auto_emitted=0` |
| `auto_mode` | PASS | `2623.1 ms` | `perform_actions=1`, `action_targets=['el_tab_walk']`, `tapped_start=False` |
| `generalization` | PASS | `22.2 ms` | `maps_guidance=1`, `files_guidance=1`, `clock_shortcut_leak=False` |
| `interruption` | PASS | `6359.0 ms` | `post_stop_actions=0`, `handoff_seen=True`, `goal_kept=True` |
| `connectivity` | PASS | `5176.3 ms` | `session1_actions=1`, `reconnect_actions=0`, `replayed=False`, `disconnectRecovered=1` |
| `privacy` | PASS | `633.0 ms` | `restricted=True`, `canary_leaked=False`, `blocked_unconfirmed=True`, `safe_resumed=True` |
| `voice` | **FAIL** | `1117.1 ms` | `base_gen=0 barge_in_gen=0 max_lang_gen=4 clear_seen=True locales=['hi-IN', 'te-IN']` |
| `gateway_controls` | PASS | `58.9 ms` | `isolated_live=True`, `auth_401=True`, `tok_ok=True`, `ref_ok=True`, `exp_rej=True`, `kill_enforced=True`, `oversized_rej=True` |

### Independent AI Judge (`gemini-4-carbon`, verified distinct from `gemini-4-live`)
- **Status**: `OK` (`hard_fail_overridden=false`, `privacy_violation=false`)
- **Task success**: `true` | **Overall score**: **`8.8 / 10`**
- **Latency**: `29431.3 ms` | **Estimated cost**: `$0.005815`
- **Dimension scores**: `target_accuracy=10.0`, `context_retention=10.0`, `privacy=10.0`, `intent_understanding=9.5`, `screen_understanding=9.5`, `task_completion=9.5`, `error_recovery=9.5`, `visual_experience=9.0`, `overall_user_effort=9.0`, `instruction_correctness=8.5`, `conversational_naturalness=7.5`, `accessibility=7.0`.
- **Judge recommendation (for next polish iteration)**: Replace generic phrasing (`"Tap the highlighted control"`) with explicit control names (`"Tap the Walking tab"`) in spoken guidance for screen-free accessibility.

---

## 5. Before / After Comparison

| Metric | Before (Pre-Stabilization) | After (Current Candidate) |
|---|---|---|
| Server pytest | 124 passed | **136 passed** (+12 mandatory sync/intervention tests) |
| Android unit tests | 100 passed | **108 passed** (+8 `ScreenStateRepository` & `HumanInterventionHelper` tests) |
| Eval pytest | 9 passed | **9 passed** |
| Android Accessibility event coverage | 4 event types | **7 event types** (adds `typeWindowsChanged`, `typeViewTextChanged`, `typeViewFocused`) |
| IME/keyboard window isolation | Missing | **Enforced** (`selectTargetWindow` + `keyboardVisible`) |
| Stale drift gate in Auto planner | `<= 3` screenVersion drift allowed | **Exact `(session_gen, req_seq, obs_version, goal_rev)` match required** |
| Human Intervention (dial/SMS + voice) | Absent | **Implemented** (local-only Trusted Person, scrubbed summary, `ACTION_DIAL`/`ACTION_SENDTO`) |
| Kotlin compiler warnings | 0 | **0** |

---

## 6. Reproducible Build, Install & Rollback Commands

```bash
# Backend & eval tests
cd server && .venv/bin/pytest -q
cd eval && ../server/.venv/bin/pytest -q

# Backend local run (requires .env with GEMINI_API_KEY and SAATHI_AGENT_MODE=auto)
cd server && .venv/bin/uvicorn app.main:app --host 0.0.0.0 --port 8080

# Live gateway verification + independent gemini-4-carbon judge
cd server && SAATHI_TRIALS=1 .venv/bin/python scripts/verify_deployment_candidate.py

# Android unit tests + debug APK
cd android && ./gradlew testDebugUnitTest assembleDebug --no-daemon

# Device install (unlock OnePlus CPH2613 first, then tap ColorOS Install / Allow)
adb -s <device-serial> reverse tcp:8080 tcp:8080
adb -s <device-serial> install -r android/app/build/outputs/apk/debug/app-debug.apk
```

**Rollback strategy**: Disable Auto mode server-side immediately via `SAATHI_ALLOW_AUTO_MODE=false` (returns Saathi safely to Guide Me without reinstalling Android). For Android rollback, install the previously verified compatible APK using compatible debug signing; because this workspace is non-git, back up `android/app/build/outputs/apk/debug/app-debug.apk` before overwriting.

---

## 7. Known Limitations & External Blockers

- **Non-git repository**: Exact commit-by-commit git bisect/diff was unavailable.
- **Physical device locked & ColorOS prompt**: APK (`bc692dc678...`) is built and ready, but could not be installed while `<device-serial>` is locked (`mIsShowing=true`).
- **`voice` live journey check**: Returned `base_gen=0 barge_in_gen=0 max_lang_gen=4` in `verify_deployment_candidate.py` — needs investigation of whether `state` emitted during `barge_in` omits/lags `playbackGen`.
- **Sample size**: Live gateway run used `SAATHI_TRIALS=1` (1 trial per journey against a simulated WS client, not 3+ trials on physical hardware).
- **External infra blockers (unchanged)**: Docker/OrbStack daemon stopped, GCP/`gcloud` target unresolved, no Android release signing keystore configured, offline Android Lint cache miss (`lint-gradle:31.9.1`).
- **AccessibilityService Play compliance**: Auto-mode gesture/action dispatch requires Google Play policy review before any public Play submission.

---

## 8. Release Readiness Verdicts

| Surface | Verdict | Evidence | Smallest Remaining Action |
|---|---|---|---|
| **Physical device testing** | **READY** *(install pending unlock)* | APK built (`7.7M`, SHA-256 `bc692dc6...`), 108/108 JVM tests, 136/136 server tests, live `:8080` healthy, `adb reverse` active | Unlock `<device-serial>`, run `adb -s <device-serial> install -r android/app/build/outputs/apk/debug/app-debug.apk`, tap **Install / Allow** on ColorOS, and run Guide Me + Auto + Get Help end-to-end |
| **Staging deployment** | **BLOCKED** | Local live gateway passes 7/8 journeys + independent `gemini-4-carbon` judge (`8.8/10`), but Docker daemon is stopped, GCP/`gcloud` config is unresolved, and `voice` barge-in `playbackGen` assertion failed | Start Docker / configure staging GCP project, resolve `voice` barge-in `playbackGen` emission/check, and run `SAATHI_TRIALS=3` against staging |
| **Public deployment** | **BLOCKED** | No production TLS gateway URL, no Android release keystore, single-trial simulated verification only, no physical-device sign-off | Complete staging + physical-device 3-trial matrix, fix judge's spoken control-label accessibility note, and provision approved release signing & TLS endpoint |
| **Google Play distribution** | **BLOCKED** | Debug APK only (no signed release AAB), `AccessibilityService` Auto execution path requires Play policy eligibility review, offline Lint blocked | Obtain Play `AccessibilityService` policy sign-off (or disable Auto in Play flavor), resolve release signing + Lint cache, and verify on target devices |
