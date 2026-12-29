package com.saathi.app

import com.saathi.app.audio.AdaptiveJitterBuffer
import com.saathi.app.audio.AudioDiagnosticsSnapshot
import com.saathi.app.audio.AudioDiagnosticsTracker
import com.saathi.app.audio.AudioEnvelope
import com.saathi.app.audio.AudioEnvelopeCodec
import com.saathi.app.audio.AudioFormatCode
import com.saathi.app.audio.ExpiryPolicyCode
import com.saathi.app.audio.NarrationCategoryCode
import com.saathi.app.audio.PlaybackLiveState
import com.saathi.app.audio.writePcmFully
import org.junit.Assert.assertArrayEquals
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotNull
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test
import java.nio.ByteBuffer
import java.nio.ByteOrder
import java.nio.charset.StandardCharsets

class AudioJitterBufferAndEnvelopeTest {

    private fun pcmBytes(durationMs: Int, sampleRate: Int = 24_000): ByteArray {
        val bytes = (sampleRate * 2 * durationMs) / 1000
        return ByteArray(bytes) { (it and 0x7F).toByte() }
    }

    private fun envelope(
        playbackGen: Int = 1,
        seq: Int = 0,
        goalRev: Int = 1,
        screenRev: Int = 1,
        narrationId: String = "nar_1",
        category: NarrationCategoryCode = NarrationCategoryCode.GUIDE_INSTRUCTION,
        expiry: ExpiryPolicyCode = ExpiryPolicyCode.ON_SCREEN_CHANGE,
        durationMs: Int = 50,
    ): AudioEnvelope = AudioEnvelope(
        sessionId = "sess_1",
        turnId = "turn_1",
        narrationId = narrationId,
        actionId = "act_1",
        goalRevision = goalRev,
        sourceScreenVersion = screenRev,
        playbackGeneration = playbackGen,
        sequenceNumber = seq,
        narrationCategory = category,
        audioFormat = AudioFormatCode.PCM_24K_MONO_S16LE,
        expiryPolicy = expiry,
        pcm = pcmBytes(durationMs),
    )

