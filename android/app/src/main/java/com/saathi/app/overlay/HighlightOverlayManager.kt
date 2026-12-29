package com.saathi.app.overlay

import android.animation.ValueAnimator
import android.annotation.SuppressLint
import android.content.Context
import android.content.Intent
import android.graphics.Canvas
import android.graphics.Color
import android.graphics.LinearGradient
import android.graphics.Paint
import android.graphics.Path
import android.graphics.PixelFormat
import android.graphics.Rect
import android.graphics.RectF
import android.graphics.Shader
import android.graphics.Typeface
import android.graphics.drawable.GradientDrawable
import android.os.Build
import android.os.Handler
import android.os.Looper
import android.text.TextUtils
import android.util.DisplayMetrics
import android.util.TypedValue
import android.view.Gravity
import android.view.MotionEvent
import android.view.View
import android.view.WindowInsets
import android.view.WindowManager
import android.view.animation.DecelerateInterpolator
import android.view.animation.LinearInterpolator
import android.widget.Button
import android.widget.LinearLayout
import android.widget.TextView
import androidx.core.content.ContextCompat
import com.saathi.app.MainActivity
import com.saathi.app.R
import com.saathi.app.accessibility.ExtractionResult
import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.accessibility.SharedTargetResolver
import com.saathi.app.accessibility.SharedTargetResult
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.protocol.ALLOWED_CLOCK_PACKAGE_SET
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.HighlightResultMessage
import com.saathi.app.protocol.PauseReason
import com.saathi.app.protocol.SessionStatus
import com.saathi.app.session.SaathiSessionState
import com.saathi.app.ui.AccessibilityHelpers
import com.saathi.app.ui.UiPreferences
import kotlin.math.hypot
import kotlin.math.roundToInt
import kotlin.math.sin

/**
 * Result of resolving a [HighlightMessage] against on-device UI snapshots.
 */
sealed class TargetResolution {
    data class Found(val bounds: LocalBounds, val label: String) : TargetResolution()
    data class Rejected(val reason: String) : TargetResolution()
}

/**
 * Pure JVM-testable highlight target resolver supporting ANY foreground app via
 * [UniversalExtractionResult] with fallback to allowlisted Clock snapshots.
 */
object HighlightTargetResolver {
    fun resolve(
        highlight: HighlightMessage,
        universalSnapshot: UniversalExtractionResult?,
        clockSnapshot: ExtractionResult?,
        sessionActive: Boolean,
        paused: Boolean,
        privacyRestricted: Boolean,
        currentScreenRev: Int,
        currentGoalRev: Int,
        currentGuidanceRev: Int,
        displayLeft: Int,
        displayTop: Int,
        displayRight: Int,
        displayBottom: Int,
    ): TargetResolution {
        if (!sessionActive) return TargetResolution.Rejected("session_inactive")
        if (paused) return TargetResolution.Rejected("session_paused")
        if (privacyRestricted) return TargetResolution.Rejected("privacy_restricted")

        if (highlight.screenRev != currentScreenRev) {
            return TargetResolution.Rejected("stale_screen_rev")
        }
        if (highlight.goalRev > 0 && currentGoalRev > 0 && highlight.goalRev < currentGoalRev) {
            return TargetResolution.Rejected("stale_goal_rev")
        }
        if (highlight.guidanceRev > 0 && currentGuidanceRev > 0 && highlight.guidanceRev < currentGuidanceRev) {
            return TargetResolution.Rejected("stale_guidance_rev")
        }

        // Check universalSnapshot FIRST (works for ANY foreground app) via SharedTargetResolver.
        if (universalSnapshot != null && !universalSnapshot.isIgnoredSystemOverlay) {
            val shared = SharedTargetResolver.resolve(
                universalSnapshot = universalSnapshot,
                elementId = highlight.controlId,
                requestedScreenRev = highlight.screenRev,
                currentScreenRev = currentScreenRev,
                displayLeft = displayLeft,
                displayTop = displayTop,
                displayRight = displayRight,
                displayBottom = displayBottom,
                rejectRedacted = false,
            )
            when (shared) {
                is SharedTargetResult.Resolved -> {
                    val el = shared.element
                    val label = el.text?.takeIf { it.isNotBlank() }
                        ?: el.contentDescription?.takeIf { it.isNotBlank() }
                        ?: highlight.cueLabel
                    return TargetResolution.Found(bounds = shared.bounds, label = label)
                }
                is SharedTargetResult.Rejected -> {
                    if (shared.reason != "control_not_found") {
                        return TargetResolution.Rejected(shared.reason)
                    }
                }
            }
        }

        // Fallback to allowlisted Clock snapshot.
        if (clockSnapshot != null &&
            clockSnapshot.isClockForeground &&
            clockSnapshot.foregroundPackage in ALLOWED_CLOCK_PACKAGE_SET
        ) {
            val control = clockSnapshot.controls.firstOrNull { it.id == highlight.controlId }
                ?: return TargetResolution.Rejected("control_not_found")
            if (!control.visible) return TargetResolution.Rejected("control_not_visible")
            if (!control.enabled) return TargetResolution.Rejected("control_disabled")
            val bounds = clockSnapshot.localBoundsMap[highlight.controlId]
                ?: return TargetResolution.Rejected("missing_bounds")
            if (!bounds.isNonEmpty) return TargetResolution.Rejected("empty_bounds")
            val intersects = bounds.right > displayLeft &&
                bounds.left < displayRight &&
                bounds.bottom > displayTop &&
                bounds.top < displayBottom
            if (!intersects) return TargetResolution.Rejected("bounds_offscreen")
            val label = control.label.takeIf { it.isNotBlank() } ?: highlight.cueLabel
            return TargetResolution.Found(bounds = bounds, label = label)
        }

        return TargetResolution.Rejected("control_not_found")
    }
}

/**
 * Pure JVM-testable policy and geometry helpers for the floating assistant overlay
 * (collapsed chip visibility/copy, TalkBack description, detached chip placement,
 * and zero-jump orb-anchored drawer expansion).
 */
internal object FloatingOverlayPolicy {
    /**
     * Resolves the collapsed status chip label.
     *
     * Intentionally omits transient audio/turn states (`THINKING`, `SPEAKING`, `LISTENING`)
     * so the chip only appears for persistent or actionable conditions.
     */
    fun resolveCollapsedChipText(
        privacyOn: Boolean,
        offline: Boolean,
        reconnecting: Boolean,
        paused: Boolean,
        pausedReason: PauseReason?,
        executionMode: ExecutionMode,
        actionLabel: String?,
        handoffBanner: String?,
    ): String? = when {
        privacyOn -> null
        offline -> "Offline"
        reconnecting -> "Reconnecting…"
        paused && pausedReason == PauseReason.SCREEN_LOCKED -> "Sleeping"
        paused -> "Paused"
        executionMode == ExecutionMode.AUTO && !actionLabel.isNullOrBlank() -> actionLabel
        !handoffBanner.isNullOrBlank() -> "Your turn"
        else -> null
    }

    /**
     * Builds an informative TalkBack description for the orb regardless of whether
     * a visual collapsed chip is shown.
     */
    fun resolveOrbContentDescription(
        baseDescription: String,
        chipText: String?,
        statusLabel: String?,
    ): String {
        val suffix = chipText?.takeIf { it.isNotBlank() }
            ?: statusLabel?.takeIf { it.isNotBlank() }
        return if (suffix != null) "$baseDescription — $suffix" else baseDescription
    }

    /**
     * Computes screen coordinates for the separate non-touchable chip window relative
     * to the orb's fixed screen bounds, keeping it inside [viewport] without overlapping the orb.
     */
    fun resolveChipPosition(
        orbX: Int,
        orbY: Int,
        orbSizePx: Int,
        chipWidthPx: Int,
        chipHeightPx: Int,
        side: EdgeSide,
        viewport: ViewportBounds,
        gapPx: Int,
        marginPx: Int,
    ): Pair<Int, Int> {
        val minX = viewport.left + marginPx
        val maxX = (viewport.right - marginPx - chipWidthPx).coerceAtLeast(minX)
        val minY = viewport.top + marginPx
        val maxY = (viewport.bottom - marginPx - chipHeightPx).coerceAtLeast(minY)

        val aboveY = orbY - gapPx - chipHeightPx
        val x: Int
        val y: Int
        if (aboveY >= minY) {
            x = if (side == EdgeSide.LEFT) {
                orbX
            } else {
                orbX + orbSizePx - chipWidthPx
            }
            y = aboveY
        } else {
            x = if (side == EdgeSide.LEFT) {
                orbX + orbSizePx + gapPx
            } else {
                orbX - gapPx - chipWidthPx
            }
            y = orbY + (orbSizePx - chipHeightPx) / 2
        }
        return x.coerceIn(minX, maxX) to y.coerceIn(minY, maxY)
    }

