# Saathi Architecture — Wave 0 Baseline & Protocol v2 Contract

> **Scope**: Authoritative architecture contract for Saathi's transition from a Clock-only demo (Protocol v1) to a universal, app-agnostic, voice-guided Android & Web assistant (Protocol v2), with strict backward compatibility for existing Clock v1 regressions.
>
> **Wave 0 Baseline Capture**: Pre-redesign Web UI screenshots are stored in `docs/screenshots/before/`:
> - `docs/screenshots/before/desktop-onboarding.png` (1280x800, light)
> - `docs/screenshots/before/desktop-home.png` (1280x800, light)
> - `docs/screenshots/before/mobile-onboarding.png` (390x844, light)
> - `docs/screenshots/before/mobile-home.png` (390x844, light)

---

## 1. System Overview

Saathi uses a thin-client, privacy-first streaming architecture over WebSocket (`/ws`). Clients (Android Accessibility Service + Web Simulator) extract **sanitized, structured UI observations** — never raw passwords, OTPs, notifications, API keys, or unredacted screen text — and send them to a FastAPI backend hosting the authoritative `SessionStateMachine`, adaptive Level 0–3 AI router, and Gemini Live / deterministic voice adapters.

```mermaid
flowchart LR
    subgraph Clients["Clients (Android & Web)"]
        A11Y["Android Accessibility Service\n(ScreenObserver + Privacy Gate)"]
        MIC["Audio Pipeline\n(16 kHz PCM in / 24 kHz PCM out)"]
        OVL["Overlay & Floating Assistant\n(Rendered-First Highlight ACK)"]
        WEB["Web Simulator & Redesign UI\n(React / Vite)"]
    end

    subgraph Server["FastAPI Backend (server/)"]
        WS["WS /ws & ConnectionGuard\n(Rate Limit, Max Sessions, Origin)"]
        PROT["Protocol v1 + v2\n(server/app/protocol.py)"]
        SM["14-State SessionStateMachine\n(server/app/state_machine.py)"]
        ERR["Typed Error Taxonomy\n(server/app/errors.py)"]
        ROUTER["Adaptive AI Router\n(Levels 0-3)"]
        DET["L0/L1 Deterministic & Structural\nGuidance Engine"]
        GEM["L2/L3 Gemini Adapter\n(google-genai 1.75.0)"]
    end

    A11Y -->|"screen_observation / privacy_state"| WS
    WEB -->|"controls (v1) or screen_observation (v2)"| WS
    MIC -->|"PCM 16kHz / task_intent"| WS
    WS --> PROT
    PROT --> SM
    PROT --> ROUTER
    ROUTER --> DET
    ROUTER --> GEM
    SM -->|"session_state"| WS
    ERR -->|"typed_error"| WS
    ROUTER -->|"agent_guidance / task_completed"| WS
    WS -->|"highlight / agent_guidance / PCM 24kHz"| OVL
    WS -->|"v1 hint / v2 agent_guidance"| WEB
    OVL -->|"highlight_result (rendered ACK)"| WS
```

### Core Invariants
1. **Rendered-first attribution**: Highlights are bound to `(screenVersion, goalRev, guidanceRev)` (or v1 `(screenRev, goalRev, guidanceRev)`). Clients ACK whether the highlight actually rendered before completion or advancement claims are trusted.
2. **Privacy by construction**: Pydantic v2 `StrictModel` uses `extra="forbid"` and rejects secrets (`AIza...`, `sk-...`, `Bearer `, `api_key`), passwords, OTPs, emails, phone numbers, raw accessibility trees, and control characters.
3. **Zero-PII structured logging**: `log_safe_error()` only emits `session_id`, `diagnostic_code`, `category`, `retryable`, `target_ui_state`, and an explicit allowlist of scalar context keys. Raw audio, transcripts, `text_input`, and UI labels are never logged.
4. **Authoritative server lifecycle**: All session transitions flow through `SessionStateMachine` with a strictly monotonic `transitionSeq`.

---

## 2. Protocol v2 Contracts (`server/app/protocol.py`)