    @Test
    fun saatV1BinaryFramingByteParityAndDuration() {
        assertEquals(1000.0, AudioEnvelopeCodec.pcmDurationMs(48_000), 0.0001)
        assertEquals(1000.0, AudioEnvelopeCodec.pcmDurationMs(32_000, sampleRate = 16_000), 0.0001)
        assertEquals(50.0, AudioEnvelopeCodec.pcmDurationMs(2_400), 0.0001)

        val pcm = byteArrayOf(0x01, 0x02, 0x7F, 0x80.toByte(), 0xFF.toByte(), 0x00)
        val env = AudioEnvelope(
            protocolVersion = AudioEnvelopeCodec.AUDIO_FRAME_PROTOCOL_V1,
            sessionId = "sess-1",
            turnId = "turn-2",
            narrationId = "nar-3",
            actionId = "act-4",
            goalRevision = 0x01020304,
            sourceScreenVersion = 0x05060708,
            playbackGeneration = 0x11223344,
            sequenceNumber = 0x55667788,
            narrationCategory = NarrationCategoryCode.TASK_COMPLETION,
            audioFormat = AudioFormatCode.PCM_24K_MONO_S16LE,
            expiryPolicy = ExpiryPolicyCode.ON_GOAL_CHANGE,
            pcm = pcm,
        )

        val encoded = AudioEnvelopeCodec.encode(env)

        // Exact magic 'SAAT'
        assertEquals(0x53.toByte(), encoded[0])
        assertEquals(0x41.toByte(), encoded[1])
        assertEquals(0x41.toByte(), encoded[2])
        assertEquals(0x54.toByte(), encoded[3])

        val buf = ByteBuffer.wrap(encoded).order(ByteOrder.BIG_ENDIAN)
        assertEquals(1, buf.get(4).toInt() and 0xFF)
        assertEquals(AudioFormatCode.PCM_24K_MONO_S16LE.code, buf.get(5).toInt() and 0xFF)
        assertEquals(NarrationCategoryCode.TASK_COMPLETION.code, buf.get(6).toInt() and 0xFF)
        assertEquals(ExpiryPolicyCode.ON_GOAL_CHANGE.code, buf.get(7).toInt() and 0xFF)
        assertEquals(0x11223344, buf.getInt(8))
        assertEquals(0x55667788, buf.getInt(12))
        assertEquals(0x01020304, buf.getInt(16))
        assertEquals(0x05060708, buf.getInt(20))

        val expectedMeta = """{"s":"sess-1","t":"turn-2","n":"nar-3","a":"act-4"}"""
            .toByteArray(StandardCharsets.UTF_8)
        assertEquals(expectedMeta.size, buf.getShort(24).toInt() and 0xFFFF)
        assertArrayEquals(
            expectedMeta,
            encoded.copyOfRange(AudioEnvelopeCodec.HEADER_SIZE, AudioEnvelopeCodec.HEADER_SIZE + expectedMeta.size),
        )
        assertArrayEquals(
            pcm,
            encoded.copyOfRange(AudioEnvelopeCodec.HEADER_SIZE + expectedMeta.size, encoded.size),
        )

        val decoded = AudioEnvelopeCodec.decode(encoded)
        assertNotNull(decoded)
        assertFalse(decoded!!.isLegacyRaw)
        assertEquals(1, decoded.protocolVersion)
        assertEquals("sess-1", decoded.sessionId)
        assertEquals("turn-2", decoded.turnId)
        assertEquals("nar-3", decoded.narrationId)
        assertEquals("act-4", decoded.actionId)
        assertEquals(0x01020304, decoded.goalRevision)
        assertEquals(0x05060708, decoded.sourceScreenVersion)
        assertEquals(0x11223344, decoded.playbackGeneration)
        assertEquals(0x55667788, decoded.sequenceNumber)
        assertEquals(NarrationCategoryCode.TASK_COMPLETION, decoded.narrationCategory)
        assertEquals(ExpiryPolicyCode.ON_GOAL_CHANGE, decoded.expiryPolicy)
        assertArrayEquals(pcm, decoded.pcm)
    }

    @Test
    fun rejectsMalformedPacketsAndPreservesOriginalPlaybackGeneration() {
        // Legacy raw bytes without SAAT magic
        val raw = byteArrayOf(0x10, 0x20, 0x30, 0x40)
        val legacy = AudioEnvelopeCodec.decode(raw)
        assertNotNull(legacy)
        assertTrue(legacy!!.isLegacyRaw)
        assertEquals(0, legacy.protocolVersion)
        assertArrayEquals(raw, legacy.pcm)

        // Truncated header
        assertNull(AudioEnvelopeCodec.decode(byteArrayOf(0x53, 0x41, 0x41, 0x54, 1)))

        // Bad protocol version
        val valid = AudioEnvelopeCodec.encode(envelope(playbackGen = 42))
        val badVer = valid.copyOf().apply { this[4] = 99 }
        assertNull(AudioEnvelopeCodec.decode(badVer))

        // Invalid category code
        val badCat = valid.copyOf().apply { this[6] = 77 }
        assertNull(AudioEnvelopeCodec.decode(badCat))

        // metaJsonLen > MAX_META_JSON_BYTES
        val hugeMeta = ByteArray(AudioEnvelopeCodec.HEADER_SIZE + AudioEnvelopeCodec.MAX_META_JSON_BYTES + 4)
        hugeMeta[0] = 0x53; hugeMeta[1] = 0x41; hugeMeta[2] = 0x41; hugeMeta[3] = 0x54
        hugeMeta[4] = 1; hugeMeta[5] = 1; hugeMeta[6] = 1; hugeMeta[7] = 1
        ByteBuffer.wrap(hugeMeta).order(ByteOrder.BIG_ENDIAN)
            .putShort(24, (AudioEnvelopeCodec.MAX_META_JSON_BYTES + 1).toShort())
        assertNull(AudioEnvelopeCodec.decode(hugeMeta))

        // Preserves original playbackGeneration (never overwritten by decoder)
        val decoded = AudioEnvelopeCodec.decode(valid)
        assertEquals(42, decoded!!.playbackGeneration)
    }

