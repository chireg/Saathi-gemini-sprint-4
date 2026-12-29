package com.saathi.app.audio

import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Immutable, privacy-safe real-time audio synchronization diagnostics snapshot.
 *
 * Strictly contains numeric counters, timing metrics, generation IDs, and
 * non-PII narration identifiers. NEVER stores raw audio, transcripts, or screen text.
 */
data class AudioDiagnosticsSnapshot(
    val currentNarrationCategory: String = "NONE",
    val activeNarrationId: String? = null,
    val playbackGeneration: Int = 0,
    val activeScreenVersion: Int = 0,
    val sourceScreenVersion: Int = 0,
    val bufferedAudioMs: Double = 0.0,
    val audioTrackPendingMs: Double = 0.0,
    val chunksReceived: Long = 0L,
    val chunksPlayed: Long = 0L,
    val cancelledUtterances: Long = 0L,
    val stalePacketsRejected: Long = 0L,
    val audioUnderruns: Long = 0L,
    val modelInferenceLatencyMs: Long = 0L,
    val firstAudioChunkLatencyMs: Long = 0L,
    val playbackStartLatencyMs: Long = 0L,
    val actionExecutionElapsedMs: Long = 0L,
    val narrationToActionSkewMs: Long = 0L,
)

/**
 * Thread-safe tracker and rate-limited [StateFlow] publisher for [AudioDiagnosticsSnapshot].
 *
 * Pure JVM (zero Android framework imports) so unit tests run directly on the host JVM.
 */
class AudioDiagnosticsTracker {
    private val lock = Any()
    private var current = AudioDiagnosticsSnapshot()
    private var lastPublishElapsedMs: Long = -1L

    private val _flow = MutableStateFlow(current)
    val flow: StateFlow<AudioDiagnosticsSnapshot> = _flow.asStateFlow()

    fun snapshot(): AudioDiagnosticsSnapshot = synchronized(lock) { current }

    fun update(
        forcePublish: Boolean = false,
        nowElapsedMs: Long = -1L,
        minPublishIntervalMs: Long = DEFAULT_MIN_PUBLISH_INTERVAL_MS,
        transform: (AudioDiagnosticsSnapshot) -> AudioDiagnosticsSnapshot,
    ): AudioDiagnosticsSnapshot {
        var shouldEmit = false
        val updated = synchronized(lock) {
            val next = transform(current)
            if (next != current) {
                current = next
                shouldEmit = when {
                    forcePublish -> true
                    nowElapsedMs < 0L -> true
                    lastPublishElapsedMs < 0L -> true
                    (nowElapsedMs - lastPublishElapsedMs) >= minPublishIntervalMs -> true
                    else -> false
                }
                if (shouldEmit && nowElapsedMs >= 0L) {
                    lastPublishElapsedMs = nowElapsedMs
                }
            }
            current
        }
        if (shouldEmit) {
            _flow.value = updated
        }
        return updated
    }

    fun recordNarrationContext(
        category: String,
        narrationId: String?,
        playbackGeneration: Int,
        activeScreenVersion: Int,
        sourceScreenVersion: Int,
        nowElapsedMs: Long = -1L,
        forcePublish: Boolean = false,
    ) {
        update(forcePublish = forcePublish, nowElapsedMs = nowElapsedMs) { snap ->
            snap.copy(
                currentNarrationCategory = category.ifBlank { "NONE" },
                activeNarrationId = narrationId?.ifBlank { null },
                playbackGeneration = playbackGeneration.coerceAtLeast(0),
                activeScreenVersion = activeScreenVersion.coerceAtLeast(0),
                sourceScreenVersion = sourceScreenVersion.coerceAtLeast(0),
            )
        }
    }

    fun recordBufferMetrics(
        bufferedAudioMs: Double,
        audioTrackPendingMs: Double,
        chunksReceived: Long,
        chunksPlayed: Long,
        cancelledUtterances: Long,
        stalePacketsRejected: Long,
        audioUnderruns: Long,
        nowElapsedMs: Long = -1L,
        forcePublish: Boolean = false,
    ) {
        update(forcePublish = forcePublish, nowElapsedMs = nowElapsedMs) { snap ->
            snap.copy(
                bufferedAudioMs = bufferedAudioMs.coerceAtLeast(0.0),
                audioTrackPendingMs = audioTrackPendingMs.coerceAtLeast(0.0),
                chunksReceived = chunksReceived.coerceAtLeast(0L),
                chunksPlayed = chunksPlayed.coerceAtLeast(0L),
                cancelledUtterances = cancelledUtterances.coerceAtLeast(0L),
                stalePacketsRejected = stalePacketsRejected.coerceAtLeast(0L),
                audioUnderruns = audioUnderruns.coerceAtLeast(0L),
            )
        }
    }

    fun recordLatencyMetrics(
        modelInferenceLatencyMs: Long? = null,
        firstAudioChunkLatencyMs: Long? = null,
        playbackStartLatencyMs: Long? = null,
        actionExecutionElapsedMs: Long? = null,
        narrationToActionSkewMs: Long? = null,
        nowElapsedMs: Long = -1L,
        forcePublish: Boolean = false,
    ) {
        update(forcePublish = forcePublish, nowElapsedMs = nowElapsedMs) { snap ->
            snap.copy(
                modelInferenceLatencyMs = modelInferenceLatencyMs?.coerceAtLeast(0L)
                    ?: snap.modelInferenceLatencyMs,
                firstAudioChunkLatencyMs = firstAudioChunkLatencyMs?.coerceAtLeast(0L)
                    ?: snap.firstAudioChunkLatencyMs,
                playbackStartLatencyMs = playbackStartLatencyMs?.coerceAtLeast(0L)
                    ?: snap.playbackStartLatencyMs,
                actionExecutionElapsedMs = actionExecutionElapsedMs?.coerceAtLeast(0L)
                    ?: snap.actionExecutionElapsedMs,
                narrationToActionSkewMs = narrationToActionSkewMs ?: snap.narrationToActionSkewMs,
            )
        }
    }

    fun publishNow() {
        val snap = synchronized(lock) { current }
        _flow.value = snap
    }

    fun reset() {
        val resetSnap = synchronized(lock) {
            current = AudioDiagnosticsSnapshot()
            lastPublishElapsedMs = -1L
            current
        }
        _flow.value = resetSnap
    }

    companion object {
        const val DEFAULT_MIN_PUBLISH_INTERVAL_MS = 50L
    }
}
