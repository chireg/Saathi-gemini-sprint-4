package com.saathi.app

import com.saathi.app.accessibility.ActionDedupeTracker
import com.saathi.app.accessibility.ActionValidation
import com.saathi.app.accessibility.AppNameMatcher
import com.saathi.app.accessibility.AutoActionSafetyGuard
import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.NodeSnapshot
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.accessibility.UniversalScreenExtractor
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.ActionKind
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.SaathiJson
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class DeploymentCandidateGuardTest {

    private class FakeNode(
        override val packageName: String? = "com.example.shop",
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

    private fun makeSnapshot(
        elements: List<UiElement>,
        bounds: Map<String, LocalBounds>,
        screenVersion: Int = 5,
    ): UniversalExtractionResult = UniversalExtractionResult(
        observation = ScreenObservationMessage(
            appPackage = "com.example.app",
            screenVersion = screenVersion,
            timestampMs = 1_700_000_000_000L,
            viewportWidth = 1080,
            viewportHeight = 2400,
            elements = elements,
        ),
        localBoundsMap = bounds,
        privacyVerdict = PrivacyVerdict.SAFE,
        semanticHash = "hash_dc",
        redactedNodeCount = 0,
        isIgnoredSystemOverlay = false,
    )

    @Test
    fun guideModeBlocksAllTenActionKinds() {
        val allKinds = ActionKind.entries
        assertEquals(11, allKinds.size)

        val elementBounds = LocalBounds(100, 400, 980, 560)
        val snap = makeSnapshot(
            elements = listOf(
                UiElement(
                    id = "el_target",
                    text = "Display",
                    role = ElementRole.BUTTON,
                    visible = true,
                    enabled = true,
                    clickable = true,
                )
            ),
            bounds = mapOf("el_target" to elementBounds),
        )

        for (kind in allKinds) {
            val msg = PerformActionMessage(
                requestId = "guide_${kind.name.lowercase()}",
                action = kind,
                targetElementId = when (kind) {
                    ActionKind.TAP, ActionKind.LONG_PRESS, ActionKind.TYPE_TEXT, ActionKind.ADJUST_SLIDER -> "el_target"
                    else -> null
                },
                appName = if (kind == ActionKind.OPEN_APP) "Settings" else null,
                text = if (kind == ActionKind.TYPE_TEXT) "hello" else null,
                sliderPercent = if (kind == ActionKind.ADJUST_SLIDER) 50 else null,
                screenVersion = 5,
                goalRev = 1,
                guidanceRev = 1,
            )

            val result = AutoActionSafetyGuard.validate(
                actionMsg = msg,
                executionMode = ExecutionMode.GUIDE,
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
                "Expected Guide Me to block $kind",
                ActionValidation.Blocked("auto_mode_disabled"),
                result,
            )
        }
    }

    @Test
    fun actionDedupeTrackerRejectsDuplicatesEvictsPast128AndResetsOnClear() {
        val tracker = ActionDedupeTracker()

        assertFalse(tracker.tryRegister(""))
        assertFalse(tracker.tryRegister("   "))

        assertTrue(tracker.tryRegister("req_0"))
        assertFalse(tracker.tryRegister("req_0"))

        for (i in 1 until 128) {
            assertTrue("Expected req_$i to register", tracker.tryRegister("req_$i"))
        }
        // Cache is now full at 128 entries; req_0 is still retained.
        assertFalse(tracker.tryRegister("req_0"))
        // Touching req_0 refreshes its recency, so req_1 becomes the least recently used.
        assertTrue(tracker.tryRegister("req_128"))
        assertTrue("Expected LRU entry req_1 to be evicted", tracker.tryRegister("req_1"))
        // req_0 should still be present after touching it before req_128 was inserted.
        assertFalse("Expected refreshed req_0 to remain tracked", tracker.tryRegister("req_0"))
        assertFalse("Expected newest req_128 to remain tracked", tracker.tryRegister("req_128"))

        // Clear resets all seen IDs.
        tracker.clear()
        assertTrue(tracker.tryRegister("req_0"))
        assertTrue(tracker.tryRegister("req_128"))
    }

    @Test
    fun cautionGuardBlocksBookingsAndPermissionSecurityLabelsWhileAllowingReadOnlyHistory() {
        val btnBounds = LocalBounds(100, 1200, 980, 1360)
        val blockedLabels = listOf(
            "Confirm Ride",
            "Book Now",
            "Request Uber",
            "Confirm Booking",
            "Reserve Now",
            "Confirm Pickup",
            "Allow all the time",
            "Grant permission",
            "Install unknown apps",
            "Device admin",
            "Disable screen lock",
            "Turn off Play Protect",
            "Remove fingerprint",
        )

        for ((index, label) in blockedLabels.withIndex()) {
            val snap = makeSnapshot(
                elements = listOf(
                    UiElement(
                        id = "el_caution_$index",
                        text = label,
                        role = ElementRole.BUTTON,
                        visible = true,
                        enabled = true,
                        clickable = true,
                    )
                ),
                bounds = mapOf("el_caution_$index" to btnBounds),
            )
            val msg = PerformActionMessage(
                requestId = "caution_$index",
                action = ActionKind.TAP,
                targetElementId = "el_caution_$index",
                screenVersion = 5,
                goalRev = 1,
                guidanceRev = 1,
            )
            assertEquals(
                "Expected caution block for '$label'",
                ActionValidation.Blocked("caution_confirmation_required"),
                AutoActionSafetyGuard.validate(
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
                ),
            )
        }

        val readOnlySnap = makeSnapshot(
            elements = listOf(
                UiElement(
                    id = "el_order_history",
                    text = "Order history",
                    role = ElementRole.LIST_ITEM,
                    visible = true,
                    enabled = true,
                    clickable = true,
                )
            ),
            bounds = mapOf("el_order_history" to btnBounds),
        )
        val historyMsg = PerformActionMessage(
            requestId = "readonly_hist",
            action = ActionKind.TAP,
            targetElementId = "el_order_history",
            screenVersion = 5,
            goalRev = 1,
            guidanceRev = 1,
        )
        val historyResult = AutoActionSafetyGuard.validate(
            actionMsg = historyMsg,
            executionMode = ExecutionMode.AUTO,
            sessionActive = true,
            paused = false,
            privacyRestricted = false,
            universalSnapshot = readOnlySnap,
            currentScreenRev = 5,
            currentGoalRev = 1,
            displayLeft = 0,
            displayTop = 0,
            displayRight = 1080,
            displayBottom = 2400,
        )
        assertTrue(historyResult is ActionValidation.Allowed)
    }

    @Test
    fun outboundPrivacyBoundaryDropsAllSyntheticCanarySecretsAndBounds() {
        val canaryOtp = "CANARY_OTP_948271"
        val canaryPassword = "CANARY_PW_7391"
        val canaryCard = "CANARY_CARD_4532015112830366"

        val root = FakeNode(packageName = "com.example.shop")
        root.add(
            FakeNode(
                className = "android.widget.EditText",
                viewIdResourceName = "com.example.shop:id/otp_input",
                text = "Enter OTP $canaryOtp",
                isEditable = true,
                boundsInScreen = LocalBounds(80, 400, 1000, 520),
            )
        )
        root.add(
            FakeNode(
                className = "android.widget.EditText",
                viewIdResourceName = "com.example.shop:id/password_input",
                text = canaryPassword,
                isPassword = true,
                isEditable = true,
                boundsInScreen = LocalBounds(80, 560, 1000, 680),
            )
        )
        root.add(
            FakeNode(
                className = "android.widget.EditText",
                viewIdResourceName = "com.example.shop:id/card_number",
                text = "Card number $canaryCard",
                isEditable = true,
                boundsInScreen = LocalBounds(80, 720, 1000, 840),
            )
        )

        val extractor = UniversalScreenExtractor()
        val result = extractor.extract(
            root = root,
            screenVersion = 9,
            viewportWidth = 1080,
            viewportHeight = 2400,
            timestampMs = 1_735_400_000_000L,
            appLabel = "Example Shop",
        )

        assertTrue(result.privacyVerdict.isBlocked)
        assertTrue(result.observation.sensitiveDetected)
        assertEquals(0, result.observation.elements.size)
        assertEquals(0, result.localBoundsMap.size)

        val encoded = SaathiJson.encodeClientMessage(result.observation)
        assertFalse(encoded.contains(canaryOtp))
        assertFalse(encoded.contains(canaryPassword))
        assertFalse(encoded.contains(canaryCard))
    }

    @Test
    fun appNameMatcherResolvesGooglePrefixedAppsWithoutHardcoding() {
        val candidates = listOf(
            AppNameMatcher.AppCandidate("Maps", "com.google.android.apps.maps"),
            AppNameMatcher.AppCandidate("Chrome", "com.android.chrome"),
            AppNameMatcher.AppCandidate("Files", "com.google.android.apps.nbu.files"),
            AppNameMatcher.AppCandidate("Play Store", "com.android.vending"),
        )
        assertEquals(
            "com.google.android.apps.maps",
            AppNameMatcher.findBestMatch("Google Maps", candidates)?.packageName,
        )
        assertEquals(
            "com.android.chrome",
            AppNameMatcher.findBestMatch("Google Chrome", candidates)?.packageName,
        )
        assertEquals(
            "com.google.android.apps.nbu.files",
            AppNameMatcher.findBestMatch("Files", candidates)?.packageName,
        )
        assertEquals(
            "com.android.vending",
            AppNameMatcher.findBestMatch("Play Store", candidates)?.packageName,
        )
        assertNull(AppNameMatcher.findBestMatch("NonExistentApp", candidates))
    }

    @Test
    fun selfAppAllowsOpenAppAndBlocksStopControlInAutoMode() {
        val btnBounds = LocalBounds(100, 1800, 500, 1960)
        val selfSnap = UniversalExtractionResult(
            observation = ScreenObservationMessage(
                appPackage = "com.saathi.app",
                screenVersion = 2,
                timestampMs = 1_700_000_000_000L,
                viewportWidth = 1080,
                viewportHeight = 2400,
                elements = listOf(
                    UiElement(
                        id = "el_stop",
                        resourceId = "stopButton",
                        text = "Stop",
                        role = ElementRole.BUTTON,
                        visible = true,
                        enabled = true,
                        clickable = true,
                    )
                ),
            ),
            localBoundsMap = mapOf("el_stop" to btnBounds),
            privacyVerdict = PrivacyVerdict.SAFE,
            semanticHash = "hash_self",
            redactedNodeCount = 0,
            isIgnoredSystemOverlay = false,
        )

        val openMaps = PerformActionMessage(
            requestId = "self_open_maps",
            action = ActionKind.OPEN_APP,
            appName = "Maps",
            screenVersion = 2,
            goalRev = 1,
            guidanceRev = 1,
        )
        val openResult = AutoActionSafetyGuard.validate(
            actionMsg = openMaps,
            executionMode = ExecutionMode.AUTO,
            sessionActive = true,
            paused = false,
            privacyRestricted = false,
            universalSnapshot = selfSnap,
            currentScreenRev = 2,
            currentGoalRev = 1,
            displayLeft = 0,
            displayTop = 0,
            displayRight = 1080,
            displayBottom = 2400,
        )
        assertTrue(openResult is ActionValidation.Allowed)

        val tapStop = PerformActionMessage(
            requestId = "self_tap_stop",
            action = ActionKind.TAP,
            targetElementId = "el_stop",
            screenVersion = 2,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertEquals(
            ActionValidation.Blocked("self_session_control_protected"),
            AutoActionSafetyGuard.validate(
                actionMsg = tapStop,
                executionMode = ExecutionMode.AUTO,
                sessionActive = true,
                paused = false,
                privacyRestricted = false,
                universalSnapshot = selfSnap,
                currentScreenRev = 2,
                currentGoalRev = 1,
                displayLeft = 0,
                displayTop = 0,
                displayRight = 1080,
                displayBottom = 2400,
            ),
        )
    }
}
