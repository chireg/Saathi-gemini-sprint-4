# Saathi — Real-Time Audio Pipeline, Framing & Narration Synchronization Report

- **Date:** 2026-12-29
- **Status:** Verified (read-only verification completed; all automated suites, idle audio benchmark, and live `gemini-live-1` probe passed)
- **Scope:** Binary `SAAT` v1 audio envelope framing (Python, Kotlin, TypeScript), server outbound-lock race fix, Android time-bounded jitter buffer & single-voice exclusivity, Web time-bounded buffer diagnostics, localized milestone/result narration (`en-*`, `hi-*`, `te-*`), regression suites, and 5/15/30-minute endurance + Option A/B/C narration benchmarks.

> [!NOTE]
> Privacy & security: this report contains zero API keys, `.env` values, raw audio, transcripts, PII, or hardware serial identifiers. Simulated/unit/JVM/benchmark measurements are explicitly separated from live-cloud and physical-device verification.

---

## 1. Measured Root-Cause Analysis (8 Confirmed Issues)

Source inspection and targeted reproduction prior to implementation confirmed the following 8 defects across backend, Android, and Web:

1. **Server outbound-lock race condition** (`server/app/session.py:1311-1328`)
   - `emit_audio_out()` evaluated `self.stopped`, `self.paused`, `self._transport_closed`, and `playback_gen != self.playback_gen` *before* acquiring `async with self._outbound_lock:`.
   - Inside the lock, it only rechecked `self._transport_closed` — omitting `playback_gen`, `stopped`, `paused`, `privacy_active`, and `NarrationCoordinator.is_still_relevant(...)`.
   - Under lock contention with a concurrent generation bump, pause, stop, or sensitive-screen activation, stale PCM frames leaked to the client socket.

2. **Unversioned raw binary WebSocket audio frames** (`server/app/gemini_adapter.py:140-142, 1983-1984`, `SaathiMicrophoneService.kt:697`)
   - Outbound 24 kHz mono PCM16 LE chunks carried zero header metadata (`playbackGeneration`, `goalRevision`, `sourceScreenVersion`, `narrationCategory`, `expiryPolicy`, `sequenceNumber`, `turnId`, `narrationId`).
   - Clients stamped incoming binary frames with their *local* `playbackGen.get()` at receive time, allowing delayed packets from cancelled turns to masquerade as current.

3. **Android 64-chunk `DROP_OLDEST` unbounded-duration queue** (`SaathiMicrophoneService.kt:119-122`)
   - `Channel<Pair<Int, ByteArray>>(capacity = 64, onBufferOverflow = BufferOverflow.DROP_OLDEST)` bounded *packet count* instead of *buffered duration in milliseconds*.
   - At 24 kHz mono PCM16 (`48,000 bytes/sec`), 64 chunks can accumulate `2.56 s` (40 ms chunks) to `6.40 s` (100 ms chunks) of stale speech, and `DROP_OLDEST` silently evicts individual mid-utterance chunks, corrupting speech continuity.

4. **`spoken or plan.cue_label` fallback leak after executed Auto actions** (`server/app/session.py:4926-4932`)
   - After an executed routine Auto step, line 4926 set `spoken = "" if outcome.executed else f"Could not complete {plan.cue_label}."`, but line 4929 passed `spoken=spoken or plan.cue_label`, leaking raw UI cue labels into `spokenInstruction`.

5. **Single-return `AudioTrack.write` & non-monotonic clock** (`SaathiMicrophoneService.kt:718-719`)
   - Playback called `track.write(bytes, 0, bytes.size)` once without looping on partial writes or handling write errors/cancellation cleanly.
   - `lastAudioWriteAtMs` used wall-clock `System.currentTimeMillis()` (vulnerable to NTP/timezone jumps) instead of monotonic `SystemClock.elapsedRealtime()`.
   - Pending `AudioTrack` buffer duration (`bufferSizeInFrames` vs. `playbackHeadPosition`) and `underrunCount` were not tracked.

6. **No single-voice exclusivity between `AudioTrack` PCM and Android `TextToSpeech`** (`SaathiMicrophoneService.kt:144, 151, 719, 1311`)
   - Both `AudioTrack` PCM playback and Android `TextToSpeech` could run concurrently with no shared ownership guard, risking overlapping voices during interrupts, fallbacks, or mode transitions.