    @Test
    fun jitterBufferOrdersBySequenceEnforcesBoundsAndInvalidatesEntireUtterance() {
        var nowMs = 1000L
        val buffer = AdaptiveJitterBuffer(
            targetMinMs = 40.0,
            targetMaxMs = 100.0,
            adaptiveMaxMs = 200.0,
            maxWaitForTargetMs = 60L,
            elapsedMsProvider = { nowMs },
        )
        val live = PlaybackLiveState(activePlaybackGen = 1, activeGoalRev = 1, activeScreenRev = 1)

        // Enqueue out of order (seq 2, 0, 1) — each 40 ms -> 120 ms total
        assertTrue(buffer.enqueue(envelope(seq = 2, durationMs = 40), live).accepted)
        assertTrue(buffer.enqueue(envelope(seq = 0, durationMs = 40), live).accepted)
        assertTrue(buffer.enqueue(envelope(seq = 1, durationMs = 40), live).accepted)
        assertEquals(120.0, buffer.bufferedMs(), 0.01)
        assertEquals(3, buffer.bufferedPacketCount())

        // Verify strict sequenceNumber ordering on dequeue
        val d0 = buffer.dequeueNext(live)
        val d1 = buffer.dequeueNext(live)
        val d2 = buffer.dequeueNext(live)
        assertEquals(0, d0.envelope!!.sequenceNumber)
        assertEquals(1, d1.envelope!!.sequenceNumber)
        assertEquals(2, d2.envelope!!.sequenceNumber)
        assertEquals(0.0, buffer.bufferedMs(), 0.01)
        assertEquals(1000L, d0.playbackStartElapsedMs)

        // Adaptive max overflow invalidates ENTIRE utterance (never drops single mid-utterance frame)
        nowMs = 2000L
        assertTrue(buffer.enqueue(envelope(seq = 0, narrationId = "nar_big", durationMs = 100), live).accepted)
        assertTrue(buffer.enqueue(envelope(seq = 1, narrationId = "nar_big", durationMs = 90), live).accepted)
        assertEquals(190.0, buffer.bufferedMs(), 0.01)

        val overflow = buffer.enqueue(envelope(seq = 2, narrationId = "nar_big", durationMs = 40), live)
        assertFalse(overflow.accepted)
        assertTrue(overflow.cancelledUtterance)
        assertEquals(0, buffer.bufferedPacketCount())
        assertEquals(0.0, buffer.bufferedMs(), 0.01)
        assertEquals(1L, buffer.cancelledUtterances)

        // Later frame belonging to the invalidated utterance is also rejected
        val lateFrame = buffer.enqueue(envelope(seq = 3, narrationId = "nar_big", durationMs = 20), live)
        assertFalse(lateFrame.accepted)

        // Fresh utterance recovers cleanly at boundary
        val fresh = buffer.enqueue(envelope(seq = 0, narrationId = "nar_next", durationMs = 50), live)
        assertTrue(fresh.accepted)
        assertEquals(1, buffer.bufferedPacketCount())
    }