All Protocol v2 models extend `StrictModel` (`ConfigDict(extra="forbid", str_strip_whitespace=True)`). Every discriminated union member uses `type` as its discriminator.

### 2.1 Shared Sub-Models & Enums

- **`ElementRole`**:
  `"button" | "switch" | "checkbox" | "tab" | "text_field" | "list_item" | "slider" | "link" | "dialog" | "menu" | "heading" | "icon" | "other"`
- **`Orientation`**: `"portrait" | "landscape"`
- **`SafetyClassification`**: `"safe" | "caution" | "privacy_blocked" | "refused"`

**`UiElement`**:
```json
{
  "id": "el_wifi_switch",
  "parentId": "el_row_wifi",
  "childIds": [],
  "text": "Wi-Fi",
  "contentDescription": "Toggle Wi-Fi",
  "resourceId": "com.android.settings:id/switch_widget",
  "role": "switch",
  "boundsNorm": [0.78, 0.24, 0.94, 0.31],
  "clickable": true,
  "scrollable": false,
  "checkable": true,
  "checked": false,
  "enabled": true,
  "selected": false,
  "visible": true,
  "sensitiveRedacted": false
}
```
Validation rules:
- `text`, `contentDescription`: optional, sanitized, max 160 chars; rejects control chars, secrets, emails/phones, password/OTP/raw-tree markers.
- `boundsNorm`: optional list of exactly 4 finite floats in `[0.0, 1.0]` with `x2 >= x1` and `y2 >= y1`.
- `id`, `parentId`, `childIds[]`: safe identifier regex `^[A-Za-z0-9_.:-]{1,64}$`.
- `resourceId`: safe resource ID regex, max 160 chars.

### 2.2 Client -> Server (v2)

#### `screen_observation`
```json
{
  "type": "screen_observation",
  "appPackage": "com.android.settings",
  "appLabel": "Settings",
  "activityName": "com.android.settings.Settings",
  "screenTitle": "Network & internet",
  "screenVersion": 4,
  "timestampMs": 1735389000000,
  "viewportWidth": 1080,
  "viewportHeight": 2400,
  "orientation": "portrait",
  "elements": [ /* up to 200 UiElement items */ ],
  "sensitiveDetected": false,
  "visualFallbackAllowed": false,
  "visualSummary": null,
  "goalRev": 2,
  "guidanceRev": 3
}
```

#### `task_intent`
```json
{
  "type": "task_intent",
  "intentText": "Turn on Wi-Fi",
  "locale": "en-IN",
  "screenVersion": 4,
  "goalRev": 2
}
```
- `intentText`: 1..400 chars, secret/sensitive validated.
- `locale`: valid BCP-47 tag.

#### `privacy_state`
```json
{
  "type": "privacy_state",
  "active": true,
  "reason": "pin_otp_detected",
  "micMuted": true,
  "userConfirmedResume": false
}
```
- `reason`: 1..128 chars, secret-free (allows descriptive codes such as `password_field` or `pin_otp_detected`).

#### `voice_config`
```json
{
  "type": "voice_config",
  "locale": "te-IN",
  "voiceId": "saathi-te-warm",
  "speechRate": 0.95
}
```
- `voiceId`: safe ID, max 64 chars.
- `speechRate`: float in `[0.5, 2.0]`.

### 2.3 Server -> Client (v2)

#### `session_state`
```json
{
  "type": "session_state",
  "phase": "SPEAKING",
  "reason": "guidance_emitted",
  "transitionSeq": 7,
  "playbackGen": 3
}
```

#### `typed_error`
```json
{
  "type": "typed_error",
  "diagnosticCode": "TARGET_NOT_FOUND",
  "category": "recoverable",
  "userMessage": "Saathi could not find that control on the current screen.",
  "recoveryAction": "Hold steady or tap Repeat so Saathi can check the updated screen.",
  "retryable": true,
  "retryAfterMs": 500,
  "targetUiState": "WAITING_FOR_USER"
}
```

