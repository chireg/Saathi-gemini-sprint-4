package com.saathi.app.ui

import android.content.Context
import android.content.res.Configuration
import android.provider.Settings
import android.view.View
import android.view.Window
import androidx.appcompat.app.AppCompatDelegate
import androidx.core.view.ViewCompat
import androidx.core.view.WindowInsetsControllerCompat
import com.saathi.app.R

enum class ThemeMode(val key: String) {
    SYSTEM("system"),
    LIGHT("light"),
    DARK("dark"),
    ;

    companion object {
        fun fromKey(raw: String?): ThemeMode =
            entries.firstOrNull { it.key.equals(raw, ignoreCase = true) } ?: SYSTEM
    }
}

enum class SpeechPace(val key: String, val rate: Float) {
    SLOW("slow", 0.75f),
    NORMAL("normal", 1.00f),
    BRISK("brisk", 1.30f),
    ;

    companion object {
        fun fromKey(raw: String?): SpeechPace =
            entries.firstOrNull { it.key.equals(raw, ignoreCase = true) } ?: NORMAL

        fun fromRate(rate: Float): SpeechPace = when {
            rate < 0.88f -> SLOW
            rate > 1.15f -> BRISK
            else -> NORMAL
        }
    }
}

data class VoicePreset(
    val id: String,
    val nameRes: Int,
    val descRes: Int,
    val pitch: Float,
    val rateMultiplier: Float,
)

object VoiceCatalog {
    const val DEFAULT_VOICE_ID = "Fola"

    val presets: List<VoicePreset> = listOf(
        VoicePreset("Fola", R.string.voice_fola_name, R.string.voice_fola_desc, pitch = 1.00f, rateMultiplier = 1.00f),
        VoicePreset("Kavi", R.string.voice_kavi_name, R.string.voice_kavi_desc, pitch = 0.90f, rateMultiplier = 0.92f),
        VoicePreset("Meera", R.string.voice_meera_name, R.string.voice_meera_desc, pitch = 1.12f, rateMultiplier = 1.04f),
        VoicePreset("Aarav", R.string.voice_aarav_name, R.string.voice_aarav_desc, pitch = 0.84f, rateMultiplier = 0.96f),
    )

    fun byId(id: String?): VoicePreset =
        presets.firstOrNull { it.id.equals(id, ignoreCase = true) } ?: presets.first()
}

/**
 * Accessibility, motion, theme, system-bar appearance, and plain-language error helpers
 * shared by all screens and the floating overlay.
 */
object AccessibilityHelpers {

    fun isSystemReducedMotion(context: Context): Boolean {
        return try {
            val scale = Settings.Global.getFloat(
                context.contentResolver,
                Settings.Global.ANIMATOR_DURATION_SCALE,
                1.0f,
            )
            scale <= 0.01f
        } catch (_: RuntimeException) {
            false
        }
    }

    fun isReducedMotionEnabled(context: Context, userPreference: Boolean): Boolean {
        return userPreference || isSystemReducedMotion(context)
    }

    fun toNightMode(mode: ThemeMode): Int = when (mode) {
        ThemeMode.LIGHT -> AppCompatDelegate.MODE_NIGHT_NO
        ThemeMode.DARK -> AppCompatDelegate.MODE_NIGHT_YES
        ThemeMode.SYSTEM -> AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM
    }

    fun applyThemeMode(mode: ThemeMode) {
        AppCompatDelegate.setDefaultNightMode(toNightMode(mode))
    }

    fun syncSystemBarAppearance(window: Window, rootView: View) {
        val isDark = (rootView.resources.configuration.uiMode and Configuration.UI_MODE_NIGHT_MASK) ==
            Configuration.UI_MODE_NIGHT_YES
        WindowInsetsControllerCompat(window, rootView).apply {
            isAppearanceLightStatusBars = !isDark
            isAppearanceLightNavigationBars = !isDark
        }
    }

    fun announce(view: View?, text: CharSequence?) {
        if (view == null || text.isNullOrBlank()) return
        view.accessibilityLiveRegion = View.ACCESSIBILITY_LIVE_REGION_POLITE
        ViewCompat.setAccessibilityPaneTitle(view, text)
    }

    /**
     * Converts any raw internal/network error string into calm, human-friendly text.
     * Strips stack traces, URLs, HTTP codes, model identifiers, and raw enum tokens.
     */
    fun toFriendlyError(context: Context, raw: String?): String {
        val text = raw?.trim().orEmpty()
        if (text.isEmpty()) return context.getString(R.string.error_body_default)
        val lower = text.lowercase()
        return when {
            lower.contains("mic") || lower.contains("record_audio") || lower.contains("microphone") ->
                context.getString(R.string.error_mic_denied_fallback)
            lower.contains("permission") || lower.contains("accessibility") || lower.contains("a11y") ->
                context.getString(R.string.error_permission_friendly)
            lower.contains("ws://") || lower.contains("wss://") ->
                context.getString(R.string.error_invalid_ws_url)
            lower.contains("clock") && lower.contains("not installed") ->
                context.getString(R.string.error_clock_not_installed)
            lower.contains("connect") || lower.contains("socket") || lower.contains("timeout") ||
                lower.contains("network") || lower.contains("offline") || lower.contains("http") ||
                lower.contains("eof") || lower.contains("failed to reach") || lower.contains("dropped") ->
                context.getString(R.string.error_connection_friendly)
            lower.contains("exception") || lower.contains("stack") || lower.contains("nullpointer") ||
                lower.contains("gemini") || lower.contains("token") || lower.contains("quota") ||
                lower.contains("error_") || lower.contains("internal") || lower.length > 180 ->
                context.getString(R.string.error_body_default)
            else -> text
        }
    }
}
