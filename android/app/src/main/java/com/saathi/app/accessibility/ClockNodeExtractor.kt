package com.saathi.app.accessibility

import com.saathi.app.protocol.ALLOWED_CLOCK_PACKAGE_SET
import com.saathi.app.protocol.ControlItem
import com.saathi.app.protocol.ControlKind
import com.saathi.app.protocol.ControlRole
import com.saathi.app.protocol.DayCode
import com.saathi.app.protocol.PersistedAlarm
import com.saathi.app.protocol.ScreenType
import java.security.MessageDigest
import java.util.Collections
import java.util.IdentityHashMap
import java.util.Locale

/**
 * Ephemeral screen bounds held strictly on-device for overlay placement.
 * NEVER placed in ControlItem, PersistedAlarm, or any WebSocket message.
 */
data class LocalBounds(
    val left: Int,
    val top: Int,
    val right: Int,
    val bottom: Int,
) {
    val width: Int get() = (right - left).coerceAtLeast(0)
    val height: Int get() = (bottom - top).coerceAtLeast(0)
    val isNonEmpty: Boolean get() = width > 0 && height > 0
}

/**
 * Pure JVM abstraction over Android's AccessibilityNodeInfo so Clock extraction
 * and privacy filtering are 100% unit-testable without Robolectric or a device.
 */
interface NodeSnapshot {
    val packageName: String?
    val className: String?
    val viewIdResourceName: String?
    val text: String?
    val contentDescription: String?
    val isEnabled: Boolean
    val isChecked: Boolean
    val isCheckable: Boolean
    val isSelected: Boolean
    val isVisibleToUser: Boolean
    val isClickable: Boolean
    val isEditable: Boolean
    val isPassword: Boolean
    val boundsInScreen: LocalBounds
    val children: List<NodeSnapshot>
    val parent: NodeSnapshot?
}

data class ExtractionResult(
    val isClockForeground: Boolean,
    val foregroundPackage: String?,
    val screen: ScreenType,
    val controls: List<ControlItem>,
    val persistedAlarms: List<PersistedAlarm>,
    val localBoundsMap: Map<String, LocalBounds>,
    val skippedSensitiveCount: Int,
    val ambiguousDayNodesSkipped: Int,
)

/**
 * Privacy-first extractor for allowlisted Android Clock apps
 * (`com.google.android.deskclock`, `com.oneplus.deskclock`,
 * `com.coloros.alarmclock`, `com.android.deskclock`).
 *
 * Guarantees:
 * - Verifies foreground package is in [allowedClockPackages].
 * - Ignores nodes from `selfPackageName` (our own overlay windows).
 * - Excludes `EditText`, editable nodes, password nodes, and personal alarm names.
 * - Never guesses ambiguous day initials ("S", "T") without unambiguous contentDescription.
 * - Keeps fresh `LocalBounds` strictly inside `localBoundsMap` (never serialized).
 */
