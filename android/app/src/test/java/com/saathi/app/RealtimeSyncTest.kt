package com.saathi.app

import com.saathi.app.audio.PipelineLatencyTracker
import com.saathi.app.audio.SaathiMicrophoneService
import com.saathi.app.audio.TranscriptStreamMerger
import com.saathi.app.session.InspectionCoalescer
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class RealtimeSyncTest {

    @Test
    fun transcriptStreamMergerHandlesCumulativeAndIdenticalUpdates() {
        val merger = TranscriptStreamMerger()

        val r1 = merger.ingest("Tap", isFinal = false)
        assertEquals("Tap", r1.text)
        assertTrue(r1.changed)

        val r2 = merger.ingest("Tap the", isFinal = false)
        assertEquals("Tap the", r2.text)
        assertTrue(r2.changed)

        val r3 = merger.ingest("Tap the button", isFinal = false)
        assertEquals("Tap the button", r3.text)
        assertTrue(r3.changed)

        val r4 = merger.ingest("Tap the button", isFinal = false)
        assertEquals("Tap the button", r4.text)
        assertFalse(r4.changed)
        assertEquals("Tap the button", merger.currentText())
    }

    @Test
    fun transcriptStreamMergerHandlesOverlapAndPreservesIntentionalRepeat() {
        val merger = TranscriptStreamMerger()

        val first = merger.ingest("Tap the blue", isFinal = false)
        assertEquals("Tap the blue", first.text)
        assertTrue(first.changed)

        val overlap = merger.ingest("blue button now", isFinal = false)
        assertEquals("Tap the blue button now", overlap.text)
        assertTrue(overlap.changed)

        merger.reset()
        assertEquals("", merger.currentText())

        // Intentional repetition inside a single final or phrase must be preserved.
        val repeatPhrase = merger.ingest("no, no", isFinal = true)
        assertEquals("no, no", repeatPhrase.text)
        assertTrue(repeatPhrase.changed)
        // Reset on final clears internal buffer for the next utterance.
        assertEquals("", merger.currentText())
    }

    @Test
    fun transcriptStreamMergerResetsAfterFinalChunk() {
        val merger = TranscriptStreamMerger()

        val partial = merger.ingest("Turn on", isFinal = false)
        assertEquals("Turn on", partial.text)
        assertTrue(partial.changed)

        val finalized = merger.ingest("Turn on Bluetooth", isFinal = true)
        assertEquals("Turn on Bluetooth", finalized.text)
        assertTrue(finalized.changed)
        assertEquals("", merger.currentText())

        val next = merger.ingest("Open Uber", isFinal = false)
        assertEquals("Open Uber", next.text)
        assertTrue(next.changed)
    }

    @Test
    fun inspectionCoalescerCapsMaxWaitAt320Ms() {
        assertTrue(InspectionCoalescer.DEFAULT_MAX_COALESCE_WAIT_MS <= 320L)
        assertEquals(320L, InspectionCoalescer.DEFAULT_MAX_COALESCE_WAIT_MS)

        val coalescer = InspectionCoalescer()
        val firstDelay = coalescer.nextDelayMs(nowMs = 1000L, requestedDelayMs = 220L)
        assertEquals(220L, firstDelay)

        val secondDelay = coalescer.nextDelayMs(nowMs = 1200L, requestedDelayMs = 220L)
        assertEquals(120L, secondDelay)

        val starvedDelay = coalescer.nextDelayMs(nowMs = 1350L, requestedDelayMs = 220L)
        assertEquals(0L, starvedDelay)

        coalescer.markStarted()
        val afterStart = coalescer.nextDelayMs(nowMs = 1400L, requestedDelayMs = 180L)
        assertEquals(180L, afterStart)
    }

    @Test
    fun clearReasonAudioInterruptionPolicyMatchesSyncContract() {
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("narration_cancelled"))
        assertTrue(SaathiMicrophoneService.shouldInterruptAudioForClearReason("handoff_to_guide"))
        assertFalse(SaathiMicrophoneService.shouldInterruptAudioForClearReason("screen_change"))
    }

    @Test
    fun pipelineLatencyTrackerComputesP50P95AndMax() {
        val tracker = PipelineLatencyTracker()

        // Record deterministic series 1..100 ms for screen detect
        for (ms in 1L..100L) {
            tracker.recordScreenDetect(ms)
        }
        tracker.recordContextUpdate(10L)
        tracker.recordContextUpdate(20L)
        tracker.recordContextUpdate(30L)
        tracker.recordActionDispatch(5L)
        tracker.recordActionDispatch(15L)
        tracker.recordAudioInterrupt(2L)
        tracker.recordAudioInterrupt(4L)
        tracker.recordAudioInterrupt(6L)
        tracker.recordAudioInterrupt(8L)

        val snap = tracker.snapshot()
        assertEquals(100, snap.screenDetect.count)
        assertEquals(50L, snap.screenDetect.p50Ms)
        assertEquals(95L, snap.screenDetect.p95Ms)
        assertEquals(100L, snap.screenDetect.maxMs)

        assertEquals(3, snap.contextUpdate.count)
        assertEquals(20L, snap.contextUpdate.p50Ms)
        assertEquals(30L, snap.contextUpdate.maxMs)

        assertEquals(2, snap.actionDispatch.count)
        assertEquals(15L, snap.actionDispatch.maxMs)

        assertEquals(4, snap.audioInterrupt.count)
        assertEquals(8L, snap.audioInterrupt.maxMs)
    }
}
