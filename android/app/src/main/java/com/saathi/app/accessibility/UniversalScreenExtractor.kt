package com.saathi.app.accessibility

import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.privacy.WindowSecurityState
import com.saathi.app.protocol.ElementRole
import com.saathi.app.protocol.Orientation
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import java.security.MessageDigest
import java.util.Collections
import java.util.IdentityHashMap
import java.util.Locale

/**
 * Result of universal screen extraction for ANY foreground Android application.
 *
 * Local pixel bounds remain strictly in [localBoundsMap] (never serialized);
 * [observation] contains only normalized `boundsNorm` `[x1, y1, x2, y2]` and
 * sanitized, privacy-checked UI metadata conforming to Protocol v2.
 */
data class UniversalExtractionResult(
    val observation: ScreenObservationMessage,
    val localBoundsMap: Map<String, LocalBounds>,
    val privacyVerdict: PrivacyVerdict,
    val semanticHash: String,
    val redactedNodeCount: Int,
    val isIgnoredSystemOverlay: Boolean,
)

/**
 * Pure JVM-testable universal screen extractor operating on [NodeSnapshot] trees.
 *
 * Security & privacy invariants:
 * - Delegates to [LocalPrivacyGuard] FIRST; on a blocked screen, emits zero UI elements
 *   and zero local bounds.
 * - Excludes `selfPackageName` (Saathi overlays) and non-credential SystemUI notification
 *   shade/status/navigation bars.
 * - Redacts sensitive individual nodes (passwords, OTP/PIN/CVV, card/gov IDs) with
 *   `sensitiveRedacted = true` and `text = null` / `contentDescription = null`.
 * - Caps output to 200 elements and sanitizes text (max 160 chars, no control chars,
 *   secrets, emails, phone numbers, or raw coordinate strings).
 * - Semantic hash deduplication ignores volatile clock, battery percentage, and timer text.
 */
