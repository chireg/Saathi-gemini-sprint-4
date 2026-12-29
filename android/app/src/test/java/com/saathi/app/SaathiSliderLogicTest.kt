package com.saathi.app

import com.saathi.app.ui.SaathiSliderView
import org.junit.Assert.assertEquals
import org.junit.Test

class SaathiSliderLogicTest {

    @Test
    fun clamp_boundsAndInvalidInputs() {
        assertEquals(0.6f, SaathiSliderView.Math.clamp(0.2f, 0.6f, 1.5f), 1e-5f)
        assertEquals(1.5f, SaathiSliderView.Math.clamp(2.4f, 0.6f, 1.5f), 1e-5f)
        assertEquals(1.0f, SaathiSliderView.Math.clamp(1.0f, 0.6f, 1.5f), 1e-5f)
        assertEquals(0.6f, SaathiSliderView.Math.clamp(Float.NaN, 0.6f, 1.5f), 1e-5f)
        assertEquals(1.0f, SaathiSliderView.Math.clamp(2.0f, 1.0f, 1.0f), 1e-5f)
        assertEquals(1.0f, SaathiSliderView.Math.clamp(0.5f, 1.0f, 0.5f), 1e-5f)
        assertEquals(0f, SaathiSliderView.Math.clamp(1.0f, Float.NaN, 1.0f), 1e-5f)
    }

    @Test
    fun snap_roundsToNearestStepAndRespectsBounds() {
        assertEquals(0.75f, SaathiSliderView.Math.snap(0.76f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.80f, SaathiSliderView.Math.snap(0.78f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.00f, SaathiSliderView.Math.snap(1.02f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.30f, SaathiSliderView.Math.snap(1.29f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.60f, SaathiSliderView.Math.snap(0.10f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.50f, SaathiSliderView.Math.snap(2.50f, 0.6f, 1.5f, 0.05f), 1e-5f)
    }

    @Test
    fun snap_zeroOrNegativeStepIsContinuous() {
        assertEquals(0.937f, SaathiSliderView.Math.snap(0.937f, 0.6f, 1.5f, 0f), 1e-5f)
        assertEquals(1.123f, SaathiSliderView.Math.snap(1.123f, 0.6f, 1.5f, -0.1f), 1e-5f)
        assertEquals(0.6f, SaathiSliderView.Math.snap(0.3f, 0.6f, 1.5f, Float.NaN), 1e-5f)
    }

    @Test
    fun valueToFraction_mapsLinearlyAndSafely() {
        assertEquals(0f, SaathiSliderView.Math.valueToFraction(0.6f, 0.6f, 1.5f), 1e-5f)
        assertEquals(1f, SaathiSliderView.Math.valueToFraction(1.5f, 0.6f, 1.5f), 1e-5f)
        assertEquals(0.5f, SaathiSliderView.Math.valueToFraction(1.05f, 0.6f, 1.5f), 1e-5f)
        assertEquals(0f, SaathiSliderView.Math.valueToFraction(0.1f, 0.6f, 1.5f), 1e-5f)
        assertEquals(1f, SaathiSliderView.Math.valueToFraction(3.0f, 0.6f, 1.5f), 1e-5f)
        assertEquals(0f, SaathiSliderView.Math.valueToFraction(1.0f, 1.0f, 1.0f), 1e-5f)
        assertEquals(0f, SaathiSliderView.Math.valueToFraction(Float.NaN, 0.6f, 1.5f), 1e-5f)
    }

    @Test
    fun fractionToValue_mapsAndSnapsAccurately() {
        assertEquals(0.60f, SaathiSliderView.Math.fractionToValue(0f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.50f, SaathiSliderView.Math.fractionToValue(1f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.05f, SaathiSliderView.Math.fractionToValue(0.5f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.75f, SaathiSliderView.Math.fractionToValue(0.1667f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.30f, SaathiSliderView.Math.fractionToValue(0.7778f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.60f, SaathiSliderView.Math.fractionToValue(-0.5f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.50f, SaathiSliderView.Math.fractionToValue(1.8f, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.60f, SaathiSliderView.Math.fractionToValue(Float.NaN, 0.6f, 1.5f, 0.05f), 1e-5f)
    }

    @Test
    fun stepValue_incrementsDecrementsAndClamps() {
        assertEquals(1.05f, SaathiSliderView.Math.stepValue(1.00f, 1, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.95f, SaathiSliderView.Math.stepValue(1.00f, -1, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.50f, SaathiSliderView.Math.stepValue(1.50f, 1, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(0.60f, SaathiSliderView.Math.stepValue(0.60f, -1, 0.6f, 1.5f, 0.05f), 1e-5f)
        assertEquals(1.00f, SaathiSliderView.Math.stepValue(0.99f, 0, 0.6f, 1.5f, 0.05f), 1e-5f)
    }

    @Test
    fun stepValue_continuousFallbackUsesTwentiethOfRange() {
        assertEquals(0.55f, SaathiSliderView.Math.stepValue(0.50f, 1, 0.0f, 1.0f, 0.0f), 1e-5f)
        assertEquals(0.45f, SaathiSliderView.Math.stepValue(0.50f, -1, 0.0f, 1.0f, 0.0f), 1e-5f)
    }

    @Test
    fun roundTrip_allPresetStepsExact() {
        val min = 0.6f
        val max = 1.5f
        val step = 0.05f
        var v = min
        while (v <= max + 1e-4f) {
            val f = SaathiSliderView.Math.valueToFraction(v, min, max)
            val back = SaathiSliderView.Math.fractionToValue(f, min, max, step)
            assertEquals(v, back, 1e-4f)
            v += step
        }
    }
}