class ClockNodeExtractor(
    private val selfPackageName: String = "com.saathi.app",
    private val allowedClockPackages: Set<String> = ALLOWED_CLOCK_PACKAGE_SET,
) {
    companion object {
        private val TIME_12H_REGEX = Regex("""\b(\d{1,2}):(\d{2})\s*([AaPp][Mm])\b""")
        private val TIME_24H_REGEX = Regex("""\b([01]?\d|2[0-3]):([0-5]\d)\b""")
        private val AMBIGUOUS_DAY_INITIALS = setOf("S", "T", "M", "W", "F")
        private val NON_ACTION_ID_TOKENS = listOf(
            "_root",
            "_layout",
            "_container",
            "_text",
            "_label",
            "_line",
            "_view",
            "_list",
            "_panel",
            "_prefs",
            "_scroll",
        )
        private val DAY_ORDER = listOf(
            DayCode.SU,
            DayCode.MO,
            DayCode.TU,
            DayCode.WE,
            DayCode.TH,
            DayCode.FR,
            DayCode.SA,
        )
    }

    fun extract(root: NodeSnapshot?, screenRev: Int): ExtractionResult {
        if (root == null) {
            return ExtractionResult(
                isClockForeground = false,
                foregroundPackage = null,
                screen = ScreenType.UNKNOWN,
                controls = emptyList(),
                persistedAlarms = emptyList(),
                localBoundsMap = emptyMap(),
                skippedSensitiveCount = 0,
                ambiguousDayNodesSkipped = 0,
            )
        }

        val rootPkg = root.packageName
        if (rootPkg == null || rootPkg !in allowedClockPackages) {
            return ExtractionResult(
                isClockForeground = false,
                foregroundPackage = rootPkg,
                screen = ScreenType.UNKNOWN,
                controls = emptyList(),
                persistedAlarms = emptyList(),
                localBoundsMap = emptyMap(),
                skippedSensitiveCount = 0,
                ambiguousDayNodesSkipped = 0,
            )
        }

        var skippedSensitive = 0
        var ambiguousDaysSkipped = 0
        val allNodes = mutableListOf<NodeSnapshot>()

        fun collect(node: NodeSnapshot) {
            // Never ingest our own overlay nodes.
            if (node.packageName == selfPackageName) return
            // Only traverse allowlisted Clock package nodes.
            if (node.packageName != null && node.packageName !in allowedClockPackages) return
            // Reject password fields, editable fields, and EditText outright.
            if (isSensitiveNode(node)) {
                skippedSensitive += 1
                return
            }
            allNodes.add(node)
            for (child in node.children) {
                collect(child)
            }
        }

        collect(root)

        val screen = detectScreen(allNodes)
        val controls = mutableListOf<ControlItem>()
        val boundsMap = mutableMapOf<String, LocalBounds>()
        val persistedAlarms = mutableListOf<PersistedAlarm>()

        var controlIndex = 0
        fun addControl(
            slug: String,
            node: NodeSnapshot,
            role: ControlRole,
            kind: ControlKind,
            safeLabel: String,
            checked: Boolean? = null,
            selected: Boolean? = null,
            alarmId: String? = null,
            hour24: Int? = null,
            minute: Int? = null,
            days: List<DayCode>? = null,
        ): String {
            controlIndex += 1
            val id = "r${screenRev}_${slug}_${controlIndex}"
            controls.add(
                ControlItem(
                    id = id,
                    role = role,
                    kind = kind,
                    label = safeLabel,
                    checked = checked,
                    enabled = node.isEnabled,
                    visible = node.isVisibleToUser,
                    selected = selected,
                    alarmId = alarmId,
                    hour24 = hour24,
                    minute = minute,
                    days = days,
                )
            )
            boundsMap[id] = node.boundsInScreen
            return id
        }

        var alarmIndex = 0
        // Use identity equality because NodeSnapshot trees contain parent<->child cycles.
        val seenAlarmContainers: MutableSet<NodeSnapshot> =
            Collections.newSetFromMap(IdentityHashMap())
        val hasOplusTimePicker = allNodes.any {
            it.isVisibleToUser && isOplusTimePickerNode(it.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty())
        }

        for (node in allNodes) {
            if (!node.isVisibleToUser) continue
            // Avoid double-counting nodes already consumed inside a parsed alarm row container.
            if (isInsideAny(node, seenAlarmContainers)) continue

            val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
            val desc = node.contentDescription?.trim().orEmpty()
            val text = node.text?.trim().orEmpty()
            val cls = node.className?.lowercase(Locale.ROOT).orEmpty()

            // 1. Bottom/top navigation tabs (Alarm / Timer)
            val tabKind = classifyTab(viewId, desc, text, node.isSelected)
            if (tabKind != null) {
                val (kind, safeLabel) = tabKind
                addControl(
                    slug = if (kind == ControlKind.TAB_ALARM) "tab_alarm" else "tab_timer",
                    node = node,
                    role = ControlRole.TAB,
                    kind = kind,
                    safeLabel = safeLabel,
                    selected = node.isSelected,
                )
                continue
            }

            // 2. Add alarm FAB / button (strictly clickable, never container/layout/text ids)
            if (isAddAlarmNode(viewId, desc, node)) {
                addControl(
                    slug = "add_alarm",
                    node = node,
                    role = ControlRole.BUTTON,
                    kind = ControlKind.ADD_ALARM,
                    safeLabel = "Add alarm",
                )
                continue
            }

            // 3. Save / OK / Done action
            if (isSaveNode(viewId, desc, text)) {
                val safeSaveLabel = if (text.equals("done", ignoreCase = true) || desc.equals("done", ignoreCase = true)) {
                    "Done"
                } else {
                    "Save"
                }
                addControl(
                    slug = "save",
                    node = node,
                    role = ControlRole.SAVE,
                    kind = ControlKind.SAVE,
                    safeLabel = safeSaveLabel,
                )
                continue
            }

            // 4. Back / Cancel / Navigate up
            if (isBackNode(viewId, desc, text)) {
                val safeBackLabel = if (text.equals("cancel", ignoreCase = true) || desc.equals("cancel", ignoreCase = true)) {
                    "Cancel"
                } else {
                    "Back"
                }
                addControl(
                    slug = "back",
                    node = node,
                    role = ControlRole.BACK,
                    kind = ControlKind.BACK,
                    safeLabel = safeBackLabel,
                )
                continue
            }

            // 4b. OnePlus / ColorOS custom time picker wheel (+ descendant hour/minute/AM-PM when unambiguous)
            if (isOplusTimePickerNode(viewId) || (!hasOplusTimePicker && isTimePickersFallbackNode(viewId))) {
                val wheel = extractTimeWheelValues(node)
                addControl(
                    slug = "time_picker",
                    node = node,
                    role = ControlRole.TIME_HOUR,
                    kind = ControlKind.HOUR_FIELD,
                    safeLabel = "Time picker",
                    hour24 = wheel.hour24,
                )
                if (wheel.minute != null && wheel.minuteNode != null) {
                    addControl(
                        slug = "minute",
                        node = wheel.minuteNode,
                        role = ControlRole.TIME_MINUTE,
                        kind = ControlKind.MINUTE_FIELD,
                        safeLabel = "Minute",
                        minute = wheel.minute,
                    )
                }
                if (wheel.amNode != null) {
                    addControl(
                        slug = "am",
                        node = wheel.amNode,
                        role = ControlRole.PERIOD_AM,
                        kind = ControlKind.PERIOD_AM,
                        safeLabel = "AM",
                        checked = wheel.isAmSelected,
                        selected = wheel.isAmSelected,
                    )
                }
                if (wheel.pmNode != null) {
                    addControl(
                        slug = "pm",
                        node = wheel.pmNode,
                        role = ControlRole.PERIOD_PM,
                        kind = ControlKind.PERIOD_PM,
                        safeLabel = "PM",
                        checked = wheel.isPmSelected,
                        selected = wheel.isPmSelected,
                    )
                }
                seenAlarmContainers.add(node)
                continue
            }

            // 4c. OnePlus / ColorOS preset repeat chips (Ring once / Weekdays / Every day / Custom)
            if (isAlarmTypeTabItemNode(viewId)) {
                val safeChipLabel = allowlistedRepeatChipLabel(desc.ifEmpty { text })
                if (safeChipLabel != null) {
                    addControl(
                        slug = "repeat_chip",
                        node = node,
                        role = ControlRole.CHECKBOX,
                        kind = ControlKind.REPEAT_OPEN,
                        safeLabel = safeChipLabel,
                        checked = if (node.isCheckable) node.isChecked else node.isSelected,
                    )
                }
                continue
            }

            // 5. Time picker fields & AM/PM toggles
            val amPm = classifyAmPm(viewId, desc, text)
            if (amPm != null) {
                val isAm = amPm == ControlKind.PERIOD_AM
                addControl(
                    slug = if (isAm) "am" else "pm",
                    node = node,
                    role = if (isAm) ControlRole.PERIOD_AM else ControlRole.PERIOD_PM,
                    kind = amPm,
                    safeLabel = if (isAm) "AM" else "PM",
                    checked = if (node.isCheckable) node.isChecked else node.isSelected,
                    selected = node.isSelected,
                )
                continue
            }

            if (isHourField(viewId, desc)) {
                val parsedHour = text.toIntOrNull()?.takeIf { it in 0..23 }
                addControl(
                    slug = "hour",
                    node = node,
                    role = ControlRole.TIME_HOUR,
                    kind = ControlKind.HOUR_FIELD,
                    safeLabel = "Hour",
                    hour24 = parsedHour,
                )
                continue
            }

            if (isMinuteField(viewId, desc)) {
                val parsedMinute = text.toIntOrNull()?.takeIf { it in 0..59 }
                addControl(
                    slug = "minute",
                    node = node,
                    role = ControlRole.TIME_MINUTE,
                    kind = ControlKind.MINUTE_FIELD,
                    safeLabel = "Minute",
                    minute = parsedMinute,
                )
                continue
            }

            // 6. Repeat toggle/opener
            if (isRepeatOpenNode(viewId, desc, text)) {
                addControl(
                    slug = "repeat",
                    node = node,
                    role = ControlRole.CHECKBOX,
                    kind = ControlKind.REPEAT_OPEN,
                    safeLabel = "Repeat",
                    checked = if (node.isCheckable) node.isChecked else null,
                )
                continue
            }

            // 7. Day-of-week chip/checkbox — NEVER guess ambiguous single initials ("S", "T").
            val dayClassification = classifyDayNode(viewId, desc, text, node.isCheckable || node.isClickable)
            when (dayClassification) {
                is DayClassification.Unambiguous -> {
                    val day = dayClassification.day
                    addControl(
                        slug = day.name.lowercase(Locale.ROOT),
                        node = node,
                        role = ControlRole.CHECKBOX,
                        kind = dayToControlKind(day),
                        safeLabel = dayToEnglishName(day),
                        checked = if (node.isCheckable) node.isChecked else null,
                        selected = if (!node.isCheckable) node.isSelected else null,
                    )
                    continue
                }
                DayClassification.Ambiguous -> {
                    ambiguousDaysSkipped += 1
                    continue
                }
                DayClassification.NotADay -> Unit
            }

            // 8. Alarm row container on alarm_list (extracts structured time/days/enabled, NEVER personal label)
            if (screen == ScreenType.ALARM_LIST && isAlarmRowNode(viewId, cls, node) && seenAlarmContainers.add(node)) {
                val parsedAlarm = extractAlarmFromContainer(node, screenRev)
                if (parsedAlarm != null) {
                    alarmIndex += 1
                    val alarmId = "a$alarmIndex"
                    ambiguousDaysSkipped += parsedAlarm.ambiguousDaysSkipped
                    persistedAlarms.add(
                        PersistedAlarm(
                            alarmId = alarmId,
                            hour24 = parsedAlarm.hour24,
                            minute = parsedAlarm.minute,
                            days = parsedAlarm.days,
                            enabled = parsedAlarm.enabled,
                            daysKnown = parsedAlarm.daysKnown,
                        )
                    )
                    val safeTimeLabel = formatSafeTime(parsedAlarm.hour24, parsedAlarm.minute)
                    addControl(
                        slug = "alarm_row",
                        node = node,
                        role = ControlRole.ALARM_ROW,
                        kind = ControlKind.ALARM_ROW,
                        safeLabel = safeTimeLabel,
                        alarmId = alarmId,
                        hour24 = parsedAlarm.hour24,
                        minute = parsedAlarm.minute,
                        days = if (parsedAlarm.daysKnown) parsedAlarm.days else null,
                    )
                    if (parsedAlarm.switchNode != null) {
                        addControl(
                            slug = "enable",
                            node = parsedAlarm.switchNode,
                            role = ControlRole.SWITCH,
                            kind = ControlKind.ENABLE_SWITCH,
                            safeLabel = "Enable alarm",
                            checked = parsedAlarm.enabled,
                            alarmId = alarmId,
                        )
                    }
                    continue
                }
            }

            // 9. Standalone enable switch outside already-parsed alarm container
            if (isSwitchNode(viewId, cls, node) && !isInsideAny(node, seenAlarmContainers)) {
                addControl(
                    slug = "enable",
                    node = node,
                    role = ControlRole.SWITCH,
                    kind = ControlKind.ENABLE_SWITCH,
                    safeLabel = "Enable alarm",
                    checked = if (node.isCheckable) node.isChecked else null,
                )
            }
        }

        return ExtractionResult(
            isClockForeground = true,
            foregroundPackage = rootPkg,
            screen = screen,
            controls = controls,
            persistedAlarms = persistedAlarms,
            localBoundsMap = boundsMap,
            skippedSensitiveCount = skippedSensitive,
            ambiguousDayNodesSkipped = ambiguousDaysSkipped,
        )
    }

    /**
     * Stable hash of the sanitized observation (screen + controls + persistedAlarms).
     * Excludes localBounds so harmless micro-layout jitter is suppressed as a duplicate.
     */
    fun snapshotHash(result: ExtractionResult): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val sb = StringBuilder()
        sb.append(result.screen.name).append('|')
        for (c in result.controls) {
            sb.append(c.role.name).append(':')
                .append(c.kind.name).append(':')
                .append(c.label).append(':')
                .append(c.checked).append(':')
                .append(c.enabled).append(':')
                .append(c.visible).append(':')
                .append(c.selected).append(':')
                .append(c.alarmId).append(':')
                .append(c.hour24).append(':')
                .append(c.minute).append(':')
                .append(c.days?.joinToString(",")).append(';')
        }
        sb.append('|')
        for (a in result.persistedAlarms) {
            sb.append(a.alarmId).append(':')
                .append(a.hour24).append(':')
                .append(a.minute).append(':')
                .append(a.days.joinToString(",")).append(':')
                .append(a.enabled).append(':')
                .append(a.daysKnown).append(';')
        }
        return digest.digest(sb.toString().toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    private fun isSensitiveNode(node: NodeSnapshot): Boolean {
        if (node.isPassword || node.isEditable) return true
        val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
        val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
        if (cls.contains("edittext") || cls.contains("autocompletetextview")) return true
        if (viewId.contains("edit_label") || viewId.contains("alarm_label") || viewId.contains("label_input")) {
            return true
        }
        return false
    }

    private fun detectScreen(nodes: List<NodeSnapshot>): ScreenType {
        var hasTimePicker = false
        var hasOemAlarmEdit = false
        var hasTimerContent = false
        var hasDayPicker = false
        var hasSaveOrOk = false
        var hasAddAlarm = false
        var hasAlarmCard = false
        var timerTabSelected = false
        var alarmTabSelected = false

        for (node in nodes) {
            if (!node.isVisibleToUser) continue
            val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
            val desc = node.contentDescription?.lowercase(Locale.ROOT).orEmpty()
            val text = node.text?.lowercase(Locale.ROOT).orEmpty()
            val cls = node.className?.lowercase(Locale.ROOT).orEmpty()

            if (viewId.contains("oplustimepicker") ||
                viewId.contains("time_pick_layout") ||
                viewId.contains("time_pickers") ||
                viewId.contains("add_alarm_root_view") ||
                viewId.contains("alarm_type_tab_list")
            ) {
                hasOemAlarmEdit = true
            }
            if (cls.contains("timepicker") || viewId.contains("radial_picker") || viewId.contains("material_clock_face")) {
                hasTimePicker = true
            }
            if (isAddAlarmNode(viewId, desc, node)) hasAddAlarm = true
            if (viewId.contains("alarm_card") || viewId.contains("alarm_recycler") || viewId.contains("alarm_list")) {
                hasAlarmCard = true
            }
            if (isSaveNode(viewId, desc, text)) hasSaveOrOk = true
            if (viewId.contains("repeat_days") || viewId.contains("days_of_week") || viewId.contains("day_button")) {
                hasDayPicker = true
            }
            if (classifyDayNode(viewId, node.contentDescription.orEmpty(), node.text.orEmpty(), true) is DayClassification.Unambiguous) {
                hasDayPicker = true
            }
            val tab = classifyTab(viewId, desc, text, node.isSelected)
            if (tab?.first == ControlKind.TAB_TIMER && node.isSelected) timerTabSelected = true
            if (tab?.first == ControlKind.TAB_ALARM && node.isSelected) alarmTabSelected = true
            if (viewId.contains("timer_setup") || viewId.contains("timer_page") || desc.contains("start timer")) {
                hasTimerContent = true
            }
        }

        return when {
            hasOemAlarmEdit -> ScreenType.ALARM_EDIT
            hasTimePicker -> ScreenType.TIME_PICKER
            timerTabSelected || (hasTimerContent && !alarmTabSelected) -> ScreenType.TIMER
            hasDayPicker && hasSaveOrOk -> ScreenType.REPEAT
            hasDayPicker && !hasAddAlarm -> ScreenType.ALARM_EDIT
            alarmTabSelected || hasAddAlarm || hasAlarmCard -> ScreenType.ALARM_LIST
            else -> ScreenType.UNKNOWN
        }
    }

    private fun classifyTab(
        viewId: String,
        desc: String,
        text: String,
        selected: Boolean,
    ): Pair<ControlKind, String>? {
        val idLower = viewId.lowercase(Locale.ROOT)
        val combined = "$desc $text".lowercase(Locale.ROOT)
        val looksLikeTab = idLower.contains("tab") || idLower.contains("navigation") || selected
        if (!looksLikeTab) return null
        return when {
            idLower.contains("tab_menu_alarm") || idLower.contains("alarm_tab") ||
                combined.contains("alarm") && !combined.contains("add") && !combined.contains("enable") ->
                ControlKind.TAB_ALARM to "Alarm"
            idLower.contains("tab_menu_timer") || idLower.contains("timer_tab") ||
                combined.contains("timer") ->
                ControlKind.TAB_TIMER to "Timer"
            else -> null
        }
    }

    private fun isAddAlarmNode(viewId: String, desc: String, node: NodeSnapshot): Boolean {
        if (!node.isClickable) return false
        if (NON_ACTION_ID_TOKENS.any { viewId.contains(it) }) return false
        val d = desc.lowercase(Locale.ROOT)
        return (viewId.contains("fab") && (d.contains("alarm") || d.contains("add") || d.contains("create") || viewId.contains("alarm") || viewId.contains("add"))) ||
            viewId.endsWith(":id/add_alarm") || viewId.endsWith("/add_alarm") ||
            viewId.endsWith(":id/create_alarm") || viewId.endsWith("/create_alarm") ||
            viewId.endsWith(":id/menu_add") || viewId.endsWith("/menu_add") ||
            viewId.endsWith(":id/action_add") || viewId.endsWith("/action_add") ||
            viewId.endsWith(":id/iv_add") || viewId.endsWith("/iv_add") ||
            viewId.endsWith(":id/add_btn") || viewId.endsWith("/add_btn") ||
            d in setOf("add alarm", "new alarm", "add", "create alarm", "अलार्म जोड़ें", "అలారం జోడించు") ||
            d.contains("add alarm") || d.contains("new alarm")
    }

    private data class TimeWheelValues(
        val hour24: Int?,
        val minute: Int?,
        val minuteNode: NodeSnapshot?,
        val amNode: NodeSnapshot?,
        val pmNode: NodeSnapshot?,
        val isAmSelected: Boolean?,
        val isPmSelected: Boolean?,
    )

    private fun extractTimeWheelValues(container: NodeSnapshot): TimeWheelValues {
        var rawHour: Int? = null
        var minute: Int? = null
        var minuteNode: NodeSnapshot? = null
        var amNode: NodeSnapshot? = null
        var pmNode: NodeSnapshot? = null
        var period: String? = null // "AM" or "PM"
        val numericCandidates = mutableListOf<Pair<NodeSnapshot, Int>>()

        fun scan(node: NodeSnapshot) {
            if (isSensitiveNode(node) || !node.isVisibleToUser) return
            val vid = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
            val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
            val desc = node.contentDescription?.trim().orEmpty()
            val text = node.text?.trim().orEmpty()
            val combined = "$desc $text".trim()

            // Direct time string like "6:30 AM" inside wheel description
            parseTime(combined)?.let { (h24, m) ->
                if (rawHour == null) rawHour = h24
                if (minute == null) {
                    minute = m
                    minuteNode = node
                }
                if (period == null) period = if (h24 < 12) "AM" else "PM"
            }

            val upper = text.uppercase(Locale.ROOT).ifEmpty { desc.uppercase(Locale.ROOT) }
            if (upper == "AM" || vid.contains("am_label") || vid.contains("period_am")) {
                amNode = node
                if (node.isSelected || node.isChecked || pmNode == null) {
                    period = "AM"
                }
            } else if (upper == "PM" || vid.contains("pm_label") || vid.contains("period_pm")) {
                pmNode = node
                if (node.isSelected || node.isChecked || amNode == null) {
                    period = "PM"
                }
            } else if (cls.contains("numberpicker") || cls.contains("textview") || cls.contains("button")) {
                val num = text.toIntOrNull() ?: desc.toIntOrNull()
                if (num != null) {
                    when {
                        vid.contains("hour") && num in 0..23 -> rawHour = num
                        vid.contains("minute") && num in 0..59 -> {
                            minute = num
                            minuteNode = node
                        }
                        else -> numericCandidates.add(node to num)
                    }
                }
            }

            for (child in node.children) scan(child)
        }

        for (child in container.children) scan(child)

        if (rawHour == null && minute == null && numericCandidates.size == 2) {
            val h = numericCandidates[0].second
            val m = numericCandidates[1].second
            if (h in 0..23 && m in 0..59) {
                rawHour = h
                minute = m
                minuteNode = numericCandidates[1].first
            }
        }

        val resolvedHour24: Int? = rawHour?.let { h ->
            when (period) {
                "AM" -> if (h == 12) 0 else if (h in 1..11) h else h.takeIf { it in 0..23 }
                "PM" -> if (h in 1..11) h + 12 else h.takeIf { it in 0..23 }
                else -> h.takeIf { it in 0..23 && (it == 0 || it >= 13) }
            }
        }

        return TimeWheelValues(
            hour24 = resolvedHour24,
            minute = minute,
            minuteNode = minuteNode,
            amNode = amNode,
            pmNode = pmNode,
            isAmSelected = amNode?.let { period == "AM" },
            isPmSelected = pmNode?.let { period == "PM" },
        )
    }

    private fun isOplusTimePickerNode(viewId: String): Boolean =
        viewId.endsWith(":id/oplustimepicker") || viewId.endsWith("/oplustimepicker")

    private fun isTimePickersFallbackNode(viewId: String): Boolean =
        viewId.endsWith(":id/time_pickers") || viewId.endsWith("/time_pickers")

    private fun isAlarmTypeTabItemNode(viewId: String): Boolean =
        viewId.endsWith(":id/alarm_type_tab_item") || viewId.endsWith("/alarm_type_tab_item")

    private fun allowlistedRepeatChipLabel(raw: String): String? {
        return when (raw.trim().lowercase(Locale.ROOT)) {
            "weekdays", "mon–fri", "mon-fri" -> "Weekdays"
            "every day", "everyday", "daily" -> "Every day"
            "ring once", "once" -> "Ring once"
            "custom", "custom repeat" -> "Custom repeat"
            else -> null
        }
    }

    private fun isSaveNode(viewId: String, desc: String, text: String): Boolean {
        val t = text.lowercase(Locale.ROOT).trim()
        val d = desc.lowercase(Locale.ROOT).trim()
        return viewId.endsWith("button1") || viewId.endsWith(":id/save") || viewId.endsWith("/save") ||
            viewId.contains("save_button") || viewId.contains("ok_button") ||
            viewId.contains("menu_save") || viewId.contains("confirm") ||
            t in setOf("ok", "save", "done", "confirm", "सहेजें", "ठीक है", "సేవ్", "సరే") ||
            d in setOf("ok", "save", "done", "confirm", "save alarm")
    }

    private fun isBackNode(viewId: String, desc: String, text: String): Boolean {
        val t = text.lowercase(Locale.ROOT).trim()
        val d = desc.lowercase(Locale.ROOT).trim()
        return viewId.endsWith("button2") || viewId.contains("cancel") || viewId.contains("navigate_up") ||
            t in setOf("cancel", "back", "रद्द करें", "రద్దు") ||
            d in setOf("navigate up", "back", "cancel", "close", "dismiss")
    }

    private fun classifyAmPm(viewId: String, desc: String, text: String): ControlKind? {
        val t = text.uppercase(Locale.ROOT).trim()
        val d = desc.uppercase(Locale.ROOT).trim()
        return when {
            viewId.contains("am_label") || viewId.contains("period_am") || t == "AM" || d == "AM" -> ControlKind.PERIOD_AM
            viewId.contains("pm_label") || viewId.contains("period_pm") || t == "PM" || d == "PM" -> ControlKind.PERIOD_PM
            else -> null
        }
    }

    private fun isHourField(viewId: String, desc: String): Boolean {
        val d = desc.lowercase(Locale.ROOT)
        return viewId.contains("material_hour_tv") || viewId.contains("hours") || d.contains("select hour") || d == "hour"
    }

    private fun isMinuteField(viewId: String, desc: String): Boolean {
        val d = desc.lowercase(Locale.ROOT)
        return viewId.contains("material_minute_tv") || viewId.contains("minutes") || d.contains("select minute") || d == "minute"
    }

    private fun isRepeatOpenNode(viewId: String, desc: String, text: String): Boolean {
        val combined = "$desc $text".lowercase(Locale.ROOT).trim()
        return viewId.contains("repeat_onoff") || viewId.contains("repeat_row") || viewId.contains("repeat_layout") ||
            combined == "repeat" || combined == "दोहराएँ" || combined == "పునరావృతం"
    }

    private sealed class DayClassification {
        data class Unambiguous(val day: DayCode) : DayClassification()
        data object Ambiguous : DayClassification()
        data object NotADay : DayClassification()
    }

    private fun classifyDayNode(
        viewId: String,
        desc: String,
        text: String,
        interactive: Boolean,
    ): DayClassification {
        val trimmedDesc = desc.trim()
        val trimmedText = text.trim()

        // Prefer contentDescription first (Google Clock sets full day name there).
        parseUnambiguousDay(trimmedDesc)?.let { return DayClassification.Unambiguous(it) }
        // Next check unambiguous multi-character text.
        parseUnambiguousDay(trimmedText)?.let { return DayClassification.Unambiguous(it) }

        // Explicitly check ambiguous single-letter initials ("S", "T", "M", "W", "F").
        val upperText = trimmedText.uppercase(Locale.ROOT)
        val upperDesc = trimmedDesc.uppercase(Locale.ROOT)
        val looksLikeDaySlot = viewId.contains("day") || viewId.contains("repeat") || interactive
        if (looksLikeDaySlot && (upperText in AMBIGUOUS_DAY_INITIALS || upperDesc in AMBIGUOUS_DAY_INITIALS)) {
            return DayClassification.Ambiguous
        }
        return DayClassification.NotADay
    }

    private fun parseUnambiguousDay(raw: String): DayCode? {
        val value = raw.trim().lowercase(Locale.ROOT)
        if (value.length < 2) return null
        return when {
            value in setOf("sun", "sunday", "रवि", "रविवार", "ఆది", "ఆదివారం") ||
                value.startsWith("sunday") -> DayCode.SU
            value in setOf("mon", "monday", "सोम", "सोमवार", "సోమ", "సోమవారం") ||
                value.startsWith("monday") -> DayCode.MO
            value in setOf("tue", "tues", "tuesday", "मंगल", "मंगलवार", "మంగళ", "మంగళవారం") ||
                value.startsWith("tuesday") -> DayCode.TU
            value in setOf("wed", "wednesday", "बुध", "बुधवार", "బుధ", "బుధవారం") ||
                value.startsWith("wednesday") -> DayCode.WE
            value in setOf("thu", "thur", "thurs", "thursday", "गुरु", "गुरुवार", "గురు", "గురువారం") ||
                value.startsWith("thursday") -> DayCode.TH
            value in setOf("fri", "friday", "शुक्र", "शुक्रवार", "శుక్ర", "శుక్రవారం") ||
                value.startsWith("friday") -> DayCode.FR
            value in setOf("sat", "saturday", "शनि", "शनिवार", "శని", "శనివారం") ||
                value.startsWith("saturday") -> DayCode.SA
            else -> null
        }
    }

    private fun isAlarmRowNode(viewId: String, cls: String, node: NodeSnapshot): Boolean {
        if (viewId.contains("alarm_card") ||
            viewId.contains("alarm_item") ||
            viewId.contains("alarm_clock") ||
            viewId.contains("clock_item") ||
            viewId.contains("item_layout") ||
            viewId.contains("alarm_root") ||
            viewId.contains("coui_card")
        ) {
            return true
        }
        // Fallback: clickable container that contains a time string and a switch/CompoundButton.
        if (node.isClickable && (
                cls.contains("viewgroup") || cls.contains("cardview") ||
                    cls.contains("linearlayout") || cls.contains("relativelayout") ||
                    cls.contains("constraintlayout") || cls.contains("framelayout")
                )
        ) {
            val hasTime = containsTimeNode(node)
            val hasSwitch = findSwitch(node) != null
            return hasTime && hasSwitch
        }
        return false
    }

    private fun isSwitchNode(viewId: String, cls: String, node: NodeSnapshot): Boolean =
        node.isCheckable && (
            cls.contains("switch") || cls.contains("toggle") || cls.contains("compoundbutton") ||
                viewId.contains("onoff") || viewId.contains("alarm_switch") || viewId.contains("switch_widget")
            )

    private fun containsTimeNode(node: NodeSnapshot): Boolean {
        if (parseTime(node.contentDescription) != null || parseTime(node.text) != null) return true
        return node.children.any { !isSensitiveNode(it) && containsTimeNode(it) }
    }

    private fun findSwitch(node: NodeSnapshot): NodeSnapshot? {
        if (isSensitiveNode(node)) return null
        val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
        val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
        if (isSwitchNode(viewId, cls, node)) return node
        for (child in node.children) {
            findSwitch(child)?.let { return it }
        }
        return null
    }

    private fun isInsideAny(node: NodeSnapshot, containers: Set<NodeSnapshot>): Boolean {
        var cur = node.parent
        while (cur != null) {
            if (cur in containers) return true
            cur = cur.parent
        }
        return false
    }

    private data class ParsedAlarm(
        val hour24: Int,
        val minute: Int,
        val days: List<DayCode>,
        val enabled: Boolean,
        val daysKnown: Boolean,
        val switchNode: NodeSnapshot?,
        val ambiguousDaysSkipped: Int,
    )

    private fun extractAlarmFromContainer(container: NodeSnapshot, @Suppress("UNUSED_PARAMETER") screenRev: Int): ParsedAlarm? {
        var time: Pair<Int, Int>? = null
        val resolvedDays = mutableSetOf<DayCode>()
        var sawAmbiguousDay = false
        var ambiguousCount = 0
        var sawExplicitRepeatText = false

        fun scan(node: NodeSnapshot) {
            if (isSensitiveNode(node)) return
            val viewId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
            val desc = node.contentDescription?.trim().orEmpty()
            val text = node.text?.trim().orEmpty()

            if (time == null) {
                time = parseTime(desc) ?: parseTime(text)
            }

            // Explicit summary phrases on Google Clock alarm cards
            val lowerText = "$desc $text".lowercase(Locale.ROOT)
            if (lowerText.contains("every day") || lowerText.contains("everyday") || lowerText.contains("daily")) {
                resolvedDays.addAll(DAY_ORDER)
                sawExplicitRepeatText = true
            } else if (lowerText.contains("weekdays") || lowerText.contains("mon–fri") || lowerText.contains("mon-fri")) {
                resolvedDays.addAll(listOf(DayCode.MO, DayCode.TU, DayCode.WE, DayCode.TH, DayCode.FR))
                sawExplicitRepeatText = true
            } else if (lowerText.contains("once") || lowerText.contains("no repeat") || lowerText.contains("tomorrow") || lowerText.contains("today")) {
                sawExplicitRepeatText = true
            } else {
                when (val d = classifyDayNode(viewId, desc, text, node.isCheckable || node.isClickable)) {
                    is DayClassification.Unambiguous -> {
                        if (!node.isCheckable || node.isChecked) {
                            resolvedDays.add(d.day)
                        }
                        sawExplicitRepeatText = true
                    }
                    DayClassification.Ambiguous -> {
                        sawAmbiguousDay = true
                        ambiguousCount += 1
                    }
                    DayClassification.NotADay -> {
                        // Also check comma-separated unambiguous day lists like "Mon, Wed, Fri"
                        if (text.contains(",")) {
                            val parts = text.split(",").map { it.trim() }.filter { it.isNotEmpty() }
                            val parsed = parts.map { parseUnambiguousDay(it) }
                            if (parts.isNotEmpty() && parsed.all { it != null }) {
                                parsed.filterNotNull().forEach { resolvedDays.add(it) }
                                sawExplicitRepeatText = true
                            }
                        }
                    }
                }
            }

            for (child in node.children) scan(child)
        }

        scan(container)
        val (h24, min) = time ?: return null
        val switchNode = findSwitch(container)
        val enabled = switchNode?.isChecked ?: false
        val daysKnown = !sawAmbiguousDay && sawExplicitRepeatText && switchNode != null
        val orderedDays = DAY_ORDER.filter { it in resolvedDays }
        return ParsedAlarm(
            hour24 = h24,
            minute = min,
            days = orderedDays,
            enabled = enabled,
            daysKnown = daysKnown,
            switchNode = switchNode,
            ambiguousDaysSkipped = ambiguousCount,
        )
    }

    private fun parseTime(raw: String?): Pair<Int, Int>? {
        if (raw.isNullOrBlank()) return null
        TIME_12H_REGEX.find(raw)?.let { match ->
            val rawHour = match.groupValues[1].toIntOrNull() ?: return null
            val minute = match.groupValues[2].toIntOrNull() ?: return null
            val amPm = match.groupValues[3].uppercase(Locale.ROOT)
            if (rawHour !in 1..12 || minute !in 0..59) return null
            val hour24 = when {
                amPm == "AM" && rawHour == 12 -> 0
                amPm == "PM" && rawHour != 12 -> rawHour + 12
                else -> rawHour
            }
            return hour24 to minute
        }
        TIME_24H_REGEX.find(raw)?.let { match ->
            val hour24 = match.groupValues[1].toIntOrNull() ?: return null
            val minute = match.groupValues[2].toIntOrNull() ?: return null
            return hour24 to minute
        }
        return null
    }

    private fun formatSafeTime(hour24: Int, minute: Int): String {
        val period = if (hour24 < 12) "AM" else "PM"
        val hour12 = when {
            hour24 == 0 -> 12
            hour24 > 12 -> hour24 - 12
            else -> hour24
        }
        return String.format(Locale.ROOT, "%d:%02d %s", hour12, minute, period)
    }

    private fun dayToControlKind(day: DayCode): ControlKind = when (day) {
        DayCode.SU -> ControlKind.DAY_SU
        DayCode.MO -> ControlKind.DAY_MO
        DayCode.TU -> ControlKind.DAY_TU
        DayCode.WE -> ControlKind.DAY_WE
        DayCode.TH -> ControlKind.DAY_TH
        DayCode.FR -> ControlKind.DAY_FR
        DayCode.SA -> ControlKind.DAY_SA
    }

    private fun dayToEnglishName(day: DayCode): String = when (day) {
        DayCode.SU -> "Sunday"
        DayCode.MO -> "Monday"
        DayCode.TU -> "Tuesday"
        DayCode.WE -> "Wednesday"
        DayCode.TH -> "Thursday"
        DayCode.FR -> "Friday"
        DayCode.SA -> "Saturday"
    }
}
