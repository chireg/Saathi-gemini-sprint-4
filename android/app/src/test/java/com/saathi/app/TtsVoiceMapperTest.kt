package com.saathi.app

import com.saathi.app.audio.TtsVoiceMapper
import com.saathi.app.audio.VoiceCandidate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class TtsVoiceMapperTest {

    @Test
    fun effectiveRateAppliesPresetMultiplierForSlowNormalAndBrisk() {
        assertEquals(0.85f, TtsVoiceMapper.computeEffectiveRate(0.85f, "Fola"), 0.001f)
        assertEquals(1.00f, TtsVoiceMapper.computeEffectiveRate(1.00f, "Fola"), 0.001f)
        assertEquals(1.15f, TtsVoiceMapper.computeEffectiveRate(1.15f, "Fola"), 0.001f)

        assertEquals(0.85f * 0.92f, TtsVoiceMapper.computeEffectiveRate(0.85f, "Kavi"), 0.001f)
        assertEquals(1.00f * 1.04f, TtsVoiceMapper.computeEffectiveRate(1.00f, "Meera"), 0.001f)
        assertEquals(1.15f * 0.96f, TtsVoiceMapper.computeEffectiveRate(1.15f, "Aarav"), 0.001f)
    }

    @Test
    fun effectiveRateClampsAndHandlesNonFiniteOrNonPositiveValues() {
        assertEquals(0.60f, TtsVoiceMapper.computeEffectiveRate(0.20f, "Kavi"), 0.001f)
        assertEquals(1.60f, TtsVoiceMapper.computeEffectiveRate(2.50f, "Meera"), 0.001f)

        assertEquals(1.00f, TtsVoiceMapper.computeEffectiveRate(Float.NaN, "Fola"), 0.001f)
        assertEquals(0.92f, TtsVoiceMapper.computeEffectiveRate(Float.POSITIVE_INFINITY, "Kavi"), 0.001f)
        assertEquals(1.04f, TtsVoiceMapper.computeEffectiveRate(Float.NEGATIVE_INFINITY, "Meera"), 0.001f)
        assertEquals(0.96f, TtsVoiceMapper.computeEffectiveRate(0f, "Aarav"), 0.001f)
        assertEquals(1.00f, TtsVoiceMapper.computeEffectiveRate(-1.2f, "Fola"), 0.001f)
    }

    @Test
    fun pitchesAreDistinctAcrossAllPresetsAndUnknownFallsBackToFola() {
        val pitches = listOf("Fola", "Kavi", "Meera", "Aarav").map { TtsVoiceMapper.resolvePitch(it) }
        assertEquals(4, pitches.toSet().size)
        assertEquals(1.00f, TtsVoiceMapper.resolvePitch("Fola"), 0.001f)
        assertEquals(0.90f, TtsVoiceMapper.resolvePitch("Kavi"), 0.001f)
        assertEquals(1.12f, TtsVoiceMapper.resolvePitch("Meera"), 0.001f)
        assertEquals(0.84f, TtsVoiceMapper.resolvePitch("Aarav"), 0.001f)
        assertEquals(1.00f, TtsVoiceMapper.resolvePitch("unknown-voice"), 0.001f)
    }

    @Test
    fun resolvePitchIsCaseInsensitive() {
        assertEquals(1.12f, TtsVoiceMapper.resolvePitch("meera"), 0.001f)
        assertEquals(0.84f, TtsVoiceMapper.resolvePitch("AARAV"), 0.001f)
    }

    @Test
    fun selectVoiceNameHandlesEmptyNoMatchAndSingleCandidate() {
        assertNull(TtsVoiceMapper.selectVoiceName(emptyList(), "te-IN", "Fola"))

        val onlyHindi = listOf(VoiceCandidate("hi-in-voice-a", "hi", "IN"))
        assertNull(TtsVoiceMapper.selectVoiceName(onlyHindi, "te-IN", "Fola"))

        val singleTelugu = listOf(VoiceCandidate("te-in-voice-a", "te", "IN"))
        for (id in listOf("Fola", "Kavi", "Meera", "Aarav")) {
            assertEquals("te-in-voice-a", TtsVoiceMapper.selectVoiceName(singleTelugu, "te-IN", id))
        }
    }

    @Test
    fun selectVoiceNamePrefersDistinctGenderMatchesDeterministically() {
        val candidates = listOf(
            VoiceCandidate("en-in-male-2", "en", "IN"),
            VoiceCandidate("en-in-female-2", "en", "IN"),
            VoiceCandidate("en-in-male-1", "en", "IN"),
            VoiceCandidate("en-in-female-1", "en", "IN"),
        )
        val fola = TtsVoiceMapper.selectVoiceName(candidates, "en-IN", "Fola")
        val kavi = TtsVoiceMapper.selectVoiceName(candidates, "en-IN", "Kavi")
        val meera = TtsVoiceMapper.selectVoiceName(candidates, "en-IN", "Meera")
        val aarav = TtsVoiceMapper.selectVoiceName(candidates, "en-IN", "Aarav")

        assertEquals("en-in-female-1", fola)
        assertEquals("en-in-female-2", meera)
        assertEquals("en-in-male-1", kavi)
        assertEquals("en-in-male-2", aarav)
        assertEquals(4, setOf(fola, kavi, meera, aarav).size)

        // Determinism under different input ordering.
        val reversed = candidates.reversed()
        assertEquals(fola, TtsVoiceMapper.selectVoiceName(reversed, "en-IN", "Fola"))
        assertEquals(kavi, TtsVoiceMapper.selectVoiceName(reversed, "en-IN", "Kavi"))
        assertEquals(meera, TtsVoiceMapper.selectVoiceName(reversed, "en-IN", "Meera"))
        assertEquals(aarav, TtsVoiceMapper.selectVoiceName(reversed, "en-IN", "Aarav"))
    }

    @Test
    fun selectVoiceNameSpreadsAcrossNeutralCandidatesAndPrefersCountryAndLocal() {
        val neutral = listOf(
            VoiceCandidate("te-in-x-a", "te", "IN"),
            VoiceCandidate("te-in-x-b", "te", "IN"),
            VoiceCandidate("te-in-x-c", "te", "IN"),
            VoiceCandidate("te-in-x-d", "te", "IN"),
        )
        val chosen = listOf("Fola", "Kavi", "Meera", "Aarav").map {
            TtsVoiceMapper.selectVoiceName(neutral, "te-IN", it)
        }
        assertEquals(listOf("te-in-x-a", "te-in-x-b", "te-in-x-c", "te-in-x-d"), chosen)

        val mixedLocaleAndNetwork = listOf(
            VoiceCandidate("en-us-local", "en", "US", isNetworkConnectionRequired = false),
            VoiceCandidate("en-in-network", "en", "IN", isNetworkConnectionRequired = true),
            VoiceCandidate("en-in-local", "en", "IN", isNetworkConnectionRequired = false),
        )
        assertEquals("en-in-local", TtsVoiceMapper.selectVoiceName(mixedLocaleAndNetwork, "en-IN", "Fola"))

        val fallbackLangOnly = listOf(
            VoiceCandidate("en-gb-local", "en", "GB", isNetworkConnectionRequired = false),
        )
        assertTrue(TtsVoiceMapper.selectVoiceName(fallbackLangOnly, "en-IN", "Fola") == "en-gb-local")
    }
}
