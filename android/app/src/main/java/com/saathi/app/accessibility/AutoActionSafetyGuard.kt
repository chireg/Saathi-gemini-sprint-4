package com.saathi.app.accessibility

import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.protocol.ActionKind
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.PerformActionMessage
import java.util.Locale

sealed class ActionValidation {
    data class Allowed(val bounds: LocalBounds?, val label: String) : ActionValidation()
    data class Blocked(val reason: String) : ActionValidation()
}

/**
 * Thread-safe bounded LRU tracker for Auto Mode `requestId`s to prevent duplicate execution.
 */
class ActionDedupeTracker(
    private val maxEntries: Int = DEFAULT_MAX_ENTRIES,
) {
    private val lock = Any()
    private val seenIds = object : LinkedHashMap<String, Boolean>(maxEntries + 1, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<String, Boolean>?): Boolean {
            return size > maxEntries
        }
    }

    init {
        require(maxEntries > 0) { "maxEntries must be > 0" }
    }

    fun tryRegister(requestId: String): Boolean {
        val normalized = requestId.trim()
        if (normalized.isEmpty()) return false
        synchronized(lock) {
            if (seenIds[normalized] != null) {
                return false
            }
            seenIds[normalized] = java.lang.Boolean.TRUE
            return true
        }
    }

    fun clear() {
        synchronized(lock) {
            seenIds.clear()
        }
    }

    companion object {
        const val DEFAULT_MAX_ENTRIES = 128
    }
}

/**
 * Pure JVM-testable launcher app name matcher (e.g. "Google Maps" -> "Maps").
 */
object AppNameMatcher {
    data class AppCandidate(val label: String, val packageName: String)

    fun findBestMatch(rawQuery: String, candidates: List<AppCandidate>): AppCandidate? {
        val key = rawQuery.trim().lowercase(Locale.ROOT)
        if (key.isEmpty()) return null
        val strippedKey = key.removePrefix("google ").trim().ifEmpty { key }

        fun normalizedLabel(c: AppCandidate) = c.label.trim().lowercase(Locale.ROOT)

        return candidates.firstOrNull { c ->
            val lbl = normalizedLabel(c)
            lbl == key || lbl == strippedKey
        } ?: candidates.firstOrNull { c ->
            val lbl = normalizedLabel(c)
            lbl.startsWith(key) || lbl.startsWith(strippedKey)
        } ?: candidates.firstOrNull { c ->
            val lbl = normalizedLabel(c)
            lbl.contains(key) || lbl.contains(strippedKey)
        } ?: candidates.firstOrNull { c ->
            val lbl = normalizedLabel(c)
            lbl.length >= 4 && key.contains(lbl)
        } ?: if (strippedKey.length >= 4) {
            candidates.firstOrNull { c ->
                val pkg = c.packageName.lowercase(Locale.ROOT)
                pkg.endsWith(".$strippedKey") || pkg.contains(".$strippedKey.")
            }
        } else {
            null
        }
    }
}

/**
 * Pure JVM-testable local safety guard for SkyLive Auto Mode actions.
 *
 * Defense-in-depth invariants (never overridden by model instructions):
 * - Blocks ALL actions when `executionMode != AUTO`, session inactive, paused, or privacy-locked.
 * - Blocks banking, UPI, wallet, payment, password manager, and authenticator apps on `OPEN_APP`.
 * - Blocks typing OTPs, PINs, passwords, card numbers, or gov IDs on `TYPE_TEXT`.
 * - Hard-blocks tapping/editing caution controls (Pay, Checkout, Place Order, Send, Delete, Reset,
 *   Transfer, Post, Publish, Share publicly, Subscribe, Call) while allowing read-only history labels.
 */
object AutoActionSafetyGuard {

    private val READONLY_BILL_LABEL_RE = Regex(
        """\b(?:bill\s+history|past\s+bills|view\s+bills|recent\s+orders|order\s+history|statements?)\b""",
        RegexOption.IGNORE_CASE,
    )

