package com.saathi.app.error

import com.saathi.app.protocol.ErrorCategory
import com.saathi.app.protocol.TypedErrorMessage

/**
 * Immutable typed error descriptor matching all 9 categories and 20 diagnostic codes
 * from `server/app/errors.py`.
 *
 * Guarantees warm, plain-language user copy — never stack traces, HTTP codes, or PII.
 */
data class SaathiError(
    val diagnosticCode: String,
    val category: ErrorCategory,
    val userMessage: String,
    val recoveryAction: String,
    val retryable: Boolean,
    val retryAfterMs: Int? = null,
    val targetUiState: String,
) {
    fun toWireMessage(): TypedErrorMessage = TypedErrorMessage(
        diagnosticCode = diagnosticCode,
        category = category,
        userMessage = userMessage,
        recoveryAction = recoveryAction,
        retryable = retryable,
        retryAfterMs = retryAfterMs,
        targetUiState = targetUiState,
    )
}

object SaathiErrorCatalog {

    private val REDACT_PATTERN = Regex(
        """(AIza[0-9A-Za-z_\-]{8,}|sk-[0-9A-Za-z_\-]{8,}|Bearer\s+\S+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})""",
        RegexOption.IGNORE_CASE,
    )

    private val CATALOG: Map<String, SaathiError> = listOf(
        SaathiError(
            diagnosticCode = "CONN_DROPPED",
            category = ErrorCategory.CONNECTIVITY,
            userMessage = "The live connection was interrupted.",
            recoveryAction = "Saathi is reconnecting automatically. Stay on this screen.",
            retryable = true,
            retryAfterMs = 1000,
            targetUiState = "RECONNECTING",
        ),
        SaathiError(
            diagnosticCode = "CONN_TIMEOUT",
            category = ErrorCategory.CONNECTIVITY,
            userMessage = "The connection took too long to respond.",
            recoveryAction = "Check your internet signal and tap Retry.",
            retryable = true,
            retryAfterMs = 2000,
            targetUiState = "RECONNECTING",
        ),
        SaathiError(
            diagnosticCode = "OFFLINE",
            category = ErrorCategory.CONNECTIVITY,
            userMessage = "You appear to be offline.",
            recoveryAction = "Reconnect to Wi-Fi or mobile data to resume live guidance.",
            retryable = true,
            retryAfterMs = 5000,
            targetUiState = "OFFLINE",
        ),
        SaathiError(
            diagnosticCode = "TARGET_NOT_FOUND",
            category = ErrorCategory.RECOVERABLE,
            userMessage = "Saathi could not find that control on the current screen.",
            recoveryAction = "Hold steady or tap Repeat so Saathi can check the updated screen.",
            retryable = true,
            retryAfterMs = 500,
            targetUiState = "WAITING_FOR_USER",
        ),
        SaathiError(
            diagnosticCode = "SCREEN_SHARE_STOPPED",
            category = ErrorCategory.USER_ACTION_REQUIRED,
            userMessage = "Screen guidance stopped because screen access paused.",
            recoveryAction = "Return to the app or re-enable Saathi screen guidance to continue.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "PAUSED",
        ),
        SaathiError(
            diagnosticCode = "PRIVACY_BLOCKED",
            category = ErrorCategory.SAFETY,
            userMessage = "Guidance is paused on this private screen.",
            recoveryAction = "Complete this private step yourself, then tap Resume when ready.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "PRIVACY_RESTRICTED",
        ),
        SaathiError(
            diagnosticCode = "PRIVACY_PIN_OTP",
            category = ErrorCategory.SAFETY,
            userMessage = "Guidance paused to protect your PIN, password, or OTP.",
            recoveryAction = "Enter it privately. Saathi never reads or stores credentials.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "PRIVACY_RESTRICTED",
        ),
        SaathiError(
            diagnosticCode = "AUTH_EXPIRED",
            category = ErrorCategory.AUTHENTICATION,
            userMessage = "Your session authorization has expired.",
            recoveryAction = "Start a new Saathi session to continue.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "FAILED",
        ),
        SaathiError(
            diagnosticCode = "AUTH_INVALID",
            category = ErrorCategory.AUTHENTICATION,
            userMessage = "Saathi could not verify this session right now.",
            recoveryAction = "Please restart Saathi or check caregiver setup.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "FAILED",
        ),
        SaathiError(
            diagnosticCode = "QUOTA_EXCEEDED",
            category = ErrorCategory.MODEL,
            userMessage = "Live AI capacity is temporarily reached.",
            recoveryAction = "Saathi is switching to simple guided help when available.",
            retryable = true,
            retryAfterMs = 30000,
            targetUiState = "CONNECTED",
        ),
        SaathiError(
            diagnosticCode = "MODEL_UNAVAILABLE",
            category = ErrorCategory.MODEL,
            userMessage = "The live voice assistant is temporarily unavailable.",
            recoveryAction = "Wait a moment and retry, or continue in guided mode.",
            retryable = true,
            retryAfterMs = 5000,
            targetUiState = "RECONNECTING",
        ),
        SaathiError(
            diagnosticCode = "STALE_SCREEN",
            category = ErrorCategory.RETRYABLE,
            userMessage = "The screen changed before the last hint could be shown.",
            recoveryAction = "Saathi is refreshing guidance for your current screen.",
            retryable = true,
            retryAfterMs = 250,
            targetUiState = "PROCESSING",
        ),
        SaathiError(
            diagnosticCode = "MIC_DENIED",
            category = ErrorCategory.PERMISSION,
            userMessage = "Microphone access is turned off.",
            recoveryAction = "Enable microphone permission in Settings or type your question instead.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "WAITING_FOR_USER",
        ),
        SaathiError(
            diagnosticCode = "A11Y_REVOKED",
            category = ErrorCategory.PERMISSION,
            userMessage = "Accessibility guidance permission is turned off.",
            recoveryAction = "Turn on Saathi Accessibility Service in Android Settings to highlight controls.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "PAUSED",
        ),
        SaathiError(
            diagnosticCode = "RATE_LIMITED",
            category = ErrorCategory.RETRYABLE,
            userMessage = "Too many requests were sent in a short time.",
            recoveryAction = "Pause for a few seconds, then try again.",
            retryable = true,
            retryAfterMs = 10000,
            targetUiState = "PAUSED",
        ),
        SaathiError(
            diagnosticCode = "MAX_SESSIONS",
            category = ErrorCategory.RETRYABLE,
            userMessage = "Saathi is currently busy helping others.",
            recoveryAction = "Please wait a moment and try again.",
            retryable = true,
            retryAfterMs = 15000,
            targetUiState = "FAILED",
        ),
        SaathiError(
            diagnosticCode = "DUPLICATE_SESSION",
            category = ErrorCategory.USER_ACTION_REQUIRED,
            userMessage = "Another Saathi session is already active for this device.",
            recoveryAction = "Close the other session or tap Resume Here.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "PAUSED",
        ),
        SaathiError(
            diagnosticCode = "INVALID_PAYLOAD",
            category = ErrorCategory.RECOVERABLE,
            userMessage = "Saathi received an unexpected message format.",
            recoveryAction = "Refresh the screen or update the app if this keeps happening.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "CONNECTED",
        ),
        SaathiError(
            diagnosticCode = "SAFETY_REFUSED",
            category = ErrorCategory.SAFETY,
            userMessage = "Saathi cannot assist with this action for safety reasons.",
            recoveryAction = "Ask for help with a safe, supported step instead.",
            retryable = false,
            retryAfterMs = null,
            targetUiState = "WAITING_FOR_USER",
        ),
        SaathiError(
            diagnosticCode = "INTERNAL_ERROR",
            category = ErrorCategory.FATAL,
            userMessage = "Something unexpected went wrong.",
            recoveryAction = "Restart your session. If it continues, try again shortly.",
            retryable = true,
            retryAfterMs = 3000,
            targetUiState = "FAILED",
        ),
    ).associateBy { it.diagnosticCode }

