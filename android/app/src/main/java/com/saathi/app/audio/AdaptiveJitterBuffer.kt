package com.saathi.app.audio

/**
 * Live playback session state used to validate audio envelope relevance at
 * reception, enqueue, dequeue, and pre-write gates.
 */
data class PlaybackLiveState(
    val activePlaybackGen: Int,
    val activeGoalRev: Int,
    val activeScreenRev: Int,
    val paused: Boolean = false,
    val privacyRestricted: Boolean = false,
    val stopped: Boolean = false,
    val cancelledNarrationIds: Set<String> = emptySet(),
)

/** Result of attempting to enqueue a decoded [AudioEnvelope]. */
data class EnqueueResult(
    val accepted: Boolean,
    val reason: String? = null,
    val cancelledUtterance: Boolean = false,
    val bufferedMs: Double = 0.0,
)

/** Result of attempting to dequeue the next ordered [AudioEnvelope]. */
data class DequeueResult(
    val envelope: AudioEnvelope? = null,
    val rejectedReason: String? = null,
    val waitingForTargetBuffer: Boolean = false,
    val bufferedMs: Double = 0.0,
    val playbackStartElapsedMs: Long? = null,
)

/**
 * Pure JVM helper that writes an entire PCM buffer even when [writer] returns
 * partial byte counts (such as `AudioTrack.write` in non-blocking/stream mode).
 *
 * Stops immediately if [isCancelled] returns true or [writer] returns `<= 0`.
 * Returns the total number of bytes written.
 */
fun writePcmFully(
    totalBytes: Int,
    isCancelled: () -> Boolean = { false },
    writer: (offset: Int, remaining: Int) -> Int,
): Int {
    if (totalBytes <= 0) return 0
    var offset = 0
    while (offset < totalBytes) {
        if (isCancelled()) break
        val remaining = totalBytes - offset
        val written = writer(offset, remaining)
        if (written <= 0) break
        offset += written.coerceAtMost(remaining)
    }
    return offset
}

/**
 * Time-bounded adaptive jitter buffer measured in milliseconds for 24 kHz mono PCM16 LE
 * (`48_000 bytes/sec`, computed via [AudioEnvelope.pcmDurationMs]).
 *
 * Key invariants:
 * - Normal buffered target: `40–100 ms`; adaptive hard ceiling: `200 ms`.
 * - Orders packets by `(playbackGeneration, sequenceNumber)` within an utterance.
 * - Never indiscriminately drops individual mid-utterance PCM frames: if an utterance
 *   becomes obsolete or overflows the adaptive hard ceiling, the ENTIRE utterance is
 *   invalidated and playback recovers cleanly at the next utterance boundary.
 * - Respects per-category expiry: `SAFETY_WARNING` (7) and `TASK_COMPLETION` (8)
 *   survive expected screen transitions when `goalRevision` and `playbackGeneration`
 *   still match.
 * - Pure JVM (zero Android framework imports) for deterministic host unit testing.
 */
