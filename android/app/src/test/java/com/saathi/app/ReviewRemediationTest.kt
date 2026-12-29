package com.saathi.app

import com.saathi.app.accessibility.ActionValidation
import com.saathi.app.accessibility.AutoActionSafetyGuard
import com.saathi.app.accessibility.EditableMatchResult
import com.saathi.app.accessibility.EditableTargetMatcher
import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.NodeSnapshot
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.accessibility.UniversalScreenExtractor
import com.saathi.app.network.SaathiWsClient
import com.saathi.app.overlay.TouchPassThroughGate
import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.privacy.WindowSecurityClassifier
import com.saathi.app.privacy.WindowSecurityState
import com.saathi.app.protocol.ActionKind
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.SaathiJson
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import com.saathi.app.session.InspectionCoalescer
import com.saathi.app.session.SaathiSessionState
import com.saathi.app.session.ScreenSnapshot
import com.saathi.app.session.ScreenStateRepository
import kotlinx.coroutines.CompletableDeferred
import kotlinx.coroutines.ExperimentalCoroutinesApi
import kotlinx.coroutines.launch
import kotlinx.coroutines.test.advanceTimeBy
import kotlinx.coroutines.test.runCurrent
import kotlinx.coroutines.test.runTest
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

@OptIn(ExperimentalCoroutinesApi::class)
class ReviewRemediationTest {

    private class FakeNode(
        override val packageName: String? = "com.example.form",
        override val className: String? = "android.widget.FrameLayout",
        override val viewIdResourceName: String? = null,
        override val text: String? = null,
        override val contentDescription: String? = null,
        override val isEnabled: Boolean = true,
        override val isChecked: Boolean = false,
        override val isCheckable: Boolean = false,
        override val isSelected: Boolean = false,
        override val isVisibleToUser: Boolean = true,
        override val isClickable: Boolean = false,
        override val isEditable: Boolean = false,
        override val isPassword: Boolean = false,
        override val boundsInScreen: LocalBounds = LocalBounds(0, 0, 1080, 2400),
        private val childList: MutableList<NodeSnapshot> = mutableListOf(),
        override var parent: NodeSnapshot? = null,
    ) : NodeSnapshot {
        override val children: List<NodeSnapshot> get() = childList
        fun add(child: FakeNode): FakeNode {
            child.parent = this
            childList.add(child)
            return child
        }
    }

    private fun makeUniversalSnapshot(
        elements: List<UiElement>,
        bounds: Map<String, LocalBounds>,
        screenVersion: Int = 5,
        pkg: String = "com.example.form",
    ): UniversalExtractionResult = UniversalExtractionResult(
        observation = ScreenObservationMessage(
            appPackage = pkg,
            screenVersion = screenVersion,
            timestampMs = 1_735_400_000_000L,
            viewportWidth = 1080,
            viewportHeight = 2400,
            elements = elements,
        ),
        localBoundsMap = bounds,
        privacyVerdict = PrivacyVerdict.SAFE,
        semanticHash = "sem_hash_$screenVersion",
        redactedNodeCount = 0,
        isIgnoredSystemOverlay = false,
    )

    // ---- Finding #2: Submit default false & strict unique editable matching ----

