package com.saathi.app.settings

import android.content.Context
import android.content.SharedPreferences
import com.saathi.app.languages.LanguageRegistry
import com.saathi.app.session.SaathiSessionState
import java.security.MessageDigest
import java.security.SecureRandom

/**
 * Safe SharedPreferences wrapper for caregiver & user accessibility settings.
 *
 * Strictly kept OUT of ordinary home screens — backend URL and PIN controls live
 * only inside protected caregiver setup.
 *
 * Security invariants:
 * - Never stores passwords, OTPs, transcripts, or screen content.
 * - Optional short-lived session auth token is stored locally only (never logged).
 * - Caregiver PIN (when enabled) is stored only as a salted SHA-256 hash.
 */
class SaathiPreferences(context: Context) {

    private val prefs: SharedPreferences =
        context.applicationContext.getSharedPreferences(PREFS_NAME, Context.MODE_PRIVATE)

    var locale: String
        get() {
            val saved = prefs.getString(KEY_LOCALE, LanguageRegistry.DEFAULT_LOCALE)
                ?: LanguageRegistry.DEFAULT_LOCALE
            return LanguageRegistry.byLocale(saved).locale
        }
        set(value) {
            val valid = LanguageRegistry.byLocale(value).locale
            prefs.edit().putString(KEY_LOCALE, valid).apply()
        }

    var voiceId: String
        get() = prefs.getString(KEY_VOICE_ID, DEFAULT_VOICE_ID)
            ?.takeIf { it.isNotBlank() && it.length <= 64 }
            ?: DEFAULT_VOICE_ID
        set(value) {
            val cleaned = value.trim().take(64).ifBlank { DEFAULT_VOICE_ID }
            prefs.edit().putString(KEY_VOICE_ID, cleaned).apply()
        }

    var speechRate: Float
        get() = prefs.getFloat(KEY_SPEECH_RATE, DEFAULT_SPEECH_RATE).coerceIn(MIN_SPEECH_RATE, MAX_SPEECH_RATE)
        set(value) {
            val clamped = if (value.isFinite()) value.coerceIn(MIN_SPEECH_RATE, MAX_SPEECH_RATE) else DEFAULT_SPEECH_RATE
            prefs.edit().putFloat(KEY_SPEECH_RATE, clamped).apply()
        }

    /**
     * Theme mode: `"system"`, `"light"`, or `"dark"`.
     */
    var themeMode: String
        get() {
            val saved = prefs.getString(KEY_THEME_MODE, THEME_SYSTEM) ?: THEME_SYSTEM
            return if (saved in VALID_THEME_MODES) saved else THEME_SYSTEM
        }
        set(value) {
            val valid = if (value in VALID_THEME_MODES) value else THEME_SYSTEM
            prefs.edit().putString(KEY_THEME_MODE, valid).apply()
        }

    /**
     * Execution mode: `"guide"` (default, read-only highlights) or `"auto"` (SkyLive hands-free).
     */
    var executionMode: String
        get() {
            val saved = prefs.getString(KEY_EXECUTION_MODE, MODE_GUIDE) ?: MODE_GUIDE
            return if (saved in VALID_EXECUTION_MODES) saved else MODE_GUIDE
        }
        set(value) {
            val valid = if (value in VALID_EXECUTION_MODES) value else MODE_GUIDE
            prefs.edit().putString(KEY_EXECUTION_MODE, valid).apply()
        }

    var reducedMotion: Boolean
        get() = prefs.getBoolean(KEY_REDUCED_MOTION, false)
        set(value) {
            prefs.edit().putBoolean(KEY_REDUCED_MOTION, value).apply()
        }

    var onboardingCompleted: Boolean
        get() = prefs.getBoolean(KEY_ONBOARDING_COMPLETED, false)
        set(value) {
            prefs.edit().putBoolean(KEY_ONBOARDING_COMPLETED, value).apply()
        }

    var caregiverPinEnabled: Boolean
        get() = prefs.getBoolean(KEY_CAREGIVER_PIN_ENABLED, false) && hasCaregiverPinHash()
        set(value) {
            prefs.edit().putBoolean(KEY_CAREGIVER_PIN_ENABLED, value).apply()
            if (!value) {
                clearCaregiverPin()
            }
        }

    /**
     * Local-only trusted person name for Human Intervention. Never logged or sent to cloud.
     */
    var trustedPersonName: String
        get() = prefs.getString(KEY_TRUSTED_PERSON_NAME, "")?.trim()?.take(64).orEmpty()
        set(value) {
            prefs.edit().putString(KEY_TRUSTED_PERSON_NAME, value.trim().take(64)).apply()
        }

    /**
     * Local-only trusted person phone number for system dialer/SMS handoff.
     * Never logged or sent to cloud.
     */
    var trustedPersonPhone: String
        get() = prefs.getString(KEY_TRUSTED_PERSON_PHONE, "")?.trim()?.take(32).orEmpty()
        set(value) {
            val cleaned = value.filter { it.isDigit() || it in "+- ()" }.trim().take(32)
            prefs.edit().putString(KEY_TRUSTED_PERSON_PHONE, cleaned).apply()
        }