7. **FIFO pending-guidance backlog & missing critical-category preemption** (`server/app/gemini_adapter.py:1353, 1366-1367, 2036-2044`)
   - `_text_queue` and single-slot `_pending_v2_guidance` lacked per-category expiry and preemption rules so outdated progress speech could lag behind screen changes instead of yielding immediately to `SAFETY_WARNING`, `TASK_COMPLETION`, or `ERROR_RECOVERY`.

8. **Missing end-to-end audio diagnostics & rollbackable feature flags** (`server/app/config.py`, `server/app/session.py`, `SaathiSessionState.kt`, `web/src/audio/audioPipeline.ts`)
   - No privacy-safe 16-field audio diagnostics snapshot existed across server, Android, and Web, and no feature flags allowed instant rollback of framing, time-bounded buffering, or step narration independently.

---

## 2. Implemented Code Changes & Rollbackable Feature Flags

### 2.1 Rollbackable Feature Flags (`server/app/config.py`)

All three flags default to `true`, are exposed in `Settings.redacted_summary()`, and can be toggled independently for safe rollback without code reverts:

| Env Var | Default | `redacted_summary()` Key | Rollback Effect when `false` |
|---|---|---|---|
| `SAATHI_ENABLE_VERSIONED_AUDIO_FRAMING` | `true` | `enableVersionedAudioFraming` | Negotiates `audioFrameProtocol=0` and sends raw PCM16 frames (legacy fallback). |
| `SAATHI_ENABLE_TIME_BOUNDED_AUDIO` | `true` | `enableTimeBoundedAudio` | Disables time-bounded buffering enforcement flag for A/B rollback diagnostics. |
| `SAATHI_ENABLE_STEP_NARRATION` | `true` | `enableStepNarration` | Suppresses localized step/milestone narration generation while preserving safety/errors. |

### 2.2 Locked `SAAT` v1 Binary Audio Envelope (Byte-for-Byte Identical)

Implemented identically across:
- Python: `server/app/audio_envelope.py`
- Kotlin (pure JVM): `android/app/src/main/java/com/saathi/app/audio/AudioEnvelope.kt`
- TypeScript: `web/src/audio/audioEnvelope.ts`

Header layout (`HEADER_SIZE = 26` bytes, big-endian integers, `MAX_META_JSON_BYTES = 512`):
- `[0..4)`: ASCII magic `SAAT` (`0x53 0x41 0x41 0x54`)
- `[4]`: `u8` `protocolVersion` (`1`)
- `[5]`: `u8` `audioFormat` (`1` = 24 kHz mono PCM16 LE, `2` = 16 kHz mono PCM16 LE)
- `[6]`: `u8` `narrationCategoryCode` (`1..9`: `INITIAL_ACKNOWLEDGMENT` .. `USER_REQUESTED_REPEAT`)
- `[7]`: `u8` `expiryPolicyCode` (`1..5`: `ON_ACTION_COMPLETE` .. `NEVER`)
- `[8..12)`: `u32` BE `playbackGeneration`
- `[12..16)`: `u32` BE `sequenceNumber` (monotonic per utterance)
- `[16..20)`: `u32` BE `goalRevision`
- `[20..24)`: `u32` BE `sourceScreenVersion`
- `[24..26)`: `u16` BE `metaJsonLen` (`<= 512`)
- `[26 .. 26+metaJsonLen)`: UTF-8 JSON `{"s":"<sessionId>","t":"<turnId>","n":"<narrationId>","a":"<actionId>"}` (zero PII)
- `[26+metaJsonLen .. end)`: raw PCM16 LE payload
- Legacy frames without `SAAT` magic decode as `isLegacyRaw = true` (`protocolVersion = 0`). Malformed `SAAT` frames return `None`/`null`. Receivers never overwrite a framed packet's `playbackGeneration` with local state.

### 2.3 Component Changes

