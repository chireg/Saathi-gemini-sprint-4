package com.saathi.app.ui

import android.content.Context
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.settings.SaathiPreferences

/**
 * UI-typed facade delegating directly to [SaathiPreferences] (single source of truth,
 * including salted SHA-256 caregiver PIN hashing and caregiver-only server URL storage).
 */
object UiPreferences {

    fun loadExecutionMode(context: Context): ExecutionMode =
        if (SaathiPreferences(context).executionMode == SaathiPreferences.MODE_AUTO) {
            ExecutionMode.AUTO
        } else {
            ExecutionMode.GUIDE
        }

    fun saveExecutionMode(context: Context, mode: ExecutionMode) {
        SaathiPreferences(context).executionMode =
            if (mode == ExecutionMode.AUTO) SaathiPreferences.MODE_AUTO else SaathiPreferences.MODE_GUIDE
    }

    fun loadThemeMode(context: Context): ThemeMode =
        ThemeMode.fromKey(SaathiPreferences(context).themeMode)

    fun saveThemeMode(context: Context, mode: ThemeMode) {
        SaathiPreferences(context).themeMode = mode.key
    }

    fun loadReducedMotion(context: Context): Boolean =
        SaathiPreferences(context).reducedMotion

    fun saveReducedMotion(context: Context, enabled: Boolean) {
        SaathiPreferences(context).reducedMotion = enabled
    }

    fun loadVoiceId(context: Context): String =
        VoiceCatalog.byId(SaathiPreferences(context).voiceId).id

    fun saveVoiceId(context: Context, voiceId: String) {
        SaathiPreferences(context).voiceId = VoiceCatalog.byId(voiceId).id
    }

    fun loadSpeechRate(context: Context): Float =
        SaathiPreferences(context).speechRate.coerceIn(0.6f, 1.5f)

    fun saveSpeechRate(context: Context, rate: Float) {
        SaathiPreferences(context).speechRate = rate.coerceIn(0.6f, 1.5f)
    }

    fun isOnboardingCompleted(context: Context): Boolean =
        SaathiPreferences(context).onboardingCompleted

    fun setOnboardingCompleted(context: Context, completed: Boolean) {
        SaathiPreferences(context).onboardingCompleted = completed
    }

    fun isCaregiverPinEnabled(context: Context): Boolean =
        SaathiPreferences(context).caregiverPinEnabled

    fun verifyCaregiverPin(context: Context, pin: String): Boolean =
        SaathiPreferences(context).verifyCaregiverPin(pin)

    fun setCaregiverPin(context: Context, pin: String): Boolean =
        SaathiPreferences(context).setCaregiverPin(pin)

    fun loadServerWsUrl(context: Context): String =
        SaathiPreferences(context).serverWsUrl

    fun saveServerWsUrl(context: Context, url: String) {
        SaathiPreferences(context).serverWsUrl = url
    }

    fun loadSessionAuthToken(context: Context): String? =
        SaathiPreferences(context).sessionAuthToken

    fun saveSessionAuthToken(context: Context, token: String?) {
        SaathiPreferences(context).sessionAuthToken = token
    }

    fun loadTrustedPersonName(context: Context): String =
        SaathiPreferences(context).trustedPersonName

    fun saveTrustedPersonName(context: Context, name: String) {
        SaathiPreferences(context).trustedPersonName = name
    }

    fun loadTrustedPersonPhone(context: Context): String =
        SaathiPreferences(context).trustedPersonPhone

    fun saveTrustedPersonPhone(context: Context, phone: String) {
        SaathiPreferences(context).trustedPersonPhone = phone
    }
}
