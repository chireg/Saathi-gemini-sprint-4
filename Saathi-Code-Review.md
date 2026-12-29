# Saathi engineering review · Hold public Auto release

[Reviewed revision 22fd0f2](https://github.com/chireg/Saathi-gemini-sprint-4/tree/22fd0f2999f524a934d926d34a7e03d254582093) · 29 December 2026

The most important defect is that an action can lose its connection to the screen that justified it. The server can relabel old requests with a newer screen version. Android sometimes accepts historical bounds even after the target disappears. Keep Auto disabled for public users until the dispatch, intervention and privacy checks pass. Guide Me needs separate testing. This was a read-only review of the downloaded source with local synthetic tests. No deployed service was probed or modified.

## Evidence and limits

- The ZIP's commit comment matches the GitHub commit. Only one commit was visible. Local changes on the developer machine and the last working version were unavailable. The exact regression on the user's phone remains unconfirmed.
- The backend checks below used Python 3.12 with installed dependencies and the actual SessionController. Four runs gave the same six failures and one passing control. These are deliberately selected edge cases, not a general failure rate. Outbound actions went into an in-memory collector. No physical gesture was performed.
- A separate Node check ran the web app's original onmessage and onclose callback bodies with stubbed UI and socket state. It reproduced stale callbacks affecting the current session. This is an isolated test, not a browser or React integration run.
- As a supplementary check, a temporary runner stripped pytest decorators and directly invoked test functions without fixture parameters or pytest dependencies. 90 passed, 26 were omitted and 7 could not run because the Google SDK was absent. This does not equal a successful pytest run. The locked Python environment and web dependencies were unavailable here. No live Gemini evaluation occurred.
- Android findings are static. The Gradle wrapper could not resolve services.gradle.org. The workspace had no Android SDK, adb server or USB bridge to the phone or emulator. No device UI, timing, Play compliance or production configuration was verified. This targeted review does not certify that all security flaws have been found.

## What can explain a previous screen persisting?

Three distinct stages can fail. First, Android may defer reading the new window indefinitely while events continue. Second, Android may observe it but decide the change does not merit a new published revision. Third, the server can discard a newer queued revision in favour of a later-arriving older one. The third case was reproduced in memory. It requires out-of-order screen versions before the worker drains the queue. A single ordered WebSocket does not itself establish that this happens on the phone.

For one failing navigation, collect only session generation, window ID, monotonically increasing event time, scheduled and actual capture time, observed and published revision, deduplication decision, socket generation, send result, queued and processed version, model request ID, and highlight or action acceptance reason. Do not log screen text, user speech, tokens or raw screenshots. Locate the first stage that does not advance from A to B.

## Findings in repair order

### 1 · Critical · Policy errors permit dispatch · reproduced

server/app/session.py 1035–1042 and 1102–1122. Broad exception handlers silently continue after safety checks fail. With a synthetic exception from is_caution_element the controller emitted a tap. This demonstrates dispatch to the client, not a completed tap on a phone. Treat a policy exception as a blocked action, stop the current automation step, emit a typed error with no sensitive payload, and offer manual control. Cover every policy dependency with failure tests.

### 2 · Critical · Text can go to the wrong field · static

SaathiAccessibilityService.kt 778–800, 1082–1093 and 1303–1343. One fallback runs after element_not_found, another after a targeted write fails. Both can reach a helper that picks a focused or first eligible editable node, clicks it, writes text and may issue IME Enter. The action message defaults submit to true in ProtocolModels.kt 909–914. Password checks do not establish the intended recipient or field. Remove the generic write fallback. Require a unique current binding, keep submission separate and default it off. Test a form with two fields, keyboard opening, focus changes and a disappearing field. Neither field should change when the requested target is missing.

### 3 · Critical · The server can refresh an obsolete action without fresh intent · reproduced

server/app/session.py 953–1001 and 1049–1092. A Back request from revision 1 for another app was emitted with revision 7. With no historical source, a reused element ID was accepted on revision 2. With two matching Search controls, the first match won. Android's UniversalScreenExtractor.kt 198 generates traversal-order IDs. Treat these as snapshot-local. Reject stale execution requests, even for Back, scrolling and swipes. Use any semantic match only as a candidate for a new plan. Require unique evidence before a new action.

### 4 · High · Android can execute against cached targets · static

SaathiAccessibilityService.kt 748–777 and AutoActionSafetyGuard.kt 198–254. A missing current target can be looked up in a same-package snapshot up to two revisions old. The guard allows that drift for targeted operations and does not apply the same revision gate to global navigation. A package can hold several unrelated screens. Use current window, task, mode, generation and target identity at final dispatch. Recheck after any delay. History is useful for diagnostics only.

### 5 · High · Older queued observations can replace newer ones · reproduced

server/app/session.py 1920–1937 and 2493–2515. The queue removes pending observations before validating the incoming version against them. With 3 then 2 offered before the worker ran, the final revision was 2. Comparing against the last processed revision is insufficient. Maintain a per-session highest accepted revision. Keep the newest pending observation separately from ordered command messages. Never evict a control message merely because a screen update arrived. Test 3→2, 2→3, duplicate 3, a fresh session starting at 1, and pause/stop amid a burst.

### 6 · High · The action ledger reports progress without evidence · reproduced

server/app/session.py 1223–1251 and 2529–2537. An unrelated app switch marked an unacknowledged tap verified. The counter advances without matching an expected outcome. Distinguish dispatch, device acknowledgement and observed success. Validate a step-specific postcondition and retain unknown when evidence is insufficient. Update the optimistic test in server/tests/test_deployment_hardening.py 96 alongside new negative cases. This defect directly affects reliability metrics. It does not establish that the end user saw a success message.

### 7 · High · Screen publication has competing sources of truth · static

SaathiAccessibilityService.kt 438–449, 523–539, 554–566 and 605–644. Every scheduled inspection cancels the previous one. Frequent content events can postpone observation. The in-flight action gate and null-root branch can also return without capturing a new state. On an unchanged semantic hash, local history is refreshed using candidateRev even though the committed revision has not advanced. UniversalScreenExtractor.kt 318–340 omits activity, window identity and geometry from the hash. ScreenStateRepository.kt 177 defines validateResponse but there are no production callers in the Android source reviewed.

Bound the maximum wait during event bursts, retry transient missing roots with a budget, and keep a pending refresh across action completion. Separate identity changes from geometry-only relayouts. On relayout update bounds under the committed revision. Publish the revision, window, bounds and active target atomically. Check the same record at response acceptance and final dispatch.

### 8 · High · Cancellation can leave the overlay unable to receive touch · static

SaathiAccessibilityService.kt 1410–1419 turns touch pass-through on, waits 60 ms and only then enters try/finally. Cancellation during the wait skips restoration. HighlightOverlayManager.kt 311–332 applies FLAG_NOT_TOUCHABLE. Enclose the wait in the cleanup scope and serialize competing gesture owners. Keep Stop reachable. With a controlled clock, cancel just before, during and after the delay and assert that controls recover.

### 9 · High · Authentication contract needs reconciliation before rollout · static

server/app/config.py 140 requires authentication in production. server/app/main.py 306–327 accepts client-provided identity and scope for token issuance without an identity check visible in that handler. Verify whether an independent trusted gateway provides one. Derive identity and scope from validated server-side claims, restrict token issuance and avoid long-lived URL credentials. No live endpoint was tested.

SaathiMicrophoneService.kt 317 reads EXTRA_AUTH_TOKEN but no Android producer was found. web/src/protocol.ts 678–681 builds a plain /ws URL and App.tsx 612–614 opens it. main.py 385–399 expects authentication when enabled. Test a clean authenticated connection, expiry, refresh and reconnect with production-equivalent settings. Keep authentication enabled. Dockerfile 19–20 local defaults must not become production settings.

### 10 · High · Privacy checks receive a constant secure-window flag · static

SaathiAccessibilityService.kt 366, 566, 1861 and 1941 supply isSecureWindow=false. LocalPrivacyGuard.kt 287–290 cannot identify a protected surface using that input. Other checks exist. No actual disclosure was observed. Screenshot capability is disabled in saathi_accessibility_config.xml, so inspect accessibility text and audio independently. Do not assume the platform always provides a secure-window signal. Treat uncertain sensitive contexts conservatively, suppress transmission and test with synthetic markers at the outbound boundary.

### 11 · High · Obsolete socket callbacks affect the current web session · reproduced in isolation

web/src/App.tsx 606–675. The guard covers only OPEN before an asynchronous microphone check. Two starts can overlap. The stale socket's close handler protects the socket reference but still clears guidance, stops the pipeline and schedules a reconnect. Its message handler also processed obsolete data. Use a generation token before the first await, one pending connection, and an identity check on every callback. Invalidate on Stop. Android's SaathiWsClient.kt 127–167 already uses socket identity checks.

### 12 · Medium · Delivery errors are lost and Clock has two processing paths · static

SaathiWsClient.kt 199–203 returns a Boolean. SaathiMicrophoneService.kt 272 and SaathiSessionState.kt 548–550 discard it. The screen hash is committed before sending. Session readiness forces a new inspection, which mitigates some reconnect failures. Separate observed from accepted-for-send state, request a fresh safe snapshot on failure and never blindly replay side effects.

SaathiAccessibilityService.kt 605–665 emits universal observations and legacy Clock controls. server/app/session.py 2165–2200 can independently clear highlights, advance playback and invoke the legacy adapter. Reproduce with both messages in both orders. Select one guidance owner per negotiated protocol and keep legacy extraction as fallback. Duplicate narration remains a risk, not a reproduced result.

## Release gate

1. Disable Auto on the server and confirm clients show Guide Me. Resolve identity and privacy prerequisites before public testing.
2. Fix policy failure, action targeting, cancellation and screen publication. Run the attached checks until all pass. Confirm no old callback, stale action or unrelated state transition advances the task.
3. Run the repository suites with locked dependencies. On the emulator repeat A→B→C, same-activity changes, keyboard, reconnect, two-field replacement and cancellation at 30 ms. On the phone repeat with the actual OEM keyboard, screen lock, voice interruption and a third-party app. Use synthetic data and never submit a real form or transaction.
4. Confirm that the app follows the current screen without losing the user's goal. Report the first failed transition, device and app versions, and proof of no dispatch after Stop. Re-enable only verified paths.

## Reproduce the isolated checks

From the reviewed repository root with the project's dependencies installed, replace the paths with the saved check files.

    (cd server && uv run python /path/to/saathi_review_checks.py)
    node /path/to/saathi_web_check.cjs

Both intentionally exit nonzero on the reviewed revision. The web check extracts the original callbacks by source boundaries. Convert it to a component-level fake WebSocket test when refactoring.

Android Kotlin paths above are relative to android/app/src/main/java/com/saathi/app. Accessibility classes are under accessibility/, the overlay under overlay/, the session and repository under session/, and the microphone service under audio/.
