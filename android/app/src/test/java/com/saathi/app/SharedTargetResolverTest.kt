package com.saathi.app

import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.SharedTargetResolver
import com.saathi.app.accessibility.SharedTargetResult
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.overlay.HighlightTargetResolver
import com.saathi.app.overlay.TargetResolution
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.ActionKind
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import org.junit.Assert.assertEquals
import org.junit.Assert.assertTrue
import org.junit.Test

class SharedTargetResolverTest {

    private fun makeSnapshot(
        elements: List<UiElement>,
        bounds: Map<String, LocalBounds>,
        screenVersion: Int = 5,
        privacyBlocked: Boolean = false,
        ignoredOverlay: Boolean = false,
    ): UniversalExtractionResult {
        val verdict = if (privacyBlocked) {
            PrivacyVerdict(
                isBlocked = true,
                muteMic = true,
                reasonCode = "sensitive_screen",
                userMessage = "Paused for privacy",
                requiresExplicitResume = true,
            )
        } else {
            PrivacyVerdict.SAFE
        }
        return UniversalExtractionResult(
            observation = ScreenObservationMessage(
                appPackage = "com.example.maps",
                appLabel = "Maps",
                screenTitle = "Directions",
                screenVersion = screenVersion,
                timestampMs = 1_000L,
                viewportWidth = 1080,
                viewportHeight = 2400,
                elements = elements,
                sensitiveDetected = privacyBlocked,
            ),
            localBoundsMap = bounds,
            privacyVerdict = verdict,
            semanticHash = "hash_$screenVersion",
            redactedNodeCount = elements.count { it.sensitiveRedacted },
            isIgnoredSystemOverlay = ignoredOverlay,
        )
    }

    @Test
    fun resolvesSameVerifiedTargetForGuideAndAuto() {
        val el = UiElement(
            id = "btn_walk",
            text = "Walking",
            role = ElementRole.BUTTON,
            clickable = true,
            visible = true,
            enabled = true,
        )
        val snap = makeSnapshot(
            elements = listOf(el),
            bounds = mapOf("btn_walk" to LocalBounds(100, 400, 350, 520)),
            screenVersion = 7,
        )

        val shared = SharedTargetResolver.resolve(
            universalSnapshot = snap,
            elementId = "btn_walk",
            requestedScreenRev = 7,
            currentScreenRev = 7,
            displayLeft = 0,
            displayTop = 0,
            displayRight = 1080,
            displayBottom = 2400,
        )
        assertTrue(shared is SharedTargetResult.Resolved)
        val resolved = shared as SharedTargetResult.Resolved
        assertEquals("btn_walk", resolved.element.id)
        assertEquals("Walking", resolved.label)

        val highlightRes = HighlightTargetResolver.resolve(
            highlight = HighlightMessage(
                requestId = "h1",
                controlId = "btn_walk",
                screenRev = 7,
                goalRev = 1,
                guidanceRev = 1,
                cueLabel = "Tap Walking",
            ),
            universalSnapshot = snap,
            clockSnapshot = null,
            sessionActive = true,
            paused = false,
            privacyRestricted = false,
            currentScreenRev = 7,
            currentGoalRev = 1,
            currentGuidanceRev = 1,
            displayLeft = 0,
            displayTop = 0,
            displayRight = 1080,
            displayBottom = 2400,
        )
        assertTrue(highlightRes is TargetResolution.Found)
        val found = highlightRes as TargetResolution.Found
        assertEquals(resolved.bounds, found.bounds)
        assertEquals(resolved.label, found.label)
    }

    @Test
    fun rejectsTargetObscuredByKeyboardInset() {
        val el = UiElement(
            id = "btn_submit",
            text = "Done",
            role = ElementRole.BUTTON,
            clickable = true,
            visible = true,
            enabled = true,
        )
        val snap = makeSnapshot(
            elements = listOf(el),
            bounds = mapOf("btn_submit" to LocalBounds(200, 1800, 880, 1950)),
            screenVersion = 3,
        )

        val result = SharedTargetResolver.resolve(
            universalSnapshot = snap,
            elementId = "btn_submit",
            requestedScreenRev = 3,
            currentScreenRev = 3,
            displayLeft = 0,
            displayTop = 0,
            displayRight = 1080,
            displayBottom = 2400,
            keyboardHeightPx = 900,
        )
        assertTrue(result is SharedTargetResult.Rejected)
        assertEquals("obscured_by_keyboard", (result as SharedTargetResult.Rejected).reason)
    }

    @Test
    fun rejectsStaleDisabledHiddenRedactedAndPrivacyBlockedTargets() {
        val visible = UiElement(id = "ok", text = "OK", visible = true, enabled = true)
        val hidden = UiElement(id = "hid", text = "Hidden", visible = false, enabled = true)
        val disabled = UiElement(id = "dis", text = "Disabled", visible = true, enabled = false)
        val redacted = UiElement(
            id = "otp",
            text = null,
            visible = true,
            enabled = true,
            sensitiveRedacted = true,
        )
        val bounds = mapOf(
            "ok" to LocalBounds(10, 10, 100, 100),
            "hid" to LocalBounds(10, 10, 100, 100),
            "dis" to LocalBounds(10, 10, 100, 100),
            "otp" to LocalBounds(10, 10, 100, 100),
        )
        val snap = makeSnapshot(listOf(visible, hidden, disabled, redacted), bounds, screenVersion = 4)

        val stale = SharedTargetResolver.resolve(snap, "ok", 3, 4, 0, 0, 1080, 2400)
        assertEquals("stale_screen_rev", (stale as SharedTargetResult.Rejected).reason)

        val hidRes = SharedTargetResolver.resolve(snap, "hid", 4, 4, 0, 0, 1080, 2400)
        assertEquals("control_not_visible", (hidRes as SharedTargetResult.Rejected).reason)

        val disRes = SharedTargetResolver.resolve(snap, "dis", 4, 4, 0, 0, 1080, 2400)
        assertEquals("control_disabled", (disRes as SharedTargetResult.Rejected).reason)

        val redRes = SharedTargetResolver.resolve(snap, "otp", 4, 4, 0, 0, 1080, 2400)
        assertEquals("privacy_restricted", (redRes as SharedTargetResult.Rejected).reason)

        val privSnap = makeSnapshot(listOf(visible), bounds, screenVersion = 4, privacyBlocked = true)
        val privRes = SharedTargetResolver.resolve(privSnap, "ok", 4, 4, 0, 0, 1080, 2400)
        assertEquals("privacy_restricted", (privRes as SharedTargetResult.Rejected).reason)
    }

    @Test
    fun longPressActionKindExistsInProtocolEnum() {
        assertEquals("long_press", ActionKind.LONG_PRESS.name.lowercase())
    }
}