class UniversalScreenExtractor(
    private val selfPackageName: String = "com.saathi.app",
    private val maxElements: Int = 200,
    private val maxChildrenPerNode: Int = 64,
    private val maxTextLength: Int = 160,
) {
    fun extract(
        root: NodeSnapshot?,
        screenVersion: Int,
        viewportWidth: Int,
        viewportHeight: Int,
        timestampMs: Long = System.currentTimeMillis(),
        appLabel: String? = null,
        activityName: String? = null,
        isSecureWindow: Boolean = false,
        goalRev: Int = 0,
        guidanceRev: Int = 0,
        visualFallbackAllowed: Boolean = false,
        windowId: Int = 0,
        windowSecurityState: WindowSecurityState = if (isSecureWindow) {
            WindowSecurityState.KNOWN_SECURE
        } else {
            WindowSecurityState.UNKNOWN
        },
        allowSelfApplicationWindow: Boolean = false,
    ): UniversalExtractionResult {
        val safeWidth = viewportWidth.coerceAtLeast(1)
        val safeHeight = viewportHeight.coerceAtLeast(1)
        val orientation = if (safeWidth > safeHeight) Orientation.LANDSCAPE else Orientation.PORTRAIT
        val safeScreenVersion = screenVersion.coerceAtLeast(0)
        val safeTimestampMs = timestampMs.coerceAtLeast(0L)
        val rawPkg = root?.packageName?.trim().takeUnless { it.isNullOrBlank() } ?: "unknown.app"
        val safePkg = sanitizePackageName(rawPkg)
        val isSelfApp = allowSelfApplicationWindow && rawPkg == selfPackageName

        // Ignore our own overlay windows entirely (unless explicitly extracting our foreground app activity).
        if (rawPkg == selfPackageName && !allowSelfApplicationWindow) {
            return ignoredResult(
                appPackage = safePkg,
                screenVersion = safeScreenVersion,
                timestampMs = safeTimestampMs,
                viewportWidth = safeWidth,
                viewportHeight = safeHeight,
                orientation = orientation,
                goalRev = goalRev,
                guidanceRev = guidanceRev,
            )
        }

        // Step 1: Run LocalPrivacyGuard FIRST (including SystemUI credential/biometric prompts!).
        // For Saathi's own foreground activity, avoid false-blocking explanatory help prose mentioning
        // "passwords", "OTPs", "PINs", or "banking apps" — only block on secure windows or real password nodes.
        val verdict = if (isSelfApp) {
            if (isSecureWindow ||
                windowSecurityState == WindowSecurityState.KNOWN_SECURE ||
                (root != null && hasVisiblePasswordNode(root))
            ) {
                LocalPrivacyGuard.evaluate(
                    packageName = rawPkg,
                    root = root,
                    isSecureWindow = isSecureWindow,
                    activityName = activityName,
                    windowSecurityState = windowSecurityState,
                )
            } else {
                PrivacyVerdict.SAFE
            }
        } else {
            LocalPrivacyGuard.evaluate(
                packageName = rawPkg,
                root = root,
                isSecureWindow = isSecureWindow,
                activityName = activityName,
                windowSecurityState = windowSecurityState,
            )
        }
        if (verdict.isBlocked) {
            val blockedObs = ScreenObservationMessage(
                appPackage = safePkg,
                appLabel = null,
                activityName = null,
                screenTitle = null,
                screenVersion = safeScreenVersion,
                timestampMs = safeTimestampMs,
                viewportWidth = safeWidth,
                viewportHeight = safeHeight,
                orientation = orientation,
                elements = emptyList(),
                sensitiveDetected = true,
                visualFallbackAllowed = false,
                visualSummary = null,
                goalRev = goalRev.coerceAtLeast(0),
                guidanceRev = guidanceRev.coerceAtLeast(0),
            )
            return UniversalExtractionResult(
                observation = blockedObs,
                localBoundsMap = emptyMap(),
                privacyVerdict = verdict,
                semanticHash = "blocked:${verdict.reasonCode}:$safePkg",
                redactedNodeCount = 1,
                isIgnoredSystemOverlay = false,
            )
        }

        // Step 2: Ignore non-credential SystemUI overlays (notification shade, status bar, nav bar).
        if (rawPkg == SYSTEM_UI_PACKAGE) {
            return ignoredResult(
                appPackage = safePkg,
                screenVersion = safeScreenVersion,
                timestampMs = safeTimestampMs,
                viewportWidth = safeWidth,
                viewportHeight = safeHeight,
                orientation = orientation,
                goalRev = goalRev,
                guidanceRev = guidanceRev,
            )
        }

        if (root == null) {
            val emptyObs = ScreenObservationMessage(
                appPackage = safePkg,
                appLabel = sanitizeText(appLabel, 64),
                activityName = sanitizeResourceId(activityName),
                screenTitle = null,
                screenVersion = safeScreenVersion,
                timestampMs = safeTimestampMs,
                viewportWidth = safeWidth,
                viewportHeight = safeHeight,
                orientation = orientation,
                elements = emptyList(),
                sensitiveDetected = false,
                visualFallbackAllowed = visualFallbackAllowed,
                visualSummary = null,
                goalRev = goalRev.coerceAtLeast(0),
                guidanceRev = guidanceRev.coerceAtLeast(0),
            )
            return UniversalExtractionResult(
                observation = emptyObs,
                localBoundsMap = emptyMap(),
                privacyVerdict = PrivacyVerdict.SAFE,
                semanticHash = computeSemanticHash(emptyObs, windowId = windowId),
                redactedNodeCount = 0,
                isIgnoredSystemOverlay = false,
            )
        }

        // Step 3: Traverse tree safely with cycle protection and element cap.
        val visited: MutableSet<NodeSnapshot> = Collections.newSetFromMap(IdentityHashMap())
        val elements = mutableListOf<UiElement>()
        val childIdsByParent = mutableMapOf<String, MutableList<String>>()
        val localBoundsMap = mutableMapOf<String, LocalBounds>()
        var redactedCount = 0
        var detectedTitle: String? = null
        var seq = 0

        data class StackEntry(val node: NodeSnapshot, val parentId: String?)

        val queue = ArrayDeque<StackEntry>()
        queue.addLast(StackEntry(root, null))

        while (queue.isNotEmpty() && elements.size < maxElements) {
            val (node, parentId) = queue.removeFirst()
            if (!visited.add(node)) continue

            // Never ingest our own overlay or SystemUI notification shade nodes embedded in a window.
            val nodePkg = node.packageName
            if (nodePkg == selfPackageName && !allowSelfApplicationWindow) continue
            if (nodePkg == SYSTEM_UI_PACKAGE && node !== root) continue

            val rawShortResId = shortResourceId(node.viewIdResourceName)
            if (isSelfApp && rawShortResId != null && rawShortResId in SELF_VOLATILE_RESOURCE_IDS) {
                continue
            }

            val sensitive = LocalPrivacyGuard.isSensitiveNode(node) ||
                LocalPrivacyGuard.isPrivateComposeField(node)
            val hasDirectInfo = node.isClickable ||
                node.isCheckable ||
                node.isEditable ||
                node.isPassword ||
                !node.text.isNullOrBlank() ||
                !node.contentDescription.isNullOrBlank() ||
                isMeaningfulContainer(node)

            var currentElementId: String? = parentId
            if (sensitive || (node.isVisibleToUser && hasDirectInfo && node.boundsInScreen.isNonEmpty)) {
                seq += 1
                val elementId = "el_$seq"
                currentElementId = elementId

                val role = inferRole(node)
                val safeText: String?
                val safeDesc: String?
                if (sensitive) {
                    redactedCount += 1
                    safeText = null
                    safeDesc = null
                } else {
                    safeText = sanitizeText(node.text, maxTextLength)
                    safeDesc = sanitizeText(node.contentDescription, maxTextLength)
                }

                if (detectedTitle == null && role == ElementRole.HEADING && !safeText.isNullOrBlank()) {
                    detectedTitle = safeText.take(128)
                }

                val safeResId = sanitizeResourceId(shortResourceId(node.viewIdResourceName))
                val normBounds = normalizeBounds(node.boundsInScreen, safeWidth, safeHeight)
                if (normBounds != null && node.boundsInScreen.isNonEmpty) {
                    localBoundsMap[elementId] = node.boundsInScreen
                }

                val element = UiElement(
                    id = elementId,
                    parentId = parentId,
                    childIds = emptyList(),
                    text = safeText,
                    contentDescription = safeDesc,
                    resourceId = safeResId,
                    role = role,
                    boundsNorm = normBounds,
                    clickable = node.isClickable,
                    scrollable = isScrollableClass(node.className),
                    checkable = node.isCheckable,
                    checked = if (node.isCheckable) node.isChecked else null,
                    enabled = node.isEnabled,
                    selected = if (node.isSelected) true else null,
                    visible = node.isVisibleToUser,
                    sensitiveRedacted = sensitive,
                )
                elements.add(element)
                if (parentId != null) {
                    val siblings = childIdsByParent.getOrPut(parentId) { mutableListOf() }
                    if (siblings.size < maxChildrenPerNode) {
                        siblings.add(elementId)
                    }
                }
            }

            // Do not descend into password nodes.
            if (!node.isPassword) {
                for (child in node.children) {
                    if (visited.size + queue.size >= maxElements * 4) break
                    queue.addLast(StackEntry(child, currentElementId))
                }
            }
        }

        // Attach collected childIds back onto parent UiElements.
        val linkedElements = if (childIdsByParent.isEmpty()) {
            elements
        } else {
            elements.map { el ->
                val kids = childIdsByParent[el.id]
                if (kids.isNullOrEmpty()) el else el.copy(childIds = kids)
            }
        }

        // Compound row label aggregation & switch/checkbox/slider label propagation.
        // Strictly skips any sensitiveRedacted node so private text NEVER propagates.
        val finalizedElements = enrichContainerAndToggleLabels(linkedElements, maxTextLength)

        // Fallback title from first meaningful heading-like element near the top of the screen.
        if (detectedTitle == null) {
            detectedTitle = finalizedElements
                .firstOrNull { el ->
                    !el.sensitiveRedacted &&
                        !el.text.isNullOrBlank() &&
                        (el.boundsNorm == null || el.boundsNorm[1] <= 0.2f) &&
                        !isVolatileText(el.text)
                }
                ?.text
                ?.take(128)
        }

        val observation = ScreenObservationMessage(
            appPackage = safePkg,
            appLabel = sanitizeText(appLabel, 64),
            activityName = sanitizeResourceId(activityName),
            screenTitle = detectedTitle,
            screenVersion = safeScreenVersion,
            timestampMs = safeTimestampMs,
            viewportWidth = safeWidth,
            viewportHeight = safeHeight,
            orientation = orientation,
            elements = finalizedElements,
            sensitiveDetected = false,
            visualFallbackAllowed = visualFallbackAllowed && redactedCount == 0,
            visualSummary = null,
            goalRev = goalRev.coerceAtLeast(0),
            guidanceRev = guidanceRev.coerceAtLeast(0),
        )

        return UniversalExtractionResult(
            observation = observation,
            localBoundsMap = localBoundsMap,
            privacyVerdict = PrivacyVerdict.SAFE,
            semanticHash = computeSemanticHash(observation, windowId = windowId),
            redactedNodeCount = redactedCount,
            isIgnoredSystemOverlay = false,
        )
    }

    /**
     * Computes a stable SHA-256 semantic hash over app package, activity, window identity,
     * title, and element semantics, ignoring volatile clock/battery/timer text and minor
     * pixel layout jitter.
     */
    fun computeSemanticHash(
        observation: ScreenObservationMessage,
        windowId: Int = 0,
    ): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val sb = StringBuilder()
        sb.append(observation.appPackage).append('|')
        sb.append(observation.activityName.orEmpty()).append('|')
        sb.append(windowId).append('|')
        sb.append(observation.orientation.name).append('|')
        sb.append(observation.sensitiveDetected).append('|')
        observation.screenTitle?.takeUnless { isVolatileText(it) }?.let { sb.append(it) }
        sb.append('|')

        for (el in observation.elements) {
            if (!el.visible && !el.sensitiveRedacted) continue
            sb.append(el.role.name).append(':')
                .append(el.resourceId.orEmpty()).append(':')
                .append(if (el.sensitiveRedacted) "<redacted>" else normalizedHashText(el.text)).append(':')
                .append(if (el.sensitiveRedacted) "" else normalizedHashText(el.contentDescription)).append(':')
                .append(el.clickable).append(':')
                .append(el.scrollable).append(':')
                .append(el.checkable).append(':')
                .append(el.checked).append(':')
                .append(el.enabled).append(':')
                .append(el.selected).append(';')
        }
        return digest.digest(sb.toString().toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    /**
     * Computes a deterministic SHA-256 hash over local element bounds to detect
     * geometry-only relayouts separately from semantic screen changes.
     */
    fun computeLayoutHash(localBoundsMap: Map<String, LocalBounds>): String {
        val digest = MessageDigest.getInstance("SHA-256")
        val sb = StringBuilder()
        for (id in localBoundsMap.keys.sorted()) {
            val b = localBoundsMap.getValue(id)
            sb.append(id).append(':')
                .append(b.left).append(',')
                .append(b.top).append(',')
                .append(b.right).append(',')
                .append(b.bottom).append(';')
        }
        return digest.digest(sb.toString().toByteArray(Charsets.UTF_8))
            .joinToString("") { "%02x".format(it) }
    }

    private fun enrichContainerAndToggleLabels(
        elements: List<UiElement>,
        maxLen: Int,
    ): List<UiElement> {
        if (elements.isEmpty()) return elements
        val byId = elements.associateBy { it.id }

        // Pass 1: Aggregate descendant labels onto clickable containers that lack direct text/desc.
        val afterRowAggregation = elements.map { el ->
            if (!el.clickable || el.sensitiveRedacted ||
                !el.text.isNullOrBlank() || !el.contentDescription.isNullOrBlank() ||
                el.childIds.isEmpty()
            ) {
                return@map el
            }
            val collected = LinkedHashSet<String>()
            var childSelected = false
            val queue = ArrayDeque<Pair<String, Int>>()
            for (kidId in el.childIds) queue.addLast(kidId to 1)
            while (queue.isNotEmpty() && (collected.size < 4 || !childSelected)) {
                val (currId, depth) = queue.removeFirst()
                val curr = byId[currId] ?: continue
                if (!curr.visible || curr.sensitiveRedacted) continue
                if (depth == 1 && curr.selected == true) {
                    childSelected = true
                }
                if (collected.size < 4) {
                    val txt = curr.text?.takeIf { it.isNotBlank() }
                    val desc = curr.contentDescription?.takeIf { it.isNotBlank() }
                    val label = if (txt != null && desc != null &&
                        desc.length > txt.length &&
                        desc.contains(txt, ignoreCase = true)
                    ) {
                        desc
                    } else {
                        txt ?: desc
                    }
                    if (label != null && !isVolatileText(label)) {
                        collected.add(label)
                    }
                }
                if (depth < 3) {
                    for (subId in curr.childIds) queue.addLast(subId to (depth + 1))
                }
            }
            val propagatedSelected = if (el.selected == true || childSelected) true else el.selected
            if (collected.isEmpty()) {
                if (propagatedSelected != el.selected) el.copy(selected = propagatedSelected) else el
            } else {
                val joined = collected.joinToString(" · ").take(maxLen).trimEnd()
                val promotedRole = if (el.role == ElementRole.OTHER) ElementRole.LIST_ITEM else el.role
                el.copy(text = joined.ifEmpty { null }, role = promotedRole, selected = propagatedSelected)
            }
        }

        // Pass 2: Propagate parent/sibling label to unlabelled switches, checkboxes, and sliders.
        val enrichedById = afterRowAggregation.associateBy { it.id }
        val toggleRoles = setOf(ElementRole.SWITCH, ElementRole.CHECKBOX, ElementRole.SLIDER)
        return afterRowAggregation.map { el ->
            if (el.role !in toggleRoles || el.sensitiveRedacted ||
                !el.text.isNullOrBlank() || !el.contentDescription.isNullOrBlank()
            ) {
                return@map el
            }
            val parent = el.parentId?.let { enrichedById[it] }
            val inheritedFromSibling = parent?.childIds
                ?.asSequence()
                ?.filter { it != el.id }
                ?.mapNotNull { enrichedById[it] }
                ?.firstOrNull { sib ->
                    sib.visible && !sib.sensitiveRedacted && !sib.text.isNullOrBlank() && !isVolatileText(sib.text)
                }
                ?.text
            val inherited = inheritedFromSibling
                ?: parent?.takeIf { !it.sensitiveRedacted }?.text?.takeIf { it.isNotBlank() }
                ?: parent?.takeIf { !it.sensitiveRedacted }?.contentDescription?.takeIf { it.isNotBlank() }
            if (inherited.isNullOrBlank()) {
                el
            } else {
                el.copy(contentDescription = inherited.take(maxLen).trimEnd())
            }
        }
    }

    private fun normalizedHashText(raw: String?): String {
        if (raw.isNullOrBlank()) return ""
        val trimmed = raw.trim()
        return if (isVolatileText(trimmed)) "" else trimmed
    }

    private fun ignoredResult(
        appPackage: String,
        screenVersion: Int,
        timestampMs: Long,
        viewportWidth: Int,
        viewportHeight: Int,
        orientation: Orientation,
        goalRev: Int,
        guidanceRev: Int,
    ): UniversalExtractionResult {
        val obs = ScreenObservationMessage(
            appPackage = appPackage,
            screenVersion = screenVersion,
            timestampMs = timestampMs,
            viewportWidth = viewportWidth,
            viewportHeight = viewportHeight,
            orientation = orientation,
            elements = emptyList(),
            sensitiveDetected = false,
            visualFallbackAllowed = false,
            goalRev = goalRev.coerceAtLeast(0),
            guidanceRev = guidanceRev.coerceAtLeast(0),
        )
        return UniversalExtractionResult(
            observation = obs,
            localBoundsMap = emptyMap(),
            privacyVerdict = PrivacyVerdict.SAFE,
            semanticHash = "ignored:$appPackage",
            redactedNodeCount = 0,
            isIgnoredSystemOverlay = true,
        )
    }

    private fun hasVisiblePasswordNode(root: NodeSnapshot): Boolean {
        val visited: MutableSet<NodeSnapshot> = Collections.newSetFromMap(IdentityHashMap())
        val queue = ArrayDeque<NodeSnapshot>()
        queue.addLast(root)
        while (queue.isNotEmpty() && visited.size < maxElements * 4) {
            val node = queue.removeFirst()
            if (!visited.add(node)) continue
            if (node.isPassword && node.isVisibleToUser) return true
            for (child in node.children) {
                queue.addLast(child)
            }
        }
        return false
    }

    companion object {
        private const val SYSTEM_UI_PACKAGE = "com.android.systemui"

        val SELF_VOLATILE_RESOURCE_IDS: Set<String> = setOf(
            "latestHintText",
            "liveStatePill",
            "liveStateHeadline",
            "liveInlineErrorText",
            "liveCaptionShimmer",
            "liveShimmerRow1",
            "liveShimmerRow2",
            "liveShimmerRow3",
            "liveOrbView",
            "liveStageTintView",
            "audioDiagnosticsText",
            "settingsAudioDiagnosticsText",
            "debugDiagnosticsText",
        )

        private val APP_PACKAGE_RE = Regex("""^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$""")
        private val RESOURCE_ID_RE = Regex("""^[A-Za-z0-9_.:/$()-]{1,160}$""")
        private val EMAIL_RE = Regex("""[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}""")
        private val PHONE_RE = Regex("""\+?\d[\d\s().-]{7,}\d""")
        private val COORDS_RE = Regex("""\(\s*\d{1,5}\s*,\s*\d{1,5}\s*\)|\b\d{1,5}px\b""")
        private val SECRET_RE = Regex(
            """(AIza[0-9A-Za-z_\-]{8,}|sk-[0-9A-Za-z_\-]{8,}|Bearer\s+\S+|api[_-]?key|private\s+key|password\s*[:=]|passcode\s*[:=]|(?:enter|confirm|current|new)\s+password|\botp\b|\bcvv\b|raw_tree|accessibilitynodeinfo|bounds=)""",
            RegexOption.IGNORE_CASE,
        )

        // Volatile text ignored during semantic hash deduplication.
        private val CLOCK_TIME_RE = Regex("""^\d{1,2}:\d{2}(?::\d{2})?\s*(?:AM|PM)?$""", RegexOption.IGNORE_CASE)
        private val TIMER_DURATION_RE = Regex("""^\d+\s*(?:h|hr|hrs|m|min|mins|s|sec|secs)(?:\s+\d+\s*(?:m|min|mins|s|sec|secs))*$""", RegexOption.IGNORE_CASE)
        private val BATTERY_PERCENT_RE = Regex("""^\d{1,3}\s*%(?:\s*(?:charging|battery))?$""", RegexOption.IGNORE_CASE)
        private val RELATIVE_SECONDS_RE = Regex("""^(?:just now|\d+\s*(?:sec|secs|second|seconds|min|mins|minute|minutes)\s*ago)$""", RegexOption.IGNORE_CASE)

        fun isVolatileText(raw: String?): Boolean {
            if (raw.isNullOrBlank()) return false
            val t = raw.trim()
            return CLOCK_TIME_RE.matches(t) ||
                TIMER_DURATION_RE.matches(t) ||
                BATTERY_PERCENT_RE.matches(t) ||
                RELATIVE_SECONDS_RE.matches(t)
        }

        fun sanitizeText(raw: String?, maxLen: Int = 160): String? {
            if (raw.isNullOrBlank()) return null
            var cleaned = raw
                .replace('\r', ' ')
                .replace('\n', ' ')
                .replace('\t', ' ')
                .replace("\u0000", "")
                .replace(Regex("""\s+"""), " ")
                .trim()
            if (cleaned.isEmpty()) return null
            if (SECRET_RE.containsMatchIn(cleaned) ||
                EMAIL_RE.containsMatchIn(cleaned) ||
                PHONE_RE.containsMatchIn(cleaned) ||
                COORDS_RE.containsMatchIn(cleaned)
            ) {
                return null
            }
            if (cleaned.length > maxLen) {
                cleaned = cleaned.take(maxLen).trimEnd()
            }
            return cleaned.ifEmpty { null }
        }

        fun shortResourceId(raw: String?): String? {
            if (raw.isNullOrBlank()) return null
            val trimmed = raw.trim()
            // Keep package-less short id if present to minimize payload size and leakage.
            val afterId = trimmed.substringAfter(":id/", missingDelimiterValue = trimmed)
            return afterId.ifBlank { null }
        }

        fun sanitizeResourceId(raw: String?): String? {
            if (raw.isNullOrBlank()) return null
            val trimmed = raw.trim().take(160)
            return if (RESOURCE_ID_RE.matches(trimmed)) trimmed else null
        }

        fun sanitizePackageName(raw: String): String {
            val trimmed = raw.trim().take(128)
            return if (APP_PACKAGE_RE.matches(trimmed)) trimmed else "unknown.app"
        }

        fun normalizeBounds(
            bounds: LocalBounds,
            viewportWidth: Int,
            viewportHeight: Int,
        ): List<Float>? {
            if (viewportWidth <= 0 || viewportHeight <= 0 || !bounds.isNonEmpty) return null
            val w = viewportWidth.toFloat()
            val h = viewportHeight.toFloat()
            val x1 = (bounds.left.toFloat() / w).coerceIn(0f, 1f)
            val y1 = (bounds.top.toFloat() / h).coerceIn(0f, 1f)
            val x2 = (bounds.right.toFloat() / w).coerceIn(x1, 1f)
            val y2 = (bounds.bottom.toFloat() / h).coerceIn(y1, 1f)
            return listOf(round4(x1), round4(y1), round4(x2), round4(y2))
        }

        private fun round4(v: Float): Float = (kotlin.math.round(v * 10000f) / 10000f).coerceIn(0f, 1f)

        fun inferRole(node: NodeSnapshot): ElementRole {
            val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
            val resId = node.viewIdResourceName?.lowercase(Locale.ROOT).orEmpty()
            val desc = node.contentDescription?.lowercase(Locale.ROOT).orEmpty()
            val text = node.text?.lowercase(Locale.ROOT).orEmpty()

            return when {
                node.isPassword || node.isEditable || cls.contains("edittext") || cls.contains("autocompletetextview") ->
                    ElementRole.TEXT_FIELD
                cls.contains("switch") || cls.contains("togglebutton") || resId.contains("switch_widget") ->
                    ElementRole.SWITCH
                cls.contains("checkbox") || cls.contains("radiobutton") ->
                    ElementRole.CHECKBOX
                cls.contains("seekbar") || cls.contains("slider") || cls.contains("numberpicker") ->
                    ElementRole.SLIDER
                cls.contains("tab") || resId.contains("_tab") || resId.contains("tab_") ||
                    resId.contains("navigation_bar_item") ->
                    ElementRole.TAB
                cls.contains("dialog") || cls.contains("alertdialog") ->
                    ElementRole.DIALOG
                cls.contains("menu") || resId.contains("overflow") || desc.contains("more options") ->
                    ElementRole.MENU
                cls.contains("button") || cls.contains("floatingactionbutton") || resId.endsWith("fab") ||
                    resId.contains("_btn") ->
                    ElementRole.BUTTON
                cls.contains("imageview") || cls.contains("imagebutton") ->
                    if (node.isClickable) ElementRole.BUTTON else ElementRole.ICON
                resId.contains("title") || resId.contains("header") || resId.contains("toolbar") ->
                    ElementRole.HEADING
                text.startsWith("http://") || text.startsWith("https://") || resId.contains("link") ->
                    ElementRole.LINK
                node.isCheckable -> ElementRole.CHECKBOX
                node.parent != null && isListContainerClass(node.parent?.className) && node.isClickable ->
                    ElementRole.LIST_ITEM
                node.isClickable -> ElementRole.BUTTON
                else -> ElementRole.OTHER
            }
        }

        private fun isScrollableClass(className: String?): Boolean {
            if (className.isNullOrBlank()) return false
            val cls = className.lowercase(Locale.ROOT)
            return cls.contains("recyclerview") ||
                cls.contains("scrollview") ||
                cls.contains("listview") ||
                cls.contains("gridview") ||
                cls.contains("viewpager") ||
                cls.contains("webview")
        }

        private fun isListContainerClass(className: String?): Boolean {
            if (className.isNullOrBlank()) return false
            val cls = className.lowercase(Locale.ROOT)
            return cls.contains("recyclerview") || cls.contains("listview") || cls.contains("gridview")
        }

        private fun isMeaningfulContainer(node: NodeSnapshot): Boolean {
            val cls = node.className?.lowercase(Locale.ROOT).orEmpty()
            return isScrollableClass(cls) ||
                cls.contains("dialog") ||
                cls.contains("tab") ||
                cls.contains("menu") ||
                cls.contains("switch") ||
                cls.contains("seekbar")
        }
    }
}
