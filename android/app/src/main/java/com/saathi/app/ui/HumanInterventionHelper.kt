package com.saathi.app.ui

import android.content.Intent
import android.net.Uri
import com.saathi.app.privacy.LocalPrivacyGuard

/**
 * Privacy-safe helper for trusted-person Human Intervention.
 *
 * Security invariants:
 * - Never auto-dials (`ACTION_CALL`) or auto-sends SMS (`SmsManager`).
 * - Strictly opens system dialer (`ACTION_DIAL`) and system messaging app (`ACTION_SENDTO`)
 *   so the user remains in direct control of every outgoing communication.
 * - Scrubs OTPs, PINs, card/account numbers, emails, and sensitive keywords from the
 *   editable summary before pre-filling the message body.
 */
object HumanInterventionHelper {

    private val EMAIL_REGEX = Regex("[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\\.[A-Za-z]{2,}")
    private val LONG_DIGIT_RUN_REGEX = Regex("\\b(?:\\d[\\s-]?){4,}\\d?\\b")
    private val EXTRA_SPACES_REGEX = Regex("\\s+")

    fun sanitizeTaskSummary(raw: String?, maxLength: Int = 180): String {
        val cleaned = raw?.trim().orEmpty()
        if (cleaned.isEmpty()) return ""
        if (LocalPrivacyGuard.isSensitiveText(cleaned)) {
            return ""
        }
        val scrubbed = cleaned
            .replace(EMAIL_REGEX, "[removed]")
            .replace(LONG_DIGIT_RUN_REGEX, "[number]")
            .replace(EXTRA_SPACES_REGEX, " ")
            .trim()
        return scrubbed.take(maxLength).trim()
    }

    fun buildPrivacySafeSummary(
        goal: String?,
        appLabel: String?,
        lastStep: String? = null,
    ): String {
        val safeGoal = sanitizeTaskSummary(goal, maxLength = 120)
        val safeApp = sanitizeTaskSummary(appLabel, maxLength = 40)
        val safeStep = sanitizeTaskSummary(lastStep, maxLength = 80)

        val parts = mutableListOf<String>()
        if (safeGoal.isNotEmpty()) {
            parts.add("I need help with: $safeGoal")
        } else {
            parts.add("I need a little help on my phone")
        }
        if (safeApp.isNotEmpty()) {
            parts.add("in $safeApp")
        }
        val base = parts.joinToString(" ").trimEnd('.') + "."
        return if (safeStep.isNotEmpty()) {
            "$base Last step: $safeStep."
        } else {
            base
        }
    }

    fun normalizeDialNumber(phone: String): String {
        val trimmed = phone.trim()
        if (trimmed.isEmpty()) return ""
        val hasPlus = trimmed.startsWith("+")
        val digits = trimmed.filter { it.isDigit() }.take(20)
        if (digits.isEmpty()) return ""
        return if (hasPlus) "+$digits" else digits
    }

    fun buildDialUriString(phone: String): String {
        val normalized = normalizeDialNumber(phone)
        return "tel:$normalized"
    }

    fun buildSmsUriString(phone: String): String {
        val normalized = normalizeDialNumber(phone)
        return "smsto:$normalized"
    }

    fun buildDialIntent(phone: String): Intent =
        Intent(Intent.ACTION_DIAL, Uri.parse(buildDialUriString(phone)))

    fun buildSmsIntent(phone: String, messageBody: String): Intent =
        Intent(Intent.ACTION_SENDTO, Uri.parse(buildSmsUriString(phone))).apply {
            putExtra("sms_body", messageBody.take(400))
        }
}