    @Test
    fun staleRejectionAtAllGatesAndCategorySurvivalOnScreenChange() {
        var nowMs = 500L
        val buffer = AdaptiveJitterBuffer(elapsedMsProvider = { nowMs })
        val liveV1 = PlaybackLiveState(activePlaybackGen = 2, activeGoalRev = 3, activeScreenRev = 5)
        val liveV2 = PlaybackLiveState(activePlaybackGen = 2, activeGoalRev = 3, activeScreenRev = 6)

        val progress = envelope(
            playbackGen = 2,
            goalRev = 3,
            screenRev = 5,
            narrationId = "nar_prog",
            category = NarrationCategoryCode.ACTION_PROGRESS,
            expiry = ExpiryPolicyCode.ON_SCREEN_CHANGE,
        )
        val safety = envelope(
            playbackGen = 2,
            goalRev = 3,
            screenRev = 5,
            narrationId = "nar_safe",
            category = NarrationCategoryCode.SAFETY_WARNING,
            expiry = ExpiryPolicyCode.ON_SCREEN_CHANGE,
        )
        val completion = envelope(
            playbackGen = 2,
            goalRev = 3,
            screenRev = 5,
            narrationId = "nar_done",
            category = NarrationCategoryCode.TASK_COMPLETION,
            expiry = ExpiryPolicyCode.ON_SCREEN_CHANGE,
        )

        // Gate 1: Receive relevance check
        assertFalse(buffer.checkRelevance(progress, liveV2).first)
        assertTrue(buffer.checkRelevance(safety, liveV2).first)
        assertTrue(buffer.checkRelevance(completion, liveV2).first)

        // Gate 2: Enqueue rejection for stale gen / privacy
        val staleGen = envelope(playbackGen = 1, goalRev = 3, screenRev = 5, narrationId = "nar_old")
        assertFalse(buffer.enqueue(staleGen, liveV1).accepted)
        assertFalse(buffer.enqueue(safety, liveV1.copy(privacyRestricted = true)).accepted)

        // Gate 3: Dequeue/pre-write rejection after screen transitions
        assertTrue(buffer.enqueue(progress, liveV1).accepted)
        val dequeueAfterNav = buffer.dequeueNext(liveV2)
        assertNull(dequeueAfterNav.envelope)
        assertNotNull(dequeueAfterNav.rejectedReason)

        // SAFETY_WARNING and TASK_COMPLETION survive expected screen transition
        assertTrue(buffer.enqueue(safety, liveV1).accepted)
        assertEquals("nar_safe", buffer.dequeueNext(liveV2).envelope!!.narrationId)

        assertTrue(buffer.enqueue(completion, liveV1).accepted)
        assertEquals("nar_done", buffer.dequeueNext(liveV2).envelope!!.narrationId)
    }

    @Test
    fun writePcmFullyHandlesSplitWritesErrorsAndCancellation() {
        // Split writes across 3 calls
        val steps = listOf(100, 150, 200)
        var idx = 0
        val written = writePcmFully(totalBytes = 400) { _, remaining ->
            minOf(steps[idx++], remaining)
        }
        assertEquals(400, written)

        // Error termination on <= 0
        var calls = 0
        val errWritten = writePcmFully(totalBytes = 400) { _, _ ->
            calls++
            if (calls == 1) 120 else -3
        }
        assertEquals(120, errWritten)

        // Cancellation mid-write
        var cancelled = false
        val cancelWritten = writePcmFully(
            totalBytes = 400,
            isCancelled = { cancelled },
        ) { _, _ ->
            cancelled = true
            100
        }
        assertEquals(100, cancelWritten)
    }

    @Test
    fun monotonicClockAndDiagnosticsSnapshotContainZeroPii() {
        var clockMs = 10_000L
        val buffer = AdaptiveJitterBuffer(elapsedMsProvider = { clockMs })
        val live = PlaybackLiveState(activePlaybackGen = 3, activeGoalRev = 1, activeScreenRev = 2)

        assertTrue(buffer.enqueue(envelope(playbackGen = 3, screenRev = 2, durationMs = 50), live).accepted)
        assertEquals(10_000L, buffer.lastEnqueueElapsedMs)

        clockMs = 10_045L
        val out = buffer.dequeueNext(live)
        assertNotNull(out.envelope)
        assertEquals(10_045L, buffer.lastPlaybackStartElapsedMs)

        val tracker = AudioDiagnosticsTracker()
        tracker.recordNarrationContext(
            category = "TASK_COMPLETION",
            narrationId = "nar_42",
            playbackGeneration = 3,
            activeScreenVersion = 4,
            sourceScreenVersion = 2,
            nowElapsedMs = clockMs,
            forcePublish = true,
        )
        tracker.recordBufferMetrics(
            bufferedAudioMs = 40.0,
            audioTrackPendingMs = 20.0,
            chunksReceived = buffer.chunksReceived,
            chunksPlayed = buffer.chunksPlayed,
            cancelledUtterances = buffer.cancelledUtterances,
            stalePacketsRejected = buffer.stalePacketsRejected,
            audioUnderruns = buffer.underruns,
            nowElapsedMs = clockMs,
            forcePublish = true,
        )
        val snap: AudioDiagnosticsSnapshot = tracker.snapshot()
        assertEquals("TASK_COMPLETION", snap.currentNarrationCategory)
        assertEquals("nar_42", snap.activeNarrationId)
        assertEquals(3, snap.playbackGeneration)
        assertEquals(4, snap.activeScreenVersion)
        assertEquals(2, snap.sourceScreenVersion)
        assertEquals(40.0, snap.bufferedAudioMs, 0.01)
        assertEquals(1L, snap.chunksReceived)
        assertEquals(1L, snap.chunksPlayed)
        // Verify diagnostics string contains no sensitive keys or payloads
        val serialized = snap.toString().lowercase()
        assertFalse(serialized.contains("transcript"))
        assertFalse(serialized.contains("password"))
        assertFalse(serialized.contains("token"))
    }

