package com.saathi.app.audio

import kotlin.math.ceil

/**
 * Pure JVM streaming transcript merger for partial and final voice captions.
 *
 * Handles duplicate chunks, cumulative prefixes, word-boundary overlaps, and
 * incremental token appends while preserving intentional repetition (e.g., `"no, no"`).
 * Resets internal buffer after `isFinal = true` so the next turn starts cleanly.
 */
class TranscriptStreamMerger {

    data class MergeResult(
        val text: String,
        val changed: Boolean,
    )

    private val lock = Any()
    private var buffer: String = ""

    fun ingest(chunk: String, isFinal: Boolean = false): MergeResult {
        synchronized(lock) {
            val incoming = normalizeWhitespace(chunk)
            val previous = buffer

            if (incoming.isEmpty()) {
                if (isFinal) {
                    buffer = ""
                }
                return MergeResult(text = previous, changed = false)
            }

            val merged = when {
                previous.isEmpty() -> incoming
                incoming == previous -> previous
                incoming.startsWith(previous, ignoreCase = true) -> incoming
                else -> mergeWithWordOverlap(previous, incoming)
            }

            val changed = merged != previous
            buffer = if (isFinal) "" else merged
            return MergeResult(text = merged, changed = changed)
        }
    }

    fun reset() {
        synchronized(lock) {
            buffer = ""
        }
    }

    fun currentText(): String = synchronized(lock) { buffer }

    private fun mergeWithWordOverlap(existing: String, incoming: String): String {
        val existingWords = existing.split(WHITESPACE_REGEX).filter { it.isNotEmpty() }
        val incomingWords = incoming.split(WHITESPACE_REGEX).filter { it.isNotEmpty() }
        if (existingWords.isEmpty()) return incoming
        if (incomingWords.isEmpty()) return existing

        val maxOverlap = minOf(existingWords.size, incomingWords.size)
        var overlap = 0
        for (k in maxOverlap downTo 1) {
            var allMatch = true
            for (i in 0 until k) {
                val left = existingWords[existingWords.size - k + i]
                val right = incomingWords[i]
                if (!left.equals(right, ignoreCase = true)) {
                    allMatch = false
                    break
                }
            }
            if (allMatch) {
                overlap = k
                break
            }
        }

        if (overlap == incomingWords.size) {
            return existing
        }
        val combined = ArrayList<String>(existingWords.size + incomingWords.size - overlap)
        combined.addAll(existingWords)
        for (i in overlap until incomingWords.size) {
            combined.add(incomingWords[i])
        }
        return combined.joinToString(" ")
    }

    private fun normalizeWhitespace(value: String): String =
        value.trim().replace(WHITESPACE_REGEX, " ")

    companion object {
        private val WHITESPACE_REGEX = Regex("\\s+")
    }
}

/**
 * Rolling, thread-safe latency percentile tracker for real-time screen sync,
 * action dispatch, and audio interruption metrics.
 */
class PipelineLatencyTracker(
    private val maxSamples: Int = 256,
) {
    init {
        require(maxSamples > 0) { "maxSamples must be > 0" }
    }

    data class LatencyMetric(
        val count: Int,
        val p50Ms: Long,
        val p95Ms: Long,
        val maxMs: Long,
    )

    data class LatencySnapshot(
        val screenDetect: LatencyMetric,
        val contextUpdate: LatencyMetric,
        val actionDispatch: LatencyMetric,
        val audioInterrupt: LatencyMetric,
    )

    private val lock = Any()
    private val screenDetectSamples = ArrayDeque<Long>()
    private val contextUpdateSamples = ArrayDeque<Long>()
    private val actionDispatchSamples = ArrayDeque<Long>()
    private val audioInterruptSamples = ArrayDeque<Long>()

    fun recordScreenDetect(ms: Long) {
        record(screenDetectSamples, ms)
    }

    fun recordContextUpdate(ms: Long) {
        record(contextUpdateSamples, ms)
    }

    fun recordActionDispatch(ms: Long) {
        record(actionDispatchSamples, ms)
    }

    fun recordAudioInterrupt(ms: Long) {
        record(audioInterruptSamples, ms)
    }

    fun snapshot(): LatencySnapshot = synchronized(lock) {
        LatencySnapshot(
            screenDetect = computeMetric(screenDetectSamples),
            contextUpdate = computeMetric(contextUpdateSamples),
            actionDispatch = computeMetric(actionDispatchSamples),
            audioInterrupt = computeMetric(audioInterruptSamples),
        )
    }

    fun reset() {
        synchronized(lock) {
            screenDetectSamples.clear()
            contextUpdateSamples.clear()
            actionDispatchSamples.clear()
            audioInterruptSamples.clear()
        }
    }

    private fun record(target: ArrayDeque<Long>, ms: Long) {
        val clamped = ms.coerceAtLeast(0L)
        synchronized(lock) {
            if (target.size >= maxSamples) {
                target.removeFirst()
            }
            target.addLast(clamped)
        }
    }

    private fun computeMetric(samples: ArrayDeque<Long>): LatencyMetric {
        if (samples.isEmpty()) {
            return LatencyMetric(count = 0, p50Ms = 0L, p95Ms = 0L, maxMs = 0L)
        }
        val sorted = samples.toLongArray()
        sorted.sort()
        val n = sorted.size
        val p50Index = (ceil(0.50 * n).toInt() - 1).coerceIn(0, n - 1)
        val p95Index = (ceil(0.95 * n).toInt() - 1).coerceIn(0, n - 1)
        return LatencyMetric(
            count = n,
            p50Ms = sorted[p50Index],
            p95Ms = sorted[p95Index],
            maxMs = sorted[n - 1],
        )
    }
}
