package com.saathi.app

import android.app.Application
import androidx.appcompat.app.AppCompatDelegate
import com.saathi.app.settings.SaathiPreferences

/**
 * Application entry point that applies the persisted theme mode before any Activity
 * launches, preventing a startup light/dark theme flash.
 */
class SaathiApplication : Application() {
    override fun onCreate() {
        super.onCreate()
        val nightMode = when (SaathiPreferences(this).themeMode) {
            SaathiPreferences.THEME_LIGHT -> AppCompatDelegate.MODE_NIGHT_NO
            SaathiPreferences.THEME_DARK -> AppCompatDelegate.MODE_NIGHT_YES
            else -> AppCompatDelegate.MODE_NIGHT_FOLLOW_SYSTEM
        }
        AppCompatDelegate.setDefaultNightMode(nightMode)
    }
}
