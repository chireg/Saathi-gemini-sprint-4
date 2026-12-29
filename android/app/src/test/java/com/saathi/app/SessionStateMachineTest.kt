package com.saathi.app

import com.saathi.app.protocol.SessionPhase
import com.saathi.app.protocol.SessionStateMessage
import com.saathi.app.session.InvalidTransitionException
import com.saathi.app.session.SessionStateMachine
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class SessionStateMachineTest {

    @Test
    fun exposesExactly14CanonicalPhases() {
        assertEquals(14, SessionPhase.entries.size)
        assertEquals(14, SessionStateMachine.ALLOWED_TRANSITIONS.size)
    }

    @Test
    fun enforcesLegalLifecycleAndMonotonicSequence() {
        var now = 1000L
        val sm = SessionStateMachine(clockMs = { now })
        assertEquals(SessionPhase.IDLE, sm.currentPhase)
        assertEquals(0, sm.transitionSeq.value)

        assertTrue(sm.transition(SessionPhase.INITIALIZING, "start", strict = true))
        assertEquals(1, sm.transitionSeq.value)
        assertEquals(SessionPhase.IDLE, sm.previousPhase)

        now = 1500L
        assertTrue(sm.transition(SessionPhase.CONNECTING, "ws_open", strict = true))
        assertEquals(2, sm.transitionSeq.value)

        // Idempotent self-transition returns false and does not increment sequence.
        assertFalse(sm.transition(SessionPhase.CONNECTING, "noop", strict = true))
        assertEquals(2, sm.transitionSeq.value)

        assertTrue(sm.transition(SessionPhase.CONNECTED, "ready", strict = true))
        assertTrue(sm.transition(SessionPhase.LISTENING, "mic_on", strict = true))
        assertTrue(sm.transition(SessionPhase.PROCESSING, "intent", strict = true))
        assertTrue(sm.transition(SessionPhase.SPEAKING, "guidance", strict = true))
        assertTrue(sm.transition(SessionPhase.PRIVACY_RESTRICTED, "pin_otp_detected", strict = true))
        assertEquals(SessionPhase.PRIVACY_RESTRICTED, sm.currentPhase)

        val wire = sm.toWireMessage(playbackGen = 4)
        assertEquals(SessionPhase.PRIVACY_RESTRICTED, wire.phase)
        assertEquals("pin_otp_detected", wire.reason)
        assertEquals(4, wire.playbackGen)
        assertEquals(sm.transitionSeq.value, wire.transitionSeq)

        assertTrue(sm.transition(SessionPhase.TERMINATED, "stop", strict = true))
        assertTrue(sm.isTerminal)
        assertFalse(sm.canTransition(SessionPhase.IDLE))
    }

    @Test(expected = InvalidTransitionException::class)
    fun throwsOnIllegalTransitionInStrictMode() {
        val sm = SessionStateMachine()
        sm.transition(SessionPhase.SPEAKING, "jump_illegal", strict = true)
    }

    @Test
    fun serverStateCannotBypassLocalPrivacyLock() {
        val sm = SessionStateMachine()
        sm.transition(SessionPhase.INITIALIZING)
        sm.transition(SessionPhase.CONNECTED)
        sm.transition(SessionPhase.PRIVACY_RESTRICTED, "banking_payment_app")

        val attemptedBypass = SessionStateMessage(
            phase = SessionPhase.LISTENING,
            reason = "server_resume",
            transitionSeq = 99,
            playbackGen = 2,
        )
        assertFalse(sm.applyServerState(attemptedBypass))
        assertEquals(SessionPhase.PRIVACY_RESTRICTED, sm.currentPhase)
    }

    @Test
    fun timeoutWatchdogAndDuplicateSessionHelpersWork() {
        var now = 10_000L
        val sm = SessionStateMachine(clockMs = { now })
        sm.transition(SessionPhase.CONNECTING, "connecting")
        assertFalse(sm.isTimedOut(timeoutMs = 5_000L))

        now = 15_500L
        assertTrue(sm.isTimedOut(timeoutMs = 5_000L))

        assertTrue(sm.isDuplicateSessionActive(setOf("s1", "s2"), "s1"))
        assertFalse(sm.isDuplicateSessionActive(setOf("s1", "s2"), "s3"))
        assertFalse(sm.isDuplicateSessionActive(setOf("s1"), null))
    }
}