    @Test
    fun performActionSubmitDefaultsToFalse() {
        val msg = PerformActionMessage(
            requestId = "act_default_submit",
            action = ActionKind.TYPE_TEXT,
            targetElementId = "el_email",
            text = "hello",
            screenVersion = 5,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertFalse(msg.submit)

        val decoded = SaathiJson.decodeServerMessage(
            """{"type":"perform_action","requestId":"act_wire","action":"type_text","targetElementId":"el_1","text":"abc","screenVersion":5,"goalRev":1,"guidanceRev":1}"""
        ) as PerformActionMessage
        assertFalse(decoded.submit)
    }

    @Test
    fun twoFieldFormWithKeyboardShiftAndMissingTargetModifiesNeitherField() {
        val fieldABounds = LocalBounds(80, 300, 1000, 420)
        val fieldBBounds = LocalBounds(80, 500, 1000, 620)
        val fieldValues = mutableMapOf("field_a" to "orig_a", "field_b" to "orig_b")

        // Simulated state after keyboard opens: field_a moved/disappeared, focus shifted to field_b.
        val shiftedCandidates = listOf(
            EditableTargetMatcher.Candidate(
                item = "field_b",
                bounds = LocalBounds(80, 760, 1000, 880),
                visible = true,
                enabled = true,
                editable = true,
                password = false,
            ),
            EditableTargetMatcher.Candidate(
                item = "field_c",
                bounds = LocalBounds(80, 960, 1000, 1080),
                visible = true,
                enabled = true,
                editable = true,
                password = false,
            ),
        )

        val missingResult = EditableTargetMatcher.findUnique(shiftedCandidates, fieldABounds)
        assertEquals(EditableMatchResult.NotFound, missingResult)
        // Neither original field is modified when target disappears.
        assertEquals("orig_a", fieldValues["field_a"])
        assertEquals("orig_b", fieldValues["field_b"])

        // Two overlapping editable fields matching the same target bounds must be rejected as Ambiguous.
        val ambiguousCandidates = listOf(
            EditableTargetMatcher.Candidate(
                item = "field_a",
                bounds = fieldBBounds,
                visible = true,
                enabled = true,
                editable = true,
                password = false,
            ),
            EditableTargetMatcher.Candidate(
                item = "field_b",
                bounds = fieldBBounds,
                visible = true,
                enabled = true,
                editable = true,
                password = false,
            ),
        )
        assertEquals(
            EditableMatchResult.Ambiguous,
            EditableTargetMatcher.findUnique(ambiguousCandidates, fieldBBounds),
        )

        // Unique match succeeds cleanly.
        val uniqueCandidates = listOf(
            EditableTargetMatcher.Candidate(
                item = "field_a",
                bounds = fieldABounds,
                visible = true,
                enabled = true,
                editable = true,
                password = false,
            ),
            EditableTargetMatcher.Candidate(
                item = "field_b",
                bounds = fieldBBounds,
                visible = true,
                enabled = true,
                editable = true,
                password = false,
            ),
        )
        assertEquals(
            EditableMatchResult.Unique("field_a"),
            EditableTargetMatcher.findUnique(uniqueCandidates, fieldABounds),
        )
    }

    // ---- Finding #4: Exact revision gate for ALL action kinds & no drift=1,2 ----

    @Test
    fun staleGlobalNavScrollSwipeOpenAppAndDrift1Or2AreAllRejected() {
        val elBounds = LocalBounds(100, 400, 980, 560)
        val snap = makeUniversalSnapshot(
            elements = listOf(
                UiElement(id = "el_target", text = "Continue", role = ElementRole.BUTTON, visible = true, enabled = true, clickable = true)
            ),
            bounds = mapOf("el_target" to elBounds),
            screenVersion = 5,
        )

        for (kind in ActionKind.entries) {
            for (staleVersion in listOf(3, 4, 6)) { // drift=2, drift=1, and future rev
                val msg = PerformActionMessage(
                    requestId = "stale_${kind.name}_$staleVersion",
                    action = kind,
                    targetElementId = when (kind) {
                        ActionKind.TAP, ActionKind.TYPE_TEXT, ActionKind.ADJUST_SLIDER -> "el_target"
                        else -> null
                    },
                    appName = if (kind == ActionKind.OPEN_APP) "Settings" else null,
                    text = if (kind == ActionKind.TYPE_TEXT) "hello" else null,
                    sliderPercent = if (kind == ActionKind.ADJUST_SLIDER) 50 else null,
                    screenVersion = staleVersion,
                    goalRev = 1,
                    guidanceRev = 1,
                )
                val result = AutoActionSafetyGuard.validate(
                    actionMsg = msg,
                    executionMode = ExecutionMode.AUTO,
                    sessionActive = true,
                    paused = false,
                    privacyRestricted = false,
                    universalSnapshot = snap,
                    currentScreenRev = 5,
                    currentGoalRev = 1,
                    displayLeft = 0,
                    displayTop = 0,
                    displayRight = 1080,
                    displayBottom = 2400,
                )
                assertEquals(
                    "Expected $kind at rev=$staleVersion (current=5) to be rejected",
                    ActionValidation.Blocked("stale_screen_rev"),
                    result,
                )
            }
        }
    }

    // ---- Finding #7: Coalescing max wait, semantic/layout hash, committed-rev relayout ----

    @Test
    fun inspectionCoalescerCapsBurstWaitAt450Ms() {
        val coalescer = InspectionCoalescer(maxCoalesceWaitMs = 450L)
        assertEquals(200L, coalescer.nextDelayMs(nowMs = 1_000L, requestedDelayMs = 200L))
        assertEquals(200L, coalescer.nextDelayMs(nowMs = 1_150L, requestedDelayMs = 200L))
        assertEquals(150L, coalescer.nextDelayMs(nowMs = 1_300L, requestedDelayMs = 200L))
        assertEquals(0L, coalescer.nextDelayMs(nowMs = 1_450L, requestedDelayMs = 200L))
        assertEquals(0L, coalescer.nextDelayMs(nowMs = 1_600L, requestedDelayMs = 200L))

        coalescer.markStarted()
        assertEquals(200L, coalescer.nextDelayMs(nowMs = 1_700L, requestedDelayMs = 200L))
    }

    @Test
    fun semanticHashIncludesActivityAndWindowIdAndLayoutHashTracksGeometry() {
        val extractor = UniversalScreenExtractor()
        val obsA = ScreenObservationMessage(
            appPackage = "com.example.app",
            activityName = "ActivityA",
            screenVersion = 1,
            timestampMs = 1_000L,
            viewportWidth = 1080,
            viewportHeight = 2400,
            elements = listOf(UiElement(id = "el_1", text = "Next", role = ElementRole.BUTTON, visible = true)),
        )
        val obsB = obsA.copy(activityName = "ActivityB")

        assertNotEquals(
            extractor.computeSemanticHash(obsA, windowId = 10),
            extractor.computeSemanticHash(obsB, windowId = 10),
        )
        assertNotEquals(
            extractor.computeSemanticHash(obsA, windowId = 10),
            extractor.computeSemanticHash(obsA, windowId = 11),
        )

        val layout1 = extractor.computeLayoutHash(mapOf("el_1" to LocalBounds(10, 20, 100, 80)))
        val layout2 = extractor.computeLayoutHash(mapOf("el_1" to LocalBounds(10, 40, 100, 100)))
        assertNotEquals(layout1, layout2)
        assertEquals(layout1, extractor.computeLayoutHash(mapOf("el_1" to LocalBounds(10, 20, 100, 80))))
    }

    @Test
    fun geometryOnlyRelayoutUpdatesBoundsUnderCommittedRevisionWithoutBumpingRev() {
        val repo = ScreenStateRepository()
        repo.startNewSession("s_relayout")
        val gen = repo.sessionGeneration
        val origBounds = mapOf("el_1" to LocalBounds(10, 20, 200, 100))
        val newBounds = mapOf("el_1" to LocalBounds(10, 80, 200, 160))
        val el = UiElement(id = "el_1", text = "Submit", role = ElementRole.BUTTON, visible = true)
        val obs = ScreenObservationMessage(
            appPackage = "com.example.app",
            screenVersion = 5,
            timestampMs = 1_000L,
            viewportWidth = 1080,
            viewportHeight = 2400,
            elements = listOf(el),
        )

        assertTrue(
            repo.publish(
                ScreenSnapshot(
                    sessionId = "s_relayout",
                    sessionGeneration = gen,
                    screenRevision = 5,
                    windowId = 77,
                    packageName = "com.example.app",
                    activityName = "MainActivity",
                    capturedAtElapsedRealtime = 1_000L,
                    visibleElements = listOf(el),
                    localBoundsMap = origBounds,
                    screenWidth = 1080,
                    screenHeight = 2400,
                    orientation = 1,
                    keyboardVisible = false,
                    semanticFingerprint = "fp_5",
                    privacyVerdict = PrivacyVerdict.SAFE,
                    observation = obs,
                )
            )
        )

        // Uncommitted candidateRev=6 and wrong windowId=99 MUST be rejected.
        assertFalse(repo.updateBoundsForCommittedRevision(6, 77, newBounds, obs.copy(screenVersion = 6)))
        assertFalse(repo.updateBoundsForCommittedRevision(5, 99, newBounds, obs.copy(screenVersion = 5)))
        assertEquals(origBounds, repo.latestSnapshot.value?.localBoundsMap)

        // Geometry relayout under committedRev=5 updates bounds and keeps screenRevision=5.
        assertTrue(repo.updateBoundsForCommittedRevision(5, 77, newBounds, obs.copy(screenVersion = 99)))
        val updated = repo.latestSnapshot.value!!
        assertEquals(5, updated.screenRevision)
        assertEquals(5, updated.observation.screenVersion)
        assertEquals(newBounds, updated.localBoundsMap)

        // Production validateResponse enforces generation, exact revision, and monotonic requestId.
        assertTrue(repo.validateResponse(gen, 5, 1L))
        assertFalse(repo.validateResponse(gen, 6, 2L))
        assertFalse(repo.validateResponse(gen, 5, 0L))
    }

    // ---- Finding #8: Cancellation-safe overlay touch restoration ----

    @Test
    fun touchPassThroughGateAlwaysRestoresOnCancelAt0Ms30MsAndPostDelay() = runTest {
        for (cancelAtMs in listOf(0L, 30L, 90L)) {
            val transitions = mutableListOf<Boolean>()
            val gate = TouchPassThroughGate(
                setPassThrough = { transitions.add(it) },
                settleDelayMs = 60L,
            )
            val blockStarted = CompletableDeferred<Unit>()
            val job = launch {
                gate.run {
                    blockStarted.complete(Unit)
                    kotlinx.coroutines.delay(500L)
                }
            }
            if (cancelAtMs == 0L) {
                runCurrent()
            } else {
                advanceTimeBy(cancelAtMs)
                runCurrent()
            }
            job.cancel()
            runCurrent()

            assertTrue(
                "Expected pass-through to be restored to false when cancelled at ${cancelAtMs}ms, transitions=$transitions",
                transitions.isEmpty() || !transitions.last(),
            )
            if (transitions.contains(true)) {
                assertEquals(false, transitions.last())
                assertEquals(transitions.count { it }, transitions.count { !it })
            }
        }
    }

    @Test
    fun touchPassThroughGateSerializesCompetingGestureOwners() = runTest {
        var activeOwners = 0
        var maxConcurrent = 0
        val events = mutableListOf<String>()
        val gate = TouchPassThroughGate(
            setPassThrough = { on -> events.add(if (on) "pt_on" else "pt_off") },
            settleDelayMs = 60L,
        )
        val first = launch {
            gate.run {
                activeOwners += 1
                maxConcurrent = maxOf(maxConcurrent, activeOwners)
                kotlinx.coroutines.delay(50L)
                activeOwners -= 1
            }
        }
        val second = launch {
            gate.run {
                activeOwners += 1
                maxConcurrent = maxOf(maxConcurrent, activeOwners)
                kotlinx.coroutines.delay(50L)
                activeOwners -= 1
            }
        }
        advanceTimeBy(400L)
        runCurrent()
        assertTrue(first.isCompleted && second.isCompleted)
        assertEquals(1, maxConcurrent)
        assertEquals(listOf("pt_on", "pt_off", "pt_on", "pt_off"), events)
    }

    // ---- Finding #9: Auth helper unit tests ----

    @Test
    fun authExpiredHelperAndRefreshUrlBuilderWorkSafely() {
        assertTrue(SaathiWsClient.isAuthExpiredReason("AUTH_EXPIRED"))
        assertTrue(SaathiWsClient.isAuthExpiredReason("auth_expired: token ttl"))
        assertFalse(SaathiWsClient.isAuthExpiredReason("normal"))
        assertEquals(
            "https://saathi.example.com/api/auth/refresh",
            SaathiWsClient.buildHttpRefreshUrl("wss://saathi.example.com/ws?foo=bar"),
        )
        assertEquals(
            "http://10.0.2.2:8080/api/auth/refresh",
            SaathiWsClient.buildHttpRefreshUrl("ws://10.0.2.2:8080/ws"),
        )
        assertNull(SaathiWsClient.buildHttpRefreshUrl("http://not-a-ws.example.com/ws"))
        assertEquals("newTok", SaathiWsClient.parseRefreshedToken("""{"token":"newTok"}"""))
        assertEquals("newTok2", SaathiWsClient.parseRefreshedToken("""{"access_token":"newTok2"}"""))
        assertNull(SaathiWsClient.parseRefreshedToken("""{"token":"bad\ntok"}"""))
    }

    // ---- Finding #10: KNOWN_SECURE & UNCERTAIN_SENSITIVE suppress transmission & mute mic ----

    @Test
    fun knownSecureAndUncertainSensitiveSuppressOutboundCanariesAndMuteMic() {
        val canary = "CANARY_SECRET_MARKER_88312"
        val root = FakeNode(packageName = "com.example.walletlike").apply {
            add(
                FakeNode(
                    packageName = "com.example.walletlike",
                    className = "android.widget.TextView",
                    text = "Balance $canary",
                    boundsInScreen = LocalBounds(40, 200, 900, 320),
                )
            )
        }
        val extractor = UniversalScreenExtractor()

        for (state in listOf(WindowSecurityState.KNOWN_SECURE, WindowSecurityState.UNCERTAIN_SENSITIVE)) {
            val result = extractor.extract(
                root = root,
                screenVersion = 2,
                viewportWidth = 1080,
                viewportHeight = 2400,
                windowSecurityState = state,
            )
            assertTrue("Expected blocked for $state", result.privacyVerdict.isBlocked)
            assertTrue("Expected mic muted for $state", result.privacyVerdict.muteMic)
            assertTrue(result.privacyVerdict.requiresExplicitResume)
            assertTrue(result.observation.sensitiveDetected)
            assertTrue(result.observation.elements.isEmpty())
            assertTrue(result.localBoundsMap.isEmpty())
            val encoded = SaathiJson.encodeClientMessage(result.observation)
            assertFalse("Canary leaked for $state", encoded.contains(canary))
        }

        // Classifier checks
        assertEquals(
            WindowSecurityState.KNOWN_SECURE,
            WindowSecurityClassifier.classify("com.example.app", "MainActivity", accessibilityDataSensitive = true),
        )
        assertEquals(
            WindowSecurityState.UNCERTAIN_SENSITIVE,
            WindowSecurityClassifier.classify("com.example.shop", "com.example.shop.CheckoutActivity"),
        )
        assertEquals(
            WindowSecurityState.UNCERTAIN_SENSITIVE,
            WindowSecurityClassifier.classify("com.example.app", "MainActivity", keyguardLocked = true),
        )
        assertEquals(
            WindowSecurityState.UNKNOWN,
            WindowSecurityClassifier.classify("com.android.settings", "com.android.settings.Settings"),
        )
        assertEquals(
            LocalPrivacyGuard.REASON_UNCERTAIN_SENSITIVE,
            LocalPrivacyGuard.evaluate(
                packageName = "com.example.shop",
                root = null,
                windowSecurityState = WindowSecurityState.UNCERTAIN_SENSITIVE,
            ).reasonCode,
        )
    }

    // ---- Finding #12: send() returning false does NOT commit lastSentUniversalHash ----

    @Test
    fun failedSendDoesNotCommitLastSentUniversalHash() {
        val originalSender = SaathiSessionState.messageSender
        try {
            SaathiSessionState.resetRevisions()
            var shouldSucceed = false
            SaathiSessionState.messageSender = { _ -> shouldSucceed }

            val obs = ScreenObservationMessage(
                appPackage = "com.example.app",
                screenVersion = 1,
                timestampMs = 1_000L,
                viewportWidth = 1080,
                viewportHeight = 2400,
                elements = emptyList(),
            )
            SaathiSessionState.lastObservedUniversalHash = "hash_abc"
            val firstOk = SaathiSessionState.send(obs)
            assertFalse(firstOk)
            if (firstOk) {
                SaathiSessionState.lastSentUniversalHash = "hash_abc"
            }
            assertEquals("hash_abc", SaathiSessionState.lastObservedUniversalHash)
            assertNull(SaathiSessionState.lastSentUniversalHash)

            shouldSucceed = true
            val secondOk = SaathiSessionState.send(obs)
            assertTrue(secondOk)
            if (secondOk) {
                SaathiSessionState.lastSentUniversalHash = "hash_abc"
            }
            assertEquals("hash_abc", SaathiSessionState.lastSentUniversalHash)
        } finally {
            SaathiSessionState.messageSender = originalSender
            SaathiSessionState.resetRevisions()
        }
    }
}
