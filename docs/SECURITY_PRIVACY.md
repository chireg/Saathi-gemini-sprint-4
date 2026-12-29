# Saathi Security & Privacy Architecture

> **Core Principle**: Privacy and action safety are enforced **locally on-device and independently of any AI model**, backed by defense-in-depth server controls. Even if a remote server or model is unreachable, misbehaving, or targeted by prompt injection embedded in an app's UI text, Saathi never reads, logs, transmits, speaks, or acts on protected user secrets.

For Google Play Store AccessibilityService policy implications of dual-mode capabilities, see [`PLAY_ACCESSIBILITY_AUDIT.md`](PLAY_ACCESSIBILITY_AUDIT.md).

---

## 1. Dual-Mode Accessibility Architecture & Guarantees

`SaathiAccessibilityService` uses `android:canRetrieveWindowContent="true"`, `android:canTakeScreenshot="false"`, and `android:canPerformGestures="true"` (configured in `android/app/src/main/res/xml/saathi_accessibility_config.xml`) to support two strictly separated execution modes:

| Mode | Default? | Gesture / Node Actions | Enforcement |
|---|---|---|---|
| **Guide Me (`ExecutionMode.GUIDE`)** | **Yes** | **Strictly read-only.** Never invokes `dispatchGesture`, `performAction`, or `performGlobalAction`. Renders only non-touchable `TYPE_ACCESSIBILITY_OVERLAY` highlight rings and the draggable `56dp` orb drawer. | `AutoActionSafetyGuard.validate(...)` immediately returns `Blocked("auto_mode_disabled")` for every `ActionKind` when `executionMode != AUTO`. |
| **SkyLive Auto Mode (`ExecutionMode.AUTO`)** | **No (opt-in)** | Executes guarded `tap`, `type_text`, `scroll_down`, `scroll_up`, `swipe_left`, `swipe_right`, `adjust_slider`, `navigate_back`, `go_home`, and `open_app` actions. | Gated simultaneously by client `ExecutionMode.AUTO`, `LocalPrivacyGuard`, `AutoActionSafetyGuard`, `ActionDedupeTracker`, and server `ALLOW_AUTO_MODE` + `ActionLedger`. |

> **Zero Screenshots**: `android:canTakeScreenshot="false"` is enforced in the accessibility config and there are zero `takeScreenshot(...)` calls anywhere in the codebase.

---

## 2. Local Privacy Guard (`LocalPrivacyGuard.kt`)

`LocalPrivacyGuard.evaluate(...)` runs **strictly on-device before UI extraction, serialization, action dispatch, or any network transmission**.

### What Is Blocked Immediately
- **Banking, UPI, wallet, and payment apps** (e.g., Google Pay, PhonePe, Paytm, BHIM, SBI YONO, HDFC, ICICI, Axis, Kotak, CRED, PayZapp, Jupiter, Fi, Slice, PayPal, Venmo, Cash App, Revolut, Google Wallet).
- **Password managers and autofill vaults** (1Password, Bitwarden, LastPass, KeePass, Dashlane, Proton Pass, Keeper, NordPass, Enpass, Zoho Vault, Google Autofill).
- **Authenticator / 2FA apps** (Google Authenticator, Microsoft Authenticator, Authy, Duo Mobile, FreeOTP, Aegis, 2FAS, Authenticator Pro).
- **SystemUI biometric, keyguard, PIN, pattern, and credential prompts** (`com.android.systemui` + credential activity/view-ID tokens).
- **`FLAG_SECURE` protected windows** (via the explicit `isSecureWindow` gate parameter; see Platform Note below).
- **Visible sensitive nodes & text patterns**:
  - `isPassword` fields and password/passphrase/recovery-phrase/private-key input fields.
  - Real OTP / PIN / MPIN / UPI PIN / ATM PIN / verification code / 2FA prompts.
  - CVV/CVC, card numbers (Luhn-validated 13–19 digits), expiry/IFSC/routing/account numbers, IBAN/SWIFT, and `debit card`/`credit card`/`bank account` labels paired with editable fields.
  - Government ID numbers and prompts (Aadhaar, PAN, SSN, passport number).