    /**
     * Computes the new top-left window origin when resizing the floating assistant
     * so the orb stays locked at its screen edge/bottom anchor.
     */
    fun resolveAnchoredOrigin(
        anchorEdgeX: Int,
        anchorBottom: Int,
        newWidth: Int,
        newHeight: Int,
        side: EdgeSide,
        viewport: ViewportBounds,
        marginPx: Int,
    ): Pair<Int, Int> {
        val minX = viewport.left + marginPx
        val maxX = (viewport.right - marginPx - newWidth).coerceAtLeast(minX)
        val minY = viewport.top + marginPx
        val maxY = (viewport.bottom - marginPx - newHeight).coerceAtLeast(minY)

        val rawX = if (side == EdgeSide.LEFT) anchorEdgeX else anchorEdgeX - newWidth
        val rawY = anchorBottom - newHeight
        return rawX.coerceIn(minX, maxX) to rawY.coerceIn(minY, maxY)
    }
}

/**
 * Screen #7: System-level Floating Assistance Overlay.
 *
 * Manages three separate `TYPE_ACCESSIBILITY_OVERLAY` windows:
 * 1. Strictly non-focusable, non-touchable highlight frame + directional cue badge
 *    rendered with warm amber cue tokens and drawn vector triangle arrows (zero emojis).
 * 2. Separate draggable, edge-snapping 56dp SkyLive orb + expandable drawer
 *    (>=48dp touch targets: Pause, Resume, Repeat, Privacy, Stop), automatically
 *    repositioned clear of highlighted controls and respecting reduced motion.
 * 3. Separate lightweight non-focusable, non-touchable persistent status chip window
 *    anchored near the orb so showing, hiding, or resizing chip text never shifts the orb.
 */
