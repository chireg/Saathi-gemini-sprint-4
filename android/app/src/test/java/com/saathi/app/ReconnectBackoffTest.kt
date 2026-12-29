package com.saathi.app

import com.saathi.app.network.BackoffPolicy
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ReconnectBackoffTest {

    @Test
    fun exponentialBackoffScalesFrom1sTo16sCapWithZeroJitter() {
        val policy = BackoffPolicy(
            baseDelayMs = 1000L,
            maxDelayMs = 16000L,
            jitterRatio = 0.0,
            maxAttempts = 6,
        )
        assertEquals(1000L, policy.delayForAttempt(1))
        assertEquals(2000L, policy.delayForAttempt(2))
        assertEquals(4000L, policy.delayForAttempt(3))
        assertEquals(8000L, policy.delayForAttempt(4))
        assertEquals(16000L, policy.delayForAttempt(5))
        assertEquals(16000L, policy.delayForAttempt(6))
        assertNull(policy.delayForAttempt(7))
        assertNull(policy.delayForAttempt(0))
        assertFalse(policy.canRetry(0))
        assertTrue(policy.canRetry(1))
        assertTrue(policy.canRetry(6))
        assertFalse(policy.canRetry(7))
    }

    @Test
    fun jitterRemainsStrictlyBoundedWithinPolicyEnvelope() {
        val policy = BackoffPolicy(
            baseDelayMs = 1000L,
            maxDelayMs = 16000L,
            jitterRatio = 0.25,
            maxAttempts = 6,
        )
        val low = policy.delayForAttempt(3, randomUnit = 0.0)!!
        val mid = policy.delayForAttempt(3, randomUnit = 0.5)!!
        val high = policy.delayForAttempt(3, randomUnit = 1.0)!!
        assertEquals(3000L, low)
        assertEquals(4000L, mid)
        assertEquals(5000L, high)

        // Even at maximum attempt with maximum jitter, delay never exceeds maxDelayMs.
        val cappedHigh = policy.delayForAttempt(6, randomUnit = 1.0)
        assertNotNull(cappedHigh)
        assertTrue(cappedHigh!! <= 16000L)
        assertTrue(low >= 500L)
    }
}
