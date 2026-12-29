package com.saathi.app

import com.saathi.app.accessibility.ClockNodeExtractor
import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.NodeSnapshot
import com.saathi.app.protocol.CLOCK_PACKAGE_NAME
import com.saathi.app.protocol.ControlKind
import com.saathi.app.protocol.ControlsMessage
import com.saathi.app.protocol.DayCode
import com.saathi.app.protocol.SaathiJson
import com.saathi.app.protocol.ScreenType
import org.junit.Assert.assertEquals
import org.junit.Assert.assertFalse
import org.junit.Assert.assertNull
import org.junit.Assert.assertTrue
import org.junit.Test

class ClockNodeExtractorTest {

    // Regular class (not data class) because parent<->children forms a cycle.
    private class FakeNode(
        override val packageName: String? = CLOCK_PACKAGE_NAME,
        override val className: String? = "android.view.View",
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
        override val boundsInScreen: LocalBounds = LocalBounds(10, 20, 110, 120),
        override val children: MutableList<NodeSnapshot> = mutableListOf(),
        override var parent: NodeSnapshot? = null,
    ) : NodeSnapshot

    private fun attach(parent: FakeNode, vararg kids: FakeNode): FakeNode {
        for (kid in kids) {
            kid.parent = parent
            parent.children.add(kid)
        }
        return parent
    }

    private val extractor = ClockNodeExtractor(selfPackageName = "com.saathi.app")

    @Test
    fun rejectsNonClockForegroundPackage() {
        val chromeRoot = FakeNode(
            packageName = "com.android.chrome",
            text = "Alarm",
        )
        val result = extractor.extract(chromeRoot, screenRev = 1)
        assertFalse(result.isClockForeground)
        assertEquals("com.android.chrome", result.foregroundPackage)
        assertTrue(result.controls.isEmpty())
        assertTrue(result.persistedAlarms.isEmpty())
        assertTrue(result.localBoundsMap.isEmpty())
    }