    /**
     * Optional local-only session auth token for authenticated gateways.
     * Never logged; cleared on sign-out or auth expiry.
     */
    var sessionAuthToken: String?
        get() = prefs.getString(KEY_SESSION_AUTH_TOKEN, null)
            ?.trim()
            ?.takeIf { it.isNotEmpty() && '\r' !in it && '\n' !in it }
        set(value) {
            val cleaned = value?.trim()?.takeIf { it.isNotEmpty() && '\r' !in it && '\n' !in it }
            if (cleaned == null) {
                prefs.edit().remove(KEY_SESSION_AUTH_TOKEN).apply()
            } else {
                prefs.edit().putString(KEY_SESSION_AUTH_TOKEN, cleaned).apply()
            }
        }

    /**
     * Advanced caregiver-only WebSocket URL. Never shown on regular user screens.
     */
    var serverWsUrl: String
        get() = prefs.getString(KEY_SERVER_WS_URL, null)
            ?.trim()
            ?.takeIf { it.startsWith("ws://") || it.startsWith("wss://") }
            ?: SaathiSessionState.resolveDefaultWsUrl()
        set(value) {
            val trimmed = value.trim()
            if (trimmed.startsWith("ws://") || trimmed.startsWith("wss://")) {
                prefs.edit().putString(KEY_SERVER_WS_URL, trimmed).apply()
            }
        }

    fun setCaregiverPin(pin: String): Boolean {
        val cleaned = pin.trim()
        if (cleaned.length !in 4..8 || cleaned.any { !it.isDigit() }) {
            return false
        }
        val salt = ByteArray(16)
        SecureRandom().nextBytes(salt)
        val saltHex = salt.joinToString("") { "%02x".format(it) }
        val hashHex = sha256Hex("$saltHex:$cleaned")
        prefs.edit()
            .putString(KEY_CAREGIVER_PIN_SALT, saltHex)
            .putString(KEY_CAREGIVER_PIN_HASH, hashHex)
            .putBoolean(KEY_CAREGIVER_PIN_ENABLED, true)
            .apply()
        return true
    }

    fun verifyCaregiverPin(pin: String): Boolean {
        if (!caregiverPinEnabled) return true
        val saltHex = prefs.getString(KEY_CAREGIVER_PIN_SALT, null) ?: return false
        val expectedHash = prefs.getString(KEY_CAREGIVER_PIN_HASH, null) ?: return false
        val candidateHash = sha256Hex("$saltHex:${pin.trim()}")
        return MessageDigest.isEqual(
            expectedHash.toByteArray(Charsets.UTF_8),
            candidateHash.toByteArray(Charsets.UTF_8),
        )
    }

    fun clearCaregiverPin() {
        prefs.edit()
            .remove(KEY_CAREGIVER_PIN_SALT)
            .remove(KEY_CAREGIVER_PIN_HASH)
            .putBoolean(KEY_CAREGIVER_PIN_ENABLED, false)
            .apply()
    }

    private fun hasCaregiverPinHash(): Boolean =
        !prefs.getString(KEY_CAREGIVER_PIN_SALT, null).isNullOrBlank() &&
            !prefs.getString(KEY_CAREGIVER_PIN_HASH, null).isNullOrBlank()

    private fun sha256Hex(input: String): String {
        val digest = MessageDigest.getInstance("SHA-256")
            .digest(input.toByteArray(Charsets.UTF_8))
        return digest.joinToString("") { "%02x".format(it) }
    }

    companion object {
        private const val PREFS_NAME = "saathi_prefs"
        private const val KEY_LOCALE = "locale"
        private const val KEY_VOICE_ID = "voice_id"
        private const val KEY_SPEECH_RATE = "speech_rate"
        private const val KEY_THEME_MODE = "theme_mode"
        private const val KEY_EXECUTION_MODE = "execution_mode"
        private const val KEY_REDUCED_MOTION = "reduced_motion"
        private const val KEY_ONBOARDING_COMPLETED = "onboarding_completed"
        private const val KEY_CAREGIVER_PIN_ENABLED = "caregiver_pin_enabled"
        private const val KEY_CAREGIVER_PIN_SALT = "caregiver_pin_salt"
        private const val KEY_CAREGIVER_PIN_HASH = "caregiver_pin_hash"
        private const val KEY_SERVER_WS_URL = "server_ws_url"
        private const val KEY_SESSION_AUTH_TOKEN = "session_auth_token"
        private const val KEY_TRUSTED_PERSON_NAME = "trusted_person_name"
        private const val KEY_TRUSTED_PERSON_PHONE = "trusted_person_phone"

        const val DEFAULT_VOICE_ID = "Fola"
        const val DEFAULT_SPEECH_RATE = 1.0f
        const val MIN_SPEECH_RATE = 0.5f
        const val MAX_SPEECH_RATE = 2.0f

        const val THEME_SYSTEM = "system"
        const val THEME_LIGHT = "light"
        const val THEME_DARK = "dark"
        val VALID_THEME_MODES: Set<String> = setOf(THEME_SYSTEM, THEME_LIGHT, THEME_DARK)

        const val MODE_GUIDE = "guide"
        const val MODE_AUTO = "auto"
        val VALID_EXECUTION_MODES: Set<String> = setOf(MODE_GUIDE, MODE_AUTO)
    }
}
