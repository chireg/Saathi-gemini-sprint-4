package com.saathi.app

import com.saathi.app.accessibility.ExtractionResult
import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.overlay.HighlightTargetResolver
import com.saathi.app.overlay.TargetResolution
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.ControlItem
import com.saathi.app.protocol.ControlKind
import com.saathi.app.protocol.ControlRole
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.ScreenType
import com.saathi.app.protocol.UiElement
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class UniversalHighlightTargetTest {

    private fun universalSnapshot(
        appPackage: String,
        elements: List<UiElement>,
        boundsMap: Map<String, LocalBounds>,
        screenVersion: Int = 5,
        privacyVerdict: PrivacyVerdict = PrivacyVerdict.SAFE,
        isIgnoredSystemOverlay: Boolean = false,
    ): UniversalExtractionResult {
        return UniversalExtractionResult(
            observation = ScreenObservationMessage(
                appPackage = appPackage,
                screenVersion = screenVersion,
                timestampMs = 1_700_000_000_000L,
                viewportWidth = 1080,
                viewportHeight = 2400,
                elements = elements,
            ),
            localBoundsMap = boundsMap,
            privacyVerdict = privacyVerdict,
            semanticHash = "hash_$appPackage",
            redactedNodeCount = 0,
            isIgnoredSystemOverlay = isIgnoredSystemOverlay,
        )
    }

    private fun clockSnapshot(
        foregroundPackage: String = "com.google.android.deskclock",
        controls: List<ControlItem>,
        boundsMap: Map<String, LocalBounds>,
        isClockForeground: Boolean = true,
    ): ExtractionResult {
        return ExtractionResult(
            isClockForeground = isClockForeground,
            foregroundPackage = foregroundPackage,
            screen = ScreenType.ALARM_LIST,
            controls = controls,
            persistedAlarms = emptyList(),
            localBoundsMap = boundsMap,
            skippedSensitiveCount = 0,
            ambiguousDayNodesSkipped = 0,
        )
    }

    private fun highlight(
        controlId: String = "el_1",
        screenRev: Int = 5,
        goalRev: Int = 0,
        guidanceRev: Int = 1,
        cueLabel: String = "Tap Bluetooth",
    ) = HighlightMessage(
        requestId = "req_1",
        controlId = controlId,
        screenRev = screenRev,
        goalRev = goalRev,
        guidanceRev = guidanceRev,
        cueLabel = cueLabel,
    )

    private fun resolveDefault(
        highlight: HighlightMessage = highlight(),
        universal: UniversalExtractionResult? = null,
        clock: ExtractionResult? = null,
        sessionActive: Boolean = true,
        paused: Boolean = false,
        privacyRestricted: Boolean = false,
        currentScreenRev: Int = 5,
        currentGoalRev: Int = 1,
        currentGuidanceRev: Int = 1,
    ): TargetResolution = HighlightTargetResolver.resolve(
        highlight = highlight,
        universalSnapshot = universal,
        clockSnapshot = clock,
        sessionActive = sessionActive,
        paused = paused,
        privacyRestricted = privacyRestricted,
        currentScreenRev = currentScreenRev,
        currentGoalRev = currentGoalRev,
        currentGuidanceRev = currentGuidanceRev,
        displayLeft = 0,
        displayTop = 0,
        displayRight = 1080,
        displayBottom = 2400,
    )

    @Test
    fun acceptsValidTargetInSettings() {
        val bounds = LocalBounds(100, 300, 980, 460)
        val snapshot = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(
                UiElement(
                    id = "el_1",
                    text = "Bluetooth",
                    role = ElementRole.LIST_ITEM,
                    visible = true,
                    enabled = true,
                    clickable = true,
                )
            ),
            boundsMap = mapOf("el_1" to bounds),
        )
        val result = resolveDefault(universal = snapshot)
        assertTrue(result is TargetResolution.Found)
        val found = result as TargetResolution.Found
        assertEquals(bounds, found.bounds)
        assertEquals("Bluetooth", found.label)
    }

    @Test
    fun acceptsValidTargetInPhotos() {
        val bounds = LocalBounds(40, 2100, 300, 2280)
        val snapshot = universalSnapshot(
            appPackage = "com.google.android.apps.photos",
            elements = listOf(
                UiElement(
                    id = "el_share",
                    text = null,
                    contentDescription = "Share photo",
                    role = ElementRole.BUTTON,
                    visible = true,
                    enabled = true,
                    clickable = true,
                )
            ),
            boundsMap = mapOf("el_share" to bounds),
        )
        val result = resolveDefault(
            highlight = highlight(controlId = "el_share", cueLabel = "Share"),
            universal = snapshot,
        )
        assertTrue(result is TargetResolution.Found)
        val found = result as TargetResolution.Found
        assertEquals(bounds, found.bounds)
        assertEquals("Share photo", found.label)
    }

    @Test
    fun acceptsValidTargetInClockFallback() {
        val bounds = LocalBounds(420, 1950, 660, 2190)
        val clock = clockSnapshot(
            foregroundPackage = "com.google.android.deskclock",
            controls = listOf(
                ControlItem(
                    id = "add_alarm",
                    role = ControlRole.BUTTON,
                    kind = ControlKind.ADD_ALARM,
                    label = "Add alarm",
                    enabled = true,
                    visible = true,
                )
            ),
            boundsMap = mapOf("add_alarm" to bounds),
        )
        val result = resolveDefault(
            highlight = highlight(controlId = "add_alarm", cueLabel = "Add alarm"),
            universal = null,
            clock = clock,
        )
        assertTrue(result is TargetResolution.Found)
        val found = result as TargetResolution.Found
        assertEquals(bounds, found.bounds)
        assertEquals("Add alarm", found.label)
    }

    @Test
    fun rejectsHiddenDisabledStaleOffscreenAndMissingBounds() {
        val onScreenBounds = LocalBounds(100, 300, 500, 420)

        // Hidden
        val hiddenSnap = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(UiElement(id = "el_1", text = "Hidden", visible = false, enabled = true)),
            boundsMap = mapOf("el_1" to onScreenBounds),
        )
        assertEquals(
            TargetResolution.Rejected("control_not_visible"),
            resolveDefault(universal = hiddenSnap),
        )

        // Disabled
        val disabledSnap = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(UiElement(id = "el_1", text = "Disabled", visible = true, enabled = false)),
            boundsMap = mapOf("el_1" to onScreenBounds),
        )
        assertEquals(
            TargetResolution.Rejected("control_disabled"),
            resolveDefault(universal = disabledSnap),
        )

        // Stale screenRev
        val validSnap = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(UiElement(id = "el_1", text = "OK", visible = true, enabled = true)),
            boundsMap = mapOf("el_1" to onScreenBounds),
        )
        assertEquals(
            TargetResolution.Rejected("stale_screen_rev"),
            resolveDefault(highlight = highlight(screenRev = 4), universal = validSnap, currentScreenRev = 5),
        )

        // Offscreen
        val offscreenSnap = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(UiElement(id = "el_1", text = "Offscreen", visible = true, enabled = true)),
            boundsMap = mapOf("el_1" to LocalBounds(100, 2500, 500, 2650)),
        )
        assertEquals(
            TargetResolution.Rejected("bounds_offscreen"),
            resolveDefault(universal = offscreenSnap),
        )

        // Missing bounds
        val missingBoundsSnap = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(UiElement(id = "el_1", text = "No bounds", visible = true, enabled = true)),
            boundsMap = emptyMap(),
        )
        assertEquals(
            TargetResolution.Rejected("missing_bounds"),
            resolveDefault(universal = missingBoundsSnap),
        )
    }

    @Test
    fun hardBlocksOnPrivacyRestrictions() {
        val bounds = LocalBounds(100, 300, 500, 420)
        val safeSnap = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(UiElement(id = "el_1", text = "Display", visible = true, enabled = true)),
            boundsMap = mapOf("el_1" to bounds),
        )
        assertEquals(
            TargetResolution.Rejected("privacy_restricted"),
            resolveDefault(universal = safeSnap, privacyRestricted = true),
        )

        val blockedSnap = universalSnapshot(
            appPackage = "com.phonepe.app",
            elements = listOf(UiElement(id = "el_1", text = "Pay", visible = true, enabled = true)),
            boundsMap = mapOf("el_1" to bounds),
            privacyVerdict = PrivacyVerdict(
                isBlocked = true,
                muteMic = true,
                reasonCode = "banking_payment_app",
                userMessage = "Paused for privacy",
                requiresExplicitResume = true,
            ),
        )
        assertEquals(
            TargetResolution.Rejected("privacy_restricted"),
            resolveDefault(universal = blockedSnap, privacyRestricted = false),
        )
    }

    @Test
    fun doesNotRejectV2HighlightWhenGoalRevIsZeroAndCurrentGoalRevIsTwo() {
        val bounds = LocalBounds(80, 500, 960, 660)
        val snapshot = universalSnapshot(
            appPackage = "com.android.settings",
            elements = listOf(
                UiElement(
                    id = "el_1",
                    text = "Display size and text",
                    role = ElementRole.LIST_ITEM,
                    visible = true,
                    enabled = true,
                )
            ),
            boundsMap = mapOf("el_1" to bounds),
        )
        val result = resolveDefault(
            highlight = highlight(screenRev = 5, goalRev = 0, guidanceRev = 1),
            universal = snapshot,
            currentScreenRev = 5,
            currentGoalRev = 2,
            currentGuidanceRev = 1,
        )
        assertTrue(result is TargetResolution.Found)
        assertEquals(bounds, (result as TargetResolution.Found).bounds)

        // When both are > 0 and highlight.goalRev < currentGoalRev, it MUST reject.
        assertEquals(
            TargetResolution.Rejected("stale_goal_rev"),
            resolveDefault(
                highlight = highlight(screenRev = 5, goalRev = 1, guidanceRev = 1),
                universal = snapshot,
                currentScreenRev = 5,
                currentGoalRev = 2,
                currentGuidanceRev = 1,
            ),
        )
    }
}