class AdaptiveJitterBuffer(
    val targetMinMs: Double = DEFAULT_TARGET_MIN_MS,
    val targetMaxMs: Double = DEFAULT_TARGET_MAX_MS,
    val adaptiveMaxMs: Double = DEFAULT_ADAPTIVE_MAX_MS,
    private val maxWaitForTargetMs: Long = DEFAULT_MAX_WAIT_FOR_TARGET_MS,
    private val elapsedMsProvider: () -> Long = { System.nanoTime() / 1_000_000L },
) {
    init {
        require(targetMinMs >= 0.0) { "targetMinMs must be >= 0" }
        require(targetMaxMs >= targetMinMs) { "targetMaxMs must be >= targetMinMs" }
        require(adaptiveMaxMs >= targetMaxMs) { "adaptiveMaxMs must be >= targetMaxMs" }
        require(maxWaitForTargetMs >= 0L) { "maxWaitForTargetMs must be >= 0" }
    }

    private data class UtteranceKey(
        val playbackGeneration: Int,
        val narrationId: String,
    )

    private data class BufferedPacket(
        val envelope: AudioEnvelope,
        val sortSeq: Int,
        val durationMs: Double,
        val enqueuedElapsedMs: Long,
        val utteranceKey: UtteranceKey,
    )

    private val lock = Any()
    private val queue = ArrayList<BufferedPacket>(16)
    private val locallyCancelledNarrationIds = object : LinkedHashSet<String>() {
        fun addBounded(id: String) {
            if (id.isEmpty()) return
            remove(id)
            add(id)
            while (size > MAX_TRACKED_CANCELLED_IDS) {
                val iter = iterator()
                if (iter.hasNext()) {
                    iter.next()
                    iter.remove()
                }
            }
        }
    }
    private val locallyCancelledUtterances = LinkedHashSet<UtteranceKey>()

    private var currentUtteranceKey: UtteranceKey? = null
    private var currentUtteranceStartedPlaying: Boolean = false
    private var utteranceFirstEnqueueMs: Long = -1L
    private var lastExpectedArrivalMs: Long = -1L
    private var legacySeqCounter: Int = 0
    private var legacySeqGen: Int = -1
    private var bufferedDurationMs: Double = 0.0
    private var currentTargetMs: Double = targetMinMs

    private var _chunksReceived: Long = 0L
    private var _chunksPlayed: Long = 0L
    private var _stalePacketsRejected: Long = 0L
    private var _cancelledUtterances: Long = 0L
    private var _underruns: Long = 0L
    private var _lastEnqueueElapsedMs: Long = -1L
    private var _lastPlaybackStartElapsedMs: Long = -1L

    val chunksReceived: Long get() = synchronized(lock) { _chunksReceived }
    val chunksPlayed: Long get() = synchronized(lock) { _chunksPlayed }
    val stalePacketsRejected: Long get() = synchronized(lock) { _stalePacketsRejected }
    val cancelledUtterances: Long get() = synchronized(lock) { _cancelledUtterances }
    val underruns: Long get() = synchronized(lock) { _underruns }
    val lastEnqueueElapsedMs: Long get() = synchronized(lock) { _lastEnqueueElapsedMs }
    val lastPlaybackStartElapsedMs: Long get() = synchronized(lock) { _lastPlaybackStartElapsedMs }
    val activeNarrationId: String? get() = synchronized(lock) { currentUtteranceKey?.narrationId?.ifEmpty { null } }
    val activePlaybackGeneration: Int get() = synchronized(lock) { currentUtteranceKey?.playbackGeneration ?: 0 }

    fun bufferedMs(): Double = synchronized(lock) { bufferedDurationMs }

    fun bufferedPacketCount(): Int = synchronized(lock) { queue.size }

    fun currentTargetBufferMs(): Double = synchronized(lock) { currentTargetMs }

    /**
     * Pure relevance check for a single packet against [state] without mutating counters.
     */
    fun checkRelevance(envelope: AudioEnvelope, state: PlaybackLiveState): Pair<Boolean, String?> {
        if (state.stopped) return false to "stopped"
        if (state.paused) return false to "paused"
        if (state.privacyRestricted) return false to "privacy_restricted"
        if (envelope.pcm.isEmpty()) return false to "empty_pcm"
        if (envelope.narrationId.isNotEmpty() && envelope.narrationId in state.cancelledNarrationIds) {
            return false to "narration_cancelled"
        }
        val key = UtteranceKey(envelope.playbackGeneration, envelope.narrationId)
        val locallyCancelled = synchronized(lock) {
            (envelope.narrationId.isNotEmpty() && envelope.narrationId in locallyCancelledNarrationIds) ||
                key in locallyCancelledUtterances
        }
        if (locallyCancelled) {
            return false to "utterance_invalidated"
        }
        if (envelope.playbackGeneration != state.activePlaybackGen) {
            return false to "stale_playback_gen"
        }
        if (envelope.isLegacyRaw) {
            return true to null
        }

        // Per-category and per-policy expiry validation.
        val survivesScreenTransition =
            envelope.expiryPolicy == ExpiryPolicyCode.NEVER ||
                envelope.expiryPolicy == ExpiryPolicyCode.ON_GOAL_CHANGE ||
                envelope.expiryPolicy == ExpiryPolicyCode.ON_MODE_CHANGE ||
                envelope.narrationCategory == NarrationCategoryCode.SAFETY_WARNING ||
                envelope.narrationCategory == NarrationCategoryCode.TASK_COMPLETION

        if (envelope.expiryPolicy != ExpiryPolicyCode.NEVER) {
            if (envelope.goalRevision > 0 &&
                state.activeGoalRev > 0 &&
                envelope.goalRevision != state.activeGoalRev
            ) {
                return false to "stale_goal_rev"
            }
            if (!survivesScreenTransition &&
                envelope.sourceScreenVersion > 0 &&
                state.activeScreenRev > envelope.sourceScreenVersion
            ) {
                return false to "stale_screen_rev"
            }
        }
        return true to null
    }

    fun isEnvelopeRelevant(envelope: AudioEnvelope, state: PlaybackLiveState): Boolean =
        checkRelevance(envelope, state).first

    fun enqueue(envelope: AudioEnvelope, liveState: PlaybackLiveState): EnqueueResult {
        val nowMs = elapsedMsProvider()
        val sampleRate = sampleRateFor(envelope.audioFormat)
        val chunkMs = AudioEnvelope.pcmDurationMs(envelope.pcm.size, sampleRate = sampleRate)

        synchronized(lock) {
            _chunksReceived += 1L

            val (relevant, rejectReason) = checkRelevanceLocked(envelope, liveState)
            if (!relevant) {
                _stalePacketsRejected += 1L
                return EnqueueResult(
                    accepted = false,
                    reason = rejectReason,
                    cancelledUtterance = false,
                    bufferedMs = bufferedDurationMs,
                )
            }

            // Detect transient jitter to adjust target smoothly within [targetMinMs, targetMaxMs].
            if (lastExpectedArrivalMs >= 0L) {
                val latenessMs = (nowMs - lastExpectedArrivalMs).coerceAtLeast(0L).toDouble()
                if (latenessMs > 15.0) {
                    currentTargetMs = (currentTargetMs + 10.0).coerceAtMost(targetMaxMs)
                } else if (latenessMs < 5.0 && currentTargetMs > targetMinMs) {
                    currentTargetMs = (currentTargetMs - 2.0).coerceAtLeast(targetMinMs)
                }
            }
            lastExpectedArrivalMs = nowMs + chunkMs.toLong()

            val incomingKey = UtteranceKey(envelope.playbackGeneration, envelope.narrationId)
            var cancelledPrev = false

            // Transition to a newer utterance cleanly by dropping the entire superseded utterance.
            val activeKey = currentUtteranceKey
            if (activeKey != null && activeKey != incomingKey) {
                if (envelope.playbackGeneration < activeKey.playbackGeneration) {
                    _stalePacketsRejected += 1L
                    return EnqueueResult(
                        accepted = false,
                        reason = "older_playback_gen",
                        cancelledUtterance = false,
                        bufferedMs = bufferedDurationMs,
                    )
                }
                if (queue.isNotEmpty()) {
                    invalidateQueueLocked(activeKey, countCancellation = true)
                    cancelledPrev = true
                }
                startNewUtteranceLocked(incomingKey, nowMs)
            } else if (activeKey == null) {
                startNewUtteranceLocked(incomingKey, nowMs)
            }

            // Compute packet sequence number (preserve framed seq; assign FIFO seq for legacy raw).
            val sortSeq = if (envelope.isLegacyRaw) {
                if (legacySeqGen != envelope.playbackGeneration) {
                    legacySeqGen = envelope.playbackGeneration
                    legacySeqCounter = 0
                }
                legacySeqCounter++
            } else {
                envelope.sequenceNumber
            }

            // Deduplicate duplicate sequence numbers for framed packets within the utterance.
            if (!envelope.isLegacyRaw &&
                queue.any { it.utteranceKey == incomingKey && it.sortSeq == sortSeq }
            ) {
                _stalePacketsRejected += 1L
                return EnqueueResult(
                    accepted = false,
                    reason = "duplicate_sequence",
                    cancelledUtterance = cancelledPrev,
                    bufferedMs = bufferedDurationMs,
                )
            }

            // Hard time-bound: never drop individual mid-utterance frames.
            // On critical overflow, invalidate the ENTIRE utterance and recover at the next one.
            if (bufferedDurationMs + chunkMs > adaptiveMaxMs) {
                invalidateQueueLocked(incomingKey, countCancellation = true)
                markUtteranceCancelledLocked(incomingKey)
                _stalePacketsRejected += 1L
                return EnqueueResult(
                    accepted = false,
                    reason = "buffer_overflow_utterance_invalidated",
                    cancelledUtterance = true,
                    bufferedMs = bufferedDurationMs,
                )
            }

            val packet = BufferedPacket(
                envelope = envelope,
                sortSeq = sortSeq,
                durationMs = chunkMs,
                enqueuedElapsedMs = nowMs,
                utteranceKey = incomingKey,
            )
            insertOrderedLocked(packet)
            bufferedDurationMs += chunkMs
            _lastEnqueueElapsedMs = nowMs

            return EnqueueResult(
                accepted = true,
                reason = null,
                cancelledUtterance = cancelledPrev,
                bufferedMs = bufferedDurationMs,
            )
        }
    }

    fun peekNext(): AudioEnvelope? = synchronized(lock) { queue.firstOrNull()?.envelope }

    /**
     * Pops the next ordered packet if buffer readiness and live relevance checks pass.
     *
     * Set [markPlayed] = false when the caller performs an additional pre-write gate
     * and calls [recordChunkPlayed] after bytes are actually written to `AudioTrack`.
     */
    fun dequeueNext(
        liveState: PlaybackLiveState,
        forceFlush: Boolean = false,
        markPlayed: Boolean = true,
    ): DequeueResult {
        val nowMs = elapsedMsProvider()
        synchronized(lock) {
            if (queue.isEmpty()) {
                if (currentUtteranceStartedPlaying && !liveState.paused && !liveState.stopped && !liveState.privacyRestricted) {
                    _underruns += 1L
                    currentTargetMs = (currentTargetMs + 15.0).coerceAtMost(targetMaxMs)
                    currentUtteranceStartedPlaying = false
                }
                return DequeueResult(bufferedMs = 0.0)
            }

            val head = queue.first()
            val (relevant, rejectReason) = checkRelevanceLocked(head.envelope, liveState)
            if (!relevant) {
                invalidateQueueLocked(head.utteranceKey, countCancellation = true)
                markUtteranceCancelledLocked(head.utteranceKey)
                _stalePacketsRejected += 1L
                return DequeueResult(
                    envelope = null,
                    rejectedReason = rejectReason,
                    bufferedMs = bufferedDurationMs,
                )
            }

            // Hold only at the start of an utterance until target lead buffer is reached
            // (or maxWaitForTargetMs elapses, so short single-chunk utterances never stall).
            if (!currentUtteranceStartedPlaying && !forceFlush) {
                val waitedMs = if (utteranceFirstEnqueueMs >= 0L) (nowMs - utteranceFirstEnqueueMs) else 0L
                if (bufferedDurationMs < currentTargetMs && waitedMs < maxWaitForTargetMs) {
                    return DequeueResult(
                        envelope = null,
                        waitingForTargetBuffer = true,
                        bufferedMs = bufferedDurationMs,
                    )
                }
            }

            queue.removeAt(0)
            bufferedDurationMs = (bufferedDurationMs - head.durationMs).coerceAtLeast(0.0)

            var startedAt: Long? = null
            if (!currentUtteranceStartedPlaying) {
                currentUtteranceStartedPlaying = true
                _lastPlaybackStartElapsedMs = nowMs
                startedAt = nowMs
            }
            if (markPlayed) {
                _chunksPlayed += 1L
            }
            return DequeueResult(
                envelope = head.envelope,
                bufferedMs = bufferedDurationMs,
                playbackStartElapsedMs = startedAt,
            )
        }
    }

    fun recordChunkPlayed() {
        synchronized(lock) {
            _chunksPlayed += 1L
        }
    }

    fun recordStaleRejected() {
        synchronized(lock) {
            _stalePacketsRejected += 1L
        }
    }

    fun recordUnderrun() {
        synchronized(lock) {
            _underruns += 1L
            currentTargetMs = (currentTargetMs + 15.0).coerceAtMost(targetMaxMs)
        }
    }

    fun cancelUtterance(narrationId: String?, playbackGeneration: Int? = null) {
        synchronized(lock) {
            if (!narrationId.isNullOrEmpty()) {
                locallyCancelledNarrationIds.addBounded(narrationId)
            }
            val active = currentUtteranceKey ?: return
            val matchesId = narrationId == null || active.narrationId == narrationId
            val matchesGen = playbackGeneration == null || active.playbackGeneration == playbackGeneration
            if (matchesId && matchesGen) {
                if (queue.isNotEmpty() || currentUtteranceStartedPlaying) {
                    invalidateQueueLocked(active, countCancellation = true)
                }
                markUtteranceCancelledLocked(active)
                currentUtteranceKey = null
                currentUtteranceStartedPlaying = false
                utteranceFirstEnqueueMs = -1L
            }
        }
    }

    fun invalidateGenerationBefore(minGen: Int) {
        synchronized(lock) {
            val active = currentUtteranceKey
            if (active != null && active.playbackGeneration < minGen) {
                if (queue.isNotEmpty() || currentUtteranceStartedPlaying) {
                    invalidateQueueLocked(active, countCancellation = true)
                }
                markUtteranceCancelledLocked(active)
                currentUtteranceKey = null
                currentUtteranceStartedPlaying = false
                utteranceFirstEnqueueMs = -1L
            }
        }
    }

    fun clearAll(countAsCancellation: Boolean = true) {
        synchronized(lock) {
            val active = currentUtteranceKey
            val hadAudio = queue.isNotEmpty() || currentUtteranceStartedPlaying
            if (countAsCancellation && hadAudio) {
                _cancelledUtterances += 1L
            }
            if (active != null && countAsCancellation) {
                markUtteranceCancelledLocked(active)
            }
            queue.clear()
            bufferedDurationMs = 0.0
            currentUtteranceKey = null
            currentUtteranceStartedPlaying = false
            utteranceFirstEnqueueMs = -1L
            lastExpectedArrivalMs = -1L
        }
    }

    fun reset() {
        synchronized(lock) {
            queue.clear()
            locallyCancelledNarrationIds.clear()
            locallyCancelledUtterances.clear()
            currentUtteranceKey = null
            currentUtteranceStartedPlaying = false
            utteranceFirstEnqueueMs = -1L
            lastExpectedArrivalMs = -1L
            legacySeqCounter = 0
            legacySeqGen = -1
            bufferedDurationMs = 0.0
            currentTargetMs = targetMinMs
            _chunksReceived = 0L
            _chunksPlayed = 0L
            _stalePacketsRejected = 0L
            _cancelledUtterances = 0L
            _underruns = 0L
            _lastEnqueueElapsedMs = -1L
            _lastPlaybackStartElapsedMs = -1L
        }
    }

    private fun checkRelevanceLocked(envelope: AudioEnvelope, state: PlaybackLiveState): Pair<Boolean, String?> {
        if (state.stopped) return false to "stopped"
        if (state.paused) return false to "paused"
        if (state.privacyRestricted) return false to "privacy_restricted"
        if (envelope.pcm.isEmpty()) return false to "empty_pcm"
        if (envelope.narrationId.isNotEmpty() && envelope.narrationId in state.cancelledNarrationIds) {
            return false to "narration_cancelled"
        }
        val key = UtteranceKey(envelope.playbackGeneration, envelope.narrationId)
        if ((envelope.narrationId.isNotEmpty() && envelope.narrationId in locallyCancelledNarrationIds) ||
            key in locallyCancelledUtterances
        ) {
            return false to "utterance_invalidated"
        }
        if (envelope.playbackGeneration != state.activePlaybackGen) {
            return false to "stale_playback_gen"
        }
        if (envelope.isLegacyRaw) {
            return true to null
        }

        val survivesScreenTransition =
            envelope.expiryPolicy == ExpiryPolicyCode.NEVER ||
                envelope.expiryPolicy == ExpiryPolicyCode.ON_GOAL_CHANGE ||
                envelope.expiryPolicy == ExpiryPolicyCode.ON_MODE_CHANGE ||
                envelope.narrationCategory == NarrationCategoryCode.SAFETY_WARNING ||
                envelope.narrationCategory == NarrationCategoryCode.TASK_COMPLETION

        if (envelope.expiryPolicy != ExpiryPolicyCode.NEVER) {
            if (envelope.goalRevision > 0 &&
                state.activeGoalRev > 0 &&
                envelope.goalRevision != state.activeGoalRev
            ) {
                return false to "stale_goal_rev"
            }
            if (!survivesScreenTransition &&
                envelope.sourceScreenVersion > 0 &&
                state.activeScreenRev > envelope.sourceScreenVersion
            ) {
                return false to "stale_screen_rev"
            }
        }
        return true to null
    }

    private fun startNewUtteranceLocked(key: UtteranceKey, nowMs: Long) {
        currentUtteranceKey = key
        currentUtteranceStartedPlaying = false
        utteranceFirstEnqueueMs = nowMs
    }

    private fun invalidateQueueLocked(key: UtteranceKey, countCancellation: Boolean) {
        queue.clear()
        bufferedDurationMs = 0.0
        currentUtteranceStartedPlaying = false
        utteranceFirstEnqueueMs = -1L
        lastExpectedArrivalMs = -1L
        if (countCancellation) {
            _cancelledUtterances += 1L
        }
        if (currentUtteranceKey == key) {
            currentUtteranceKey = null
        }
    }

    private fun markUtteranceCancelledLocked(key: UtteranceKey) {
        if (key.narrationId.isEmpty()) {
            // Never permanently blacklist an empty narrationId so anonymous/legacy
            // streams cannot silence subsequent utterances on the same playbackGen.
            return
        }
        locallyCancelledNarrationIds.addBounded(key.narrationId)
        locallyCancelledUtterances.add(key)
        while (locallyCancelledUtterances.size > MAX_TRACKED_CANCELLED_IDS) {
            val iter = locallyCancelledUtterances.iterator()
            if (iter.hasNext()) {
                iter.next()
                iter.remove()
            }
        }
    }

    private fun insertOrderedLocked(packet: BufferedPacket) {
        var insertAt = queue.size
        for (i in queue.indices.reversed()) {
            val existing = queue[i]
            val cmpGen = existing.envelope.playbackGeneration.compareTo(packet.envelope.playbackGeneration)
            val cmp = if (cmpGen != 0) cmpGen else existing.sortSeq.compareTo(packet.sortSeq)
            if (cmp <= 0) {
                insertAt = i + 1
                break
            }
            insertAt = i
        }
        queue.add(insertAt, packet)
    }

    private fun sampleRateFor(format: AudioFormatCode): Int = when (format) {
        AudioFormatCode.PCM_24K_MONO_S16LE -> 24_000
        AudioFormatCode.PCM_16K_MONO_S16LE -> 16_000
    }

    companion object {
        const val DEFAULT_TARGET_MIN_MS = 40.0
        const val DEFAULT_TARGET_MAX_MS = 100.0
        const val DEFAULT_ADAPTIVE_MAX_MS = 200.0
        const val DEFAULT_MAX_WAIT_FOR_TARGET_MS = 60L
        private const val MAX_TRACKED_CANCELLED_IDS = 128

        fun writePcmFully(
            totalBytes: Int,
            isCancelled: () -> Boolean = { false },
            writer: (offset: Int, remaining: Int) -> Int,
        ): Int = com.saathi.app.audio.writePcmFully(totalBytes, isCancelled, writer)
    }
}
