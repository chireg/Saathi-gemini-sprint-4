package com.saathi.app

import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.NodeSnapshot
import com.saathi.app.accessibility.UniversalScreenExtractor
import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.Orientation
import com.saathi.app.protocol.SaathiJson
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNotEquals
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class UniversalScreenExtractorTest {

    private class FakeNode(
        override val packageName: String? = "com.android.settings",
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
        val childList: MutableList<NodeSnapshot> = mutableListOf(),
        override var parent: NodeSnapshot? = null,
    ) : NodeSnapshot {
        override val children: List<NodeSnapshot> get() = childList

        fun add(child: FakeNode): FakeNode {
            child.parent = this
            childList.add(child)
            return child
        }
    }

    private val extractor = UniversalScreenExtractor()

    @Test
    fun extractsGenericSettingsScreenWithNormalizedBoundsAndSafeSerialization() {
        val root = FakeNode(packageName = "com.android.settings")
        root.add(
            FakeNode(
                className = "android.widget.TextView",
                viewIdResourceName = "com.android.settings:id/collapsing_toolbar_title",
                text = "Connected devices",
                boundsInScreen = LocalBounds(48, 120, 700, 220),
            )
        )
        root.add(
            FakeNode(
                className = "android.widget.Switch",
                viewIdResourceName = "com.android.settings:id/switch_widget",
                text = "Bluetooth",
                contentDescription = "Toggle Bluetooth",
                isClickable = true,
                isCheckable = true,
                isChecked = false,
                boundsInScreen = LocalBounds(810, 480, 1026, 600),
            )
        )

        val result = extractor.extract(
            root = root,
            screenVersion = 3,
            viewportWidth = 1080,
            viewportHeight = 2400,
            timestampMs = 1735389000000L,
            appLabel = "Settings",
        )

        assertFalse(result.privacyVerdict.isBlocked)
        assertFalse(result.isIgnoredSystemOverlay)
        assertEquals("com.android.settings", result.observation.appPackage)
        assertEquals("Connected devices", result.observation.screenTitle)
        assertEquals(Orientation.PORTRAIT, result.observation.orientation)
        assertEquals(3, result.observation.screenVersion)
        assertFalse(result.observation.sensitiveDetected)

        val switchEl = result.observation.elements.first { it.role == ElementRole.SWITCH }
        assertEquals("switch_widget", switchEl.resourceId)
        assertEquals("Bluetooth", switchEl.text)
        assertEquals(false, switchEl.checked)
        assertTrue(switchEl.clickable)
        assertTrue(switchEl.checkable)

        val bn = switchEl.boundsNorm!!
        assertEquals(4, bn.size)
        assertTrue(bn[0] in 0f..1f && bn[1] in 0f..1f && bn[2] in bn[0]..1f && bn[3] in bn[1]..1f)
        assertEquals(0.75f, bn[0], 0.01f)
        assertEquals(0.20f, bn[1], 0.01f)
        assertEquals(0.95f, bn[2], 0.01f)
        assertEquals(0.25f, bn[3], 0.01f)

        // Local bounds remain local and never appear in wire JSON.
        assertTrue(result.localBoundsMap.containsKey(switchEl.id))
        val json = SaathiJson.encodeClientMessage(result.observation)
        assertTrue(json.contains("\"type\":\"screen_observation\""))
        assertTrue(json.contains("\"boundsNorm\""))
        assertFalse(json.contains("\"left\""))
        assertFalse(json.contains("\"top\""))
        assertFalse(json.contains("\"right\""))
        assertFalse(json.contains("\"bottom\""))
    }

    @Test
    fun semanticHashIgnoresVolatileClockAndBatteryText() {
        fun makeScreen(timeText: String, batteryText: String): FakeNode {
            val root = FakeNode(packageName = "com.example.reader")
            root.add(FakeNode(className = "android.widget.TextView", text = timeText, boundsInScreen = LocalBounds(20, 20, 200, 80)))
            root.add(FakeNode(className = "android.widget.TextView", text = batteryText, boundsInScreen = LocalBounds(900, 20, 1050, 80)))
            root.add(FakeNode(className = "android.widget.Button", text = "Next page", isClickable = true, boundsInScreen = LocalBounds(100, 2000, 980, 2150)))
            return root
        }

        val first = extractor.extract(makeScreen("10:15 AM", "82%"), 1, 1080, 2400)
        val second = extractor.extract(makeScreen("10:16 AM", "81%"), 2, 1080, 2400)
        assertEquals(first.semanticHash, second.semanticHash)

        // Meaningful structural/text change produces a different hash.
        val changed = makeScreen("10:16 AM", "81%").apply {
            add(FakeNode(className = "android.widget.Button", text = "Bookmark", isClickable = true, boundsInScreen = LocalBounds(100, 1800, 980, 1950)))
        }
        val third = extractor.extract(changed, 3, 1080, 2400)
        assertNotEquals(first.semanticHash, third.semanticHash)
    }

    @Test
    fun ignoresSelfOverlayAndNonCredentialSystemUiShade() {
        val selfRoot = FakeNode(packageName = "com.saathi.app")
        selfRoot.add(FakeNode(packageName = "com.saathi.app", text = "Floating orb"))
        val selfResult = extractor.extract(selfRoot, 1, 1080, 2400)
        assertTrue(selfResult.isIgnoredSystemOverlay)
        assertTrue(selfResult.observation.elements.isEmpty())

        val shadeRoot = FakeNode(packageName = "com.android.systemui")
        shadeRoot.add(FakeNode(packageName = "com.android.systemui", text = "Wi-Fi"))
        val shadeResult = extractor.extract(shadeRoot, 2, 1080, 2400)
        assertTrue(shadeResult.isIgnoredSystemOverlay)
        assertFalse(shadeResult.privacyVerdict.isBlocked)
        assertTrue(shadeResult.observation.elements.isEmpty())
    }

    @Test
    fun blocksBankingAppAndEmitsZeroElementsOrLocalBounds() {
        val root = FakeNode(packageName = "com.phonepe.app")
        root.add(FakeNode(packageName = "com.phonepe.app", className = "android.widget.Button", text = "Pay ₹500", isClickable = true))
        val result = extractor.extract(root, 5, 1080, 2400)

        assertTrue(result.privacyVerdict.isBlocked)
        assertTrue(result.privacyVerdict.muteMic)
        assertEquals(LocalPrivacyGuard.REASON_BANKING_APP, result.privacyVerdict.reasonCode)
        assertTrue(result.observation.sensitiveDetected)
        assertFalse(result.observation.visualFallbackAllowed)
        assertTrue(result.observation.elements.isEmpty())
        assertTrue(result.localBoundsMap.isEmpty())
    }

    @Test
    fun redactsIndividualEmailPhoneAndSecretStringsInNormalApp() {
        val root = FakeNode(packageName = "com.example.help")
        root.add(FakeNode(packageName = "com.example.help", className = "android.widget.TextView", text = "Contact user@example.com"))
        root.add(FakeNode(packageName = "com.example.help", className = "android.widget.TextView", text = "Call +91 98765 43210"))
        root.add(FakeNode(packageName = "com.example.help", className = "android.widget.TextView", text = "AIzaSyFakeSecretKey1234567890"))
        root.add(FakeNode(packageName = "com.example.help", className = "android.widget.Button", text = "Help center", isClickable = true))

        val result = extractor.extract(root, 1, 1080, 2400)
        assertFalse(result.privacyVerdict.isBlocked)
        val texts = result.observation.elements.mapNotNull { it.text }
        assertEquals(listOf("Help center"), texts)
        assertNull(result.observation.visualSummary)
    }

    @Test
    fun capsElementCountAt200AndHandlesCyclesSafely() {
        val root = FakeNode(packageName = "com.example.big")
        repeat(240) { i ->
            root.add(
                FakeNode(
                    packageName = "com.example.big",
                    className = "android.widget.Button",
                    text = "Item $i",
                    isClickable = true,
                    boundsInScreen = LocalBounds(10, 10, 200, 100),
                )
            )
        }
        val result = extractor.extract(root, 1, 1080, 2400)
        assertEquals(200, result.observation.elements.size)
    }

    @Test
    fun detectsLandscapeOrientationWhenWidthExceedsHeight() {
        val root = FakeNode(packageName = "com.example.video", boundsInScreen = LocalBounds(0, 0, 2400, 1080))
        val result = extractor.extract(root, 1, 2400, 1080)
        assertEquals(Orientation.LANDSCAPE, result.observation.orientation)
    }

    @Test
    fun allowsAndroidSettingsMenuLabelsIncludingPasswordAndSecurity() {
        val root = FakeNode(packageName = "com.android.settings")
        root.add(FakeNode(className = "android.widget.TextView", text = "Settings", viewIdResourceName = "com.android.settings:id/collapsing_toolbar_title", boundsInScreen = LocalBounds(48, 120, 480, 210)))
        root.add(FakeNode(className = "android.widget.EditText", text = "Search settings", isEditable = true, isClickable = true, boundsInScreen = LocalBounds(48, 240, 1032, 360)))
        root.add(FakeNode(className = "android.widget.Switch", text = "Bluetooth", isClickable = true, isCheckable = true, isChecked = false, boundsInScreen = LocalBounds(48, 400, 1032, 540)))
        root.add(FakeNode(className = "android.widget.TextView", text = "Display & brightness", isClickable = true, boundsInScreen = LocalBounds(48, 560, 1032, 700)))
        root.add(FakeNode(className = "android.widget.TextView", text = "Password & security", isClickable = true, boundsInScreen = LocalBounds(48, 720, 1032, 860)))
        root.add(FakeNode(className = "android.widget.TextView", text = "Passwords & accounts", isClickable = true, boundsInScreen = LocalBounds(48, 880, 1032, 1020)))

        val result = extractor.extract(root, 2, 1080, 2400, appLabel = "Settings")
        assertFalse(result.privacyVerdict.isBlocked)
        assertFalse(result.privacyVerdict.muteMic)
        assertFalse(result.observation.sensitiveDetected)
        assertTrue(result.observation.elements.any { it.text == "Password & security" })
        assertTrue(result.observation.elements.any { it.text == "Passwords & accounts" })
        val btEl = result.observation.elements.first { it.text == "Bluetooth" }
        assertTrue(result.localBoundsMap.containsKey(btEl.id))
        val encoded = SaathiJson.encodeClientMessage(result.observation)
        assertTrue(encoded.contains("Bluetooth"))
    }

    @Test
    fun aggregatesCompoundRowLabelsAndPropagatesToUnlabelledSwitchWithoutLeakingRedactedNodes() {
        val root = FakeNode(
            packageName = "com.android.settings",
            className = "androidx.recyclerview.widget.RecyclerView",
        )
        val btRow = root.add(
            FakeNode(
                className = "android.widget.LinearLayout",
                isClickable = true,
                text = null,
                boundsInScreen = LocalBounds(0, 400, 1080, 560),
            )
        )
        btRow.add(
            FakeNode(
                className = "android.widget.TextView",
                text = "Bluetooth",
                boundsInScreen = LocalBounds(48, 420, 400, 480),
            )
        )
        btRow.add(
            FakeNode(
                className = "android.widget.TextView",
                text = "Off",
                boundsInScreen = LocalBounds(48, 485, 200, 535),
            )
        )
        btRow.add(
            FakeNode(
                className = "android.widget.Switch",
                text = null,
                contentDescription = null,
                isClickable = true,
                isCheckable = true,
                isChecked = false,
                boundsInScreen = LocalBounds(860, 430, 1032, 530),
            )
        )

        val result = extractor.extract(root, 4, 1080, 2400, appLabel = "Settings")
        assertFalse(result.privacyVerdict.isBlocked)
        val rowEl = result.observation.elements.first { it.clickable && it.role == ElementRole.LIST_ITEM }
        assertEquals("Bluetooth · Off", rowEl.text)
        val swEl = result.observation.elements.first { it.role == ElementRole.SWITCH }
        assertEquals("Bluetooth", swEl.contentDescription)

        // Ensure sensitive redacted nodes NEVER propagate into clickable parent rows.
        val sensitiveRoot = FakeNode(packageName = "com.example.form")
        val secretRow = sensitiveRoot.add(
            FakeNode(
                className = "android.widget.LinearLayout",
                isClickable = true,
                text = null,
                boundsInScreen = LocalBounds(0, 400, 1080, 560),
            )
        )
        secretRow.add(
            FakeNode(
                className = "android.widget.EditText",
                isEditable = true,
                isPassword = true,
                text = "SuperSecret123",
                boundsInScreen = LocalBounds(48, 420, 800, 520),
            )
        )
        val secretResult = extractor.extract(sensitiveRoot, 5, 1080, 2400)
        assertTrue(secretResult.privacyVerdict.isBlocked)
        assertTrue(secretResult.observation.elements.isEmpty())
    }

    @Test
    fun preservesPublicRouteFieldsWhileRedactingPrivateComposeInputs() {
        val mapsRoot = FakeNode(packageName = "com.google.android.apps.maps")
        mapsRoot.add(
            FakeNode(
                className = "android.widget.EditText",
                text = "India Gate",
                isEditable = true,
                isClickable = true,
                viewIdResourceName = "com.google.android.apps.maps:id/directions_startpoint_textbox",
                boundsInScreen = LocalBounds(100, 120, 960, 220),
            )
        )
        mapsRoot.add(
            FakeNode(
                className = "android.widget.EditText",
                text = "Connaught Place",
                isEditable = true,
                isClickable = true,
                viewIdResourceName = "com.google.android.apps.maps:id/directions_endpoint_textbox",
                boundsInScreen = LocalBounds(100, 240, 960, 340),
            )
        )
        val mapsRes = extractor.extract(mapsRoot, 1, 1080, 2400, appLabel = "Maps")
        assertFalse(mapsRes.privacyVerdict.isBlocked)
        assertTrue(mapsRes.observation.elements.any { it.text == "India Gate" && !it.sensitiveRedacted })
        assertTrue(mapsRes.observation.elements.any { it.text == "Connaught Place" && !it.sensitiveRedacted })

        // Private messaging compose fields MUST stay completely redacted.
        val chatRoot = FakeNode(packageName = "com.whatsapp")
        chatRoot.add(
            FakeNode(
                packageName = "com.whatsapp",
                className = "android.widget.EditText",
                text = "Meet me at the bank at 5pm",
                contentDescription = "Type a message",
                isEditable = true,
                isClickable = true,
                viewIdResourceName = "com.whatsapp:id/entry",
                boundsInScreen = LocalBounds(48, 2100, 900, 2220),
            )
        )
        val chatRes = extractor.extract(chatRoot, 2, 1080, 2400, appLabel = "WhatsApp")
        val inputEl = chatRes.observation.elements.first { it.role == ElementRole.TEXT_FIELD }
        assertTrue(inputEl.sensitiveRedacted)
        assertNull(inputEl.text)
        assertNull(inputEl.contentDescription)
    }

    @Test
    fun skipsZeroBoundsNodesAndPrefersRicherContentDescriptionAndSelectedState() {
        val root = FakeNode(packageName = "com.google.android.apps.maps")
        // Zero-bounds hidden/placeholder button should be skipped.
        root.add(
            FakeNode(
                className = "android.widget.Button",
                contentDescription = "Zero bounds button",
                isClickable = true,
                boundsInScreen = LocalBounds(0, 0, 0, 0),
            )
        )
        // Clickable start row with child whose contentDescription enriches its text.
        val startRow = root.add(
            FakeNode(
                className = "android.widget.LinearLayout",
                isClickable = true,
                boundsInScreen = LocalBounds(108, 131, 876, 275),
            )
        )
        startRow.add(
            FakeNode(
                className = "android.widget.TextView",
                text = "Your location",
                contentDescription = "Start location, Your location",
                boundsInScreen = LocalBounds(162, 166, 489, 239),
            )
        )
        // Non-clickable tab wrapper whose direct child has selected=true.
        val modeRow = root.add(
            FakeNode(
                className = "android.widget.LinearLayout",
                isClickable = true,
                isSelected = false,
                boundsInScreen = LocalBounds(0, 1843, 308, 1999),
            )
        )
        modeRow.add(
            FakeNode(
                className = "android.widget.TextView",
                text = "26 min",
                contentDescription = "Driving mode: 26 minutes",
                isSelected = true,
                boundsInScreen = LocalBounds(48, 1885, 260, 1957),
            )
        )

        val result = extractor.extract(root, 3, 1080, 2400, appLabel = "Maps")
        assertFalse(result.privacyVerdict.isBlocked)
        assertFalse(result.observation.elements.any { it.contentDescription == "Zero bounds button" })
        val startEl = result.observation.elements.first { it.clickable && it.text == "Start location, Your location" }
        assertEquals(ElementRole.BUTTON, startEl.role)
        val drivingEl = result.observation.elements.first { it.clickable && it.text == "Driving mode: 26 minutes" }
        assertEquals(true, drivingEl.selected)
    }

    @Test
    fun extractsSelfApplicationWindowStrippingVolatileViewsWithoutFalsePrivacyBlock() {
        fun makeSaathiScreen(captionText: String, statePill: String): FakeNode {
            val root = FakeNode(packageName = "com.saathi.app")
            root.add(
                FakeNode(
                    packageName = "com.saathi.app",
                    className = "android.widget.TextView",
                    viewIdResourceName = "com.saathi.app:id/privacyHelpBody",
                    text = "Saathi never sends passwords, OTPs, PINs, or banking apps.",
                    boundsInScreen = LocalBounds(40, 200, 1040, 340),
                )
            )
            root.add(
                FakeNode(
                    packageName = "com.saathi.app",
                    className = "android.widget.Button",
                    viewIdResourceName = "com.saathi.app:id/liveModeToggleButton",
                    text = "Auto Mode",
                    isClickable = true,
                    boundsInScreen = LocalBounds(600, 100, 920, 200),
                )
            )
            root.add(
                FakeNode(
                    packageName = "com.saathi.app",
                    className = "android.widget.TextView",
                    viewIdResourceName = "com.saathi.app:id/latestHintText",
                    text = captionText,
                    boundsInScreen = LocalBounds(40, 1800, 1040, 1960),
                )
            )
            root.add(
                FakeNode(
                    packageName = "com.saathi.app",
                    className = "android.widget.TextView",
                    viewIdResourceName = "com.saathi.app:id/liveStatePill",
                    text = statePill,
                    boundsInScreen = LocalBounds(200, 100, 500, 180),
                )
            )
            root.add(
                FakeNode(
                    packageName = "com.saathi.app",
                    className = "android.widget.TextView",
                    viewIdResourceName = "com.saathi.app:id/liveStateHeadline",
                    text = statePill,
                    boundsInScreen = LocalBounds(200, 900, 880, 1000),
                )
            )
            return root
        }

        val firstRoot = makeSaathiScreen("Listening for your request", "Listening")
        val secondRoot = makeSaathiScreen("Opening Google Maps now", "Thinking")

        // Default allowSelfApplicationWindow = false still ignores com.saathi.app.
        val defaultIgnored = extractor.extract(firstRoot, 1, 1080, 2400)
        assertTrue(defaultIgnored.isIgnoredSystemOverlay)
        assertTrue(defaultIgnored.observation.elements.isEmpty())

        // Opt-in allowSelfApplicationWindow = true extracts real controls, ignores volatile UI,
        // and does not false-block explanatory help prose mentioning passwords/OTPs/PINs/banking.
        val first = extractor.extract(firstRoot, 1, 1080, 2400, appLabel = "Saathi", allowSelfApplicationWindow = true)
        val second = extractor.extract(secondRoot, 2, 1080, 2400, appLabel = "Saathi", allowSelfApplicationWindow = true)

        assertFalse(first.isIgnoredSystemOverlay)
        assertFalse(first.privacyVerdict.isBlocked)
        assertTrue(first.observation.elements.any { it.resourceId == "liveModeToggleButton" })
        assertFalse(first.observation.elements.any { it.resourceId == "latestHintText" })
        assertFalse(first.observation.elements.any { it.resourceId == "liveStatePill" })
        assertFalse(first.observation.elements.any { it.resourceId == "liveStateHeadline" })
        assertEquals(first.semanticHash, second.semanticHash)
    }
}
