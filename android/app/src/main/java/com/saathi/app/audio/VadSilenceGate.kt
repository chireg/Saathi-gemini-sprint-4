package com.saathi.app.audio

import kotlin.math.sqrt

/**
 * Decision emitted per 20 ms PCM frame so callers can stream speech AND emit an explicit
 * end-of-utterance signal (`SILENCE_EDGE`) to prevent server VAD starvation.
 */
enum class VadDecision {
    SPEECH,
    SILENCE_EDGE,
    SILENT,
}

/**
 * Pure JVM Voice Activity Detection (VAD) silence gate for 16-bit signed LE mono PCM.
 *
 * Uses a responsive 280 ms hangover window so trailing syllables are preserved without
 * delaying end-of-turn responses, and emits [VadDecision.SILENCE_EDGE] once per utterance
 * when speech transitions to silence.
 */
class VadSilenceGate(
    private val rmsThreshold: Double = 220.0,
    private val hangoverMs: Long = 280L,
) {
    private var lastSpeechMs: Long = Long.MIN_VALUE
    private var inSpeech: Boolean = false

    fun computeRms(pcm16LeBytes: ByteArray, length: Int = pcm16LeBytes.size): Double {
        val sampleCount = (length.coerceAtMost(pcm16LeBytes.size)) / 2
        if (sampleCount <= 0) return 0.0
        var sumSq = 0.0
        var i = 0
        while (i + 1 < sampleCount * 2) {
            val lo = pcm16LeBytes[i].toInt() and 0xFF
            val hi = pcm16LeBytes[i + 1].toInt()
            val sample = (hi shl 8) or lo
            sumSq += sample.toDouble() * sample.toDouble()
            i += 2
        }
        return sqrt(sumSq / sampleCount.toDouble())
    }

    fun evaluate(
        pcm16LeBytes: ByteArray,
        length: Int = pcm16LeBytes.size,
        nowMs: Long = System.currentTimeMillis(),
        thresholdMultiplier: Double = 1.0,
    ): VadDecision {
        val rms = computeRms(pcm16LeBytes, length)
        val effectiveThreshold = rmsThreshold * thresholdMultiplier.coerceAtLeast(1.0)
        if (rms >= effectiveThreshold) {
            lastSpeechMs = nowMs
            inSpeech = true
            return VadDecision.SPEECH
        }
        if (lastSpeechMs != Long.MIN_VALUE && (nowMs - lastSpeechMs) in 0..hangoverMs) {
            return VadDecision.SPEECH
        }
        if (inSpeech) {
            inSpeech = false
            return VadDecision.SILENCE_EDGE
        }
        return VadDecision.SILENT
    }

    fun shouldTransmit(
        pcm16LeBytes: ByteArray,
        length: Int = pcm16LeBytes.size,
        nowMs: Long = System.currentTimeMillis(),
        thresholdMultiplier: Double = 1.0,
    ): Boolean = evaluate(pcm16LeBytes, length, nowMs, thresholdMultiplier) == VadDecision.SPEECH

    fun reset() {
        lastSpeechMs = Long.MIN_VALUE
        inSpeech = false
    }
}