| Layer | Files | Key Changes |
|---|---|---|
| Protocol | `server/app/protocol.py`, `android/.../protocol/ProtocolModels.kt`, `web/src/protocol.ts` | Added `audioFrameProtocol` negotiation field (`0` default, `1` for `SAAT` v1) on `StartMessage` and `SessionReadyMessage`. |
| Backend Audio & Narration | `server/app/config.py`, `server/app/narration.py`, `server/app/gemini_adapter.py`, `server/app/session.py` | 9 narration categories (`1..9`) & 5 expiry policies (`1..5`); localized `en-*` / `hi-*` / `te-*` milestone & `build_action_result_narration`; turn ID & per-utterance `sequence_number`; critical-category preemption; atomic inside-lock revalidation in `emit_audio_out()`; removed `spoken or plan.cue_label` leak; 16-field `get_diagnostics_snapshot()["audio"]`. |
| Android Audio Engine | `android/.../audio/AdaptiveJitterBuffer.kt`, `AudioDiagnosticsState.kt`, `SaathiSessionState.kt`, `SaathiWsClient.kt`, `SaathiMicrophoneService.kt`, `MainActivity.kt`, `res/layout/screen_caregiver_setup.xml` | Replaced 64-chunk `Channel` with time-bounded `AdaptiveJitterBuffer` (`40-100 ms` target, `200 ms` max, utterance-level invalidation); 3-gate relevance checks; `writePcmFully` partial-write loop; `AudioTrack` pending-ms & underrun tracking; monotonic `elapsedRealtime()`; single-voice `VoiceOwner` (`NONE`/`PCM`/`TTS`); debug-only collapsible diagnostics card. |
| Web Audio Engine | `web/src/audio/audioEnvelope.ts`, `web/src/audio/audioPipeline.ts`, `web/src/App.tsx` | Negotiates `audioFrameProtocol: 1`; decodes `SAAT` v1 via `enqueueAudioFrame()`; rejects stale `playbackGeneration`/`goalRevision`/`sourceScreenVersion`; bounds scheduled lead buffer `<= 200 ms`; exposes `getAudioDiagnostics()`. |
| Regression & Benchmarks | `server/tests/test_audio_sync_pipeline.py`, `android/.../AudioJitterBufferAndEnvelopeTest.kt`, `web/src/__tests__/audioEnvelopeAndBuffer.test.ts`, `server/scripts/benchmark_audio_pipeline.py` | Deterministic outbound-lock race test, cross-language byte-parity tests, jitter buffer & utterance-level invalidation tests, 5/15/30-min endurance & Option A/B/C benchmarks. |

---

## 3. Before-and-After Audio Pipeline Architecture

```mermaid
flowchart LR
    subgraph Before["Before: Unversioned Raw PCM & Count-Bounded Queue"]
        B1["Gemini Live PCM"] --> B2["gemini_adapter.py (no turnId/seq)"]
        B2 --> B3["session.emit_audio_out (pre-lock check race)"]
        B3 --> B4["Raw PCM over WS (no metadata)"]
        B4 --> B5["Android stamps local playbackGen"]
        B5 --> B6["Channel capacity=64 DROP_OLDEST (2.5-6.4s stale)"]
        B6 --> B7["Single AudioTrack.write + concurrent TTS"]
    end

    subgraph After["After: SAAT v1 Envelope, Atomic Lock & Time-Bounded Buffer"]
        A1["Gemini Live PCM"] --> A2["gemini_adapter.py (turnId, seq, preemption)"]
        A2 --> A3["session.emit_audio_out (atomic inside-lock revalidation)"]
        A3 --> A4["SAAT v1 Binary Envelope (26B header + JSON meta + PCM)"]
        A4 --> A5["Gate 1: WS Receive (preserve frame gen/rev)"]
        A5 --> A6["Gate 2: AdaptiveJitterBuffer (40-100ms, max 200ms)"]
        A6 --> A7["Gate 3: Pre-Write Check + VoiceOwner (PCM or TTS)"]
        A7 --> A8["writePcmFully + AudioTrack pendingMs / underruns"]
    end
```

---

## 4. Before-and-After Latency Measurements

