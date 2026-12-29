# Google Play AccessibilityService Policy Audit

**Subject**: `com.saathi.app.accessibility.SaathiAccessibilityService`  
**Scope**: Internal/controlled testing vs. Google Play Store public distribution  
**Status**: **Remediation required before any Google Play submission**

---

## 1. Executive Summary & Eligibility Verdict

| Distribution Channel | Current Build Eligibility | Rationale |
|---|---|---|
| **Internal / Controlled Testing** (QA, consented research devices, sideloaded enterprise pilot) | **Eligible with explicit consent & safeguards** | Users explicitly opt in to SkyLive Auto Mode; `LocalPrivacyGuard`, `AutoActionSafetyGuard`, `ALLOW_AUTO_MODE` kill switch, and Smart Sleep protect sensitive screens and high-risk actions. |
| **Google Play Store Public Submission** | **NOT eligible in current dual-mode form** | `saathi_accessibility_config.xml` sets `android:canPerformGestures="true"` without `android:packageNames` scoping, and `SaathiAccessibilityService` dispatches synthetic taps, swipes, scrolls, slider adjustments, and text input across arbitrary third-party apps. **Do NOT assume a Play Console AccessibilityService declaration grants an exemption for general-purpose third-party UI automation.** |

Google Play's AccessibilityService API policy strictly limits autonomous UI interaction (`dispatchGesture`, `performAction`) to genuine assistive tools built specifically for users with disabilities—and explicitly restricts general-purpose task automation, autonomous tapping/typing across arbitrary third-party apps, and actions that bypass user confirmation or modify device settings.

---

## 2. Capability Contrast: Guide Me vs. SkyLive Auto Mode

| Dimension | Guide Me (Default) | SkyLive Auto Mode (Opt-In) |
|---|---|---|
| **Purpose** | Read-only step-by-step voice + visual guidance | Executes UI actions on the user's behalf |
| **`canRetrieveWindowContent`** | `true` (sanitized allowlist only) | `true` (sanitized allowlist only) |
| **`canTakeScreenshot`** | `false` | `false` |
| **`canPerformGestures`** | Not needed (`false` sufficient) | **`true` (REQUIRED)** |
| **Overlay type** | Non-touchable `TYPE_ACCESSIBILITY_OVERLAY` highlight ring + user-tappable `56dp` orb drawer | Same overlay + `160ms` preview ring before actions |
| **`dispatchGesture(...)` calls** | None | `tap`, `scroll_down`, `scroll_up`, `swipe_left`, `swipe_right`, `adjust_slider` |
| **`performAction(...)` calls** | None | `ACTION_CLICK`, `ACTION_FOCUS`, `ACTION_SET_TEXT`, `ACTION_IME_ENTER`, `ACTION_SCROLL_FORWARD`, `ACTION_SCROLL_BACKWARD`, `ACTION_SET_PROGRESS` |
| **`performGlobalAction(...)` calls** | None | `GLOBAL_ACTION_BACK` (`navigate_back`), `GLOBAL_ACTION_HOME` (`go_home`) |
| **Cross-app launching** | None | `open_app` (blocks banking/payment/vault/authenticator apps) |
| **Google Play policy risk** | **Lower** — assistive screen-reading & visual cueing still requires full prominent disclosure, consent, and Play Console review | **High / Likely Rejection** — general-purpose third-party UI automation via `dispatchGesture` & `performAction` |

---

## 3. Exact Restricted Code Paths

Every file and method below participates in automated interaction or broad accessibility capability exposure:

| File | Symbol / Config | Capability / Policy Trigger |
|---|---|---|
| `android/app/src/main/res/xml/saathi_accessibility_config.xml` | `android:canPerformGestures="true"` | Declares gesture injection capability system-wide to all apps. |
| `android/app/src/main/res/xml/saathi_accessibility_config.xml` | No `android:packageNames` restriction | Allows window content retrieval across any foreground app (mitigated locally by `LocalPrivacyGuard`, but broad in policy review). |
| `android/app/src/main/AndroidManifest.xml` | `<service android:name=".accessibility.SaathiAccessibilityService">` | Registers the service with `BIND_ACCESSIBILITY_SERVICE` and documents dual-mode behavior. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `executeAutoAction` | Top-level dispatcher for all 10 `ActionKind`s (`tap`, `type_text`, `scroll_down`, `scroll_up`, `swipe_left`, `swipe_right`, `adjust_slider`, `navigate_back`, `go_home`, `open_app`). |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `dispatchTapGesture` | Synthetic tap injection via `AccessibilityService.dispatchGesture(...)`. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `dispatchLinearSwipe` | Synthetic scroll/swipe/slider drag injection via `AccessibilityService.dispatchGesture(...)`. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `clickNodeAtBounds` | Fallback node click via `AccessibilityNodeInfo.ACTION_CLICK`. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `setTextOnNodeAtBounds`, `setTextOnFocusedEditableNode` | Programmatic text injection via `ACTION_SET_TEXT` + `ACTION_IME_ENTER`. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `setSliderProgressOnNode` | Fallback slider mutation via `ACTION_SET_PROGRESS`. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `performScrollableNodeAction` | Fallback scrolling via `ACTION_SCROLL_FORWARD` / `ACTION_SCROLL_BACKWARD`. |
| `android/app/src/main/java/com/saathi/app/accessibility/SaathiAccessibilityService.kt` | `hasGestureCapability` | Runtime check for `CAPABILITY_CAN_PERFORM_GESTURES`. |
| `android/app/src/main/java/com/saathi/app/accessibility/AutoActionSafetyGuard.kt` | `AutoActionSafetyGuard`, `ActionDedupeTracker` | Safety gates for Auto Mode (required for internal builds; unused/stubbed in a read-only Play variant). |