- **Private compose fields**: Editable fields inside messaging, email, and notes apps or compose-style resource IDs (`message_body`, `chat_input`, `sms_body`, `email_body`, `reply_input`, etc.) are individually redacted (`sensitiveRedacted=true`, `text=null`).

### Invisible-Node & Passive-Consent Refinements
- **Invisible nodes ignored**: Tree scanning in `scanTreeForBlockingSignals(...)` only evaluates nodes where `node.isVisibleToUser == true`, preventing hidden/recycled off-screen views from causing spurious privacy lockouts.
- **Passive OTP/handoff consent copy allowed**: Non-editable informational text such as ride/delivery PIN handoff instructions (e.g., *"Share PIN with your driver"*) or passive SMS consent notices (e.g., *"We'll send an OTP"*) without `"enter"` or actual 4–8 digit codes is permitted (`isSafePassiveOtpOrHandoffText`). Actual OTP/PIN inputs, `"enter OTP/PIN"` prompts, and visible 4–8 digit verification codes remain **strictly blocked**.

### On Any Privacy Trigger
1. Pending debounce jobs and in-flight Auto Mode actions are cancelled immediately.
2. All highlight rings and control overlays are cleared.
3. Pending screen snapshots and cached local bounds are dropped.
4. `SessionStateMachine` transitions to `PRIVACY_RESTRICTED`.
5. When `verdict.muteMic == true` (default for PIN/OTP/password/banking/card/gov-ID/credential blocks), `AudioRecord` and `SpeechRecognizer` are stopped and locked immediately.
6. A sanitized `privacy_state` frame (`active=true, reason=<safe_code>, micMuted=true, userConfirmedResume=false`) is sent to the backend.
7. Resuming requires **both** explicit user confirmation (`confirmSafeResume()`) **and** a live re-verification (`verifyCurrentWindowIsSafe()`) that the current foreground screen is safe.
8. Incoming server `session_state` messages can never clear a local `PRIVACY_RESTRICTED` lock.

> **Platform Note on `FLAG_SECURE`**: Android's public `AccessibilityWindowInfo` API does not expose `WindowManager.LayoutParams.FLAG_SECURE` directly to third-party accessibility services. `LocalPrivacyGuard.evaluate(...)` and `UniversalScreenExtractor.extract(...)` expose an explicit `isSecureWindow: Boolean` flag for immediate hard-blocking whenever the platform signals a protected window, alongside package, activity, view-ID, password-flag, and visible credential-text detection.

---

## 3. Auto Mode Safety Guard (`AutoActionSafetyGuard.kt`)

Even when the user explicitly opts in to `ExecutionMode.AUTO`, every `PerformActionMessage` must pass **all** local checks before any gesture or node action executes:

1. **Duplicate `requestId` Rejection (`ActionDedupeTracker`)**: A bounded LRU set (max `128` `requestId`s) rejects duplicate or blank `requestId`s with `duplicate_action_id` to prevent replay or double-tap execution. Cleared automatically when a session ends or the service cleans up.
2. **State & Freshness Checks**: Rejects if `executionMode != AUTO`, `!sessionActive`, `paused`, `privacyRestricted`, snapshot blocked by `LocalPrivacyGuard`, stale `goalRev`, or `screenVersion` drift outside `0..2`.
3. **App & Text Blocking**:
   - `OPEN_APP` rejects banking, UPI, wallet, payment, password manager, and authenticator app names/packages (`privacy_blocked_app`).
   - `TYPE_TEXT` rejects any string matching `LocalPrivacyGuard.isSensitiveText(...)` (`sensitive_text_blocked`).