    fun allCodes(): Set<String> = CATALOG.keys

    fun fromCode(code: String, overrideMessage: String? = null): SaathiError {
        val base = CATALOG[code] ?: CATALOG.getValue("INTERNAL_ERROR")
        val sanitized = overrideMessage?.let { sanitizeUserText(it) }
        return if (!sanitized.isNullOrBlank()) {
            base.copy(userMessage = sanitized)
        } else {
            base
        }
    }

    fun fromWireMessage(msg: TypedErrorMessage): SaathiError {
        val known = CATALOG[msg.diagnosticCode]
        return SaathiError(
            diagnosticCode = if (known != null) msg.diagnosticCode else "INTERNAL_ERROR",
            category = msg.category,
            userMessage = sanitizeUserText(msg.userMessage).ifBlank {
                known?.userMessage ?: CATALOG.getValue("INTERNAL_ERROR").userMessage
            },
            recoveryAction = sanitizeUserText(msg.recoveryAction).ifBlank {
                known?.recoveryAction ?: CATALOG.getValue("INTERNAL_ERROR").recoveryAction
            },
            retryable = msg.retryable,
            retryAfterMs = msg.retryAfterMs?.takeIf { it >= 0 } ?: known?.retryAfterMs,
            targetUiState = msg.targetUiState.ifBlank {
                known?.targetUiState ?: "FAILED"
            },
        )
    }

    fun sanitizeUserText(raw: String, maxLen: Int = 320): String {
        val cleaned = raw
            .replace("\r", " ")
            .replace("\n", " ")
            .replace("\u0000", "")
            .trim()
        val redacted = REDACT_PATTERN.replace(cleaned, "[REDACTED]")
        return if (redacted.length > maxLen) redacted.take(maxLen) else redacted
    }
}