    @Test
    fun ignoresSelfGeneratedOverlayNodes() {
        val overlayChild = FakeNode(
            packageName = "com.saathi.app",
            text = "Stop",
            contentDescription = "Save",
            viewIdResourceName = "com.saathi.app:id/save_button",
        )
        val clockRoot = attach(
            FakeNode(packageName = CLOCK_PACKAGE_NAME, className = "android.widget.FrameLayout"),
            overlayChild,
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = true,
            ),
        )
        val result = extractor.extract(clockRoot, screenRev = 2)
        assertTrue(result.isClockForeground)
        assertTrue(result.controls.none { it.kind == ControlKind.SAVE })
        assertTrue(result.controls.any { it.kind == ControlKind.TAB_ALARM })
    }

    @Test
    fun excludesEditTextPasswordsAndPersonalAlarmLabels() {
        val secretInput = FakeNode(
            className = "android.widget.EditText",
            text = "Mom medicine private note",
            isEditable = true,
        )
        val passwordField = FakeNode(
            className = "android.widget.EditText",
            text = "SuperSecret123",
            isPassword = true,
        )
        val labelNode = FakeNode(
            viewIdResourceName = "com.google.android.deskclock:id/edit_label",
            text = "Secret doctor appointment",
        )
        val alarmCard = attach(
            FakeNode(
                className = "androidx.cardview.widget.CardView",
                viewIdResourceName = "com.google.android.deskclock:id/alarm_card",
                isClickable = true,
                boundsInScreen = LocalBounds(0, 200, 1080, 420),
            ),
            FakeNode(text = "6:30 AM", contentDescription = "6:30 AM"),
            FakeNode(text = "Every day"),
            labelNode,
            FakeNode(
                className = "android.widget.Switch",
                viewIdResourceName = "com.google.android.deskclock:id/onoff",
                isCheckable = true,
                isChecked = true,
                boundsInScreen = LocalBounds(860, 260, 1020, 360),
            ),
        )
        val root = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = true,
            ),
            secretInput,
            passwordField,
            alarmCard,
        )

        val result = extractor.extract(root, screenRev = 3)
        assertEquals(ScreenType.ALARM_LIST, result.screen)
        assertEquals(3, result.skippedSensitiveCount)
        assertEquals(1, result.persistedAlarms.size)
        val alarm = result.persistedAlarms.first()
        assertEquals(6, alarm.hour24)
        assertEquals(30, alarm.minute)
        assertTrue(alarm.enabled)
        assertTrue(alarm.daysKnown)
        assertEquals(
            listOf(DayCode.MO, DayCode.TU, DayCode.WE, DayCode.TH, DayCode.FR, DayCode.SA, DayCode.SU).toSet(),
            alarm.days.toSet(),
        )

        val encoded = SaathiJson.encodeClientMessage(
            ControlsMessage(
                screen = result.screen,
                screenRev = 3,
                goalRev = 1,
                guidanceRev = 1,
                controls = result.controls,
                persistedAlarms = result.persistedAlarms,
            )
        )
        assertFalse(encoded.contains("Mom medicine"))
        assertFalse(encoded.contains("SuperSecret123"))
        assertFalse(encoded.contains("Secret doctor"))
        assertFalse(encoded.contains("1080"))
        assertFalse(encoded.contains("860"))
        assertFalse(encoded.contains("bounds"))
        assertTrue(result.localBoundsMap.values.any { it.right == 1080 })
    }

    @Test
    fun neverGuessesAmbiguousDayInitialsWithoutContentDescription() {
        val ambiguousSunday = FakeNode(
            className = "android.widget.ToggleButton",
            viewIdResourceName = "com.google.android.deskclock:id/day_button_0",
            text = "S",
            contentDescription = null,
            isCheckable = true,
            isChecked = true,
        )
        val ambiguousTuesday = FakeNode(
            className = "android.widget.ToggleButton",
            viewIdResourceName = "com.google.android.deskclock:id/day_button_2",
            text = "T",
            contentDescription = "T",
            isCheckable = true,
            isChecked = false,
        )
        val unambiguousSaturday = FakeNode(
            className = "android.widget.ToggleButton",
            viewIdResourceName = "com.google.android.deskclock:id/day_button_6",
            text = "S",
            contentDescription = "Saturday",
            isCheckable = true,
            isChecked = true,
        )
        val root = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            ambiguousSunday,
            ambiguousTuesday,
            unambiguousSaturday,
            FakeNode(text = "Save", viewIdResourceName = "com.google.android.deskclock:id/save_button"),
        )

        val result = extractor.extract(root, screenRev = 4)
        assertEquals(ScreenType.REPEAT, result.screen)
        assertEquals(2, result.ambiguousDayNodesSkipped)
        assertEquals(1, result.controls.count { it.kind == ControlKind.DAY_SA })
        assertTrue(result.controls.none { it.kind == ControlKind.DAY_SU })
        assertTrue(result.controls.none { it.kind == ControlKind.DAY_TU })
    }

    @Test
    fun marksDaysKnownFalseWhenAlarmCardUsesAmbiguousInitials() {
        val alarmCard = attach(
            FakeNode(
                className = "androidx.cardview.widget.CardView",
                viewIdResourceName = "com.google.android.deskclock:id/alarm_card",
                isClickable = true,
            ),
            FakeNode(text = "6:30 AM"),
            FakeNode(text = "S", viewIdResourceName = "com.google.android.deskclock:id/day_s"),
            FakeNode(
                className = "android.widget.Switch",
                viewIdResourceName = "com.google.android.deskclock:id/onoff",
                isCheckable = true,
                isChecked = true,
            ),
        )
        val root = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = true,
            ),
            alarmCard,
        )

        val result = extractor.extract(root, screenRev = 5)
        assertEquals(1, result.persistedAlarms.size)
        assertFalse(result.persistedAlarms.first().daysKnown)
        assertNull(result.controls.first { it.kind == ControlKind.ALARM_ROW }.days)
    }

    @Test
    fun resolvesUnambiguousMultilingualDaysAndTimerScreen() {
        val timerRoot = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_timer",
                contentDescription = "Timer",
                isSelected = true,
            ),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = false,
            ),
        )
        assertEquals(ScreenType.TIMER, extractor.extract(timerRoot, screenRev = 6).screen)

        val repeatRoot = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(contentDescription = "ఆదివారం", text = "ఆ", isCheckable = true, isChecked = true),
            FakeNode(contentDescription = "सोमवार", text = "सो", isCheckable = true, isChecked = true),
            FakeNode(text = "Save", viewIdResourceName = "com.google.android.deskclock:id/button1"),
        )
        val repeatResult = extractor.extract(repeatRoot, screenRev = 7)
        assertTrue(repeatResult.controls.any { it.kind == ControlKind.DAY_SU && it.checked == true })
        assertTrue(repeatResult.controls.any { it.kind == ControlKind.DAY_MO && it.checked == true })
    }

    @Test
    fun snapshotHashIgnoresBoundsJitterAndDetectsStateChange() {
        val r1 = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = true,
                boundsInScreen = LocalBounds(10, 10, 100, 100),
            ),
        )
        val r2 = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = true,
                boundsInScreen = LocalBounds(14, 12, 104, 102),
            ),
        )
        val r3 = attach(
            FakeNode(className = "android.widget.FrameLayout"),
            FakeNode(
                viewIdResourceName = "com.google.android.deskclock:id/tab_menu_timer",
                contentDescription = "Timer",
                isSelected = true,
            ),
        )
        assertEquals(
            extractor.snapshotHash(extractor.extract(r1, 1)),
            extractor.snapshotHash(extractor.extract(r2, 2)),
        )
        assertTrue(
            extractor.snapshotHash(extractor.extract(r1, 1)) !=
                extractor.snapshotHash(extractor.extract(r3, 3))
        )
    }

    @Test
    fun acceptsOnePlusDeskClockAndExcludesSensitiveFields() {
        val onePlusPkg = "com.oneplus.deskclock"
        val alarmCard = attach(
            FakeNode(
                packageName = onePlusPkg,
                className = "android.widget.LinearLayout",
                viewIdResourceName = "$onePlusPkg:id/alarm_item",
                isClickable = true,
                boundsInScreen = LocalBounds(0, 180, 1080, 380),
            ),
            FakeNode(packageName = onePlusPkg, text = "6:30 AM"),
            FakeNode(packageName = onePlusPkg, text = "Weekdays"),
            FakeNode(
                packageName = onePlusPkg,
                viewIdResourceName = "$onePlusPkg:id/alarm_label",
                text = "Private family note",
            ),
            FakeNode(
                packageName = onePlusPkg,
                className = "android.widget.Switch",
                viewIdResourceName = "$onePlusPkg:id/alarm_switch",
                isCheckable = true,
                isChecked = true,
            ),
        )
        val root = attach(
            FakeNode(packageName = onePlusPkg, className = "android.widget.FrameLayout"),
            FakeNode(
                packageName = onePlusPkg,
                viewIdResourceName = "$onePlusPkg:id/alarm_tab",
                contentDescription = "Alarm",
                isSelected = true,
            ),
            FakeNode(
                packageName = onePlusPkg,
                viewIdResourceName = "$onePlusPkg:id/menu_add",
                contentDescription = "Add alarm",
                isClickable = true,
            ),
            alarmCard,
        )

        val result = extractor.extract(root, screenRev = 8)
        assertTrue(result.isClockForeground)
        assertEquals(onePlusPkg, result.foregroundPackage)
        assertEquals(ScreenType.ALARM_LIST, result.screen)
        assertEquals(1, result.persistedAlarms.size)
        assertTrue(result.controls.any { it.kind == ControlKind.ADD_ALARM })
        assertTrue(result.controls.any { it.kind == ControlKind.ENABLE_SWITCH && it.checked == true })
        val encoded = SaathiJson.encodeClientMessage(
            ControlsMessage(
                screen = result.screen,
                screenRev = 8,
                goalRev = 1,
                guidanceRev = 1,
                appId = result.foregroundPackage!!,
                controls = result.controls,
                persistedAlarms = result.persistedAlarms,
            )
        )
        assertTrue(encoded.contains("\"appId\":\"com.oneplus.deskclock\""))
        assertFalse(encoded.contains("Private family note"))
    }

    @Test
    fun extractsOnePlusAddAlarmSheetWithoutFalseAddAlarmAndWithValidBounds() {
        val pkg = "com.oneplus.deskclock"
        val timePickerBounds = LocalBounds(96, 366, 984, 843)
        val weekdaysBounds = LocalBounds(290, 890, 520, 990)
        val doneBounds = LocalBounds(900, 120, 1040, 240)

        val tabList = attach(
            FakeNode(
                packageName = pkg,
                className = "androidx.recyclerview.widget.RecyclerView",
                viewIdResourceName = "$pkg:id/alarm_type_tab_list",
                isClickable = false,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.Button",
                viewIdResourceName = "$pkg:id/alarm_type_tab_item",
                text = "Ring once",
                isClickable = true,
                isCheckable = true,
                isChecked = true,
                boundsInScreen = LocalBounds(40, 890, 270, 990),
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.Button",
                viewIdResourceName = "$pkg:id/alarm_type_tab_item",
                text = "Weekdays",
                isClickable = true,
                isCheckable = true,
                isChecked = false,
                boundsInScreen = weekdaysBounds,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.Button",
                viewIdResourceName = "$pkg:id/alarm_type_tab_item",
                text = "Every day",
                isClickable = true,
                isCheckable = true,
                isChecked = false,
                boundsInScreen = LocalBounds(540, 890, 770, 990),
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.Button",
                viewIdResourceName = "$pkg:id/alarm_type_tab_item",
                text = "Custom",
                isClickable = true,
                isCheckable = true,
                isChecked = false,
                boundsInScreen = LocalBounds(790, 890, 1020, 990),
            ),
        )

        val root = attach(
            FakeNode(
                packageName = pkg,
                className = "android.widget.LinearLayout",
                viewIdResourceName = "$pkg:id/add_alarm_root_view",
                isClickable = false,
                boundsInScreen = LocalBounds(0, 0, 1080, 2400),
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.LinearLayout",
                viewIdResourceName = "$pkg:id/add_alarm_common_layout",
                isClickable = false,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.LinearLayout",
                viewIdResourceName = "$pkg:id/add_alarm_label_layout",
                isClickable = false,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.TextView",
                viewIdResourceName = "$pkg:id/add_alarm_ringtone_text",
                text = "Default ringtone",
                isClickable = false,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.FrameLayout",
                viewIdResourceName = "$pkg:id/oplusTimePicker",
                isEnabled = true,
                boundsInScreen = timePickerBounds,
            ),
            tabList,
            FakeNode(
                packageName = pkg,
                className = "android.widget.Button",
                viewIdResourceName = "$pkg:id/save",
                text = "Done",
                contentDescription = "Done",
                isClickable = true,
                boundsInScreen = doneBounds,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.Button",
                viewIdResourceName = "$pkg:id/cancel",
                text = "Cancel",
                contentDescription = "Cancel",
                isClickable = true,
                boundsInScreen = LocalBounds(40, 120, 180, 240),
            ),
        )

        val result = extractor.extract(root, screenRev = 10)
        assertTrue(result.isClockForeground)
        assertEquals(pkg, result.foregroundPackage)
        assertEquals(ScreenType.ALARM_EDIT, result.screen)
        assertTrue("Non-clickable add_alarm_* containers must never emit ADD_ALARM", result.controls.none { it.kind == ControlKind.ADD_ALARM })

        val timePicker = result.controls.first { it.kind == ControlKind.HOUR_FIELD && it.label == "Time picker" }
        assertNull(timePicker.hour24)
        assertEquals(timePickerBounds, result.localBoundsMap[timePicker.id])

        val ringOnce = result.controls.first { it.kind == ControlKind.REPEAT_OPEN && it.label == "Ring once" }
        assertEquals(true, ringOnce.checked)

        val weekdays = result.controls.first { it.kind == ControlKind.REPEAT_OPEN && it.label == "Weekdays" }
        assertEquals(false, weekdays.checked)
        assertEquals(weekdaysBounds, result.localBoundsMap[weekdays.id])

        val done = result.controls.first { it.kind == ControlKind.SAVE && it.label == "Done" }
        assertEquals(doneBounds, result.localBoundsMap[done.id])

        assertTrue(result.controls.any { it.kind == ControlKind.BACK && it.label == "Cancel" })
    }

    @Test
    fun extractsOnePlusAlarmListRowAndActionAddAndWheelTime() {
        val pkg = "com.oneplus.deskclock"
        val alarmRow = attach(
            FakeNode(
                packageName = pkg,
                className = "android.widget.RelativeLayout",
                viewIdResourceName = "$pkg:id/coui_card",
                isClickable = true,
                boundsInScreen = LocalBounds(32, 240, 1048, 440),
            ),
            FakeNode(packageName = pkg, text = "7:15 AM"),
            FakeNode(packageName = pkg, text = "Weekdays"),
            FakeNode(
                packageName = pkg,
                className = "android.widget.CompoundButton",
                viewIdResourceName = "$pkg:id/switch_widget",
                isCheckable = true,
                isChecked = true,
                boundsInScreen = LocalBounds(880, 290, 1010, 380),
            ),
        )
        val listRoot = attach(
            FakeNode(packageName = pkg, className = "android.widget.FrameLayout"),
            FakeNode(
                packageName = pkg,
                viewIdResourceName = "$pkg:id/tab_menu_alarm",
                contentDescription = "Alarm",
                isSelected = true,
            ),
            FakeNode(
                packageName = pkg,
                className = "android.widget.ImageButton",
                viewIdResourceName = "$pkg:id/action_add",
                contentDescription = "Add",
                isClickable = true,
                boundsInScreen = LocalBounds(900, 110, 1030, 220),
            ),
            alarmRow,
        )

        val listResult = extractor.extract(listRoot, screenRev = 11)
        assertEquals(ScreenType.ALARM_LIST, listResult.screen)
        assertEquals(1, listResult.persistedAlarms.size)
        assertEquals(7, listResult.persistedAlarms.first().hour24)
        assertEquals(15, listResult.persistedAlarms.first().minute)
        assertTrue(listResult.controls.any { it.kind == ControlKind.ADD_ALARM })
        assertTrue(listResult.controls.any { it.kind == ControlKind.ALARM_ROW && it.hour24 == 7 && it.minute == 15 })

        // Verify oplusTimePicker descendant hour/minute/AM-PM extraction
        val wheelNode = attach(
            FakeNode(
                packageName = pkg,
                className = "android.widget.FrameLayout",
                viewIdResourceName = "$pkg:id/oplusTimePicker",
                boundsInScreen = LocalBounds(96, 366, 984, 843),
            ),
            FakeNode(packageName = pkg, className = "android.widget.NumberPicker", viewIdResourceName = "$pkg:id/hour", text = "6"),
            FakeNode(packageName = pkg, className = "android.widget.NumberPicker", viewIdResourceName = "$pkg:id/minute", text = "30"),
            FakeNode(packageName = pkg, className = "android.widget.Button", text = "AM", isSelected = true),
        )
        val editRoot = attach(
            FakeNode(packageName = pkg, viewIdResourceName = "$pkg:id/add_alarm_root_view"),
            wheelNode,
        )
        val editResult = extractor.extract(editRoot, screenRev = 12)
        assertEquals(ScreenType.ALARM_EDIT, editResult.screen)
        assertTrue(editResult.controls.any { it.kind == ControlKind.HOUR_FIELD && it.hour24 == 6 })
        assertTrue(editResult.controls.any { it.kind == ControlKind.MINUTE_FIELD && it.minute == 30 })
        assertTrue(editResult.controls.any { it.kind == ControlKind.PERIOD_AM && it.selected == true })
    }

    @Test
    fun rejectsWhatsAppForegroundPackage() {
        val whatsappRoot = attach(
            FakeNode(packageName = "com.whatsapp", className = "android.widget.FrameLayout"),
            FakeNode(packageName = "com.whatsapp", text = "Alarm at 6:30 AM"),
        )
        val result = extractor.extract(whatsappRoot, screenRev = 9)
        assertFalse(result.isClockForeground)
        assertEquals("com.whatsapp", result.foregroundPackage)
        assertTrue(result.controls.isEmpty())
        assertTrue(result.persistedAlarms.isEmpty())
        assertTrue(result.localBoundsMap.isEmpty())
    }
}