4. **Caution Handback (`caution_confirmation_required`)**: Hard-blocks automatic interaction with high-risk controls while preserving read-only history/statement browsing (e.g., *"Bill history"*, *"Recent orders"*, *"Statements"*):
   - **Payments & Purchases**: `Pay now`, `Buy now`, `Checkout`, `Place order`, `Confirm order/payment/purchase/checkout/transfer`, `Pay bill`, `Make/Submit payment`, `Subscribe`, `Transfer now`.
   - **Bookings**: `Book now`, `Confirm booking`, `Reserve now`, `Request Uber`, `Confirm ride`, `Confirm pickup`.
   - **Messages & Public Posts**: `Send`, `Send message/reply/now/msg`, `Post now/publicly`, `Share publicly`, `Publish`, `Make public`, `Call now`, `Place call`.
   - **Deletions & Destructive Actions**: `Delete`, `Confirm delete`, `Remove account`, `Erase`, `Factory reset`, `Reset all`, `Uninstall`, `Clear (all) data`.
   - **Permissions & Security Changes**: `Allow all the time`, `Grant permission`, `Device admin`, `Install unknown apps`, `Disable screen lock`, `Turn off Play Protect`, `Remove fingerprint`.
5. **Visual Preview & Re-Check**: Before `tap` or `adjust_slider`, Saathi shows a `160ms` highlight preview, re-checks mode/session/pause/privacy state, clears the overlay so it cannot intercept touch, and only then dispatches the gesture. Any user barge-in or **Switch to Guide Me** tap immediately cancels pending actions and reverts to `ExecutionMode.GUIDE`.

---

## 4. Server-Side Kill Switch, Grounding & `ActionLedger`

Defense in depth on the FastAPI backend (`server/`):

- **Global Kill Switch (`ALLOW_AUTO_MODE`)**:
  - Defaults to `true`. Setting `ALLOW_AUTO_MODE=false` instantly blocks all Auto Mode execution server-side without requiring an Android app update.
  - Rejects `execution_mode="auto"` (forces `guide` mode with `reason="auto_mode_disabled_by_server"`).
  - Rejects `request_v2_action(...)` with `ActionOutcome(executed=False, reason="auto_mode_disabled_by_server")`.
  - Exposed safely as `autoModeEnabled` in `GET /healthz`.
- **Bounded `ActionLedger` (`server/app/session.py`)**:
  - Tracks up to `100` recent actions per session via `ActionLedgerEntry` (`request_id`, `action`, `target_element_id`, `screen_version`, `goal_rev`, `guidance_rev`, `status`, `reason`, `created_at`, `updated_at`).
  - Status lifecycle: `requested` → `dispatched` → `verified` (when a newer `screenVersion` arrives) or `failed` (explicit rejection) or `unknown` (timeout, disconnect, session close, or screen lock).
- **Prompt-Injection Defense (`server/app/agent/grounding.py`)**:
  - Treats all UI text from third-party apps as **untrusted data**, stripping injection phrases and refusing any model output requesting secrets.
  - Validates that `target_element_id` exists, is visible, is enabled, and is not `sensitiveRedacted`.
  - Mirrors Android's caution handback patterns (payments, purchases, bookings, messages, public posts, deletions, credentials, permissions, and security changes), converting them to `clarify` with `safety_classification="caution_confirm"`.
- **Fail-Closed Startup Validation (`server/app/config.py`)**:
  - `validate_deployment_config()` runs at app startup: in `staging`/`production`, rejects `ALLOW_FIXTURE_MODE=true`, missing/short (`< 32` chars) `AUTH_SECRET` when `AUTH_REQUIRED=true`, missing `GEMINI_API_KEY` when `SAATHI_AGENT_MODE=gemini_live`, and empty/wildcard `ALLOWED_ORIGINS`. In `production`, also rejects `AUTH_REQUIRED=false` and `localhost`/`127.0.0.1` origins.

---

## 5. Data Flow & Wire Allowlist