    @Test
    fun liveBurstTwoSecondsPlaysAllChunksInOrderAndClearsOnInterrupt() {
        var nowMs = 1_000L
        val buffer = AdaptiveJitterBuffer(
            targetMinMs = 40.0,
            targetMaxMs = 100.0,
            adaptiveMaxMs = 8_000.0,
            maxWaitForTargetMs = 50L,
            elapsedMsProvider = { nowMs },
        )
        val live = PlaybackLiveState(activePlaybackGen = 0, activeGoalRev = 0, activeScreenRev = 1)

        // 40 x 50 ms = 2,000 ms burst arriving instantaneously at playbackGen = 0
        for (seq in 0 until 40) {
            val res = buffer.enqueue(
                envelope(
                    playbackGen = 0,
                    seq = seq,
                    goalRev = 0,
                    screenRev = 0,
                    narrationId = "live_turn_greet",
                    expiry = ExpiryPolicyCode.ON_GOAL_CHANGE,
                    durationMs = 50,
                ),
                live,
            )
            assertTrue("seq=$seq should be accepted", res.accepted)
        }
        assertEquals(0L, buffer.stalePacketsRejected)
        assertEquals(0L, buffer.cancelledUtterances)
        assertEquals(2_000.0, buffer.bufferedMs(), 0.01)

        // Drain all 40 chunks in exact sequence order (even after screen advances 1 -> 2)
        val liveAfterTick = live.copy(activeScreenRev = 2)
        for (seq in 0 until 40) {
            val out = buffer.dequeueNext(liveAfterTick)
            assertNotNull("seq=$seq should dequeue", out.envelope)
            assertEquals(seq, out.envelope!!.sequenceNumber)
        }
        assertEquals(0.0, buffer.bufferedMs(), 0.01)

        // Interrupt still clears immediately
        assertTrue(buffer.enqueue(envelope(playbackGen = 0, seq = 0, goalRev = 0, screenRev = 2, narrationId = "live_turn_2", durationMs = 50), liveAfterTick).accepted)
        buffer.clearAll(countAsCancellation = true)
        assertEquals(0, buffer.bufferedPacketCount())
        assertEquals(1L, buffer.cancelledUtterances)
    }

    @Test
    fun acceptsNewerServerGoalRevisionAndRejectsOlderGoalRevision() {
        val buffer = AdaptiveJitterBuffer(elapsedMsProvider = { 1_000L })
        val live = PlaybackLiveState(activePlaybackGen = 2, activeGoalRev = 1, activeScreenRev = 3)

        val newerGoal = envelope(playbackGen = 2, seq = 0, goalRev = 2, screenRev = 3, narrationId = "nar_g2")
        assertTrue(buffer.enqueue(newerGoal, live).accepted)

        val staleGoalLive = live.copy(activeGoalRev = 2)
        val olderGoal = envelope(playbackGen = 2, seq = 0, goalRev = 1, screenRev = 3, narrationId = "nar_g1")
        val rejected = buffer.enqueue(olderGoal, staleGoalLive)
        assertFalse(rejected.accepted)
        assertEquals("stale_goal_rev", rejected.reason)
    }
}