#### `agent_guidance`
```json
{
  "type": "agent_guidance",
  "currentGoal": "Turn on Wi-Fi",
  "screenInterpretation": "Wi-Fi switch is currently off on Network & internet",
  "recommendedAction": "Tap the Wi-Fi switch",
  "targetElementId": "el_wifi_switch",
  "supportingEvidence": ["el_wifi_switch role=switch checked=false"],
  "expectedNextState": "Wi-Fi switch checked becomes true",
  "verificationCriteria": "el_wifi_switch.checked == true",
  "clarificationNeeded": false,
  "clarificationQuestion": null,
  "spokenInstruction": "Tap the Wi-Fi switch to turn it on.",
  "safetyClassification": "safe",
  "screenVersion": 4,
  "guidanceRev": 4,
  "routingLevel": 1,
  "playbackGen": 3,
  "cueLabel": "Wi-Fi",
  "highlightRendered": false
}
```
- `routingLevel`: integer `0..3`.

#### `task_completed`
```json
{
  "type": "task_completed",
  "summary": "Wi-Fi is now turned on.",
  "verifiedEvidence": ["el_wifi_switch.checked == true on screenVersion=5"],
  "totalSteps": 1,
  "routingLevelsUsed": [1]
}
```

---

## 3. Backward Compatibility — Clock v1 Regression

All Protocol v1 models, helpers, and tests remain **100% intact** in `server/app/protocol.py`:

- **Client v1**: `start`, `language`, `goal_update`, `controls`, `highlight_result`, `interrupt`, `text_input`, `repeat`, `pause`, `resume`, `stop`
- **Server v1**: `session_ready`, `state`, `goal`, `hint`, `highlight`, `clear_highlight`, `transcript`, `error`, `stopped`
- **Shared v1 helpers**: `GoalSpec`, `ControlItem`, `PersistedAlarm`, `normalize_days()`, `parse_client_message()`, `parse_client_dict()`, `validate_server_message()`.

Both v1 and v2 frame types coexist inside the same `ClientMessage` and `ServerMessage` Pydantic discriminated unions (`Field(discriminator="type")`). Existing clients speaking only v1 (`web_sim` and Clock Android) continue working unmodified, while v2 clients opt into `screen_observation` / `task_intent` / `agent_guidance` / `session_state` / `typed_error` / `task_completed` on the same `/ws` endpoint.

---

## 4. 14-State `SessionStateMachine` (`server/app/state_machine.py`)

`SessionStateMachine` enforces legal transitions, tracks `previous_phase`, `last_reason` (sanitized, max 128 chars), `last_transition_at` (monotonic), `last_transition_iso` (UTC), and a strictly monotonic `transition_seq` (self-transitions are idempotent no-ops returning `False`). Illegal transitions raise `InvalidTransitionError` when `strict=True`.