class HighlightOverlayManager(
    private val context: Context,
    private val windowManager: WindowManager,
    private val onPauseClicked: () -> Unit,
    private val onRepeatClicked: () -> Unit,
    private val onStopClicked: () -> Unit,
    private val onResumeClicked: () -> Unit,
    private val onHighlightResult: (HighlightResultMessage) -> Unit,
    private val onPrivacyClicked: () -> Unit = {
        SaathiSessionState.setPaused(PauseReason.USER_PAUSE)
        val intent = Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            putExtra(MainActivity.EXTRA_OPEN_SCREEN, MainActivity.SCREEN_ARG_PRIVACY)
        }
        context.startActivity(intent)
    },
    private val onAutoStopHandoffClicked: () -> Unit = {
        SaathiSessionState.autoInterruptHandoffHandler?.invoke()
    },
    private val onHumanHelpClicked: () -> Unit = {
        SaathiSessionState.cancelPendingActionsHandler?.invoke("human_help_requested")
        val intent = Intent(context, MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            putExtra(MainActivity.EXTRA_OPEN_SCREEN, MainActivity.SCREEN_ARG_HUMAN_HELP)
        }
        context.startActivity(intent)
    },
) {
    private val mainHandler = Handler(Looper.getMainLooper())
    private var ringView: HighlightRingView? = null
    private var assistantRoot: LinearLayout? = null
    private var assistantParams: WindowManager.LayoutParams? = null
    private var orbView: FloatingOrbView? = null
    private var chipView: TextView? = null
    private var chipParams: WindowManager.LayoutParams? = null
    private var chipAdded: Boolean = false
    private var currentChipText: String? = null
    private var statusBannerView: TextView? = null
    private var autoStopButton: Button? = null
    private var drawerView: LinearLayout? = null
    private var pauseButton: Button? = null
    private var resumeButton: Button? = null

    private var activeHighlightRequestId: String? = null
    private var activeHighlightMessage: HighlightMessage? = null
    private var activeHighlightBounds: LocalBounds? = null
    private var ringAdded: Boolean = false
    private var assistantAdded: Boolean = false
    private var passThroughCount: Int = 0
    private var drawerExpanded: Boolean = false
    private var preferredSide: EdgeSide = EdgeSide.RIGHT
    private var preferredY: Int = -1
    private var snapAnimator: ValueAnimator? = null
    private var currentStatus: SessionStatus = SessionStatus.DISCONNECTED
    private var currentPaused: Boolean = false
    private var currentExecutionMode: ExecutionMode = ExecutionMode.GUIDE
    private var currentActionLabel: String? = null
    private var currentHandoffBanner: String? = null
    private var currentReconnecting: Boolean = false
    private var currentOffline: Boolean = false

    private fun isReducedMotion(): Boolean =
        AccessibilityHelpers.isReducedMotionEnabled(context, UiPreferences.loadReducedMotion(context))

    fun showHighlight(
        highlight: HighlightMessage,
        snapshot: ExtractionResult?,
    ) {
        showHighlight(highlight, SaathiSessionState.latestUniversalExtraction, snapshot)
    }

    fun showHighlight(
        highlight: HighlightMessage,
        universalSnapshot: UniversalExtractionResult?,
        clockSnapshot: ExtractionResult?,
    ) {
        mainHandler.post {
            val displayRect = currentUsableScreenRect()
            val repo = SaathiSessionState.screenRepository
            if (repo.latestSnapshot.value != null &&
                !repo.validateResponse(
                    sessionGeneration = repo.sessionGeneration,
                    screenRevision = highlight.screenRev,
                    requestId = highlight.guidanceRev.toLong(),
                )
            ) {
                clearHighlightInternal()
                emitResult(highlight, rendered = false, reason = "stale_screen_rev")
                return@post
            }
            val resolution = HighlightTargetResolver.resolve(
                highlight = highlight,
                universalSnapshot = universalSnapshot,
                clockSnapshot = clockSnapshot,
                sessionActive = SaathiSessionState.sessionActive.value,
                paused = SaathiSessionState.pausedReason.value != null,
                privacyRestricted = SaathiSessionState.privacyRestricted.value,
                currentScreenRev = SaathiSessionState.screenRev.get(),
                currentGoalRev = SaathiSessionState.goalRev.get(),
                currentGuidanceRev = SaathiSessionState.guidanceRev.get(),
                displayLeft = displayRect.left,
                displayTop = displayRect.top,
                displayRight = displayRect.right,
                displayBottom = displayRect.bottom,
            )
            if (resolution is TargetResolution.Rejected) {
                clearHighlightInternal()
                emitResult(highlight, rendered = false, reason = resolution.reason)
                return@post
            }

            val found = resolution as TargetResolution.Found
            val bounds = found.bounds
            activeHighlightMessage = highlight
            activeHighlightBounds = bounds
            val cue = formatCueBadge(highlight.cueLabel.ifBlank { found.label })
            val view = ringView ?: HighlightRingView(context).also { ringView = it }
            val params = configureHighlightView(view, bounds, cue, displayRect)

            try {
                if (!ringAdded) {
                    windowManager.addView(view, params)
                    ringAdded = true
                } else {
                    windowManager.updateViewLayout(view, params)
                }
                activeHighlightRequestId = highlight.requestId
                if (!isReducedMotion()) {
                    view.startPulse()
                } else {
                    view.stopPulse()
                }
                repositionAssistantClearOfTarget(animated = !isReducedMotion())
                view.post {
                    val attached = (ringAdded || view.isAttachedToWindow) &&
                        activeHighlightRequestId == highlight.requestId
                    emitResult(
                        highlight = highlight,
                        rendered = attached,
                        reason = if (attached) null else "overlay_detached_before_draw",
                    )
                }
            } catch (_: RuntimeException) {
                clearHighlightInternal()
                emitResult(highlight, rendered = false, reason = "window_add_failed")
            }
        }
    }

    fun clearHighlight() {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            clearHighlightInternal()
        } else {
            mainHandler.post { clearHighlightInternal() }
        }
    }

    fun clearHighlightSync() {
        if (Looper.myLooper() == Looper.getMainLooper()) {
            clearHighlightInternal()
        } else {
            mainHandler.post { clearHighlightInternal() }
        }
    }

    fun activeControlId(): String? = activeHighlightMessage?.controlId

    /**
     * Keeps the active amber highlight ring rendered across cosmetic same-app DOM updates
     * when the target control is still visible, enabled, and unchanged in state.
     */
    fun updateActiveHighlightRevision(
        newScreenRev: Int,
        updatedExtraction: UniversalExtractionResult,
    ) {
        mainHandler.post {
            val current = activeHighlightMessage ?: return@post
            if (!ringAdded) return@post
            val el = updatedExtraction.observation.elements
                .firstOrNull { it.id == current.controlId }
            if (el == null || !el.visible || !el.enabled) {
                clearHighlightInternal()
                return@post
            }
            val updatedMsg = current.copy(screenRev = newScreenRev)
            val newBounds = updatedExtraction.localBoundsMap[current.controlId]
            activeHighlightMessage = updatedMsg
            if (newBounds != null && newBounds.isNonEmpty && newBounds != activeHighlightBounds) {
                activeHighlightBounds = newBounds
                val view = ringView ?: return@post
                val displayRect = currentUsableScreenRect()
                val cue = formatCueBadge(updatedMsg.cueLabel.ifBlank { el.text ?: el.contentDescription.orEmpty() })
                val params = configureHighlightView(view, newBounds, cue, displayRect)
                try {
                    windowManager.updateViewLayout(view, params)
                    repositionAssistantClearOfTarget(animated = !isReducedMotion())
                } catch (_: RuntimeException) {
                    clearHighlightInternal()
                }
            }
        }
    }

    /**
     * Temporarily toggles `FLAG_NOT_TOUCHABLE` on Saathi's floating overlay window so
     * injected `AccessibilityService.dispatchGesture` strokes never hit or get cancelled
     * by the floating orb/chip window.
     *
     * Reference-counted and idempotent on the main thread so Stop always becomes
     * touchable again after any cancellation (before, during, or after delay).
     */
    fun setTouchPassThrough(passThrough: Boolean) {
        val apply = {
            if (passThrough) {
                passThroughCount += 1
            } else {
                passThroughCount = (passThroughCount - 1).coerceAtLeast(0)
            }
            val shouldBePassThrough = passThroughCount > 0
            val container = assistantRoot
            val params = assistantParams
            if (container != null && params != null && (assistantAdded || container.windowToken != null)) {
                val updatedFlags = if (shouldBePassThrough) {
                    params.flags or WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE
                } else {
                    params.flags and WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE.inv()
                }
                if (updatedFlags != params.flags) {
                    params.flags = updatedFlags
                    safeUpdateAssistantLayout(container, params)
                }
            }
        }
        if (Looper.myLooper() == Looper.getMainLooper()) {
            apply()
        } else {
            mainHandler.post(apply)
        }
    }

    fun refreshActiveHighlight(snapshot: ExtractionResult?) {
        refreshActiveHighlight(SaathiSessionState.latestUniversalExtraction, snapshot)
    }

    fun refreshActiveHighlight(
        universalSnapshot: UniversalExtractionResult?,
        clockSnapshot: ExtractionResult?,
    ) {
        mainHandler.post {
            val current = activeHighlightMessage ?: return@post
            if (!ringAdded) return@post
            val displayRect = currentUsableScreenRect()
            val resolution = HighlightTargetResolver.resolve(
                highlight = current,
                universalSnapshot = universalSnapshot,
                clockSnapshot = clockSnapshot,
                sessionActive = SaathiSessionState.sessionActive.value,
                paused = SaathiSessionState.pausedReason.value != null,
                privacyRestricted = SaathiSessionState.privacyRestricted.value,
                currentScreenRev = SaathiSessionState.screenRev.get(),
                currentGoalRev = SaathiSessionState.goalRev.get(),
                currentGuidanceRev = SaathiSessionState.guidanceRev.get(),
                displayLeft = displayRect.left,
                displayTop = displayRect.top,
                displayRight = displayRect.right,
                displayBottom = displayRect.bottom,
            )
            if (resolution is TargetResolution.Rejected) {
                clearHighlightInternal()
                return@post
            }
            val found = resolution as TargetResolution.Found
            val bounds = found.bounds
            if (bounds == activeHighlightBounds) return@post
            activeHighlightBounds = bounds
            val view = ringView ?: return@post
            val cue = formatCueBadge(current.cueLabel.ifBlank { found.label })
            val params = configureHighlightView(view, bounds, cue, displayRect)
            try {
                windowManager.updateViewLayout(view, params)
                repositionAssistantClearOfTarget(animated = !isReducedMotion())
            } catch (_: RuntimeException) {
                clearHighlightInternal()
            }
        }
    }

    private fun configureHighlightView(
        view: HighlightRingView,
        bounds: LocalBounds,
        cue: String,
        displayRect: Rect,
    ): WindowManager.LayoutParams {
        val ringPadPx = dp(12)
        val badgeHeightPx = dp(48)
        val badgeAbove = (bounds.top - displayRect.top) >= (badgeHeightPx + dp(16))
        val desiredBadgeWidth = view.measureBadgeWidth(cue) + dp(8)
        val targetCenterX = (bounds.left + bounds.right) / 2
        val rawLeft = minOf(bounds.left - ringPadPx, targetCenterX - desiredBadgeWidth / 2)
        val rawRight = maxOf(bounds.right + ringPadPx, targetCenterX + desiredBadgeWidth / 2)
        val left = rawLeft.coerceAtLeast(displayRect.left)
        val right = rawRight.coerceAtMost(displayRect.right)
        val top = (if (badgeAbove) bounds.top - ringPadPx - badgeHeightPx else bounds.top - ringPadPx)
            .coerceAtLeast(displayRect.top)
        val bottom = (if (badgeAbove) bounds.bottom + ringPadPx else bounds.bottom + ringPadPx + badgeHeightPx)
            .coerceAtMost(displayRect.bottom)
        val width = (right - left).coerceAtLeast(dp(24))
        val height = (bottom - top).coerceAtLeast(dp(24))

        val targetRelativeRect = RectF(
            (bounds.left - left - dp(5)).coerceAtLeast(dp(4)).toFloat(),
            (bounds.top - top - dp(5)).coerceAtLeast(if (badgeAbove) badgeHeightPx else dp(4)).toFloat(),
            (bounds.right - left + dp(5)).coerceAtMost(width - dp(4)).toFloat(),
            (bounds.bottom - top + dp(5)).coerceAtMost(if (badgeAbove) height - dp(4) else height - badgeHeightPx).toFloat(),
        )
        view.setReducedMotion(isReducedMotion())
        view.configure(targetRelativeRect, cue, badgeAbove)

        return WindowManager.LayoutParams(
            width,
            height,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
            x = left
            y = top
        }
    }

    private fun formatCueBadge(rawCue: String): String {
        val trimmed = rawCue.trim()
        if (trimmed.isEmpty()) return context.getString(R.string.cue_tap_here)
        if (trimmed.startsWith("Tap ", ignoreCase = true) ||
            trimmed.equals("Tap", ignoreCase = true) ||
            trimmed.startsWith("Hold ", ignoreCase = true) ||
            trimmed.startsWith("Long press", ignoreCase = true) ||
            trimmed.startsWith("Slide ", ignoreCase = true) ||
            trimmed.startsWith("Swipe ", ignoreCase = true) ||
            trimmed.startsWith("Open ", ignoreCase = true) ||
            trimmed.startsWith("Press ", ignoreCase = true) ||
            trimmed.startsWith("Scroll", ignoreCase = true) ||
            trimmed.startsWith("Toggle ", ignoreCase = true) ||
            trimmed.startsWith("Select ", ignoreCase = true)
        ) {
            return trimmed
        }
        return "Tap $trimmed"
    }

    fun updateSessionStatus(status: SessionStatus, isPaused: Boolean) {
        mainHandler.post {
            currentStatus = status
            currentPaused = isPaused
            val privacyOn = SaathiSessionState.privacyRestricted.value
            orbView?.setReducedMotion(isReducedMotion())
            orbView?.setSessionStatus(if (isPaused) SessionStatus.PAUSED else status, privacyOn)
            pauseButton?.visibility = if (isPaused) View.GONE else View.VISIBLE
            resumeButton?.visibility = if (isPaused) View.VISIBLE else View.GONE
            applyActorStateUi()
        }
    }

    fun updateActorState(
        executionMode: ExecutionMode,
        activeActionLabel: String?,
        handoffBannerText: String?,
        reconnecting: Boolean,
        offline: Boolean,
    ) {
        mainHandler.post {
            currentExecutionMode = executionMode
            currentActionLabel = activeActionLabel
            currentHandoffBanner = handoffBannerText
            currentReconnecting = reconnecting
            currentOffline = offline
            applyActorStateUi()
        }
    }

    private fun applyActorStateUi(syncChip: Boolean = true) {
        val privacyOn = SaathiSessionState.privacyRestricted.value
        val pausedReason = SaathiSessionState.pausedReason.value
        val bannerText = when {
            privacyOn -> context.getString(R.string.live_state_privacy)
            currentOffline -> context.getString(R.string.overlay_offline_saved)
            currentReconnecting -> context.getString(R.string.overlay_reconnecting_saved)
            currentPaused && pausedReason == PauseReason.SCREEN_LOCKED ->
                context.getString(R.string.overlay_sleeping_tap_resume)
            currentPaused -> context.getString(R.string.overlay_paused_tap_resume)
            !currentHandoffBanner.isNullOrBlank() -> currentHandoffBanner!!
            currentExecutionMode == ExecutionMode.AUTO && !currentActionLabel.isNullOrBlank() ->
                "Auto · $currentActionLabel"
            currentExecutionMode == ExecutionMode.AUTO ->
                context.getString(R.string.overlay_auto_acting)
            else -> context.getString(R.string.overlay_guide_your_turn)
        }
        statusBannerView?.text = bannerText
        statusBannerView?.contentDescription = bannerText
        val chipText = FloatingOverlayPolicy.resolveCollapsedChipText(
            privacyOn = privacyOn,
            offline = currentOffline,
            reconnecting = currentReconnecting,
            paused = currentPaused,
            pausedReason = pausedReason,
            executionMode = currentExecutionMode,
            actionLabel = currentActionLabel,
            handoffBanner = currentHandoffBanner,
        )
        currentChipText = chipText
        val statusLabel = when {
            privacyOn -> context.getString(R.string.live_state_privacy)
            currentPaused -> null
            currentStatus == SessionStatus.THINKING -> "Thinking…"
            currentStatus == SessionStatus.SPEAKING -> context.getString(R.string.live_state_speaking)
            currentStatus == SessionStatus.LISTENING -> context.getString(R.string.live_state_listening)
            else -> null
        }
        orbView?.contentDescription = FloatingOverlayPolicy.resolveOrbContentDescription(
            baseDescription = context.getString(R.string.floating_orb_desc),
            chipText = chipText,
            statusLabel = statusLabel,
        )
        if (syncChip) {
            updateChipWindow()
        }
        val isAutoActing = currentExecutionMode == ExecutionMode.AUTO &&
            !currentPaused &&
            !privacyOn &&
            !currentOffline &&
            !currentReconnecting
        autoStopButton?.visibility = if (isAutoActing) View.VISIBLE else View.GONE

        // Keep screen awake ONLY during active, unpaused, non-private guidance.
        assistantParams?.let { params ->
            val shouldKeepOn = !currentPaused && !privacyOn && SaathiSessionState.sessionActive.value
            val updatedFlags = if (shouldKeepOn) {
                params.flags or WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
            } else {
                params.flags and WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON.inv()
            }
            if (updatedFlags != params.flags) {
                params.flags = updatedFlags
                assistantRoot?.let { root -> safeUpdateAssistantLayout(root, params) }
            }
        }
    }

    fun updateControlPill(
        visible: Boolean,
        isPaused: Boolean,
    ) {
        mainHandler.post {
            currentPaused = isPaused
            if (!visible) {
                removeAssistantInternal()
                return@post
            }

            val container = assistantRoot ?: createFloatingAssistant().also { assistantRoot = it }
            container.gravity = if (preferredSide == EdgeSide.LEFT) Gravity.START else Gravity.END
            pauseButton?.visibility = if (isPaused) View.GONE else View.VISIBLE
            resumeButton?.visibility = if (isPaused) View.VISIBLE else View.GONE
            orbView?.setReducedMotion(isReducedMotion())
            orbView?.setSessionStatus(
                if (isPaused) SessionStatus.PAUSED else currentStatus,
                SaathiSessionState.privacyRestricted.value,
            )

            val viewport = currentSafeViewport()
            if (preferredY < 0) {
                preferredY = (viewport.bottom - dp(156)).coerceAtLeast(viewport.top + dp(12))
            }

            val placement = FloatingPositionSolver.resolve(
                buttonWidth = currentAssistantWidthPx(),
                buttonHeight = currentAssistantHeightPx(),
                viewport = viewport,
                preferredSide = preferredSide,
                preferredY = preferredY,
                targetBounds = activeHighlightBounds,
                marginPx = dp(12),
                clearancePx = dp(16),
            )

            val params = assistantParams ?: WindowManager.LayoutParams(
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.WRAP_CONTENT,
                WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
                WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                    WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
                PixelFormat.TRANSLUCENT,
            ).apply {
                gravity = Gravity.TOP or Gravity.START
            }.also { assistantParams = it }

            val shouldKeepOn = !isPaused &&
                !SaathiSessionState.privacyRestricted.value &&
                SaathiSessionState.sessionActive.value
            params.flags = if (shouldKeepOn) {
                params.flags or WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON
            } else {
                params.flags and WindowManager.LayoutParams.FLAG_KEEP_SCREEN_ON.inv()
            }
            params.x = placement.x
            params.y = placement.y

            try {
                if (!assistantAdded) {
                    windowManager.addView(container, params)
                    assistantAdded = true
                } else {
                    windowManager.updateViewLayout(container, params)
                }
                applyActorStateUi()
            } catch (_: RuntimeException) {
                removeAssistantInternal()
            }
        }
    }

    fun removeAll() {
        mainHandler.post {
            clearHighlightInternal()
            removeAssistantInternal()
        }
    }

    private fun repositionAssistantClearOfTarget(animated: Boolean) {
        val container = assistantRoot ?: return
        val params = assistantParams ?: return
        if (!assistantAdded && container.windowToken == null) return

        val placement = FloatingPositionSolver.resolve(
            buttonWidth = currentAssistantWidthPx(),
            buttonHeight = currentAssistantHeightPx(),
            viewport = currentSafeViewport(),
            preferredSide = preferredSide,
            preferredY = preferredY.takeIf { it >= 0 } ?: params.y,
            targetBounds = activeHighlightBounds,
            marginPx = dp(12),
            clearancePx = dp(16),
        )
        preferredSide = placement.side
        preferredY = placement.y + currentAssistantHeightPx() - context.resources.getDimensionPixelSize(R.dimen.orb_floating)
        container.gravity = if (preferredSide == EdgeSide.LEFT) Gravity.START else Gravity.END

        if (animated && !isReducedMotion()) {
            animateAssistantTo(placement.x, placement.y)
        } else {
            params.x = placement.x
            params.y = placement.y
            safeUpdateAssistantLayout(container, params)
            positionChipWindow()
        }
    }

    private fun animateAssistantTo(targetX: Int, targetY: Int) {
        val container = assistantRoot ?: return
        val params = assistantParams ?: return
        if (!assistantAdded && container.windowToken == null) return

        snapAnimator?.cancel()
        val startX = params.x
        val startY = params.y
        if (startX == targetX && startY == targetY) {
            positionChipWindow()
            return
        }

        snapAnimator = ValueAnimator.ofFloat(0f, 1f).apply {
            duration = 200L
            interpolator = DecelerateInterpolator()
            addUpdateListener { anim ->
                val f = anim.animatedValue as Float
                params.x = (startX + (targetX - startX) * f).roundToInt()
                params.y = (startY + (targetY - startY) * f).roundToInt()
                safeUpdateAssistantLayout(container, params)
                positionChipWindow()
            }
            start()
        }
    }

    private fun safeUpdateAssistantLayout(view: View, params: WindowManager.LayoutParams) {
        try {
            if (assistantAdded || view.windowToken != null) {
                windowManager.updateViewLayout(view, params)
            }
        } catch (_: RuntimeException) {
            // Detached during transition.
        }
    }

    private fun safeUpdateChipLayout(view: View, params: WindowManager.LayoutParams) {
        try {
            if (chipAdded || view.windowToken != null) {
                windowManager.updateViewLayout(view, params)
            }
        } catch (_: RuntimeException) {
            // Detached during transition.
        }
    }

    private fun createChipView(): TextView {
        val safeViewport = currentSafeViewport()
        val viewportW = (safeViewport.right - safeViewport.left).coerceAtLeast(dp(320))
        val surfaceColor = ContextCompat.getColor(context, R.color.token_surface)
        val outlineColor = ContextCompat.getColor(context, R.color.token_outline_strong)
        val pillRadius = context.resources.getDimension(R.dimen.radius_pill)
        val strokeHairlinePx = context.resources.getDimensionPixelSize(R.dimen.stroke_hairline).coerceAtLeast(1)

        return TextView(context).apply {
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            typeface = Typeface.DEFAULT_BOLD
            setTextColor(ContextCompat.getColor(context, R.color.token_ink_primary))
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
            maxWidth = (viewportW * 0.48f).roundToInt().coerceIn(dp(140), dp(220))
            setPadding(dp(10), dp(4), dp(10), dp(4))
            elevation = dp(4).toFloat()
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadius = pillRadius
                setColor(surfaceColor)
                setStroke(strokeHairlinePx, outlineColor)
            }
        }
    }

    private fun updateChipWindow(rootWOverride: Int? = null, rootHOverride: Int? = null) {
        val text = currentChipText
        if (!assistantAdded || drawerExpanded || text.isNullOrBlank()) {
            removeChipWindowInternal()
            return
        }

        val chip = chipView ?: createChipView().also { chipView = it }
        chip.text = text
        chip.contentDescription = text

        val params = chipParams ?: WindowManager.LayoutParams(
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.WRAP_CONTENT,
            WindowManager.LayoutParams.TYPE_ACCESSIBILITY_OVERLAY,
            WindowManager.LayoutParams.FLAG_NOT_FOCUSABLE or
                WindowManager.LayoutParams.FLAG_NOT_TOUCHABLE or
                WindowManager.LayoutParams.FLAG_LAYOUT_IN_SCREEN,
            PixelFormat.TRANSLUCENT,
        ).apply {
            gravity = Gravity.TOP or Gravity.START
        }.also { chipParams = it }

        applyChipCoordinates(chip, params, rootWOverride, rootHOverride)

        try {
            if (!chipAdded) {
                windowManager.addView(chip, params)
                chipAdded = true
            } else {
                windowManager.updateViewLayout(chip, params)
            }
        } catch (_: RuntimeException) {
            removeChipWindowInternal()
        }
    }

    private fun positionChipWindow(rootWOverride: Int? = null, rootHOverride: Int? = null) {
        val chip = chipView ?: return
        val params = chipParams ?: return
        if (!chipAdded && chip.windowToken == null) return
        applyChipCoordinates(chip, params, rootWOverride, rootHOverride)
        safeUpdateChipLayout(chip, params)
    }

    private fun applyChipCoordinates(
        chip: TextView,
        params: WindowManager.LayoutParams,
        rootWOverride: Int? = null,
        rootHOverride: Int? = null,
    ) {
        val aParams = assistantParams ?: return
        val viewport = currentSafeViewport()
        val viewportW = (viewport.right - viewport.left).coerceAtLeast(dp(320))
        val maxChipWidth = (viewportW * 0.48f).roundToInt().coerceIn(dp(140), dp(220))
        chip.measure(
            View.MeasureSpec.makeMeasureSpec(maxChipWidth, View.MeasureSpec.AT_MOST),
            View.MeasureSpec.makeMeasureSpec(0, View.MeasureSpec.UNSPECIFIED),
        )
        val chipW = chip.measuredWidth.coerceAtLeast(dp(32))
        val chipH = chip.measuredHeight.coerceAtLeast(dp(20))

        val orbSize = context.resources.getDimensionPixelSize(R.dimen.orb_floating)
        val rootW = rootWOverride ?: currentAssistantWidthPx()
        val rootH = rootHOverride ?: currentAssistantHeightPx()
        val orbX = if (preferredSide == EdgeSide.LEFT) {
            aParams.x
        } else {
            aParams.x + rootW - orbSize
        }
        val orbY = aParams.y + rootH - orbSize

        val (cx, cy) = FloatingOverlayPolicy.resolveChipPosition(
            orbX = orbX,
            orbY = orbY,
            orbSizePx = orbSize,
            chipWidthPx = chipW,
            chipHeightPx = chipH,
            side = preferredSide,
            viewport = viewport,
            gapPx = dp(6),
            marginPx = dp(12),
        )
        params.x = cx
        params.y = cy
    }

    private fun removeChipWindowInternal() {
        val wasAdded = chipAdded
        chipAdded = false
        chipView?.let { view ->
            try {
                if (wasAdded || view.windowToken != null) {
                    windowManager.removeViewImmediate(view)
                }
            } catch (_: RuntimeException) {
                // Already detached.
            }
        }
        chipView = null
        chipParams = null
    }

    private fun currentAssistantWidthPx(): Int {
        val measured = assistantRoot?.width ?: 0
        if (measured > 0) return measured
        return if (drawerExpanded) dp(216) else dp(56)
    }

    private fun currentAssistantHeightPx(): Int {
        val measured = assistantRoot?.height ?: 0
        if (measured > 0) return measured
        return if (drawerExpanded) dp(320) else dp(56)
    }

    @SuppressLint("ClickableViewAccessibility")
    private fun createFloatingAssistant(): LinearLayout {
        val orbSize = context.resources.getDimensionPixelSize(R.dimen.orb_floating)
        val touchSize = context.resources.getDimensionPixelSize(R.dimen.touch_min)
        val drawerRadius = context.resources.getDimension(R.dimen.radius_xl)
        val pillRadius = context.resources.getDimension(R.dimen.radius_pill)
        val strokeHairlinePx = context.resources.getDimensionPixelSize(R.dimen.stroke_hairline).coerceAtLeast(1)
        val slopPx = dp(8).toFloat()

        val root = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            gravity = if (preferredSide == EdgeSide.LEFT) Gravity.START else Gravity.END
        }

        val surfaceColor = ContextCompat.getColor(context, R.color.token_surface)
        val outlineColor = ContextCompat.getColor(context, R.color.token_outline_strong)
        val primaryColor = ContextCompat.getColor(context, R.color.token_primary)
        val onPrimaryColor = ContextCompat.getColor(context, R.color.token_on_primary)
        val primaryContainer = ContextCompat.getColor(context, R.color.token_primary_container)
        val onPrimaryContainer = ContextCompat.getColor(context, R.color.token_on_primary_container)
        val amberContainer = ContextCompat.getColor(context, R.color.token_amber_container)
        val onAmberContainer = ContextCompat.getColor(context, R.color.token_on_amber_container)
        val errorContainer = ContextCompat.getColor(context, R.color.token_error_container)
        val onErrorContainer = ContextCompat.getColor(context, R.color.token_on_error_container)

        val drawer = LinearLayout(context).apply {
            orientation = LinearLayout.VERTICAL
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadius = drawerRadius
                setColor(surfaceColor)
                setStroke(strokeHairlinePx, outlineColor)
            }
            setPadding(dp(12), dp(12), dp(12), dp(12))
            elevation = dp(10).toFloat()
            visibility = if (drawerExpanded) View.VISIBLE else View.GONE
        }
        drawerView = drawer

        val safeViewport = currentSafeViewport()
        val viewportW = (safeViewport.right - safeViewport.left).coerceAtLeast(dp(320))
        val maxDrawerBtnWidth = (viewportW * 0.72f).roundToInt().coerceAtLeast(dp(168))

        fun makeActionButton(
            labelText: String,
            bgColor: Int,
            textColor: Int,
            strokeColor: Int? = null,
            contentDesc: String = labelText,
            onClick: () -> Unit,
        ): Button = Button(context).apply {
            text = labelText
            contentDescription = contentDesc
            minimumWidth = dp(156)
            maxWidth = maxDrawerBtnWidth
            maxLines = 2
            ellipsize = TextUtils.TruncateAt.END
            minimumHeight = touchSize
            minHeight = touchSize
            setTextColor(textColor)
            background = GradientDrawable().apply {
                shape = GradientDrawable.RECTANGLE
                cornerRadius = pillRadius
                setColor(bgColor)
                if (strokeColor != null) setStroke(strokeHairlinePx, strokeColor)
            }
            setPadding(dp(16), dp(8), dp(16), dp(8))
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 15f)
            typeface = Typeface.DEFAULT_BOLD
            isAllCaps = false
            stateListAnimator = null
            setOnClickListener {
                setDrawerExpanded(false)
                onClick()
            }
        }

        val statusHeader = TextView(context).apply {
            setTextSize(TypedValue.COMPLEX_UNIT_SP, 12f)
            setTextColor(ContextCompat.getColor(context, R.color.token_ink_secondary))
            maxLines = 1
            ellipsize = TextUtils.TruncateAt.END
        }
        statusBannerView = statusHeader
        drawer.addView(
            statusHeader,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(4) },
        )

        val resumeBtn = makeActionButton(
            labelText = context.getString(R.string.btn_resume),
            bgColor = primaryColor,
            textColor = onPrimaryColor,
        ) { onResumeClicked() }.apply {
            visibility = if (currentPaused) View.VISIBLE else View.GONE
        }
        resumeButton = resumeBtn

        val pauseBtn = makeActionButton(
            labelText = context.getString(R.string.btn_pause),
            bgColor = amberContainer,
            textColor = onAmberContainer,
            strokeColor = ContextCompat.getColor(context, R.color.token_highlight_amber),
        ) { onPauseClicked() }.apply {
            visibility = if (currentPaused) View.GONE else View.VISIBLE
        }
        pauseButton = pauseBtn

        val autoStopBtn = makeActionButton(
            labelText = "Switch to ${context.getString(R.string.mode_guide)}",
            bgColor = errorContainer,
            textColor = onErrorContainer,
            strokeColor = ContextCompat.getColor(context, R.color.token_error),
            contentDesc = "Switch to Guide Me",
        ) { onAutoStopHandoffClicked() }.apply {
            visibility = View.GONE
        }
        autoStopButton = autoStopBtn

        val repeatBtn = makeActionButton(
            labelText = context.getString(R.string.btn_repeat),
            bgColor = primaryContainer,
            textColor = onPrimaryContainer,
        ) { onRepeatClicked() }

        val privacyBtn = makeActionButton(
            labelText = context.getString(R.string.btn_privacy),
            bgColor = surfaceColor,
            textColor = primaryColor,
            strokeColor = primaryColor,
        ) { onPrivacyClicked() }

        val humanHelpBtn = makeActionButton(
            labelText = context.getString(R.string.overlay_human_help),
            bgColor = surfaceColor,
            textColor = primaryColor,
            strokeColor = outlineColor,
        ) { onHumanHelpClicked() }

        val stopBtn = makeActionButton(
            labelText = context.getString(R.string.btn_stop),
            bgColor = errorContainer,
            textColor = onErrorContainer,
            strokeColor = ContextCompat.getColor(context, R.color.token_error),
        ) { onStopClicked() }

        val gap = dp(8)
        drawer.addView(
            resumeBtn,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ),
        )
        drawer.addView(
            pauseBtn,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.MATCH_PARENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ),
        )
        listOf(autoStopBtn, repeatBtn, humanHelpBtn, privacyBtn, stopBtn).forEach { btn ->
            drawer.addView(
                btn,
                LinearLayout.LayoutParams(
                    LinearLayout.LayoutParams.MATCH_PARENT,
                    LinearLayout.LayoutParams.WRAP_CONTENT,
                ).apply { topMargin = gap },
            )
        }

        val orb = FloatingOrbView(context).apply {
            contentDescription = context.getString(R.string.floating_orb_desc)
            elevation = dp(8).toFloat()
            setReducedMotion(isReducedMotion())
            setSessionStatus(
                if (currentPaused) SessionStatus.PAUSED else currentStatus,
                SaathiSessionState.privacyRestricted.value,
            )
        }
        orbView = orb

        var downRawX = 0f
        var downRawY = 0f
        var startWinX = 0
        var startWinY = 0
        var dragging = false

        orb.setOnTouchListener { _, event ->
            val params = assistantParams ?: return@setOnTouchListener false
            when (event.actionMasked) {
                MotionEvent.ACTION_DOWN -> {
                    snapAnimator?.cancel()
                    downRawX = event.rawX
                    downRawY = event.rawY
                    startWinX = params.x
                    startWinY = params.y
                    dragging = false
                    true
                }
                MotionEvent.ACTION_MOVE -> {
                    val dx = event.rawX - downRawX
                    val dy = event.rawY - downRawY
                    if (!dragging && hypot(dx.toDouble(), dy.toDouble()) >= slopPx) {
                        dragging = true
                    }
                    if (dragging) {
                        val viewport = currentSafeViewport()
                        val w = currentAssistantWidthPx()
                        val h = currentAssistantHeightPx()
                        params.x = (startWinX + dx.roundToInt())
                            .coerceIn(viewport.left, (viewport.right - w).coerceAtLeast(viewport.left))
                        params.y = (startWinY + dy.roundToInt())
                            .coerceIn(viewport.top, (viewport.bottom - h).coerceAtLeast(viewport.top))
                        safeUpdateAssistantLayout(root, params)
                        positionChipWindow()
                    }
                    true
                }
                MotionEvent.ACTION_UP, MotionEvent.ACTION_CANCEL -> {
                    if (dragging) {
                        val viewport = currentSafeViewport()
                        val centerX = params.x + currentAssistantWidthPx() / 2
                        preferredSide = FloatingPositionSolver.snapSide(centerX, viewport)
                        preferredY = params.y + currentAssistantHeightPx() - orbSize
                        repositionAssistantClearOfTarget(animated = !isReducedMotion())
                    } else if (event.actionMasked == MotionEvent.ACTION_UP) {
                        handleOrbTap()
                    }
                    true
                }
                else -> false
            }
        }

        root.addView(
            drawer,
            LinearLayout.LayoutParams(
                LinearLayout.LayoutParams.WRAP_CONTENT,
                LinearLayout.LayoutParams.WRAP_CONTENT,
            ).apply { bottomMargin = dp(8) }
        )
        root.addView(orb, LinearLayout.LayoutParams(orbSize, orbSize))
        applyActorStateUi()
        return root
    }

    private fun handleOrbTap() {
        if (!SaathiSessionState.sessionActive.value) {
            val intent = Intent(context, MainActivity::class.java).apply {
                addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            }
            context.startActivity(intent)
            return
        }
        setDrawerExpanded(!drawerExpanded)
    }

    private fun setDrawerExpanded(expanded: Boolean) {
        if (drawerExpanded == expanded) return
        val root = assistantRoot
        val params = assistantParams
        val drawer = drawerView
        if (root == null || params == null || drawer == null) {
            drawerExpanded = expanded
            applyActorStateUi()
            return
        }

        snapAnimator?.cancel()
        val oldW = currentAssistantWidthPx()
        val oldH = currentAssistantHeightPx()
        val anchorEdgeX = if (preferredSide == EdgeSide.LEFT) params.x else params.x + oldW
        val anchorBottom = params.y + oldH
        val viewport = currentSafeViewport()
        val marginPx = dp(12)

        drawerExpanded = expanded
        drawer.visibility = if (expanded) View.VISIBLE else View.GONE
        applyActorStateUi(syncChip = false)
        if (expanded) {
            removeChipWindowInternal()
        }

        // Measure synchronously and adjust window origin immediately to avoid a 1-frame jump.
        val maxW = (viewport.right - viewport.left - marginPx * 2).coerceAtLeast(dp(56))
        val maxH = (viewport.bottom - viewport.top - marginPx * 2).coerceAtLeast(dp(56))
        root.measure(
            View.MeasureSpec.makeMeasureSpec(maxW, View.MeasureSpec.AT_MOST),
            View.MeasureSpec.makeMeasureSpec(maxH, View.MeasureSpec.AT_MOST),
        )
        val preW = root.measuredWidth.coerceAtLeast(dp(56))
        val preH = root.measuredHeight.coerceAtLeast(dp(56))
        val (preX, preY) = FloatingOverlayPolicy.resolveAnchoredOrigin(
            anchorEdgeX = anchorEdgeX,
            anchorBottom = anchorBottom,
            newWidth = preW,
            newHeight = preH,
            side = preferredSide,
            viewport = viewport,
            marginPx = marginPx,
        )
        params.x = preX
        params.y = preY
        safeUpdateAssistantLayout(root, params)
        if (!expanded) {
            preferredY = params.y
            updateChipWindow(rootWOverride = preW, rootHOverride = preH)
        }

        // Verify once after actual layout so the orb remains locked to the exact pixel anchor.
        val observer = root.viewTreeObserver
        if (observer.isAlive) {
            observer.addOnPreDrawListener(object : android.view.ViewTreeObserver.OnPreDrawListener {
                override fun onPreDraw(): Boolean {
                    val vto = root.viewTreeObserver
                    if (vto.isAlive) {
                        vto.removeOnPreDrawListener(this)
                    }
                    val actualW = root.width
                    val actualH = root.height
                    if (actualW > 0 && actualH > 0) {
                        val (cx, cy) = FloatingOverlayPolicy.resolveAnchoredOrigin(
                            anchorEdgeX = anchorEdgeX,
                            anchorBottom = anchorBottom,
                            newWidth = actualW,
                            newHeight = actualH,
                            side = preferredSide,
                            viewport = viewport,
                            marginPx = marginPx,
                        )
                        if (cx != params.x || cy != params.y) {
                            params.x = cx
                            params.y = cy
                            safeUpdateAssistantLayout(root, params)
                            if (!expanded) {
                                preferredY = params.y
                            }
                            positionChipWindow(rootWOverride = actualW, rootHOverride = actualH)
                            return false
                        }
                        if (!expanded) {
                            preferredY = params.y
                        }
                        positionChipWindow(rootWOverride = actualW, rootHOverride = actualH)
                    }
                    return true
                }
            })
        } else {
            positionChipWindow(rootWOverride = preW, rootHOverride = preH)
        }
    }

    private fun emitResult(
        highlight: HighlightMessage,
        rendered: Boolean,
        reason: String?,
    ) {
        onHighlightResult(
            HighlightResultMessage(
                requestId = highlight.requestId,
                controlId = highlight.controlId,
                screenRev = highlight.screenRev,
                goalRev = highlight.goalRev,
                guidanceRev = highlight.guidanceRev,
                rendered = rendered,
                reason = reason,
            )
        )
    }

    private fun clearHighlightInternal() {
        activeHighlightRequestId = null
        activeHighlightMessage = null
        activeHighlightBounds = null
        val wasAdded = ringAdded
        ringAdded = false
        ringView?.let { view ->
            view.stopPulse()
            try {
                if (wasAdded || view.windowToken != null) {
                    windowManager.removeViewImmediate(view)
                }
            } catch (_: RuntimeException) {
                // Already detached.
            }
        }
        ringView = null
    }

    private fun removeAssistantInternal() {
        snapAnimator?.cancel()
        snapAnimator = null
        removeChipWindowInternal()
        orbView?.stopAnimation()
        val wasAdded = assistantAdded
        assistantAdded = false
        passThroughCount = 0
        assistantRoot?.let { view ->
            try {
                if (wasAdded || view.windowToken != null) {
                    windowManager.removeViewImmediate(view)
                }
            } catch (_: RuntimeException) {
                // Already detached.
            }
        }
        assistantRoot = null
        assistantParams = null
        orbView = null
        currentChipText = null
        statusBannerView = null
        autoStopButton = null
        drawerView = null
        pauseButton = null
        resumeButton = null
        drawerExpanded = false
    }

    private fun currentSafeViewport(): ViewportBounds {
        val screen = currentUsableScreenRect()
        val insets = currentSystemInsets()
        return ViewportBounds(
            left = screen.left + insets.left,
            top = screen.top + insets.top,
            right = screen.right - insets.right,
            bottom = screen.bottom - insets.bottom,
        )
    }

    private fun currentUsableScreenRect(): Rect {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val metrics = windowManager.currentWindowMetrics
            val bounds = metrics.bounds
            val insets = metrics.windowInsets.getInsetsIgnoringVisibility(
                WindowInsets.Type.displayCutout()
            )
            Rect(
                bounds.left + insets.left,
                bounds.top + insets.top,
                bounds.right - insets.right,
                bounds.bottom - insets.bottom,
            )
        } else {
            val dm = DisplayMetrics()
            @Suppress("DEPRECATION")
            windowManager.defaultDisplay.getRealMetrics(dm)
            Rect(0, 0, dm.widthPixels, dm.heightPixels)
        }
    }

    private fun currentSystemInsets(): Rect {
        return if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            val insets = windowManager.currentWindowMetrics.windowInsets.getInsets(
                WindowInsets.Type.systemBars() or WindowInsets.Type.displayCutout()
            )
            Rect(insets.left, insets.top, insets.right, insets.bottom)
        } else {
            Rect(0, dp(24), 0, dp(24))
        }
    }

    private fun dp(value: Int): Int = TypedValue.applyDimension(
        TypedValue.COMPLEX_UNIT_DIP,
        value.toFloat(),
        context.resources.displayMetrics,
    ).roundToInt()

    /**
     * Compact 56dp edge-snapping SkyLive orb reflecting real runtime state & privacy mode.
     * Respects reduced-motion preferences and uses warm sage-teal / seafoam tokens.
     */
    private class FloatingOrbView(context: Context) : View(context) {
        private var status: SessionStatus = SessionStatus.DISCONNECTED
        private var privacyMode: Boolean = false
        private var reducedMotion: Boolean = false
        private var phase: Float = 0f
        private var animator: ValueAnimator? = null

        private val corePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply { style = Paint.Style.FILL }
        private val borderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = dpF(2.2f)
            color = ContextCompat.getColor(context, R.color.token_orb_rim)
        }
        private val accentRingPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = dpF(2.8f)
            strokeCap = Paint.Cap.ROUND
        }
        private val iconFillPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = ContextCompat.getColor(context, R.color.token_on_primary)
        }
        private val iconStrokePaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            strokeWidth = dpF(2.1f)
            strokeCap = Paint.Cap.ROUND
            strokeJoin = Paint.Join.ROUND
            color = ContextCompat.getColor(context, R.color.token_on_primary)
        }
        private val shieldPath = Path()
        private val ovalRect = RectF()

        fun setReducedMotion(enabled: Boolean) {
            if (reducedMotion == enabled) return
            reducedMotion = enabled
            if (enabled) stopAnimation() else applyAnimator()
            invalidate()
        }

        fun setSessionStatus(newStatus: SessionStatus, isPrivacyMode: Boolean) {
            if (status == newStatus && privacyMode == isPrivacyMode) return
            status = newStatus
            privacyMode = isPrivacyMode
            applyAnimator()
            invalidate()
        }

        private fun applyAnimator() {
            if (reducedMotion || privacyMode) {
                stopAnimation()
                return
            }
            when (status) {
                SessionStatus.THINKING -> startLoop(durationMs = 3200L)
                SessionStatus.SPEAKING -> startLoop(durationMs = 2400L)
                SessionStatus.LISTENING,
                SessionStatus.PAUSED,
                SessionStatus.DISCONNECTED,
                -> stopAnimation()
            }
        }

        private fun startLoop(durationMs: Long) {
            stopAnimation()
            animator = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = durationMs
                repeatCount = ValueAnimator.INFINITE
                repeatMode = ValueAnimator.RESTART
                interpolator = LinearInterpolator()
                addUpdateListener {
                    phase = it.animatedValue as Float
                    invalidate()
                }
                start()
            }
        }

        fun stopAnimation() {
            animator?.cancel()
            animator = null
            phase = 0f
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val cx = width / 2f
            val cy = height / 2f
            val maxR = minOf(width, height) / 2f - dpF(2f)
            val coreR = maxR * 0.74f
            val haloR = coreR + dpF(3.5f)

            val primaryColor = ContextCompat.getColor(context, R.color.token_primary)
            val amberColor = ContextCompat.getColor(context, R.color.token_highlight_amber)

            if (!privacyMode) {
                val breath = if (reducedMotion) 0.5f else ((sin(phase * Math.PI * 2.0).toFloat() + 1f) * 0.5f)
                when (status) {
                    SessionStatus.LISTENING -> {
                        // Static serene orb with a subtle steady outer rim.
                        accentRingPaint.color = primaryColor
                        accentRingPaint.strokeWidth = dpF(1.6f)
                        accentRingPaint.alpha = 64
                        canvas.drawCircle(cx, cy, haloR, accentRingPaint)
                    }
                    SessionStatus.THINKING -> {
                        // Slow gentle opacity breath (55..130) on a thin 1.8dp static amber halo.
                        accentRingPaint.color = amberColor
                        accentRingPaint.strokeWidth = dpF(1.8f)
                        accentRingPaint.alpha = if (reducedMotion) 92 else (55 + (75 * breath)).roundToInt()
                        canvas.drawCircle(cx, cy, haloR, accentRingPaint)
                    }
                    SessionStatus.SPEAKING -> {
                        // Slow gentle soft glow halo (65..125), no expanding ripples.
                        accentRingPaint.color = amberColor
                        accentRingPaint.strokeWidth = dpF(2.2f)
                        accentRingPaint.alpha = if (reducedMotion) 95 else (65 + (60 * breath)).roundToInt()
                        canvas.drawCircle(cx, cy, haloR, accentRingPaint)
                    }
                    SessionStatus.PAUSED, SessionStatus.DISCONNECTED -> Unit
                }
            }

            val muted = !privacyMode && (status == SessionStatus.PAUSED || status == SessionStatus.DISCONNECTED)
            val startColor = ContextCompat.getColor(
                context,
                if (muted) R.color.token_orb_muted_start else R.color.token_orb_core_start,
            )
            val endColor = ContextCompat.getColor(
                context,
                if (muted) R.color.token_orb_muted_end else R.color.token_orb_core_end,
            )
            corePaint.shader = LinearGradient(
                cx - coreR,
                cy - coreR,
                cx + coreR,
                cy + coreR,
                startColor,
                endColor,
                Shader.TileMode.CLAMP,
            )
            canvas.drawCircle(cx, cy, coreR, corePaint)
            canvas.drawCircle(cx, cy, coreR, borderPaint)

            when {
                privacyMode -> {
                    val u = dpF(8.5f)
                    shieldPath.reset()
                    shieldPath.moveTo(cx, cy - u)
                    shieldPath.lineTo(cx + u * 0.8f, cy - u * 0.58f)
                    shieldPath.lineTo(cx + u * 0.72f, cy + u * 0.1f)
                    shieldPath.cubicTo(cx + u * 0.55f, cy + u * 0.65f, cx + u * 0.25f, cy + u * 0.88f, cx, cy + u)
                    shieldPath.cubicTo(cx - u * 0.25f, cy + u * 0.88f, cx - u * 0.55f, cy + u * 0.65f, cx - u * 0.72f, cy + u * 0.1f)
                    shieldPath.lineTo(cx - u * 0.8f, cy - u * 0.58f)
                    shieldPath.close()
                    canvas.drawPath(shieldPath, iconStrokePaint)
                }
                status == SessionStatus.PAUSED -> {
                    val barW = dpF(3.5f)
                    val barH = dpF(12.5f)
                    val gap = dpF(3f)
                    ovalRect.set(cx - gap - barW, cy - barH / 2f, cx - gap, cy + barH / 2f)
                    canvas.drawRoundRect(ovalRect, dpF(1.5f), dpF(1.5f), iconFillPaint)
                    ovalRect.set(cx + gap, cy - barH / 2f, cx + gap + barW, cy + barH / 2f)
                    canvas.drawRoundRect(ovalRect, dpF(1.5f), dpF(1.5f), iconFillPaint)
                }
                status == SessionStatus.DISCONNECTED -> {
                    canvas.drawLine(cx, cy - dpF(6.5f), cx, cy + dpF(1.5f), iconStrokePaint)
                    canvas.drawCircle(cx, cy + dpF(5.5f), dpF(1.8f), iconFillPaint)
                }
                status == SessionStatus.THINKING -> {
                    val dotR = dpF(2.5f)
                    val spacing = dpF(7.2f)
                    for (i in -1..1) {
                        val angle = (phase * Math.PI * 2.0) - ((i + 1) * (Math.PI * 2.0 / 3.0))
                        val wave = if (reducedMotion) 0.5f else ((sin(angle).toFloat() + 1f) * 0.5f)
                        iconFillPaint.alpha = if (reducedMotion) 220 else (155 + (95 * wave)).roundToInt()
                        canvas.drawCircle(cx + i * spacing, cy, dotR, iconFillPaint)
                    }
                    iconFillPaint.alpha = 255
                }
                status == SessionStatus.SPEAKING -> {
                    val barW = dpF(2.8f)
                    val spacing = dpF(6.0f)
                    val baseHeights = floatArrayOf(7.5f, 13.5f, 7.5f)
                    for (i in -1..1) {
                        val angle = (phase * Math.PI * 2.0) + ((i + 1) * 1.1)
                        val scale = if (reducedMotion) 1f else (0.85f + 0.20f * ((sin(angle).toFloat() + 1f) * 0.5f))
                        val h = dpF(baseHeights[i + 1] * scale)
                        val bx = cx + i * spacing
                        ovalRect.set(bx - barW / 2f, cy - h / 2f, bx + barW / 2f, cy + h / 2f)
                        canvas.drawRoundRect(ovalRect, barW / 2f, barW / 2f, iconFillPaint)
                    }
                }
                else -> {
                    val capW = dpF(6.2f)
                    val capH = dpF(10.5f)
                    ovalRect.set(cx - capW / 2f, cy - dpF(8f), cx + capW / 2f, cy - dpF(8f) + capH)
                    canvas.drawRoundRect(ovalRect, capW / 2f, capW / 2f, iconFillPaint)
                    val cradleR = dpF(6.2f)
                    ovalRect.set(cx - cradleR, cy - dpF(4.8f), cx + cradleR, cy + dpF(5.2f))
                    canvas.drawArc(ovalRect, 14f, 152f, false, iconStrokePaint)
                    canvas.drawLine(cx, cy + dpF(5.2f), cx, cy + dpF(8.6f), iconStrokePaint)
                    canvas.drawLine(cx - dpF(3.8f), cy + dpF(8.6f), cx + dpF(3.8f), cy + dpF(8.6f), iconStrokePaint)
                }
            }
        }

        private fun dpF(value: Float): Float = TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value,
            resources.displayMetrics,
        )
    }

    /**
     * Refined non-touchable warm-amber highlight frame + high-contrast cue badge
     * with a drawn geometric directional arrow (no emoji/glyph mismatch across locales).
     */
    private class HighlightRingView(context: Context) : View(context) {
        private var targetRect: RectF = RectF()
        private var cueText: String = ""
        private var drawBadgeAbove: Boolean = true
        private var reducedMotion: Boolean = false
        private var pulseProgress: Float = 0f
        private var animator: ValueAnimator? = null

        private val amberHighlightColor: Int = Color.parseColor("#F59E0B")
        private val darkContrastColor: Int = Color.parseColor("#F0111827")
        private val badgeTextColor: Int = Color.parseColor("#FFFBEB")

        private val ringGlowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = amberHighlightColor
            strokeWidth = dpF(12f)
        }
        private val ringOuterPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = darkContrastColor
            strokeWidth = dpF(7.5f)
        }
        private val ringPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = amberHighlightColor
            strokeWidth = dpF(4f)
        }
        private val badgeBgPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = darkContrastColor
        }
        private val badgeBorderPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.STROKE
            color = amberHighlightColor
            strokeWidth = dpF(2f)
        }
        private val arrowPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            style = Paint.Style.FILL
            color = amberHighlightColor
        }
        private val textPaint = Paint(Paint.ANTI_ALIAS_FLAG).apply {
            color = badgeTextColor
            textSize = TypedValue.applyDimension(
                TypedValue.COMPLEX_UNIT_SP,
                14f,
                resources.displayMetrics,
            )
            typeface = Typeface.DEFAULT_BOLD
        }
        private val arrowPath = Path()

        fun measureBadgeWidth(cue: String): Int {
            if (cue.isEmpty()) return 0
            val padX = dpF(12f)
            val arrowW = dpF(9f)
            val arrowGap = dpF(6f)
            return (textPaint.measureText(cue) + padX * 2 + arrowW + arrowGap).roundToInt()
        }

        fun setReducedMotion(enabled: Boolean) {
            reducedMotion = enabled
            if (enabled) stopPulse()
        }

        fun configure(rect: RectF, cue: String, badgeAbove: Boolean) {
            targetRect = rect
            cueText = cue
            drawBadgeAbove = badgeAbove
            invalidate()
        }

        fun startPulse() {
            stopPulse()
            if (reducedMotion) return
            animator = ValueAnimator.ofFloat(0f, 1f).apply {
                duration = 1200L
                repeatCount = ValueAnimator.INFINITE
                repeatMode = ValueAnimator.REVERSE
                addUpdateListener {
                    pulseProgress = it.animatedValue as Float
                    invalidate()
                }
                start()
            }
        }

        fun stopPulse() {
            animator?.cancel()
            animator = null
            pulseProgress = 0f
            invalidate()
        }

        override fun onDraw(canvas: Canvas) {
            super.onDraw(canvas)
            val expand = if (reducedMotion) 0f else pulseProgress * dpF(2.5f)
            val drawRect = RectF(
                (targetRect.left - expand).coerceAtLeast(dpF(4f)),
                (targetRect.top - expand).coerceAtLeast(dpF(4f)),
                (targetRect.right + expand).coerceAtMost(width - dpF(4f)),
                (targetRect.bottom + expand).coerceAtMost(height - dpF(4f)),
            )
            val radius = resources.getDimension(R.dimen.radius_lg)
            ringGlowPaint.alpha = if (reducedMotion) 72 else (58 + (52 * pulseProgress)).roundToInt()
            canvas.drawRoundRect(drawRect, radius, radius, ringGlowPaint)
            canvas.drawRoundRect(drawRect, radius, radius, ringOuterPaint)
            canvas.drawRoundRect(drawRect, radius, radius, ringPaint)

            if (cueText.isNotEmpty()) {
                val padX = dpF(12f)
                val padY = dpF(7f)
                val arrowW = dpF(9f)
                val arrowGap = dpF(6f)
                val textWidth = textPaint.measureText(cueText)
                val textHeight = textPaint.fontMetrics.descent - textPaint.fontMetrics.ascent
                val badgeW = (textWidth + padX * 2 + arrowW + arrowGap).coerceAtMost(width - dpF(4f))
                val badgeH = textHeight + padY * 2
                val badgeLeft = (drawRect.centerX() - badgeW / 2f)
                    .coerceAtLeast(dpF(2f))
                    .coerceAtMost((width - badgeW - dpF(2f)).coerceAtLeast(dpF(2f)))
                val badgeTop = if (drawBadgeAbove) {
                    (drawRect.top - badgeH - dpF(6f)).coerceAtLeast(dpF(2f))
                } else {
                    (drawRect.bottom + dpF(6f)).coerceAtMost((height - badgeH - dpF(2f)).coerceAtLeast(dpF(2f)))
                }
                val badgeRect = RectF(badgeLeft, badgeTop, badgeLeft + badgeW, badgeTop + badgeH)
                val pillRadius = resources.getDimension(R.dimen.radius_pill)
                canvas.drawRoundRect(badgeRect, pillRadius, pillRadius, badgeBgPaint)
                canvas.drawRoundRect(badgeRect, pillRadius, pillRadius, badgeBorderPaint)

                // Drawn geometric triangle arrow
                val ax = badgeLeft + padX + arrowW / 2f
                val ay = badgeRect.centerY()
                val ah = dpF(4f)
                arrowPath.reset()
                if (drawBadgeAbove) {
                    arrowPath.moveTo(ax - arrowW / 2f, ay - ah)
                    arrowPath.lineTo(ax + arrowW / 2f, ay - ah)
                    arrowPath.lineTo(ax, ay + ah)
                } else {
                    arrowPath.moveTo(ax, ay - ah)
                    arrowPath.lineTo(ax + arrowW / 2f, ay + ah)
                    arrowPath.lineTo(ax - arrowW / 2f, ay + ah)
                }
                arrowPath.close()
                canvas.drawPath(arrowPath, arrowPaint)

                val textX = badgeLeft + padX + arrowW + arrowGap
                val textY = badgeTop + padY - textPaint.fontMetrics.ascent
                canvas.drawText(cueText, textX, textY, textPaint)
            }
        }

        private fun dpF(value: Float): Float = TypedValue.applyDimension(
            TypedValue.COMPLEX_UNIT_DIP,
            value,
            resources.displayMetrics,
        )
    }
}
