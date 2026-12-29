package com.saathi.app

import com.saathi.app.accessibility.ActionValidation
import com.saathi.app.accessibility.AutoActionSafetyGuard
import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.ActionKind
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertTrue
import org.junit.Test

class AutoActionSafetyGuardTest {

    private fun makeSnapshot(
        elements: List<UiElement>,
        bounds: Map<String, LocalBounds>,
        screenVersion: Int = 4,
        verdict: PrivacyVerdict = PrivacyVerdict.SAFE,
    ): UniversalExtractionResult = UniversalExtractionResult(
        observation = ScreenObservationMessage(
            appPackage = "com.android.settings",
            screenVersion = screenVersion,
            timestampMs = 1_700_000_000_000L,
            viewportWidth = 1080,
            viewportHeight = 2400,
            elements = elements,
        ),
        localBoundsMap = bounds,
        privacyVerdict = verdict,
        semanticHash = "hash",
        redactedNodeCount = 0,
        isIgnoredSystemOverlay = false,
    )

    private fun validate(
        msg: PerformActionMessage,
        mode: ExecutionMode = ExecutionMode.AUTO,
        sessionActive: Boolean = true,
        paused: Boolean = false,
        privacyRestricted: Boolean = false,
        snapshot: UniversalExtractionResult? = null,
        currentScreenRev: Int = 4,
        currentGoalRev: Int = 1,
    ): ActionValidation = AutoActionSafetyGuard.validate(
        actionMsg = msg,
        executionMode = mode,
        sessionActive = sessionActive,
        paused = paused,
        privacyRestricted = privacyRestricted,
        universalSnapshot = snapshot,
        currentScreenRev = currentScreenRev,
        currentGoalRev = currentGoalRev,
        displayLeft = 0,
        displayTop = 0,
        displayRight = 1080,
        displayBottom = 2400,
    )

    @Test
    fun allowsSafeTapInAutoModeAndBlocksInGuideMode() {
        val btBounds = LocalBounds(100, 400, 980, 560)
        val snap = makeSnapshot(
            elements = listOf(
                UiElement(id = "el_bt", text = "Bluetooth", role = ElementRole.SWITCH, visible = true, enabled = true, clickable = true)
            ),
            bounds = mapOf("el_bt" to btBounds),
        )
        val tapMsg = PerformActionMessage(
            requestId = "act_1",
            action = ActionKind.TAP,
            targetElementId = "el_bt",
            screenVersion = 4,
            goalRev = 1,
            guidanceRev = 1,
        )

        val allowed = validate(tapMsg, mode = ExecutionMode.AUTO, snapshot = snap)
        assertTrue(allowed is ActionValidation.Allowed)
        assertEquals(btBounds, (allowed as ActionValidation.Allowed).bounds)

        val blocked = validate(tapMsg, mode = ExecutionMode.GUIDE, snapshot = snap)
        assertEquals(ActionValidation.Blocked("auto_mode_disabled"), blocked)
    }