    private val CAUTION_LABEL_RE = Regex(
        """(?:\bpay\s+now\b|\bplace\s+order\b|\bconfirm\s+(?:order|payment|purchase|checkout|transfer|send|booking|ride|pickup)\b|\bbuy\s+now\b|\bcomplete\s+purchase\b|\bcheckout\b|\bproceed\s+to\s+checkout\b|\bpay\s+bill\b|\bmake\s+payment\b|\bsubmit\s+payment\b|\bbook\s+now\b|\breserve\s+now\b|\brequest\s+uber\b|\ballow\s+all\s+the\s+time\b|\bgrant\s+permission\b|\bdevice\s+admin\b|\binstall\s+unknown\s+apps\b|\bdisable\s+screen\s+lock\b|\bturn\s+off\s+play\s+protect\b|\bremove\s+fingerprint\b|\bsend\s+message\b|\bsend\s+reply\b|\bsend\s+now\b|\bsend\s+msg\b|^\s*send\s*$|\bpost\s+now\b|\bpost\s+publicly\b|\bshare\s+publicly\b|\bpublish\b|\bmake\s+public\b|\bdelete\b|\bremove\s+account\b|\berase\b|\bfactory\s+reset\b|\breset\s+all\b|\buninstall\b|\bclear\s+(?:all\s+)?data\b|\bconfirm\s+delete\b|\bsubscribe\b|\btransfer\s+now\b|\bcall\s+now\b|\bplace\s+call\b)""",
        RegexOption.IGNORE_CASE,
    )

    private val CAUTION_RESOURCE_ID_RE = Regex(
        """(?:btn_?send|send_?button|send_?msg|btn_?pay|pay_?now|checkout_?btn|place_?order|confirm_?order|confirm_?payment|buy_?now|book_?now|confirm_?booking|reserve_?now|request_?uber|confirm_?ride|confirm_?pickup|allow_?all_?the_?time|grant_?permission|device_?admin|install_?unknown_?apps|disable_?screen_?lock|turn_?off_?play_?protect|remove_?fingerprint|btn_?delete|delete_?confirm|factory_?reset|confirm_?transfer|submit_?payment|btn_?share_?confirm|post_?public|share_?public|btn_?post|btn_?publish)""",
        RegexOption.IGNORE_CASE,
    )

    private val BLOCKED_APP_KEYWORDS: List<String> = listOf(
        "bank",
        "upi",
        "paytm",
        "phonepe",
        "gpay",
        "google pay",
        "wallet",
        "password",
        "authenticator",
        "1password",
        "bitwarden",
        "lastpass",
        "keepass",
        "dashlane",
        "bhim",
        "yono",
        "imobile",
        "paisa",
        "payzapp",
        "paypal",
        "razorpay",
        "cred",
        "venmo",
        "cash app",
        "revolut",
    )

    fun isCautionLabel(raw: String?): Boolean {
        if (raw.isNullOrBlank()) return false
        val trimmed = raw.trim()
        if (READONLY_BILL_LABEL_RE.containsMatchIn(trimmed)) return false
        return CAUTION_LABEL_RE.containsMatchIn(trimmed)
    }

    fun isCautionResourceId(raw: String?): Boolean {
        if (raw.isNullOrBlank()) return false
        return CAUTION_RESOURCE_ID_RE.containsMatchIn(raw)
    }

    fun isBlockedAppName(raw: String?): Boolean {
        if (raw.isNullOrBlank()) return true
        val lowered = raw.trim().lowercase(Locale.ROOT)
        if (LocalPrivacyGuard.isBankingOrPaymentPackage(lowered) ||
            LocalPrivacyGuard.isPasswordManagerPackage(lowered) ||
            LocalPrivacyGuard.isAuthenticatorPackage(lowered)
        ) {
            return true
        }
        return BLOCKED_APP_KEYWORDS.any { lowered.contains(it) }
    }

