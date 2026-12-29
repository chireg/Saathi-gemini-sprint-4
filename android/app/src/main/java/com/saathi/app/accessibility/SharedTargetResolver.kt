package com.saathi.app.accessibility

import com.saathi.app.protocol.UiElement

sealed class SharedTargetResult {
    data class Resolved(
        val element: UiElement,
        val bounds: LocalBounds,
        val label: String,
    ) : SharedTargetResult()

    data class Rejected(val reason: String) : SharedTargetResult()
}

/**
 * Pure JVM-testable shared target-resolution engine guaranteeing that Guide Me
 * highlights and Auto Mode actions resolve the exact same verified element,
 * respecting exact screen revision, visibility, enabled/redacted state, and
 * usable viewport bounds (including optional IME keyboard bottom inset).
 */
object SharedTargetResolver {
    fun resolve(
        universalSnapshot: UniversalExtractionResult?,
        elementId: String?,
        requestedScreenRev: Int,
        currentScreenRev: Int,
        displayLeft: Int,
        displayTop: Int,
        displayRight: Int,
        displayBottom: Int,
        keyboardHeightPx: Int = 0,
        rejectRedacted: Boolean = true,
        notFoundReason: String = "control_not_found",
        notVisibleReason: String = "control_not_visible",
        disabledReason: String = "control_disabled",
    ): SharedTargetResult {
        if (universalSnapshot == null) {
            return SharedTargetResult.Rejected("no_observation")
        }
        if (universalSnapshot.privacyVerdict.isBlocked) {
            return SharedTargetResult.Rejected("privacy_restricted")
        }
        if (universalSnapshot.isIgnoredSystemOverlay) {
            return SharedTargetResult.Rejected("ignored_overlay")
        }
        if (requestedScreenRev != currentScreenRev ||
            universalSnapshot.observation.screenVersion != currentScreenRev
        ) {
            return SharedTargetResult.Rejected("stale_screen_rev")
        }
        val targetId = elementId?.trim().orEmpty()
        if (targetId.isEmpty()) {
            return SharedTargetResult.Rejected("missing_target")
        }
        val el = universalSnapshot.observation.elements.firstOrNull { it.id == targetId }
            ?: return SharedTargetResult.Rejected(notFoundReason)
        if (!el.visible) return SharedTargetResult.Rejected(notVisibleReason)
        if (!el.enabled) return SharedTargetResult.Rejected(disabledReason)
        if (rejectRedacted && el.sensitiveRedacted) {
            return SharedTargetResult.Rejected("privacy_restricted")
        }
        val bounds = universalSnapshot.localBoundsMap[targetId]
            ?: return SharedTargetResult.Rejected("missing_bounds")
        if (!bounds.isNonEmpty) return SharedTargetResult.Rejected("empty_bounds")

        val safeBottom = if (keyboardHeightPx > 0) {
            (displayBottom - keyboardHeightPx).coerceAtLeast(displayTop + 1)
        } else {
            displayBottom
        }
        val intersects = bounds.right > displayLeft &&
            bounds.left < displayRight &&
            bounds.bottom > displayTop &&
            bounds.top < safeBottom
        if (!intersects) {
            val reason = if (keyboardHeightPx > 0 && bounds.top >= safeBottom) {
                "obscured_by_keyboard"
            } else {
                "bounds_offscreen"
            }
            return SharedTargetResult.Rejected(reason)
        }

        val label = el.text?.takeIf { it.isNotBlank() }
            ?: el.contentDescription?.takeIf { it.isNotBlank() }
            ?: targetId
        return SharedTargetResult.Resolved(
            element = el,
            bounds = bounds,
            label = label,
        )
    }
}
