package com.saathi.app

import com.saathi.app.ui.HumanInterventionHelper
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class HumanInterventionHelperTest {

    @Test
    fun sanitizeAndBuildSummaryScrubsOtpEmailsAndLongNumbers() {
        val safe = HumanInterventionHelper.buildPrivacySafeSummary(
            goal = "Send order confirmation to alice@example.com for card 4111 2222 3333 4444",
            appLabel = "Shopping",
            lastStep = "Enter OTP 482913",
        )
        assertFalse(safe.contains("alice@example.com"))
        assertFalse(safe.contains("4111"))
        assertFalse(safe.contains("482913"))
        assertTrue(safe.contains("Shopping"))
    }

    @Test
    fun sanitizeRejectsSensitiveGoalWithoutLeakingText() {
        val scrubbed = HumanInterventionHelper.sanitizeTaskSummary("My banking password is secret")
        assertEquals("", scrubbed)
    }

    @Test
    fun dialAndSmsUrisNormalizePhoneSafely() {
        assertEquals("tel:+919876543210", HumanInterventionHelper.buildDialUriString("+91 98765-43210"))
        assertEquals("smsto:+919876543210", HumanInterventionHelper.buildSmsUriString("+91 (98765) 43210"))
        assertEquals("tel:", HumanInterventionHelper.buildDialUriString(""))
        assertEquals("smsto:", HumanInterventionHelper.buildSmsUriString("abc"))
    }
}