    fun validate(
        actionMsg: PerformActionMessage,
        executionMode: ExecutionMode,
        sessionActive: Boolean,
        paused: Boolean,
        privacyRestricted: Boolean,
        universalSnapshot: UniversalExtractionResult?,
        currentScreenRev: Int,
        currentGoalRev: Int,
        displayLeft: Int,
        displayTop: Int,
        displayRight: Int,
        displayBottom: Int,
    ): ActionValidation {
        if (executionMode != ExecutionMode.AUTO) {
            return ActionValidation.Blocked("auto_mode_disabled")
        }
        if (!sessionActive) return ActionValidation.Blocked("session_inactive")
        if (paused) return ActionValidation.Blocked("session_paused")
        if (privacyRestricted) return ActionValidation.Blocked("privacy_restricted")

        if (universalSnapshot != null && universalSnapshot.privacyVerdict.isBlocked) {
            return ActionValidation.Blocked("privacy_restricted")
        }

        if (actionMsg.goalRev > 0 && currentGoalRev > 0 && actionMsg.goalRev < currentGoalRev) {
            return ActionValidation.Blocked("stale_goal_rev")
        }

        return when (actionMsg.action) {
            ActionKind.OPEN_APP -> {
                val appName = actionMsg.appName?.trim().orEmpty()
                if (appName.isEmpty()) return ActionValidation.Blocked("missing_app_name")
                if (isBlockedAppName(appName)) return ActionValidation.Blocked("privacy_blocked_app")
                ActionValidation.Allowed(bounds = null, label = appName)
            }

            ActionKind.GO_HOME,
            ActionKind.NAVIGATE_BACK,
            ActionKind.SCROLL_DOWN,
            ActionKind.SCROLL_UP,
            ActionKind.SWIPE_LEFT,
            ActionKind.SWIPE_RIGHT -> {
                ActionValidation.Allowed(bounds = null, label = actionMsg.cueLabel)
            }

            ActionKind.TAP,
            ActionKind.TYPE_TEXT,
            ActionKind.ADJUST_SLIDER -> {
                val targetId = actionMsg.targetElementId
                    ?: return ActionValidation.Blocked("missing_target_element")
                if (actionMsg.action == ActionKind.ADJUST_SLIDER &&
                    actionMsg.sliderPercent != null &&
                    actionMsg.sliderPercent !in 0..100
                ) {
                    return ActionValidation.Blocked("invalid_slider_percent")
                }
                if (universalSnapshot == null) {
                    return ActionValidation.Blocked("no_observation")
                }
                if (actionMsg.screenVersion != currentScreenRev) {
                    val drift = currentScreenRev - actionMsg.screenVersion
                    if (drift !in 0..2) {
                        return ActionValidation.Blocked("stale_screen_rev")
                    }
                }
                if (actionMsg.action == ActionKind.TYPE_TEXT) {
                    val text = actionMsg.text?.trim().orEmpty()
                    if (text.isEmpty()) return ActionValidation.Blocked("missing_text")
                    if (LocalPrivacyGuard.isSensitiveText(text)) {
                        return ActionValidation.Blocked("sensitive_text_blocked")
                    }
                }
                val el = universalSnapshot.observation.elements.firstOrNull { it.id == targetId }
                    ?: return ActionValidation.Blocked("element_not_found")
                if (!el.visible) return ActionValidation.Blocked("control_not_visible")
                if (!el.enabled) return ActionValidation.Blocked("control_disabled")
                if (el.sensitiveRedacted) return ActionValidation.Blocked("privacy_blocked")
                if (isCautionLabel(el.text) ||
                    isCautionLabel(el.contentDescription) ||
                    isCautionResourceId(el.resourceId)
                ) {
                    return ActionValidation.Blocked("caution_confirmation_required")
                }
                val bounds = universalSnapshot.localBoundsMap[targetId]
                    ?: return ActionValidation.Blocked("missing_bounds")
                if (!bounds.isNonEmpty) return ActionValidation.Blocked("empty_bounds")
                val intersects = bounds.right > displayLeft &&
                    bounds.left < displayRight &&
                    bounds.bottom > displayTop &&
                    bounds.top < displayBottom
                if (!intersects) return ActionValidation.Blocked("bounds_offscreen")
                val label = el.text?.takeIf { it.isNotBlank() }
                    ?: el.contentDescription?.takeIf { it.isNotBlank() }
                    ?: actionMsg.cueLabel
                ActionValidation.Allowed(bounds = bounds, label = label)
            }
        }
    }
}
