package com.saathi.app

import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import com.saathi.app.session.ScreenSnapshot
import com.saathi.app.session.ScreenStateRepository
import com.saathi.app.session.WindowCandidate
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class ScreenStateRepositoryTest {

    private fun makeSnapshot(
        generation: Int,
        screenRevision: Int,
        capturedAtMs: Long,
        fingerprint: String,
        keyboardVisible: Boolean = false,
        pkg: String = "com.example.app",
    ): ScreenSnapshot {
        val el = UiElement(id = "el_1", text = "Open")
        return ScreenSnapshot(
            sessionId = "s_1",
            sessionGeneration = generation,
            screenRevision = screenRevision,
            windowId = 42,
            packageName = pkg,
            activityName = "MainActivity",
            capturedAtElapsedRealtime = capturedAtMs,
            visibleElements = listOf(el),
            localBoundsMap = emptyMap(),
            screenWidth = 1080,
            screenHeight = 2400,
            orientation = 1,
            keyboardVisible = keyboardVisible,
            semanticFingerprint = fingerprint,
            privacyVerdict = PrivacyVerdict.SAFE,
            observation = ScreenObservationMessage(
                appPackage = pkg,
                screenVersion = screenRevision,
                timestampMs = capturedAtMs,
                viewportWidth = 1080,
                viewportHeight = 2400,
                elements = listOf(el),
            ),
        )
    }

    @Test
    fun test03_sameActivityDifferentContentUpdatesRevisionAndFingerprint() {
        val repo = ScreenStateRepository()
        repo.startNewSession("s_1")
        val gen = repo.sessionGeneration

        assertTrue(repo.publish(makeSnapshot(gen, 1, 1000L, "fp_tab_one")))
        assertTrue(repo.publish(makeSnapshot(gen, 2, 1200L, "fp_tab_two")))

        val latest = repo.latestSnapshot.value!!
        assertEquals(2, latest.screenRevision)
        assertNotEquals("fp_tab_one", latest.semanticFingerprint)
    }

    @Test
    fun test09_foregroundReturnBumpsGenerationAndInvalidatesOldResponses() {
        val repo = ScreenStateRepository()
        repo.startNewSession("s_1")
        val oldGen = repo.sessionGeneration
        assertTrue(repo.publish(makeSnapshot(oldGen, 3, 2000L, "fp_old")))

        val newGen = repo.bumpGeneration("foreground_return")
        assertTrue(newGen > oldGen)
        assertFalse(repo.validateResponse(sessionGeneration = oldGen, screenRevision = 3, requestId = 1L))
        assertTrue(repo.publish(makeSnapshot(newGen, 4, 3000L, "fp_fresh")))
        assertTrue(repo.validateResponse(sessionGeneration = newGen, screenRevision = 4, requestId = 2L))
    }

    @Test
    fun test10_selectTargetWindowIgnoresKeyboardOverlayAndPicksDialog() {
        val candidates = listOf(
            WindowCandidate(
                windowId = 1,
                type = ScreenStateRepository.WINDOW_TYPE_ACCESSIBILITY_OVERLAY,
                packageName = "com.saathi.app",
                layer = 100,
                isActive = false,
                isFocused = false,
                hasRoot = true,
            ),
            WindowCandidate(
                windowId = 2,
                type = ScreenStateRepository.WINDOW_TYPE_INPUT_METHOD,
                packageName = "com.google.android.inputmethod.latin",
                layer = 80,
                isActive = false,
                isFocused = false,
                hasRoot = true,
            ),
            WindowCandidate(
                windowId = 3,
                type = ScreenStateRepository.WINDOW_TYPE_APPLICATION,
                packageName = "com.android.systemui",
                layer = 90,
                isActive = false,
                isFocused = false,
                hasRoot = true,
            ),
            WindowCandidate(
                windowId = 4,
                type = ScreenStateRepository.WINDOW_TYPE_APPLICATION,
                packageName = "com.example.shop",
                layer = 10,
                isActive = true,
                isFocused = false,
                hasRoot = true,
            ),
            WindowCandidate(
                windowId = 5,
                type = ScreenStateRepository.WINDOW_TYPE_APPLICATION,
                packageName = "com.example.shop",
                layer = 20, // Dialog / bottom sheet above base activity
                isActive = true,
                isFocused = true,
                hasRoot = true,
            ),
        )

        val result = ScreenStateRepository.selectTargetWindow(
            candidates = candidates,
            selfPackageName = "com.saathi.app",
        )
        assertTrue(result.keyboardVisible)
        assertTrue("com.google.android.inputmethod.latin" in result.imePackages)
        assertEquals(5, result.selected?.windowId)
        assertEquals("com.example.shop", result.selected?.packageName)
    }

    @Test
    fun test11_conflictingObservationSourcesRejectOlderScreenshot() {
        assertFalse(
            ScreenStateRepository.validateObservationSources(
                accessibilityCapturedAtMs = 5_000L,
                screenshotCapturedAtMs = 4_200L,
                maxDriftMs = 500L,
            )
        )
        assertTrue(
            ScreenStateRepository.validateObservationSources(
                accessibilityCapturedAtMs = 5_000L,
                screenshotCapturedAtMs = 4_750L,
                maxDriftMs = 500L,
            )
        )
        assertTrue(
            ScreenStateRepository.validateObservationSources(
                accessibilityCapturedAtMs = 5_000L,
                screenshotCapturedAtMs = null,
            )
        )
    }

    @Test
    fun test12_outOfOrderResponsesAndRegressedSnapshotsAreRejected() {
        val repo = ScreenStateRepository()
        repo.startNewSession("s_1")
        val gen = repo.sessionGeneration
        assertTrue(repo.publish(makeSnapshot(gen, 5, 5000L, "fp_5")))
        assertFalse(repo.publish(makeSnapshot(gen, 4, 5100L, "fp_4")))
        assertFalse(repo.publish(makeSnapshot(gen, 6, 4900L, "fp_old_ts")))

        assertTrue(repo.validateResponse(sessionGeneration = gen, screenRevision = 5, requestId = 10L))
        assertFalse(repo.validateResponse(sessionGeneration = gen, screenRevision = 5, requestId = 9L))
        assertFalse(repo.validateResponse(sessionGeneration = gen, screenRevision = 4, requestId = 11L))

        val diag = repo.diagnosticsSnapshot(nowElapsedRealtime = 5500L)
        assertEquals(2L, diag.snapshotsRejectedStale)
        assertEquals(1L, diag.responsesAccepted)
        assertEquals(2L, diag.responsesRejectedStale)
        assertEquals(500L, diag.observationAgeMs)
    }

    @Test
    fun selectTargetWindowSelectsSelfAppActivityWhileIgnoringSelfOverlayAndPreferringThirdParty() {
        val selfOverlay = WindowCandidate(
            windowId = 10,
            type = ScreenStateRepository.WINDOW_TYPE_ACCESSIBILITY_OVERLAY,
            packageName = "com.saathi.app",
            layer = 100,
            isActive = true,
            isFocused = true,
            hasRoot = true,
        )
        val selfActivity = WindowCandidate(
            windowId = 11,
            type = ScreenStateRepository.WINDOW_TYPE_APPLICATION,
            packageName = "com.saathi.app",
            layer = 10,
            isActive = true,
            isFocused = true,
            hasRoot = true,
        )
        val onlySelf = ScreenStateRepository.selectTargetWindow(
            candidates = listOf(selfOverlay, selfActivity),
            selfPackageName = "com.saathi.app",
        )
        assertEquals(11, onlySelf.selected?.windowId)
        assertEquals("com.saathi.app", onlySelf.selected?.packageName)

        // When a third-party app ties on focus/active (e.g. split-screen), third-party wins.
        val thirdParty = WindowCandidate(
            windowId = 12,
            type = ScreenStateRepository.WINDOW_TYPE_APPLICATION,
            packageName = "com.example.maps",
            layer = 5,
            isActive = true,
            isFocused = true,
            hasRoot = true,
        )
        val tieResult = ScreenStateRepository.selectTargetWindow(
            candidates = listOf(selfOverlay, selfActivity, thirdParty),
            selfPackageName = "com.saathi.app",
        )
        assertEquals(12, tieResult.selected?.windowId)
        assertEquals("com.example.maps", tieResult.selected?.packageName)
    }
}
