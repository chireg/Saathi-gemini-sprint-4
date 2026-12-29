package com.saathi.app

import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.PauseReason
import com.saathi.app.session.SaathiSessionState
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class SaathiSessionStateTest {

    @Test
    fun freshSessionStartClearsStalePausedReason() {
        SaathiSessionState.setSessionActive(true)
        SaathiSessionState.setPaused(PauseReason.SCREEN_LOCKED)
        assertEquals(PauseReason.SCREEN_LOCKED, SaathiSessionState.pausedReason.value)

        // Starting a fresh guidance session must always clear stale pause state.
        SaathiSessionState.setSessionActive(true)
        assertTrue(SaathiSessionState.sessionActive.value)
        assertNull(SaathiSessionState.pausedReason.value)

        // Cleanup shared singleton state after test.
        SaathiSessionState.setSessionActive(false)
        assertNull(SaathiSessionState.pausedReason.value)
    }

    @Test
    fun selectedLocalePersistsAcrossResetRevisions() {
        val original = SaathiSessionState.locale.value
        try {
            SaathiSessionState.setLocale("hi-IN")
            assertEquals("hi-IN", SaathiSessionState.locale.value)

            SaathiSessionState.resetRevisions()
            assertEquals("hi-IN", SaathiSessionState.locale.value)
        } finally {
            SaathiSessionState.setLocale(original)
        }
    }

    @Test
    fun activeTaskIntentRejectsSensitiveTextAndCancelHandlerFires() {
        SaathiSessionState.setSessionActive(true)
        try {
            SaathiSessionState.setActiveTaskIntent("Walking directions from India Gate to Connaught Place")
            assertEquals(
                "Walking directions from India Gate to Connaught Place",
                SaathiSessionState.activeTaskIntent.value,
            )

            // Sensitive text (OTP/PIN/password) must never overwrite or enter activeTaskIntent.
            SaathiSessionState.setActiveTaskIntent("My OTP is 123456")
            assertEquals(
                "Walking directions from India Gate to Connaught Place",
                SaathiSessionState.activeTaskIntent.value,
            )

            var cancelledReason: String? = null
            SaathiSessionState.cancelPendingActionsHandler = { reason -> cancelledReason = reason }
            SaathiSessionState.inFlightAutoAction.set(true)
            SaathiSessionState.hadUncertainActionOnDisconnect.set(true)
            SaathiSessionState.cancelPendingActionsHandler?.invoke("connection_lost")
            assertEquals("connection_lost", cancelledReason)
            assertTrue(SaathiSessionState.hadUncertainActionOnDisconnect.get())
        } finally {
            SaathiSessionState.cancelPendingActionsHandler = null
            SaathiSessionState.setSessionActive(false)
            assertNull(SaathiSessionState.activeTaskIntent.value)
            assertTrue(!SaathiSessionState.hadUncertainActionOnDisconnect.get())
        }
    }

    @Test
    fun smartSleepPreservesGoalStepsDownAutoAndCancelsPendingActions() {
        SaathiSessionState.setSessionActive(true)
        var cancelledReason: String? = null
        try {
            SaathiSessionState.cancelPendingActionsHandler = { reason -> cancelledReason = reason }
            SaathiSessionState.setExecutionMode(ExecutionMode.AUTO)
            SaathiSessionState.setActiveTaskIntent("Walking directions from India Gate to Connaught Place")
            SaathiSessionState.inFlightAutoAction.set(true)
            SaathiSessionState.setActiveActionLabel("Tapping Directions")

            SaathiSessionState.enterSmartSleep()

            assertTrue(SaathiSessionState.sessionActive.value)
            assertEquals(PauseReason.SCREEN_LOCKED, SaathiSessionState.pausedReason.value)
            assertEquals("screen_locked", cancelledReason)
            assertEquals(ExecutionMode.GUIDE, SaathiSessionState.executionMode.value)
            assertTrue(SaathiSessionState.hadUncertainActionOnDisconnect.get())
            assertTrue(!SaathiSessionState.inFlightAutoAction.get())
            assertNull(SaathiSessionState.activeActionLabel.value)
            assertEquals(
                "Walking directions from India Gate to Connaught Place",
                SaathiSessionState.activeTaskIntent.value,
            )
        } finally {
            SaathiSessionState.cancelPendingActionsHandler = null
            SaathiSessionState.setExecutionMode(ExecutionMode.GUIDE)
            SaathiSessionState.setSessionActive(false)
        }
    }

    @Test
    fun smartSleepKeepsAutoModeWhenNoActionInFlight() {
        SaathiSessionState.setSessionActive(true)
        var cancelledReason: String? = null
        try {
            SaathiSessionState.cancelPendingActionsHandler = { reason -> cancelledReason = reason }
            SaathiSessionState.setExecutionMode(ExecutionMode.AUTO)
            SaathiSessionState.setActiveTaskIntent("Walking directions from India Gate to Connaught Place")
            SaathiSessionState.inFlightAutoAction.set(false)
            SaathiSessionState.hadUncertainActionOnDisconnect.set(false)

            SaathiSessionState.enterSmartSleep()

            assertTrue(SaathiSessionState.sessionActive.value)
            assertEquals(PauseReason.SCREEN_LOCKED, SaathiSessionState.pausedReason.value)
            assertEquals("screen_locked", cancelledReason)
            assertEquals(ExecutionMode.AUTO, SaathiSessionState.executionMode.value)
            assertTrue(!SaathiSessionState.hadUncertainActionOnDisconnect.get())
            assertEquals(
                "Walking directions from India Gate to Connaught Place",
                SaathiSessionState.activeTaskIntent.value,
            )
        } finally {
            SaathiSessionState.cancelPendingActionsHandler = null
            SaathiSessionState.setExecutionMode(ExecutionMode.GUIDE)
            SaathiSessionState.setSessionActive(false)
        }
    }
}