| From Phase | Allowed Next Phases |
|---|---|
| `IDLE` | `INITIALIZING`, `CONNECTING`, `TERMINATED` |
| `INITIALIZING` | `CONNECTING`, `CONNECTED`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `CONNECTING` | `CONNECTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `CONNECTED` | `LISTENING`, `PROCESSING`, `SPEAKING`, `WAITING_FOR_USER`, `PAUSED`, `PRIVACY_RESTRICTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `LISTENING` | `PROCESSING`, `SPEAKING`, `WAITING_FOR_USER`, `PAUSED`, `PRIVACY_RESTRICTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `PROCESSING` | `SPEAKING`, `LISTENING`, `WAITING_FOR_USER`, `PAUSED`, `PRIVACY_RESTRICTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `SPEAKING` | `LISTENING`, `WAITING_FOR_USER`, `PROCESSING`, `PAUSED`, `PRIVACY_RESTRICTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `WAITING_FOR_USER` | `LISTENING`, `PROCESSING`, `SPEAKING`, `PAUSED`, `PRIVACY_RESTRICTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `RECONNECTING` | `CONNECTING`, `CONNECTED`, `OFFLINE`, `PAUSED`, `FAILED`, `TERMINATED` |
| `OFFLINE` | `RECONNECTING`, `CONNECTING`, `PAUSED`, `FAILED`, `TERMINATED` |
| `PAUSED` | `CONNECTED`, `LISTENING`, `WAITING_FOR_USER`, `PRIVACY_RESTRICTED`, `RECONNECTING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `PRIVACY_RESTRICTED` | `PAUSED`, `WAITING_FOR_USER`, `CONNECTED`, `LISTENING`, `OFFLINE`, `FAILED`, `TERMINATED` |
| `FAILED` | `INITIALIZING`, `RECONNECTING`, `CONNECTING`, `TERMINATED` |
| `TERMINATED` | *(none — terminal state)* |

Additional helpers:
- `NON_INTERACTIVE_PHASES`: `{IDLE, PAUSED, PRIVACY_RESTRICTED, OFFLINE, FAILED, TERMINATED}`
- `DuplicateSessionGuard`: async-safe registry rejecting concurrent duplicate sessions per `client_key` with `DUPLICATE_SESSION`.
- `to_wire_message(playback_gen)` -> `SessionStateMessage`.

---

## 5. Typed Error Taxonomy (`server/app/errors.py`)

Categories (`ErrorCategory`): `recoverable`, `retryable`, `user_action_required`, `permission`, `authentication`, `connectivity`, `model`, `safety`, `fatal`.

| Diagnostic Code | Category | Retryable | Retry After (ms) | Target UI State |
|---|---|---:|---:|---|
| `CONN_DROPPED` | `connectivity` | Yes | 1000 | `RECONNECTING` |
| `CONN_TIMEOUT` | `connectivity` | Yes | 2000 | `RECONNECTING` |
| `OFFLINE` | `connectivity` | Yes | 5000 | `OFFLINE` |
| `TARGET_NOT_FOUND` | `recoverable` | Yes | 500 | `WAITING_FOR_USER` |
| `SCREEN_SHARE_STOPPED` | `user_action_required` | No | — | `PAUSED` |
| `PRIVACY_BLOCKED` | `safety` | No | — | `PRIVACY_RESTRICTED` |
| `PRIVACY_PIN_OTP` | `safety` | No | — | `PRIVACY_RESTRICTED` |
| `AUTH_EXPIRED` | `authentication` | No | — | `FAILED` |
| `AUTH_INVALID` | `authentication` | No | — | `FAILED` |
| `QUOTA_EXCEEDED` | `model` | Yes | 30000 | `CONNECTED` |
| `MODEL_UNAVAILABLE` | `model` | Yes | 5000 | `RECONNECTING` |
| `STALE_SCREEN` | `retryable` | Yes | 250 | `PROCESSING` |
| `MIC_DENIED` | `permission` | No | — | `WAITING_FOR_USER` |
| `A11Y_REVOKED` | `permission` | No | — | `PAUSED` |
| `RATE_LIMITED` | `retryable` | Yes | 10000 | `PAUSED` |
| `MAX_SESSIONS` | `retryable` | Yes | 15000 | `FAILED` |
| `DUPLICATE_SESSION` | `user_action_required` | No | — | `PAUSED` |
| `INVALID_PAYLOAD` | `recoverable` | No | — | `CONNECTED` |
| `SAFETY_REFUSED` | `safety` | No | — | `WAITING_FOR_USER` |
| `INTERNAL_ERROR` | `fatal` | Yes | 3000 | `FAILED` |

Helpers:
- `make_error(code, override_message=None, **safe_context) -> SaathiError`
- `to_wire_message(err) -> TypedErrorMessage`
- `log_safe_error(logger, session_id, err)` (filters context through `_ALLOWED_CONTEXT_KEYS` and redacts secret/email patterns).

---

## 6. Adaptive AI Routing Contract (Levels 0–3)

Every `AgentGuidanceMessage` reports `routingLevel` (`0..3`), and `TaskCompletedMessage` summarizes `routingLevelsUsed`.

| Level | Name | When Used | Latency / Cost Profile | Example |
|---:|---|---|---|---|
| **0** | Deterministic Rule / State Guard | Known exact-match flows (Clock v1 regression, privacy pauses, duplicate/stale rejections, explicit verification checks) | `< 1 ms`, zero model tokens | Clock Timer wrong-tab recovery, `PRIVACY_PIN_OTP` pause |
| **1** | Fast Structured Reasoning | Unambiguous `screen_observation` where target element matches intent directly via normalized labels/roles/resourceIds | Low latency, cheap/compact model or deterministic matcher | Tapping `"Wi-Fi"` switch in Settings when `checked == false` |
| **2** | Standard Multimodal / Context Reasoning | Multi-step planning, ambiguous UI hierarchies, localization/clarification questions, or recovery after `TARGET_NOT_FOUND` | Moderate latency, standard Gemini call | Navigating nested app menus, asking clarifying question |
| **3** | Deep / Visual-Fallback Reasoning | Repeated failures, novel layouts, or `visualFallbackAllowed == true` with `visualSummary` (never on `sensitiveDetected == true`) | Highest latency/budget, gated by daily quota & safety | Interpreting custom/non-standard controls or icon-only UI |

### Escalation & Guardrails
- **Hard block**: When `sensitiveDetected == true`, routing MUST stop at Level 0 (`PRIVACY_BLOCKED` / `PRIVACY_PIN_OTP`), mute audio guidance, and transition `SessionStateMachine` to `PRIVACY_RESTRICTED`.
- **Quota degradation**: On `QUOTA_EXCEEDED` or `MODEL_UNAVAILABLE`, L2/L3 gracefully fall back to L0/L1 and emit a `typed_error` frame without dropping the session.
- **Verification loop**: Completion (`task_completed`) requires verified evidence from a subsequent `screenVersion` (or rendered-first ACK on v1), never optimistic self-reporting.

---

## 7. Wave 1 File Ownership Map

To avoid merge conflicts (non-git workspace), every Wave 1 worker owns a strictly disjoint file set:

| Worker | Owns (Exclusive Write Access) | Must NOT Touch |
|---|---|---|
| **architect** (Wave 0, done) | `docs/ARCHITECTURE.md`, `server/app/protocol.py`, `server/app/errors.py`, `server/app/state_machine.py`, `docs/screenshots/before/` | All Wave 1 files below |
| **agent-runtime** | `server/app/router.py` (NEW), `server/app/universal_agent.py` (NEW), `server/app/gemini_adapter.py`, `server/app/domain.py`, `server/app/languages.py` | `server/app/protocol.py`, `errors.py`, `state_machine.py`, `main.py`, `session.py`, `web/`, `android/` |
| **backend-scale** | `server/app/main.py`, `server/app/session.py`, `server/app/config.py`, `server/app/observability.py` (NEW) | `server/app/protocol.py`, `errors.py`, `state_machine.py`, `router.py`, `universal_agent.py`, `web/`, `android/` |
| **android-core** | `android/app/src/main/java/com/saathi/app/protocol/`, `accessibility/`, `network/`, `audio/`, `session/`, `languages/`, and corresponding `android/app/src/test/` unit tests | `MainActivity.kt`, `overlay/`, `res/layout/`, `res/values*/`, `res/drawable/`, `server/`, `web/` |
| **android-ui** | `android/app/src/main/java/com/saathi/app/MainActivity.kt`, `overlay/`, `android/app/src/main/res/` | `accessibility/`, `network/`, `audio/`, `protocol/`, `session/`, `server/`, `web/` |
| **web-redesign** | `web/src/`, `web/index.html`, `web/public/`, `docs/screenshots/after/` (after rebuild) | `server/`, `android/`, `docs/screenshots/before/` |
| **eval-harness** | `server/tests/test_protocol_v2.py` (NEW), `server/tests/test_router.py` (NEW), `server/tests/test_errors_sm.py` (NEW), `web/e2e/`, `fixtures/`, `EVALUATION.md`, `STATUS.md` | Production code under `server/app/`, `web/src/`, `android/app/src/` |

*(Existing `server/tests/test_session_protocol.py` and `server/tests/test_domain_recovery.py` are regression baselines — preserve all 38 passing tests.)*
