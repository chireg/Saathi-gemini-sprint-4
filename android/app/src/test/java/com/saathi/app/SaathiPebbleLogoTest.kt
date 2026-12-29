package com.saathi.app

import com.saathi.app.ui.SaathiPebbleLogoView.LogoState
import com.saathi.app.ui.SaathiPebbleLogoView.PebbleMotionCurves
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SaathiPebbleLogoTest {

    @Test
    fun splashRibbonDrawsSmoothlyAndSettlesImmediatelyUnderReducedMotion() {
        assertEquals(0f, PebbleMotionCurves.splashRibbonFraction(0L, reducedMotion = false), 0.001f)
        val mid = PebbleMotionCurves.splashRibbonFraction(475L, reducedMotion = false)
        assertTrue("Expected ribbon mid-progress in (0, 1), got $mid", mid > 0f && mid < 1f)
        assertEquals(1f, PebbleMotionCurves.splashRibbonFraction(950L, reducedMotion = false), 0.001f)
        assertEquals(1f, PebbleMotionCurves.splashRibbonFraction(1500L, reducedMotion = false), 0.001f)
        assertEquals(1f, PebbleMotionCurves.splashRibbonFraction(0L, reducedMotion = true), 0.001f)
    }

    @Test
    fun splashAmberBloomDelaysOvershootsAndSettlesCleanly() {
        val (preScale, preAlpha) = PebbleMotionCurves.splashAmberScale(300L, reducedMotion = false)
        assertEquals(0.2f, preScale, 0.001f)
        assertEquals(0f, preAlpha, 0.001f)

        val (peakScale, peakAlpha) = PebbleMotionCurves.splashAmberScale(520L + 357L, reducedMotion = false)
        assertTrue("Expected amber bloom overshoot > 1f, got $peakScale", peakScale > 1f)
        assertTrue("Expected visible alpha, got $peakAlpha", peakAlpha > 0.9f)

        val (endScale, endAlpha) = PebbleMotionCurves.splashAmberScale(1100L, reducedMotion = false)
        assertEquals(1f, endScale, 0.001f)
        assertEquals(1f, endAlpha, 0.001f)

        val (rmScale, rmAlpha) = PebbleMotionCurves.splashAmberScale(0L, reducedMotion = true)
        assertEquals(1f, rmScale, 0.001f)
        assertEquals(1f, rmAlpha, 0.001f)
    }

    @Test
    fun glossSheenSweepsDuringActiveWindowAndHidesWhenReduced() {
        val (xMid, alphaMid) = PebbleMotionCurves.sheenProgress(
            elapsedMs = 1120L, // 20% of 5600ms header cycle
            periodMs = PebbleMotionCurves.HEADER_SHEEN_PERIOD_MS,
            delayMs = 0L,
            reducedMotion = false,
        )
        assertTrue("Expected sheen traversing tile, got x=$xMid", xMid > -12f && xMid < 96f)
        assertEquals(1f, alphaMid, 0.001f)

        val (_, alphaRest) = PebbleMotionCurves.sheenProgress(
            elapsedMs = 4000L, // resting tail
            periodMs = PebbleMotionCurves.HEADER_SHEEN_PERIOD_MS,
            delayMs = 0L,
            reducedMotion = false,
        )
        assertEquals(0f, alphaRest, 0.001f)

        val (_, alphaReduced) = PebbleMotionCurves.sheenProgress(
            elapsedMs = 1120L,
            periodMs = PebbleMotionCurves.HEADER_SHEEN_PERIOD_MS,
            delayMs = 0L,
            reducedMotion = true,
        )
        assertEquals(0f, alphaReduced, 0.001f)
    }

    @Test
    fun listeningEchoPulsesAndSpeakingAmberCadencePeaksAboveOnePointTwo() {
        val echoLow = PebbleMotionCurves.echoAlpha(0L, LogoState.LISTENING, reducedMotion = false)
        val echoHigh = PebbleMotionCurves.echoAlpha(900L, LogoState.LISTENING, reducedMotion = false)
        assertEquals(0.35f, echoLow, 0.01f)
        assertEquals(0.95f, echoHigh, 0.01f)
        assertEquals(0.45f, PebbleMotionCurves.echoAlpha(900L, LogoState.IDLE, reducedMotion = false), 0.001f)

        var peakSpeak = 0f
        for (t in 0L..1500L step 30L) {
            peakSpeak = maxOf(peakSpeak, PebbleMotionCurves.amberDotScale(t, LogoState.SPEAKING, reducedMotion = false))
        }
        assertTrue("Expected speaking cadence peak > 1.2f, got $peakSpeak", peakSpeak > 1.2f)
        assertEquals(1f, PebbleMotionCurves.amberDotScale(270L, LogoState.SPEAKING, reducedMotion = true), 0.001f)
    }

    @Test
    fun completedNodAnimatesAndSettlesToIdentity() {
        val (midY, midRot, midScale) = PebbleMotionCurves.completedNodTransform(550L, reducedMotion = false)
        assertTrue("Expected nod vertical movement, got y=$midY", midY != 0f)
        assertTrue("Expected nod rotation, got rot=$midRot", midRot != 0f)
        assertTrue("Expected nod scale bump, got scale=$midScale", midScale != 1f)

        assertEquals(Triple(0f, 0f, 1f), PebbleMotionCurves.completedNodTransform(950L, reducedMotion = false))
        assertEquals(Triple(0f, 0f, 1f), PebbleMotionCurves.completedNodTransform(400L, reducedMotion = true))
    }
}
