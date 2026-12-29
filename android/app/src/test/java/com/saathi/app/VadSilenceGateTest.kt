package com.saathi.app

import com.saathi.app.audio.VadDecision
import com.saathi.app.audio.VadSilenceGate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class VadSilenceGateTest {

    private fun pcmFrame(sampleValue: Short, sampleCount: Int = 320): ByteArray {
        val bytes = ByteArray(sampleCount * 2)
        val lo = (sampleValue.toInt() and 0xFF).toByte()
        val hi = ((sampleValue.toInt() shr 8) and 0xFF).toByte()
        for (i in 0 until sampleCount) {
            bytes[i * 2] = lo
            bytes[i * 2 + 1] = hi
        }
        return bytes
    }

    @Test
    fun computesExactRmsForConstantPcm16LeFrame() {
        val gate = VadSilenceGate()
        assertEquals(0.0, gate.computeRms(pcmFrame(0)), 0.01)
        assertEquals(1200.0, gate.computeRms(pcmFrame(1200)), 0.01)
        assertEquals(1200.0, gate.computeRms(pcmFrame((-1200).toShort())), 0.01)
    }

    @Test
    fun suppressesPureSilenceAndQuietRoomNoiseWhilePassingSoftSpeech() {
        val gate = VadSilenceGate()
        assertFalse(gate.shouldTransmit(pcmFrame(0), nowMs = 1000L))
        assertFalse(gate.shouldTransmit(pcmFrame(100), nowMs = 1020L))
        // Soft natural speech (RMS=300 >= default 220.0) passes cleanly
        assertTrue(gate.shouldTransmit(pcmFrame(300), nowMs = 1040L))
    }

    @Test
    fun transmitsSpeechMaintains280MsHangoverAndEmitsSingleSilenceEdge() {
        val gate = VadSilenceGate()
        val speech = pcmFrame(1500)
        val silence = pcmFrame(40)

        assertEquals(VadDecision.SILENT, gate.evaluate(silence, nowMs = 1900L))
        assertEquals(VadDecision.SPEECH, gate.evaluate(speech, nowMs = 2000L))
        // Still within 280 ms hangover
        assertEquals(VadDecision.SPEECH, gate.evaluate(silence, nowMs = 2150L))
        assertEquals(VadDecision.SPEECH, gate.evaluate(silence, nowMs = 2280L))
        // Hangover expired (> 280 ms) -> fires SILENCE_EDGE ONCE, then SILENT
        assertEquals(VadDecision.SILENCE_EDGE, gate.evaluate(silence, nowMs = 2281L))
        assertEquals(VadDecision.SILENT, gate.evaluate(silence, nowMs = 2300L))
    }

    @Test
    fun resetClearsHangoverImmediately() {
        val gate = VadSilenceGate()
        assertTrue(gate.shouldTransmit(pcmFrame(1500), nowMs = 3000L))
        gate.reset()
        assertFalse(gate.shouldTransmit(pcmFrame(0), nowMs = 3100L))
    }

    @Test
    fun thresholdMultiplierSuppressesLoudspeakerEchoWhileAllowingCloseSpeech() {
        val gate = VadSilenceGate()
        // During active loudspeaker playback (4x multiplier -> effective threshold 880.0):
        // Loudspeaker-level echo (RMS 400) is suppressed, while close-mic speech (RMS 1200) barges in.
        assertFalse(gate.shouldTransmit(pcmFrame(400), nowMs = 5000L, thresholdMultiplier = 4.0))
        assertTrue(gate.shouldTransmit(pcmFrame(1200), nowMs = 5020L, thresholdMultiplier = 4.0))
    }

    @Test
    fun holdsThrough500MsPauseWith750MsHangoverAndFiresSingleSilenceEdge() {
        val gate = VadSilenceGate(rmsThreshold = 150.0, hangoverMs = 750L)
        val speech = pcmFrame(900)
        val silence = pcmFrame(30)

        assertEquals(VadDecision.SPEECH, gate.evaluate(speech, nowMs = 1000L))
        // Mid-sentence 500 ms pause must stay in SPEECH (do not chop place names)
        assertEquals(VadDecision.SPEECH, gate.evaluate(silence, nowMs = 1500L))
        assertEquals(VadDecision.SPEECH, gate.evaluate(silence, nowMs = 1750L))
        // After >750 ms hangover, emit SILENCE_EDGE once and then SILENT
        assertEquals(VadDecision.SILENCE_EDGE, gate.evaluate(silence, nowMs = 1751L))
        assertEquals(VadDecision.SILENT, gate.evaluate(silence, nowMs = 1770L))
    }
}