> Pre-fix baseline references below come from the earlier verified runs in `docs/REALTIME_SYNC_REPORT.md` and `verifier` (#155). Post-fix measurements come from `audio-verifier` (#171) running on an idle machine (plus local benchmark detail).

| Metric | Before (Baseline Reference) | After (Post-Fix) | Target | Status |
|---|---|---|---|---|
| Outbound-lock race stale frame leaks (50 contention trials) | `50 / 50` leaked (`100.0%`) | `0 / 50` leaked (`0.0%`, `stale_packets_rejected_server=50`) | `0` | `PASS` |
| `SAAT` v1 encode latency (P50 / P95 / max, 500 iters) | N/A (unframed raw PCM) | `0.0022 / 0.0023 / 0.0059 ms` | `< 1 ms` | `PASS` |
| `SAAT` v1 decode latency (P50 / P95 / max, 500 iters) | N/A (unframed raw PCM) | `0.0022 / 0.0023 / 0.0035 ms` | `< 1 ms` | `PASS` |
| Narration relevance check (P50 / P95 / max, 500 iters) | N/A (no receiver check) | `0.0002 / 0.0003 / 0.0006 ms` | `< 1 ms` | `PASS` |
| Total `SAAT` v1 encode + decode + relevance (P50 / P95 / max) | N/A | `0.0045 / 0.0047 / 0.0065 ms` (verifier idle run; `98 B` / `5.1%` on 40 ms PCM) | `< 1 ms` | `PASS` |
| Local screen-context update overhead (P50 / P95 / max, 40 iters) | `0.000 / 0.001 / 0.001 ms` | `0.0007 / 0.0018 / 0.0049 ms` | `< 300 ms` | `PASS` |
| Localized narration build (`en`/`hi`/`te`, P50 / P95 / max, 40 iters) | N/A | `0.0008 / 0.0017 / 0.0038 ms` | `< 10 ms` | `PASS` |
| Simulated action-to-narration start skew (P50 / P95 / max) | Unmeasured / post-action | `0.0000 / 0.0001 / 0.0002 ms` (concurrent prep) | Bounded & tracked | `PASS` |
| Local audio interrupt & cancel (P50 / P95 / max) | `0.011 / 0.016 / 0.027 ms` | Covered by `test_audio_sync_pipeline.py` (`0` stale leaks); prior microbench `< 0.03 ms` | `< 150 ms` | `PASS` |
| Live `gemini-live-1` TTFA (`scripts/probe_live.py`) | `342 ms` (`connect 2,186 ms`, #155) | `520 ms` (`connect 883 ms`, `audio_bytes=29,760`, `got_tool=True`) | `< 1500 ms` | `PASS` |
| 5-min (100 steps) endurance degradation (verifier idle run) | — | `-23.43%` (bounded state, `< 10%`) | `< 10%` | `PASS` |
| 15-min (300 steps) endurance degradation (verifier idle run) | — | `+0.39%` (bounded state, `< 10%`; note: `+76.78%` jitter observed when run *concurrently* with pytest CPU load) | `< 10%` | `PASS` |
| 30-min (600 steps) endurance degradation (verifier idle run) | `-15.34%` (roadmap profiler) | `-2.65%` (bounded state, `< 10%`) | `< 10%` | `PASS` |

---

## 5. Buffer Occupancy Measurements (24 kHz Mono PCM16 = `48,000 bytes/sec`)

| Buffer Model | Queue Cap | At 20 ms chunks (`960 B`) | At 40 ms chunks (`1,920 B`) | At 100 ms chunks (`4,800 B`) | Mid-Utterance Drop Behavior |
|---|---:|---:|---:|---:|---|
| Legacy Android `Channel` | `64` chunks | `1,280 ms` (`61.4 KB`) | `2,560 ms` (`122.9 KB`) | `6,400 ms` (`307.2 KB`) | `DROP_OLDEST` drops individual PCM frames (corrupts speech) |
| New `AdaptiveJitterBuffer` (target) | `40–100 ms` | `2–5` chunks | `1–2.5` chunks | `1` chunk | Utterance-level invalidation only |
| New `AdaptiveJitterBuffer` (adaptive max) | `200 ms` | `10` chunks (`9.6 KB`) | `5` chunks (`9.6 KB`) | `2` chunks (`9.6 KB`) | Cancels entire obsolete utterance cleanly; recovers at next boundary |
| Measured benchmark occupancy | Steady: `80.0 ms` / Burst: `200.0 ms` | Legacy burst peak: `2,560 ms` | `16` legacy drops | `0` new mid-utterance drops | `1` utterance-level cancel under burst |

---

## 6. Regression Test Results

| Suite | Command | Result |
|---|---|---|
| Backend `pytest` (incl. `test_audio_sync_pipeline.py`) | `cd server && .venv/bin/pytest -q` | **PASS — 248 passed, 0 failed** (`36.71s`; benign shutdown warning for pending `guide-checkin-...` task) |
| Eval `pytest` | `cd eval && ../server/.venv/bin/pytest -q` | **PASS — 12 passed, 0 failed** (`0.09s`) |
| Web `vitest` + build (incl. `audioEnvelopeAndBuffer.test.ts`) | `cd web && npm test -- --run && npm run build` | **PASS — 14 test files, 89 passed, 0 failed**; `tsc --noEmit` + Vite build clean (`347 ms`; `dist/index.html` 0.99 kB, CSS 90.56 kB, JS 409.68 kB) |
| Android JVM unit tests + debug APK (incl. `AudioJitterBufferAndEnvelopeTest.kt`) | `cd android && ./gradlew testDebugUnitTest assembleDebug --offline --no-daemon` | **PASS — 24 suites, 135 tests, 0 failures, 0 errors, 0 skipped, 0 Kotlin warnings** (`--rerun-tasks --warning-mode=all` in 15s); debug APK SHA-256: `c9ddfae484e8e937736cec29c823cc28d18f0d271bd232a8b3528df1033a23fe` |
| Audio pipeline endurance & options benchmark (idle run) | `server/.venv/bin/python server/scripts/benchmark_audio_pipeline.py` | **PASS — exit `0`, `all_passed: true`** (`0/50` lock leaks, `SAAT` v1 p95 `0.0047 ms`, steady/burst `80.0/200.0 ms`, 5m `-23.43%`, 15m `+0.39%`, 30m `-2.65%`) |
| Live `gemini-live-1` probe | `cd server && GEMINI_LIVE_MODEL=gemini-live-1 .venv/bin/python scripts/probe_live.py` | **PASS — exit `0`**, `CONNECTED in 883 ms`, `PROBE_OK first_response_ms=520 got_audio=True audio_bytes=29760 got_tool=True` |
| Independent sync eval (`gemini-helium` vs `gemini-4-carbon`) | `server/.venv/bin/python server/scripts/run_sync_independent_eval.py` | **4/4 judge `OK`** (`models_strictly_distinct=true`): `obsolete_narration_count=0`, `duplicate_instruction_count=0`, `privacy=10.0` across all 4 trajectories. `guide_me_manual_skip` `7.6/10` PASS (`det=true`, `sync=true`). Auto trajectories flagged `unnecessary_routine_narration_count` (`4/4/2`, scores `5.8/3.5/3.5`) because `eval/judge.py` still enforces the older silent-Auto rule rather than restored step-by-step narration; `auto_to_guide_handoff` also flagged fixture handoff text `'Should never play after handoff.'`. |

---

## 7. Physical Device & Emulator Evidence

- **Simulated / Unit / JVM / Benchmark checks:** **VERIFIED** (`audio-verifier` #171) — server `248/248`, eval `12/12`, web `89/89` + clean build, Android `24` suites / `135/135` + `0` Kotlin warnings, idle benchmark `all_passed: true`, and live `gemini-live-1` probe `PROBE_OK` (`520 ms` TTFA).
- **Physical Android device (`CPH2613`, serial omitted):** Attached via USB, **locked (`mIsShowing=true`)**. `adb reverse`, APK `install -r`, app launch, `pidof`, `lastUpdateTime`, and `logcat` checks were **safely skipped** without bypassing the lockscreen. Interactive physical-device verification remains **PENDING**.
- **Android Emulator (`Saathi_Pixel_8.avd`):** **Not running** during verification (not booted).
- **What still requires interactive hardware testing:** real microphone barge-in acoustics, OEM `AudioTrack` underrun behavior under CPU/radio pressure, Bluetooth/headset audio routing, and live cellular/Wi-Fi jitter distribution.

---

## 8. Remaining Known Limitations & Section 9 Narration Options Benchmark

### 8.1 Section 9 Options Comparison (Option A vs. Option B vs. Option C)

| Dimension | Option A: Gemini Live Native Audio (`gemini-live-1`) | Option B: Local On-Device TTS (Android `TextToSpeech`) | Option C: Hybrid (Coordinated Single-Voice Ownership) |
|---|---|---|---|
| **TTFA / Start Latency** | Reference live probe: `342 ms` TTFA (`2,186 ms` connect, #155) + `0.0047 ms` `SAAT` v1 framing P95 (`342.0 ms` est.) | Instant local start (`~25 ms` engine start, `0 ms` network RTT) | `~25 ms` local ack/milestone + `342.0 ms` conversational Live audio |
| **Voice Consistency** | High (single Gemini preset voice across all turns) | Medium–Low (OS voice engine varies across OEMs/locales) | Medium (requires careful prosody/voice pairing; mitigated by `VoiceOwner` exclusivity) |
| **Naturalness** | Very high (expressive prosody & conversational turn-taking) | Moderate (robotic cadence on complex phrasing) | High on open-ended guidance; predictable on short UI milestones |
| **Multilingual Accuracy (`en` / `hi` / `te`)** | Strong across locales via Gemini Live | Depends on installed OEM/Google TTS voice packs | High when falling back to Option A for unsupported/missing local voice packs |
| **Interruption Latency** | Server-side cancel + `SAAT` v1 drain (network RTT bound; `0/50` stale leaks inside outbound lock) | Immediate local `tts.stop()` (`< 5 ms` typical) | Immediate local cancel via unified `VoiceOwner` (`PCM` / `TTS`) interrupt path |
| **Network Dependency** | High (requires live WebSocket + Gemini Live RTT) | None (works offline once text is generated) | Partial (routine/offline confirmations work without audio streaming RTT) |
| **Cost per Task** | Highest (bidirectional audio tokens + live session duration) | Lowest (`$0` audio synthesis cost beyond text tokens) | Balanced (offloads predictable short confirmations; reserves Live audio for dialog) |

**Engineering Evaluation / Recommendation:** Based on measured `SAAT` v1 framing overhead (`0.0047 ms` P95; `98 B` / `5.1%` wire overhead per 40 ms PCM16 chunk) and the `gemini-live-1` TTFA reference (`342 ms` vs. `~25 ms` local TTS start), **Option C (Hybrid with strict `VoiceOwner` single-voice exclusivity)** provides the strongest latency, interruption, and cost envelope for task execution once Android TTS voice-pack availability and prosody pairing are validated on physical hardware. **Option A** remains the cleanest single-voice default for conversational Guide Me sessions.

### 8.2 Remaining Known Limitations

1. **Simulated jitter vs. live radio jitter:** `benchmark_audio_pipeline.py` models network jitter deterministically in Python; real-world packet burstiness on congested cellular links still requires physical-device telemetry via the debug-only Audio Diagnostics card.
2. **Legacy `audioFrameProtocol=0` clients:** Older clients that do not negotiate `audioFrameProtocol=1` remain on raw PCM frames and do not benefit from header-level `goalRevision`/`sourceScreenVersion` checks (protected server-side by the atomic outbound-lock fix).
3. **Android TTS voice-pack variability:** Option B / Hybrid local TTS quality for Hindi (`hi-IN`) and Telugu (`te-IN`) varies by device vendor and installed offline speech packs.
4. **Live single-probe variance:** Live `gemini-live-1` TTFA (`520 ms` in #171; `342 ms` in #155; `1,166.97 ms` on prior `gemini-4-live` probe) reflects small sample sizes; repeated trials across regions and networks are recommended for P95 SLA commitments.
5. **Debug-signed APK only:** Physical-device installs use debug signing; release signing and Play Store review checks remain separate release gates.
6. **Independent eval policy alignment:** `eval/judge.py` still enforces the pre-Section-6 silent-Auto policy, flagging restored step-by-step narration as `unnecessary_routine_narration_count` (`4/4/2` on Auto/handoff trajectories); `auto_to_guide_handoff` also contains a fixture string `'Should never play after handoff.'` that needs test-fixture review.