```text
Foreground App UI
   │
   ▼
[LocalPrivacyGuard] ──(blocked)──▶ Cancel Actions + Clear Overlays + Mute Mic + PRIVACY_RESTRICTED
   │                               (0 elements, 0 bounds, 0 text sent)
 (safe)
   ▼
[UniversalScreenExtractor]
   ├── Excludes com.saathi.app overlays & non-credential SystemUI shade
   ├── Redacts individual sensitive / private-compose nodes (sensitiveRedacted=true, text=null)
   ├── Sanitizes visible text (max 160 chars; strips emails, phones, keys, coords)
   ├── Normalizes boundsNorm to [0.0..1.0] (raw pixels stay in localBoundsMap)
   ├── Computes semantic SHA-256 hash (ignores volatile clock/battery/timer text)
   └── Caps observation to 200 UiElements
   │
   ▼
[SaathiJson (strict, ignoreUnknownKeys=false)] ──▶ WebSocket (wss + optional Bearer token)
```

### What Leaves the Device
- **Protocol v2 `screen_observation`**: `appPackage`, sanitized `appLabel`/`screenTitle`, `activityName`, `screenVersion`, `timestampMs`, `viewportWidth`/`viewportHeight`, `orientation`, up to 200 sanitized `UiElement`s (`id`, `parentId`, `childIds`, sanitized `text`/`contentDescription`, short `resourceId`, inferred `role`, normalized `boundsNorm`, boolean states, `sensitiveRedacted`), `sensitiveDetected`, `visualFallbackAllowed`.
- **Protocol v2 `task_intent`**: sanitized user request text (max 400 chars), BCP-47 `locale`, `screenVersion`, `goalRev`.
- **Protocol v2 `privacy_state`**: `active`, descriptive safe `reason` code (no sensitive values), `micMuted`, `userConfirmedResume`.
- **Protocol v2 `execution_mode` / `action_result`**: mode flag (`guide` or `auto`), `requestId`, `action`, `executed`, safe `reason` code.
- **Audio (live voice mode only)**: VAD-gated 16 kHz s16le mono PCM during active, unpaused, non-private sessions with `RECORD_AUDIO` granted.

### What NEVER Leaves the Device
- Raw pixel coordinates (`Rect` / `LocalBounds` remain strictly in local memory).
- Passwords, passcodes, PINs, OTPs, CVVs, card numbers, Aadhaar/PAN/SSN values, or seed phrases.
- Personal message/mail/note drafts inside editable compose fields.
- Notifications or SystemUI notification shade content.
- Screenshots (`canTakeScreenshot="false"`).
- Personal alarm labels.

---

## 6. Audio Hygiene, Logging & Local Storage

- **PIN / OTP Microphone Mute Lock**: When `micMutedForPrivacy` becomes `true`, `SaathiMicrophoneService` immediately stops `AudioRecord`, destroys `SpeechRecognizer`, flushes queued TTS/`AudioTrack` output, and refuses restart until both explicit user confirmation and safe-screen verification pass.
- **Release Logging Gate (`BuildConfig.DEBUG`)**: All diagnostic logs for `ACTION_LOG_TAG` (`SaathiAction`) and `PRIVACY_LOG_TAG` (`SaathiPrivacy`) in `SaathiAccessibilityService.kt` are gated behind `if (BuildConfig.DEBUG)` so release APKs emit zero diagnostic action or privacy logs. Neither debug nor server logs ever print UI text, coordinates, transcripts, raw audio bytes, or bearer tokens.
- **Typed Error Catalog (`SaathiError.kt`)**: Emits warm, plain-language copy with secret/email redaction (`[REDACTED]`). Zero stack traces or raw HTTP status codes reach users.
- **Local Preferences (`SaathiPreferences.kt`)**: `android:allowBackup="false"` in `AndroidManifest.xml`. Stores only non-sensitive UX settings (`locale`, `voiceId`, `speechRate`, `themeMode`, `reducedMotion`, `onboardingCompleted`, caregiver-only `serverWsUrl`). Optional caregiver PIN is stored exclusively as a random-salted SHA-256 hash—never plaintext. Auth tokens, OTPs, passwords, transcripts, and screen contents are never persisted.
- **Foreground Service & Smart Sleep**: `SaathiMicrophoneService` runs with `android:foregroundServiceType="microphone"`, started only from visible `MainActivity` with `RECORD_AUDIO` granted. `ACTION_SCREEN_OFF` enters Smart Sleep, clears overlays, cancels in-flight actions, and pauses inspection cleanly.