> **Note**: `SaathiAccessibilityService.kt` does **not** invoke `takeScreenshot`, does **not** call `performAction` or `dispatchGesture` when `ExecutionMode.GUIDE` is active, and does **not** bypass `LocalPrivacyGuard` or lockscreens. However, Google Play static and manual reviewers evaluate the **declared capabilities and shipped bytecode**—runtime gating alone does not eliminate policy risk.

---

## 4. Recommended Architecture for Google Play Submission

Split the Android app into **two Gradle product flavors** before submitting to Google Play:

```gradle
// Illustrative recommendation for android/app/build.gradle.kts (not yet applied)
flavorDimensions += "distribution"
productFlavors {
    create("play") {
        dimension = "distribution"
        buildConfigField("boolean", "AUTO_MODE_SUPPORTED", "false")
    }
    create("internal") {
        dimension = "distribution"
        applicationIdSuffix = ".internal"
        buildConfigField("boolean", "AUTO_MODE_SUPPORTED", "true")
    }
}
```

### What the `play` Flavor Must Do
1. **Override Accessibility XML (`src/play/res/xml/saathi_accessibility_config.xml`)**:
   - Set `android:canPerformGestures="false"`.
   - Keep `android:canTakeScreenshot="false"`.
   - Keep `android:canRetrieveWindowContent="true"` strictly for user-initiated assistive guidance.
2. **Exclude / Compile Out Gesture & Action Execution Paths**:
   - Move `executeAutoAction`, `dispatchTapGesture`, `dispatchLinearSwipe`, `clickNodeAtBounds`, `setTextOnNodeAtBounds`, `setTextOnFocusedEditableNode`, `setSliderProgressOnNode`, and `performScrollableNodeAction` behind a source-set interface (`src/internal/` implements guarded execution; `src/play/` provides a no-op stub returning `ActionResultMessage(executed=false, reason="auto_mode_unavailable")`).
   - Disable `AutoActionSafetyGuard` execution paths / Auto Mode toggle UI in `play` (`BuildConfig.AUTO_MODE_SUPPORTED == false`).
3. **Server Alignment**:
   - Backend remains compatible with `play` clients (never sends `perform_action` when client stays in `ExecutionMode.GUIDE`, and production can additionally toggle `ALLOW_AUTO_MODE=false` globally).
4. **Update Play Store Metadata & Disclosure**:
   - Describe only **Guide Me** (visual highlight + voice guidance) in the Play Store listing, privacy policy, and AccessibilityService declaration form.

---

## 5. Pre-Submission Checklist (For `play` Flavor)

- [ ] Confirm `aapt dump xmltree` on the `play` AAB shows `canPerformGestures=false` and `canTakeScreenshot=false`.
- [ ] Confirm zero bytecode references to `dispatchGesture`, `ACTION_SET_TEXT`, `ACTION_CLICK`, `ACTION_SCROLL_FORWARD`, `ACTION_SCROLL_BACKWARD`, or `ACTION_SET_PROGRESS` in the `play` release artifact.
- [ ] Verify prominent in-app disclosure modal appears **before** navigating to Android Accessibility Settings, explaining clearly what on-screen data is processed, that sensitive apps/fields are blocked locally, and requiring explicit affirmative consent (`Agree` / `Not now`).
- [ ] Record a short, honest Play Console review video demonstrating real-device consent → Guide Me highlight → Privacy Mode lockout → Stop.
- [ ] Confirm accurate `isAccessibilityTool` declaration (do **not** self-attest as an accessibility tool solely to gain an exemption unless the app's primary purpose genuinely satisfies Google Play's assistive-tool criteria).
- [ ] Verify published Privacy Policy URL accurately matches [`SECURITY_PRIVACY.md`](SECURITY_PRIVACY.md) and Play Data Safety declarations.
- [ ] Verify signed release artifact uses the approved Play Upload Key and `ALLOW_FIXTURE_MODE=false` / `SAATHI_ENV=production`.