    @Test
    fun blocksPrivacyLockedAndCautionControlsWhileAllowingReadOnlyBillHistory() {
        val btnBounds = LocalBounds(100, 1200, 980, 1360)

        for (dangerLabel in listOf("Pay Now", "Send message", "Delete account", "Place Order")) {
            val snap = makeSnapshot(
                elements = listOf(
                    UiElement(id = "el_danger", text = dangerLabel, role = ElementRole.BUTTON, visible = true, enabled = true, clickable = true)
                ),
                bounds = mapOf("el_danger" to btnBounds),
            )
            val msg = PerformActionMessage(
                requestId = "act_2",
                action = ActionKind.TAP,
                targetElementId = "el_danger",
                screenVersion = 4,
                goalRev = 1,
                guidanceRev = 1,
            )
            assertEquals(
                ActionValidation.Blocked("caution_confirmation_required"),
                validate(msg, snapshot = snap),
            )
        }

        val billHistorySnap = makeSnapshot(
            elements = listOf(
                UiElement(id = "el_hist", text = "Bill history", role = ElementRole.LIST_ITEM, visible = true, enabled = true, clickable = true)
            ),
            bounds = mapOf("el_hist" to btnBounds),
        )
        val histMsg = PerformActionMessage(
            requestId = "act_3",
            action = ActionKind.TAP,
            targetElementId = "el_hist",
            screenVersion = 4,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertTrue(validate(histMsg, snapshot = billHistorySnap) is ActionValidation.Allowed)

        assertEquals(
            ActionValidation.Blocked("privacy_restricted"),
            validate(histMsg, privacyRestricted = true, snapshot = billHistorySnap),
        )
    }

    @Test
    fun blocksFinancialAndPasswordAppsOnOpenAppAndSensitiveTextOnTypeText() {
        for (blockedApp in listOf("PhonePe", "1Password", "Google Pay", "HDFC Bank")) {
            val msg = PerformActionMessage(
                requestId = "act_open",
                action = ActionKind.OPEN_APP,
                appName = blockedApp,
                screenVersion = 0,
                goalRev = 1,
                guidanceRev = 1,
            )
            assertEquals(
                ActionValidation.Blocked("privacy_blocked_app"),
                validate(msg),
            )
        }

        assertFalse(AutoActionSafetyGuard.isBlockedAppName("Settings"))
        val safeOpen = PerformActionMessage(
            requestId = "act_open_ok",
            action = ActionKind.OPEN_APP,
            appName = "Settings",
            screenVersion = 0,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertTrue(validate(safeOpen) is ActionValidation.Allowed)

        val fieldSnap = makeSnapshot(
            elements = listOf(
                UiElement(id = "el_in", text = "Search", role = ElementRole.TEXT_FIELD, visible = true, enabled = true, clickable = true)
            ),
            bounds = mapOf("el_in" to LocalBounds(100, 200, 980, 340)),
        )
        val secretType = PerformActionMessage(
            requestId = "act_type_bad",
            action = ActionKind.TYPE_TEXT,
            targetElementId = "el_in",
            text = "My OTP 123456",
            screenVersion = 4,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertEquals(
            ActionValidation.Blocked("sensitive_text_blocked"),
            validate(secretType, snapshot = fieldSnap),
        )
    }

    @Test
    fun validatesSwipeAndSliderActionsStrictly() {
        val leftMsg = PerformActionMessage(
            requestId = "act_sw_l",
            action = ActionKind.SWIPE_LEFT,
            screenVersion = 4,
            goalRev = 1,
            guidanceRev = 1,
        )
        val rightMsg = PerformActionMessage(
            requestId = "act_sw_r",
            action = ActionKind.SWIPE_RIGHT,
            screenVersion = 4,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertTrue(validate(leftMsg) is ActionValidation.Allowed)
        assertTrue(validate(rightMsg) is ActionValidation.Allowed)
        assertEquals(
            ActionValidation.Blocked("auto_mode_disabled"),
            validate(leftMsg, mode = ExecutionMode.GUIDE),
        )

        val sliderSnap = makeSnapshot(
            elements = listOf(
                UiElement(id = "el_br", text = "Brightness", role = ElementRole.SLIDER, visible = true, enabled = true, clickable = true)
            ),
            bounds = mapOf("el_br" to LocalBounds(80, 400, 1000, 520)),
        )
        val okSlider = PerformActionMessage(
            requestId = "act_sl_ok",
            action = ActionKind.ADJUST_SLIDER,
            targetElementId = "el_br",
            sliderPercent = 80,
            screenVersion = 4,
            goalRev = 1,
            guidanceRev = 1,
        )
        assertTrue(validate(okSlider, snapshot = sliderSnap) is ActionValidation.Allowed)
        assertEquals(
            ActionValidation.Blocked("auto_mode_disabled"),
            validate(okSlider, mode = ExecutionMode.GUIDE, snapshot = sliderSnap),
        )
        val noBoundsSlider = okSlider.copy(requestId = "act_sl_nb", targetElementId = "missing")
        assertEquals(
            ActionValidation.Blocked("element_not_found"),
            validate(noBoundsSlider, snapshot = sliderSnap),
        )
    }
}
