package com.saathi.app

import com.saathi.app.languages.LanguageRegistry
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class LanguageRegistryTest {

    @Test
    fun exposesAllFifteenLocalesWithPriorityAndExperimentalFlags() {
        assertEquals(15, LanguageRegistry.supported.size)
        val locales = LanguageRegistry.supported.map { it.locale }.toSet()
        val expected = setOf(
            "te-IN", "hi-IN", "en-IN",
            "ta-IN", "kn-IN", "ml-IN", "mr-IN", "bn-IN", "gu-IN",
            "pa-IN", "ur-IN", "or-IN", "as-IN", "ne-NP", "sd-PK",
        )
        assertEquals(expected, locales)

        val priority = LanguageRegistry.supported.filter { it.priority }.map { it.locale }.toSet()
        assertEquals(setOf("te-IN", "hi-IN", "en-IN"), priority)

        val experimental = LanguageRegistry.supported.filter { it.voiceExperimental }
        assertEquals(12, experimental.size)
    }

    @Test
    fun everyLocaleHasNonEmptyOnboardingAndPermissionCopy() {
        for (entry in LanguageRegistry.supported) {
            val copy = entry.onboarding
            assertTrue("${entry.locale} welcomeTitle blank", copy.welcomeTitle.isNotBlank())
            assertTrue("${entry.locale} step1 blank", copy.step1LanguageTitle.isNotBlank())
            assertTrue("${entry.locale} step2 title blank", copy.step2AccessibilityTitle.isNotBlank())
            assertTrue("${entry.locale} step2 body blank", copy.step2AccessibilityBody.isNotBlank())
            assertTrue("${entry.locale} step3 title blank", copy.step3MicPrivacyTitle.isNotBlank())
            assertTrue("${entry.locale} step3 body blank", copy.step3MicPrivacyBody.isNotBlank())
            assertTrue("${entry.locale} listenLabel blank", copy.listenLabel.isNotBlank())
            assertTrue("${entry.locale} stopReadingLabel blank", copy.stopReadingLabel.isNotBlank())
        }
    }

    @Test
    fun marksUrduAndSindhiAsRtlOnly() {
        val rtlLocales = LanguageRegistry.supported.filter { it.isRtl }.map { it.locale }.toSet()
        assertEquals(setOf("ur-IN", "sd-PK"), rtlLocales)
        assertFalse(LanguageRegistry.byLocale("te-IN").isRtl)
        assertFalse(LanguageRegistry.byLocale("hi-IN").isRtl)
        assertFalse(LanguageRegistry.byLocale("en-IN").isRtl)
    }
}
