package com.saathi.app.accessibility

import android.accessibilityservice.AccessibilityService
import android.accessibilityservice.AccessibilityServiceInfo
import android.accessibilityservice.GestureDescription
import android.app.KeyguardManager
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.res.Configuration
import android.graphics.Path
import android.graphics.Rect
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.Looper
import android.os.SystemClock
import android.provider.Settings
import android.util.Log
import android.view.WindowManager
import android.view.accessibility.AccessibilityEvent
import android.view.accessibility.AccessibilityNodeInfo
import android.view.accessibility.AccessibilityWindowInfo
import com.saathi.app.BuildConfig
import com.saathi.app.R
import com.saathi.app.overlay.HighlightOverlayManager
import com.saathi.app.overlay.TouchPassThroughGate
import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.privacy.WindowSecurityClassifier
import com.saathi.app.privacy.WindowSecurityState
import com.saathi.app.protocol.ALLOWED_CLOCK_PACKAGE_SET
import com.saathi.app.protocol.ActionKind
import com.saathi.app.protocol.ActionResultMessage
import com.saathi.app.protocol.CLOCK_PACKAGE_NAME
import com.saathi.app.protocol.ControlsMessage
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.ExecutionModeMessage
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.InterruptMessage
import com.saathi.app.protocol.InterruptReason
import com.saathi.app.protocol.PauseMessage
import com.saathi.app.protocol.PauseReason
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.RepeatMessage
import com.saathi.app.protocol.SessionPhase
import com.saathi.app.session.InspectionCoalescer
import com.saathi.app.session.SaathiSessionState
import com.saathi.app.session.ScreenSnapshot
import com.saathi.app.session.ScreenStateRepository
import com.saathi.app.session.WindowCandidate
import com.saathi.app.ui.UiPreferences
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.launch
import kotlinx.coroutines.suspendCancellableCoroutine
import kotlinx.coroutines.withTimeoutOrNull
import kotlin.coroutines.resume
import kotlin.math.abs

/**
 * Universal opt-in AccessibilityService with independent local privacy enforcement.
 *
 * Security guarantees:
 * - Zero `takeScreenshot` calls.
 * - Zero logging of UI text, credentials, alarm names, transcripts, or coordinates.
 * - `performAction` and `dispatchGesture` are strictly gated behind `ExecutionMode.AUTO`,
 *   [AutoActionSafetyGuard], and [LocalPrivacyGuard] (never executed in Guide Me or Privacy Mode).
 * - Runs [LocalPrivacyGuard] BEFORE extracting or sending anything over the network.
 * - On banking/UPI/password manager/authenticator/credential/PIN/OTP screens:
 *   immediately clears overlays, drops pending frames, transitions to `PRIVACY_RESTRICTED`,
 *   mutes mic if needed, sends `PrivacyStateMessage`, and requires explicit user confirmation
 *   plus a fresh safe-screen verification to resume.
 * - Keeps [ClockNodeExtractor] as a fallback regression helper for allowlisted Clock apps.
 */
class SaathiAccessibilityService : AccessibilityService() {

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.Main.immediate)
    private val actionDedupeTracker = ActionDedupeTracker()
    private lateinit var universalExtractor: UniversalScreenExtractor
    private lateinit var clockExtractor: ClockNodeExtractor
    private var overlayManager: HighlightOverlayManager? = null
    private val inspectionCoalescer = InspectionCoalescer()
    private val touchPassThroughGate = TouchPassThroughGate(
        setPassThrough = { passThrough -> overlayManager?.setTouchPassThrough(passThrough) },
        clearHighlight = { overlayManager?.clearHighlightSync() },
    )
    private var debounceJob: Job? = null
    private var nullRootRetryJob: Job? = null
    private var nullRootRetryCount: Int = 0
    @Volatile
    private var pendingInspectAfterAction: Boolean = false
    @Volatile
    private var pendingPostActionObservation: UniversalExtractionResult? = null
    @Volatile
    private var lastEventElapsedRealtimeMs: Long = 0L
    @Volatile
    private var lastMeasuredEventElapsedMs: Long = 0L
    private var privacySafeCheckJob: Job? = null
    private var activeActionJob: Job? = null
    @Volatile
    private var activeActionMsg: PerformActionMessage? = null
    private var screenOffReceiverRegistered = false

    @Volatile
    private var lastActivityName: String? = null

    @Volatile
    private var lastActivityPackage: String? = null

    @Volatile
    private var lastObservedPackage: String? = null

    @Volatile
    private var lastClockForeground: Boolean = false

    @Volatile
    private var lastKeyboardVisible: Boolean = false

    @Volatile
    private var lastImePackages: Set<String> = emptySet()

    @Volatile
    private var lastSelfOverlayWindowIds: Set<Int> = emptySet()

    @Volatile
    private var lastEmptyFallbackPackage: String? = null

    private var emptyFallbackJob: Job? = null

    private val screenOffReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            when (intent?.action) {
                Intent.ACTION_SCREEN_OFF -> {
                    if (SaathiSessionState.sessionActive.value) {
                        enterSmartSleepFromAccessibility()
                    }
                }
                Intent.ACTION_USER_PRESENT -> {
                    restoreSleepingPillIfSafe()
                }
            }
        }
    }

    override fun onServiceConnected() {
        super.onServiceConnected()
        universalExtractor = UniversalScreenExtractor(selfPackageName = packageName)
        clockExtractor = ClockNodeExtractor(
            selfPackageName = packageName,
            allowedClockPackages = ALLOWED_CLOCK_PACKAGE_SET,
        )
        overlayManager?.removeAll()
        val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
        overlayManager = HighlightOverlayManager(
            context = this,
            windowManager = wm,
            onPauseClicked = {
                if (SaathiSessionState.sessionActive.value) {
                    handleImmediatePause(PauseReason.USER_PAUSE)
                }
            },
            onRepeatClicked = {
                if (SaathiSessionState.sessionActive.value) {
                    SaathiSessionState.send(
                        RepeatMessage(
                            screenRev = SaathiSessionState.screenRev.get(),
                            goalRev = SaathiSessionState.goalRev.get(),
                            guidanceRev = SaathiSessionState.guidanceRev.get(),
                        )
                    )
                }
            },
            onStopClicked = {
                overlayManager?.removeAll()
                SaathiSessionState.sessionStopHandler?.invoke("user_stop")
            },
            onResumeClicked = {
                if (SaathiSessionState.privacyRestricted.value) {
                    if (SaathiSessionState.confirmSafeResume()) {
                        scheduleInspection()
                    }
                } else {
                    SaathiSessionState.sessionResumeHandler?.invoke()
                    scheduleInspection()
                }
            },
            onHighlightResult = { result ->
                SaathiSessionState.send(result)
            },
            onAutoStopHandoffClicked = {
                handoffAutoToGuide()
            },
            onHumanHelpClicked = {
                openHumanIntervention()
            },
        )

        SaathiSessionState.setAccessibilityEnabled(true)
        SaathiSessionState.highlightRenderer = { highlight ->
            if (!SaathiSessionState.privacyRestricted.value) {
                overlayManager?.showHighlight(
                    highlight,
                    SaathiSessionState.latestUniversalExtraction,
                    SaathiSessionState.latestExtraction,
                )
            }
        }
        SaathiSessionState.highlightClearer = { _ ->
            overlayManager?.clearHighlight()
        }
        SaathiSessionState.actionExecutor = { actionMsg ->
            scope.launch {
                if (SaathiSessionState.inFlightAutoAction.get()) {
                    SaathiSessionState.send(
                        ActionResultMessage(
                            requestId = actionMsg.requestId,
                            action = actionMsg.action,
                            targetElementId = actionMsg.targetElementId,
                            screenVersion = actionMsg.screenVersion,
                            goalRev = actionMsg.goalRev,
                            guidanceRev = actionMsg.guidanceRev,
                            executed = false,
                            reason = "action_in_flight",
                        )
                    )
                    return@launch
                }
                cancelPendingAutoAction("superseded_by_new_action")
                activeActionMsg = actionMsg
                val nextJob = launch {
                    executeAutoAction(actionMsg)
                }
                activeActionJob = nextJob
            }
        }
        SaathiSessionState.cancelPendingActionsHandler = { reason ->
            cancelPendingAutoAction(reason)
        }
        SaathiSessionState.resetActionDedupeHandler = {
            actionDedupeTracker.clear()
        }
        SaathiSessionState.autoInterruptHandoffHandler = {
            handoffAutoToGuide()
        }
        SaathiSessionState.forceInspectHandler = {
            SaathiSessionState.lastSnapshotHash = null
            SaathiSessionState.lastObservedUniversalHash = null
            SaathiSessionState.lastSentUniversalHash = null
            SaathiSessionState.lastUniversalLayoutHash = null
            inspectionCoalescer.reset()
            scheduleInspection()
        }
        SaathiSessionState.safeResumeVerifier = {
            verifyCurrentWindowIsSafe()
        }

        scope.launch {
            SaathiSessionState.sessionActive.collectLatest { active ->
                lastClockForeground = false
                lastObservedPackage = null
                if (active) {
                    scheduleInspection(delayMs = 150L)
                } else {
                    actionDedupeTracker.clear()
                    debounceJob?.cancel()
                    overlayManager?.removeAll()
                }
            }
        }
        scope.launch {
            SaathiSessionState.status.collectLatest { status ->
                overlayManager?.updateSessionStatus(
                    status = status,
                    isPaused = SaathiSessionState.pausedReason.value != null ||
                        SaathiSessionState.privacyRestricted.value,
                )
            }
        }
        scope.launch {
            SaathiSessionState.privacyRestricted.collectLatest { restricted ->
                if (restricted) {
                    debounceJob?.cancel()
                    privacySafeCheckJob?.cancel()
                    overlayManager?.clearHighlight()
                    overlayManager?.updateControlPill(visible = false, isPaused = true)
                } else {
                    privacySafeCheckJob?.cancel()
                    if (SaathiSessionState.sessionActive.value) {
                        overlayManager?.updateSessionStatus(
                            status = SaathiSessionState.status.value,
                            isPaused = SaathiSessionState.pausedReason.value != null,
                        )
                        pushActorStateToOverlay()
                    }
                }
            }
        }
        scope.launch {
            SaathiSessionState.pausedReason.collectLatest { reason ->
                overlayManager?.updateSessionStatus(
                    status = SaathiSessionState.status.value,
                    isPaused = reason != null || SaathiSessionState.privacyRestricted.value,
                )
            }
        }
        scope.launch {
            SaathiSessionState.executionMode.collectLatest {
                pushActorStateToOverlay()
            }
        }
        scope.launch {
            SaathiSessionState.activeActionLabel.collectLatest {
                pushActorStateToOverlay()
            }
        }
        scope.launch {
            SaathiSessionState.handoffBannerText.collectLatest {
                pushActorStateToOverlay()
            }
        }
        scope.launch {
            SaathiSessionState.reconnectingAttempt.collectLatest {
                pushActorStateToOverlay()
            }
        }
        scope.launch {
            SaathiSessionState.sessionPhase.collectLatest {
                pushActorStateToOverlay()
            }
        }

        registerScreenOffReceiver()
    }

    override fun onAccessibilityEvent(event: AccessibilityEvent?) {
        if (event == null) return

        // Ignore events generated by our own overlay windows, and ignore volatile live-caption/status
        // updates inside Saathi's own activity so speech/state ticks never cause self-observation loops.
        val eventPkg = event.packageName?.toString()
        if (eventPkg == packageName) {
            if (event.windowId in lastSelfOverlayWindowIds) return
            if (event.eventType == AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED) {
                val src = try {
                    event.source
                } catch (_: RuntimeException) {
                    null
                }
                if (src != null) {
                    val srcResId = try {
                        UniversalScreenExtractor.shortResourceId(src.viewIdResourceName)
                    } catch (_: RuntimeException) {
                        null
                    } finally {
                        recycleSafely(src)
                    }
                    if (srcResId != null && srcResId in UniversalScreenExtractor.SELF_VOLATILE_RESOURCE_IDS) {
                        return
                    }
                }
            }
        }

        // Update keyboard/IME visibility when windows change, and ignore noisy IME text/content
        // events so keyboard typing never masquerades as foreground app navigation.
        if (event.eventType == AccessibilityEvent.TYPE_WINDOWS_CHANGED) {
            refreshWindowMetadata()
        } else if (!eventPkg.isNullOrBlank() && eventPkg in lastImePackages) {
            return
        }

        // Track current activity name safely for SystemUI credential detection.
        if (event.eventType == AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED) {
            val cls = event.className?.toString()
            if (!cls.isNullOrBlank()) {
                lastActivityName = cls
                lastActivityPackage = eventPkg
            }
        }

        // Only inspect during an explicitly started session.
        if (!SaathiSessionState.sessionActive.value) {
            overlayManager?.removeAll()
            SaathiSessionState.setInClockForeground(false)
            return
        }

        // Ignore lockscreen / SystemUI keyguard events while in Smart Sleep so unlocking
        // never triggers a false Privacy Mode screen.
        if (SaathiSessionState.pausedReason.value == PauseReason.SCREEN_LOCKED &&
            (isDeviceLocked() || eventPkg == SYSTEM_UI_PACKAGE)
        ) {
            return
        }

        val rootNode = try {
            rootInActiveWindow
        } catch (_: RuntimeException) {
            null
        }
        val rootPkgRaw = try {
            rootNode?.packageName?.toString()
        } catch (_: RuntimeException) {
            null
        }
        val rootPkg = rootPkgRaw ?: eventPkg
        val isSelfAppEvent = rootPkg == packageName

        // Immediate local privacy check on foreground package/activity (before waiting for debounce).
        // Skip quick-check for Saathi's own activity; password/secure checks still run in inspectCurrentWindow.
        if (!isSelfAppEvent) {
            val quickActivity = lastActivityName.takeIf { lastActivityPackage == rootPkg }
            val quickSecurity = evaluateWindowSecurity(
                windowInfo = null,
                rootNode = rootNode,
                packageName = rootPkg,
                activityName = quickActivity,
            )
            val quickVerdict = LocalPrivacyGuard.evaluate(
                packageName = rootPkg,
                root = null,
                isSecureWindow = quickSecurity == WindowSecurityState.KNOWN_SECURE,
                activityName = quickActivity,
                windowSecurityState = quickSecurity,
            )
            if (quickVerdict.isBlocked) {
                rootNode?.let { recycleSafely(it) }
                triggerPrivacyLock(quickVerdict)
                return
            }
        }

        // Ignore non-credential SystemUI ONLY when the event itself is from SystemUI.
        // On ColorOS, rootInActiveWindow can momentarily report com.android.systemui while
        // a real app transition event fires; let findBestActiveRootNode() resolve it.
        if (rootPkg == SYSTEM_UI_PACKAGE &&
            (eventPkg.isNullOrBlank() || eventPkg == SYSTEM_UI_PACKAGE || eventPkg == packageName)
        ) {
            rootNode?.let { recycleSafely(it) }
            return
        }
        val effectivePkg = if (rootPkg == SYSTEM_UI_PACKAGE && !eventPkg.isNullOrBlank()) {
            eventPkg
        } else {
            rootPkg
        }

        rootNode?.let { recycleSafely(it) }

        val inClock = effectivePkg in ALLOWED_CLOCK_PACKAGE_SET
        SaathiSessionState.setInClockForeground(inClock)
        val enteredNewApp = inClock != lastClockForeground
        lastClockForeground = inClock

        // If already in Privacy Mode or paused, never auto-resume or inspect silently.
        if (SaathiSessionState.privacyRestricted.value) {
            overlayManager?.clearHighlight()
            // Never extract or transmit any observation while in Privacy Mode; only run a
            // local-only check so the 56dp shield orb can reappear once the user navigates
            // away from the private screen, letting them tap Resume right inside the app.
            schedulePrivacySafeOrbCheck()
            return
        }
        if (SaathiSessionState.pausedReason.value != null) {
            overlayManager?.clearHighlight()
            val showPill = SaathiSessionState.pausedReason.value != PauseReason.SCREEN_LOCKED || !isDeviceLocked()
            overlayManager?.updateControlPill(visible = showPill, isPaused = true)
            pushActorStateToOverlay()
            return
        }

        overlayManager?.updateControlPill(visible = effectivePkg != packageName, isPaused = false)

        val packageChanged = !effectivePkg.isNullOrBlank() && effectivePkg != lastObservedPackage
        if (!effectivePkg.isNullOrBlank()) {
            lastObservedPackage = effectivePkg
        }
        if (packageChanged) {
            lastEventElapsedRealtimeMs = SystemClock.elapsedRealtime()
            SaathiSessionState.lastObservedUniversalHash = null
            SaathiSessionState.lastSentUniversalHash = null
            SaathiSessionState.lastUniversalLayoutHash = null
            SaathiSessionState.lastSnapshotHash = null
            nullRootRetryCount = 0
            overlayManager?.clearHighlight()
            scheduleInspection(delayMs = 180L)
            return
        }

        if (!enteredNewApp && !isMeaningfulEvent(event)) {
            return
        }
        lastEventElapsedRealtimeMs = SystemClock.elapsedRealtime()

        if (event.eventType == AccessibilityEvent.TYPE_VIEW_CLICKED) {
            // Clear the old highlight visually, but do NOT interrupt active speech
            // on ordinary taps — voice barge-in handles interruptions naturally.
            overlayManager?.clearHighlight()
        }

        val delayMs = when (event.eventType) {
            AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED,
            AccessibilityEvent.TYPE_WINDOWS_CHANGED -> 180L
            AccessibilityEvent.TYPE_VIEW_CLICKED,
            AccessibilityEvent.TYPE_VIEW_SCROLLED,
            AccessibilityEvent.TYPE_VIEW_SELECTED -> 220L
            AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED,
            AccessibilityEvent.TYPE_VIEW_FOCUSED -> 300L
            else -> 300L
        }
        scheduleInspection(delayMs = delayMs)
    }

    /**
     * Pre-filters accessibility events to meaningful structural, state, window, click, scroll,
     * selection, text, or focus changes, avoiding noisy non-structural content bursts (such as
     * ticking timers/animations) while keeping navigation, dialogs, and edits responsive.
     */
    private fun isMeaningfulEvent(event: AccessibilityEvent): Boolean {
        return when (event.eventType) {
            AccessibilityEvent.TYPE_WINDOW_STATE_CHANGED,
            AccessibilityEvent.TYPE_WINDOWS_CHANGED,
            AccessibilityEvent.TYPE_VIEW_CLICKED,
            AccessibilityEvent.TYPE_VIEW_SCROLLED,
            AccessibilityEvent.TYPE_VIEW_SELECTED,
            AccessibilityEvent.TYPE_VIEW_TEXT_CHANGED,
            AccessibilityEvent.TYPE_VIEW_FOCUSED -> true

            AccessibilityEvent.TYPE_WINDOW_CONTENT_CHANGED -> {
                val types = event.contentChangeTypes
                if (types == AccessibilityEvent.CONTENT_CHANGE_TYPE_UNDEFINED) {
                    true
                } else {
                    val structuralMask = AccessibilityEvent.CONTENT_CHANGE_TYPE_SUBTREE or
                        AccessibilityEvent.CONTENT_CHANGE_TYPE_STATE_DESCRIPTION or
                        AccessibilityEvent.CONTENT_CHANGE_TYPE_CONTENT_DESCRIPTION or
                        AccessibilityEvent.CONTENT_CHANGE_TYPE_TEXT or
                        AccessibilityEvent.CONTENT_CHANGE_TYPE_PANE_APPEARED or
                        AccessibilityEvent.CONTENT_CHANGE_TYPE_PANE_DISAPPEARED
                    (types and structuralMask) != 0
                }
            }

            else -> false
        }
    }

    override fun onConfigurationChanged(newConfig: Configuration) {
        super.onConfigurationChanged(newConfig)
        overlayManager?.clearHighlight()
        val showPill = SaathiSessionState.sessionActive.value &&
            !SaathiSessionState.privacyRestricted.value
        overlayManager?.updateControlPill(
            visible = showPill,
            isPaused = SaathiSessionState.pausedReason.value != null,
        )
        if (SaathiSessionState.sessionActive.value &&
            SaathiSessionState.pausedReason.value == null &&
            !SaathiSessionState.privacyRestricted.value
        ) {
            scheduleInspection()
        }
    }

    override fun onInterrupt() {
        overlayManager?.clearHighlight()
    }

    override fun onUnbind(intent: Intent?): Boolean {
        if (SaathiSessionState.sessionActive.value) {
            handleImmediatePause(PauseReason.PERMISSION_REVOKED)
        }
        cleanup()
        return super.onUnbind(intent)
    }

    override fun onDestroy() {
        if (SaathiSessionState.sessionActive.value) {
            handleImmediatePause(PauseReason.PERMISSION_REVOKED)
        }
        cleanup()
        super.onDestroy()
    }

    private fun scheduleInspection(delayMs: Long = 110L) {
        if (SaathiSessionState.inFlightAutoAction.get()) {
            pendingInspectAfterAction = true
        }
        val effectiveDelay = inspectionCoalescer.nextDelayMs(
            nowMs = SystemClock.elapsedRealtime(),
            requestedDelayMs = delayMs,
        )
        if (debounceJob?.isActive == true && effectiveDelay == 0L) {
            return
        }
        debounceJob?.cancel()
        debounceJob = scope.launch {
            if (effectiveDelay > 0L) {
                delay(effectiveDelay)
            }
            inspectionCoalescer.markStarted()
            inspectCurrentWindow()
        }
    }

    private fun inspectCurrentWindow() {
        if (!SaathiSessionState.sessionActive.value ||
            SaathiSessionState.pausedReason.value != null ||
            SaathiSessionState.privacyRestricted.value
        ) {
            nullRootRetryCount = 0
            return
        }
        val inspectStartElapsed = SystemClock.elapsedRealtime()
        val inFlight = SaathiSessionState.inFlightAutoAction.get()
        if (inFlight) {
            pendingInspectAfterAction = true
        }
        val selectedWindow = findBestActiveWindowRoot()
        if (selectedWindow == null) {
            if (nullRootRetryCount < MAX_NULL_ROOT_RETRIES) {
                nullRootRetryCount += 1
                nullRootRetryJob?.cancel()
                nullRootRetryJob = scope.launch {
                    delay(NULL_ROOT_RETRY_DELAY_MS)
                    if (SaathiSessionState.sessionActive.value &&
                        SaathiSessionState.pausedReason.value == null &&
                        !SaathiSessionState.privacyRestricted.value
                    ) {
                        inspectCurrentWindow()
                    }
                }
            }
            return
        }
        nullRootRetryCount = 0
        nullRootRetryJob?.cancel()
        val (rootNode, windowId, windowType, keyboardVisible) = selectedWindow
        val allowSelfApp = windowType == AccessibilityWindowInfo.TYPE_APPLICATION

        val rootActivity = try {
            lastActivityName.takeIf { lastActivityPackage == rootNode.packageName?.toString() }
        } catch (_: RuntimeException) {
            null
        }
        val securityState = evaluateWindowSecurity(
            windowInfo = null,
            rootNode = rootNode,
            packageName = try {
                rootNode.packageName?.toString()
            } catch (_: RuntimeException) {
                null
            },
            activityName = rootActivity,
        )

        val snapshotTree = try {
            snapshotFromNode(
                rootNode,
                parent = null,
                depth = 0,
                maxDepth = 36,
                allowSelfPackage = allowSelfApp,
            )
        } finally {
            recycleSafely(rootNode)
        }

        val rootPkg = snapshotTree.packageName
        if (rootPkg == packageName && !allowSelfApp) {
            return
        }

        val (viewportWidth, viewportHeight) = readViewportSize()
        val candidateRev = SaathiSessionState.screenRev.get() + 1
        val capturedAtElapsed = SystemClock.elapsedRealtime()

        // Step 1: Universal extraction (runs LocalPrivacyGuard FIRST).
        val universalResult = universalExtractor.extract(
            root = snapshotTree,
            screenVersion = candidateRev,
            viewportWidth = viewportWidth,
            viewportHeight = viewportHeight,
            timestampMs = System.currentTimeMillis(),
            appLabel = resolveAppLabel(rootPkg),
            activityName = lastActivityName.takeIf { lastActivityPackage == rootPkg },
            isSecureWindow = securityState == WindowSecurityState.KNOWN_SECURE,
            goalRev = SaathiSessionState.goalRev.get(),
            guidanceRev = SaathiSessionState.guidanceRev.get(),
            windowId = windowId,
            windowSecurityState = securityState,
            allowSelfApplicationWindow = allowSelfApp,
        )

        if (universalResult.privacyVerdict.isBlocked) {
            triggerPrivacyLock(universalResult.privacyVerdict)
            return
        }

        if (universalResult.isIgnoredSystemOverlay) {
            return
        }

        // Bounded 1-shot fallback observation if a third-party app temporarily exposes an empty tree.
        if (universalResult.observation.elements.isEmpty() && !rootPkg.isNullOrBlank()) {
            if (lastEmptyFallbackPackage != rootPkg) {
                lastEmptyFallbackPackage = rootPkg
                emptyFallbackJob?.cancel()
                emptyFallbackJob = scope.launch {
                    delay(1000L)
                    if (SaathiSessionState.sessionActive.value &&
                        SaathiSessionState.pausedReason.value == null &&
                        !SaathiSessionState.privacyRestricted.value
                    ) {
                        inspectCurrentWindow()
                    }
                }
            }
        } else if (universalResult.observation.elements.isNotEmpty()) {
            lastEmptyFallbackPackage = null
            emptyFallbackJob?.cancel()
        }

        overlayManager?.updateControlPill(visible = rootPkg != packageName, isPaused = false)

        val inClock = rootPkg in ALLOWED_CLOCK_PACKAGE_SET
        SaathiSessionState.setInClockForeground(inClock)
        val layoutHash = universalExtractor.computeLayoutHash(universalResult.localBoundsMap)
        val eventElapsed = lastEventElapsedRealtimeMs
        if (eventElapsed > 0L && eventElapsed != lastMeasuredEventElapsedMs && capturedAtElapsed >= eventElapsed) {
            lastMeasuredEventElapsedMs = eventElapsed
            SaathiSessionState.latencyTracker.recordScreenDetect(capturedAtElapsed - eventElapsed)
        }
        val targetComparisonHash = if (inFlight) {
            pendingPostActionObservation?.semanticHash ?: SaathiSessionState.lastSentUniversalHash
        } else {
            SaathiSessionState.lastSentUniversalHash
        }

        if (universalResult.semanticHash != targetComparisonHash) {
            val snapshot = ScreenSnapshot(
                sessionId = SaathiSessionState.screenRepository.currentSessionId(),
                sessionGeneration = SaathiSessionState.screenRepository.sessionGeneration,
                screenRevision = candidateRev,
                windowId = windowId,
                packageName = rootPkg.orEmpty(),
                activityName = lastActivityName.takeIf { lastActivityPackage == rootPkg },
                capturedAtElapsedRealtime = capturedAtElapsed,
                visibleElements = universalResult.observation.elements,
                localBoundsMap = universalResult.localBoundsMap,
                screenWidth = viewportWidth,
                screenHeight = viewportHeight,
                orientation = resources.configuration.orientation,
                keyboardVisible = keyboardVisible,
                semanticFingerprint = universalResult.semanticHash,
                privacyVerdict = universalResult.privacyVerdict,
                observation = universalResult.observation,
            )
            val accepted = SaathiSessionState.screenRepository.publish(snapshot)
            if (accepted) {
                val prevUniversal = SaathiSessionState.latestUniversalExtraction
                SaathiSessionState.lastObservedUniversalHash = universalResult.semanticHash
                SaathiSessionState.lastUniversalLayoutHash = layoutHash
                SaathiSessionState.screenRev.set(candidateRev)
                SaathiSessionState.recordUniversalExtraction(universalResult)

                if (inFlight) {
                    // During an in-flight Auto action, keep local state fresh and defer WS send until finally.
                    pendingPostActionObservation = universalResult
                    SaathiSessionState.latencyTracker.recordContextUpdate(
                        (SystemClock.elapsedRealtime() - inspectStartElapsed).coerceAtLeast(0L)
                    )
                    return
                }

                val activeId = overlayManager?.activeControlId()
                val keepHighlightOnCosmeticTick = if (
                    activeId != null &&
                    !rootPkg.isNullOrBlank() &&
                    rootPkg == lastObservedPackage &&
                    prevUniversal != null &&
                    prevUniversal.observation.appPackage == rootPkg
                ) {
                    val prevEl = prevUniversal.observation.elements.firstOrNull { it.id == activeId }
                    val newEl = universalResult.observation.elements.firstOrNull { it.id == activeId }
                    prevEl != null &&
                        newEl != null &&
                        newEl.visible &&
                        newEl.enabled &&
                        !newEl.sensitiveRedacted &&
                        prevEl.role == newEl.role &&
                        prevEl.text == newEl.text &&
                        prevEl.contentDescription == newEl.contentDescription &&
                        prevEl.checked == newEl.checked &&
                        prevEl.selected == newEl.selected
                } else {
                    false
                }
                if (keepHighlightOnCosmeticTick) {
                    overlayManager?.updateActiveHighlightRevision(candidateRev, universalResult)
                } else {
                    overlayManager?.clearHighlight()
                }

                if (SaathiSessionState.sessionPhase.value == SessionPhase.CONNECTED ||
                    SaathiSessionState.sessionPhase.value == SessionPhase.WAITING_FOR_USER
                ) {
                    SaathiSessionState.transitionPhase(SessionPhase.LISTENING, reason = "screen_observed")
                }

                // Commit lastSentUniversalHash ONLY when send() returns true.
                val sent = SaathiSessionState.send(universalResult.observation)
                if (sent) {
                    SaathiSessionState.lastSentUniversalHash = universalResult.semanticHash
                }
                SaathiSessionState.latencyTracker.recordContextUpdate(
                    (SystemClock.elapsedRealtime() - inspectStartElapsed).coerceAtLeast(0L)
                )
            }
        } else if (layoutHash != SaathiSessionState.lastUniversalLayoutHash) {
            // Geometry-only relayout: keep the COMMITTED screenRev (never stamp candidateRev).
            val committedRev = SaathiSessionState.screenRev.get()
            val committedObs = universalResult.observation.copy(screenVersion = committedRev)
            val boundsUpdated = SaathiSessionState.screenRepository.updateBoundsForCommittedRevision(
                committedRev = committedRev,
                windowId = windowId,
                updatedBoundsMap = universalResult.localBoundsMap,
                updatedObservation = committedObs,
            )
            if (boundsUpdated) {
                val committedExtraction = universalResult.copy(observation = committedObs)
                SaathiSessionState.lastUniversalLayoutHash = layoutHash
                SaathiSessionState.recordUniversalExtraction(committedExtraction)
                overlayManager?.refreshActiveHighlight(committedExtraction, SaathiSessionState.latestExtraction)
            }
        }

        // Step 2: Emit legacy v1 ControlsMessage ONLY when explicitly in v1 fallback mode.
        if (inClock && !SaathiSessionState.v2ProtocolActive && !inFlight) {
            val clockExtraction = clockExtractor.extract(snapshotTree, SaathiSessionState.screenRev.get())
            if (clockExtraction.isClockForeground) {
                val clockHash = clockExtractor.snapshotHash(clockExtraction)
                if (clockHash == SaathiSessionState.lastSnapshotHash) {
                    SaathiSessionState.latestExtraction = clockExtraction
                    overlayManager?.refreshActiveHighlight(clockExtraction)
                } else {
                    SaathiSessionState.lastSnapshotHash = clockHash
                    SaathiSessionState.latestExtraction = clockExtraction
                    val sent = SaathiSessionState.send(
                        ControlsMessage(
                            screen = clockExtraction.screen,
                            screenRev = SaathiSessionState.screenRev.get(),
                            goalRev = SaathiSessionState.goalRev.get(),
                            guidanceRev = SaathiSessionState.guidanceRev.get(),
                            appId = clockExtraction.foregroundPackage ?: CLOCK_PACKAGE_NAME,
                            controls = clockExtraction.controls,
                            persistedAlarms = clockExtraction.persistedAlarms,
                        )
                    )
                    if (!sent) {
                        SaathiSessionState.lastSnapshotHash = null
                    }
                }
            }
        }
    }

    private fun pushActorStateToOverlay() {
        overlayManager?.updateActorState(
            executionMode = SaathiSessionState.executionMode.value,
            activeActionLabel = SaathiSessionState.activeActionLabel.value,
            handoffBannerText = SaathiSessionState.handoffBannerText.value,
            reconnecting = SaathiSessionState.reconnectingAttempt.value > 0 ||
                SaathiSessionState.sessionPhase.value == SessionPhase.RECONNECTING,
            offline = SaathiSessionState.sessionPhase.value == SessionPhase.OFFLINE,
        )
    }

    private fun cancelPendingAutoAction(reason: String) {
        activeActionJob?.cancel()
        activeActionJob = null
        val pending = activeActionMsg
        activeActionMsg = null
        SaathiSessionState.inFlightAutoAction.set(false)
        SaathiSessionState.setActiveActionLabel(null)
        overlayManager?.clearHighlight()
        if (pending != null) {
            SaathiSessionState.send(
                ActionResultMessage(
                    requestId = pending.requestId,
                    action = pending.action,
                    targetElementId = pending.targetElementId,
                    screenVersion = pending.screenVersion,
                    goalRev = pending.goalRev,
                    guidanceRev = pending.guidanceRev,
                    executed = false,
                    reason = reason,
                )
            )
        }
    }

    private fun handoffAutoToGuide() {
        cancelPendingAutoAction("user_handoff_to_guide")
        val gen = SaathiSessionState.nextPlaybackGen()
        SaathiSessionState.audioInterruptHandler?.invoke(gen)
        UiPreferences.saveExecutionMode(this, ExecutionMode.GUIDE)
        SaathiSessionState.setExecutionMode(ExecutionMode.GUIDE)
        SaathiSessionState.setHandoffBannerText(getString(R.string.overlay_handoff_your_turn))
        SaathiSessionState.send(InterruptMessage(InterruptReason.BARGE_IN, gen))
        SaathiSessionState.send(ExecutionModeMessage(ExecutionMode.GUIDE))
        pushActorStateToOverlay()
        scheduleInspection(delayMs = 180L)
    }

    private suspend fun executeAutoAction(actionMsg: PerformActionMessage) {
        val validationStartElapsed = SystemClock.elapsedRealtime()
        fun emitActionResult(executed: Boolean, reason: String? = null) {
            activeActionMsg = null
            SaathiSessionState.send(
                ActionResultMessage(
                    requestId = actionMsg.requestId,
                    action = actionMsg.action,
                    targetElementId = actionMsg.targetElementId,
                    screenVersion = actionMsg.screenVersion,
                    goalRev = actionMsg.goalRev,
                    guidanceRev = actionMsg.guidanceRev,
                    executed = executed,
                    reason = reason,
                )
            )
        }

        if (!actionDedupeTracker.tryRegister(actionMsg.requestId)) {
            emitActionResult(false, "duplicate_action_id")
            return
        }

        if (!verifyCurrentWindowIsSafe()) {
            emitActionResult(false, "privacy_restricted")
            return
        }

        val (vw, vh) = readViewportSize()
        val repo = SaathiSessionState.screenRepository
        val currentRev = SaathiSessionState.screenRev.get()
        val capturedSnapshot = repo.latestSnapshot.value
        val capturedGen = repo.sessionGeneration
        val capturedWindowId = capturedSnapshot?.windowId
        val effectiveSnapshot = SaathiSessionState.latestUniversalExtraction

        fun revalidateBeforeDispatch(expectedBounds: LocalBounds?): Boolean {
            if (SaathiSessionState.executionMode.value != ExecutionMode.AUTO) return false
            if (!SaathiSessionState.sessionActive.value) return false
            if (SaathiSessionState.pausedReason.value != null) return false
            if (SaathiSessionState.privacyRestricted.value) return false
            if (repo.sessionGeneration != capturedGen) return false
            if (SaathiSessionState.screenRev.get() != currentRev) return false
            val liveSnap = repo.latestSnapshot.value
            if (capturedWindowId != null && liveSnap?.windowId != capturedWindowId) return false
            if (liveSnap != null && !repo.validateResponse(capturedGen, currentRev, actionMsg.guidanceRev.toLong())) {
                return false
            }
            if (expectedBounds != null) {
                val targetId = actionMsg.targetElementId ?: return false
                val liveBounds = liveSnap?.localBoundsMap?.get(targetId)
                    ?: SaathiSessionState.latestUniversalExtraction?.localBoundsMap?.get(targetId)
                if (liveBounds != expectedBounds) return false
            }
            return true
        }

        val validation = AutoActionSafetyGuard.validate(
            actionMsg = actionMsg,
            executionMode = SaathiSessionState.executionMode.value,
            sessionActive = SaathiSessionState.sessionActive.value,
            paused = SaathiSessionState.pausedReason.value != null,
            privacyRestricted = SaathiSessionState.privacyRestricted.value,
            universalSnapshot = effectiveSnapshot,
            currentScreenRev = currentRev,
            currentGoalRev = SaathiSessionState.goalRev.get(),
            displayLeft = 0,
            displayTop = 0,
            displayRight = vw,
            displayBottom = vh,
        )
        if (validation is ActionValidation.Blocked) {
            emitActionResult(false, validation.reason)
            return
        }
        val allowed = validation as ActionValidation.Allowed
        if (!revalidateBeforeDispatch(allowed.bounds)) {
            emitActionResult(false, "stale_screen_rev")
            return
        }

        val shortLabel = when (actionMsg.action) {
            ActionKind.OPEN_APP -> "Opening ${allowed.label}"
            ActionKind.TAP -> "Tapping ${allowed.label}"
            ActionKind.LONG_PRESS -> "Holding ${allowed.label}"
            ActionKind.ADJUST_SLIDER -> "Adjusting ${allowed.label}"
            ActionKind.TYPE_TEXT -> "Typing…"
            ActionKind.SCROLL_DOWN, ActionKind.SCROLL_UP -> "Scrolling…"
            ActionKind.SWIPE_LEFT, ActionKind.SWIPE_RIGHT -> "Swiping…"
            ActionKind.NAVIGATE_BACK -> "Going back"
            ActionKind.GO_HOME -> "Going home"
        }
        SaathiSessionState.inFlightAutoAction.set(true)
        SaathiSessionState.setHandoffBannerText(null)
        SaathiSessionState.setActiveActionLabel(shortLabel)
        pushActorStateToOverlay()
        SaathiSessionState.latencyTracker.recordActionDispatch(
            (SystemClock.elapsedRealtime() - validationStartElapsed).coerceAtLeast(0L)
        )
        var needsPostActionInspect = false

        try {
            when (actionMsg.action) {
                ActionKind.OPEN_APP -> {
                    val ok = launchSafeAppByName(allowed.label)
                    emitActionResult(ok, if (ok) null else "app_not_found")
                    if (ok) {
                        needsPostActionInspect = true
                    }
                }
                ActionKind.GO_HOME -> {
                    val ok = performGlobalAction(GLOBAL_ACTION_HOME)
                    emitActionResult(ok, if (ok) null else "global_action_failed")
                    if (ok) needsPostActionInspect = true
                }
                ActionKind.NAVIGATE_BACK -> {
                    val ok = performGlobalAction(GLOBAL_ACTION_BACK)
                    emitActionResult(ok, if (ok) null else "global_action_failed")
                    if (ok) needsPostActionInspect = true
                }
                ActionKind.SCROLL_DOWN, ActionKind.SCROLL_UP -> {
                    val isDown = actionMsg.action == ActionKind.SCROLL_DOWN
                    val actionTag = if (isDown) "scroll_down" else "scroll_up"
                    val beforeSig = quickVisibleTreeSignature()
                    val scrollRect = findLargestScrollableBounds()
                    val swipeX = scrollRect?.exactCenterX() ?: (vw / 2f)
                    val insetY = scrollRect?.let { (it.height() * 0.16f) } ?: 0f
                    val startY = if (scrollRect != null) {
                        if (isDown) scrollRect.bottom - insetY else scrollRect.top + insetY
                    } else {
                        if (isDown) vh * 0.72f else vh * 0.28f
                    }
                    val endY = if (scrollRect != null) {
                        if (isDown) scrollRect.top + insetY else scrollRect.bottom - insetY
                    } else {
                        if (isDown) vh * 0.28f else vh * 0.72f
                    }
                    val gestureStartElapsedMs = SystemClock.elapsedRealtime()
                    val (swipeOk, swipeReason) = withOverlayPassThrough {
                        dispatchLinearSwipe(
                            startX = swipeX,
                            startY = startY,
                            endX = swipeX,
                            endY = endY,
                            viewportWidth = vw,
                            viewportHeight = vh,
                            durationMs = 380L,
                        )
                    }
                    val needsBackup = if (swipeOk) {
                        if (lastEventElapsedRealtimeMs > gestureStartElapsedMs) {
                            false
                        } else {
                            delay(80L)
                            if (lastEventElapsedRealtimeMs > gestureStartElapsedMs) {
                                false
                            } else {
                                val afterSig = quickVisibleTreeSignature()
                                beforeSig != 0 && afterSig == beforeSig
                            }
                        }
                    } else {
                        true
                    }
                    val (ok, method) = when {
                        swipeOk && !needsBackup -> true to "gesture"
                        performScrollableNodeAction(forward = isDown) -> true to if (swipeOk) "gesture+node_scroll" else "node_scroll"
                        swipeOk -> true to "gesture_no_shift"
                        else -> false to "none"
                    }
                    if (BuildConfig.DEBUG) {
                        Log.i(
                            ACTION_LOG_TAG,
                            "action=$actionTag method=$method ok=$ok reason=${swipeReason ?: "none"}",
                        )
                    }
                    emitActionResult(ok, if (ok) null else swipeReason)
                    if (ok) needsPostActionInspect = true
                }
                ActionKind.SWIPE_LEFT, ActionKind.SWIPE_RIGHT -> {
                    val isLeft = actionMsg.action == ActionKind.SWIPE_LEFT
                    val actionTag = if (isLeft) "swipe_left" else "swipe_right"
                    val beforeSig = quickVisibleTreeSignature()
                    val startX = if (isLeft) vw * 0.78f else vw * 0.22f
                    val endX = if (isLeft) vw * 0.22f else vw * 0.78f
                    val midY = vh * 0.50f
                    val gestureStartElapsedMs = SystemClock.elapsedRealtime()
                    val (swipeOk, swipeReason) = withOverlayPassThrough {
                        dispatchLinearSwipe(
                            startX = startX,
                            startY = midY,
                            endX = endX,
                            endY = midY,
                            viewportWidth = vw,
                            viewportHeight = vh,
                            durationMs = 360L,
                        )
                    }
                    val needsBackup = if (swipeOk) {
                        if (lastEventElapsedRealtimeMs > gestureStartElapsedMs) {
                            false
                        } else {
                            delay(80L)
                            if (lastEventElapsedRealtimeMs > gestureStartElapsedMs) {
                                false
                            } else {
                                val afterSig = quickVisibleTreeSignature()
                                beforeSig != 0 && afterSig == beforeSig
                            }
                        }
                    } else {
                        true
                    }
                    val (ok, method) = when {
                        swipeOk && !needsBackup -> true to "gesture"
                        performScrollableNodeAction(forward = isLeft) -> true to if (swipeOk) "gesture+node_scroll" else "node_scroll"
                        swipeOk -> true to "gesture_no_shift"
                        else -> false to "none"
                    }
                    if (BuildConfig.DEBUG) {
                        Log.i(
                            ACTION_LOG_TAG,
                            "action=$actionTag method=$method ok=$ok reason=${swipeReason ?: "none"}",
                        )
                    }
                    emitActionResult(ok, if (ok) null else swipeReason)
                    if (ok) needsPostActionInspect = true
                }
                ActionKind.ADJUST_SLIDER -> {
                    val bounds = allowed.bounds
                    if (bounds == null || actionMsg.targetElementId == null) {
                        emitActionResult(false, "missing_bounds")
                        return
                    }
                    overlayManager?.showHighlight(
                        HighlightMessage(
                            requestId = "auto_${actionMsg.requestId}",
                            controlId = actionMsg.targetElementId,
                            screenRev = currentRev,
                            goalRev = actionMsg.goalRev,
                            guidanceRev = actionMsg.guidanceRev,
                            cueLabel = actionMsg.cueLabel.ifBlank { allowed.label },
                        ),
                        SaathiSessionState.latestUniversalExtraction,
                        SaathiSessionState.latestExtraction,
                    )
                    delay(120L)
                    if (!revalidateBeforeDispatch(bounds)) {
                        overlayManager?.clearHighlightSync()
                        emitActionResult(false, "cancelled_during_preview")
                        return
                    }
                    val targetPct = (actionMsg.sliderPercent ?: 75).coerceIn(0, 100)
                    // Try native Accessibility ACTION_SET_PROGRESS first (instant & reliable on SeekBar/Settings).
                    val (ok, method, failReason) = if (setSliderProgressOnNode(bounds, targetPct)) {
                        overlayManager?.clearHighlightSync()
                        Triple(true, "node_progress", null)
                    } else {
                        val trackW = (bounds.right - bounds.left).coerceAtLeast(1).toFloat()
                        val safeEdge = 64f
                        val trackLeft = (bounds.left + trackW * 0.08f).coerceAtLeast(safeEdge)
                        val trackRight = (bounds.right - trackW * 0.08f).coerceAtMost((vw - safeEdge).coerceAtLeast(trackLeft + 1f))
                        val targetX = trackLeft + (trackRight - trackLeft) * (targetPct / 100f)
                        val centerY = (bounds.top + bounds.bottom) / 2f
                        val currentFrac = readSliderFractionAtBounds(bounds)
                        var startX = currentFrac?.let { trackLeft + (trackRight - trackLeft) * it.coerceIn(0f, 1f) }
                            ?: ((bounds.left + bounds.right) / 2f).coerceIn(trackLeft, trackRight)
                        if (abs(targetX - startX) < 20f) {
                            startX = (targetX + if (targetPct >= 50) -36f else 36f)
                                .coerceIn(trackLeft, trackRight)
                        }
                        val (gestureOk, gestureReason) = withOverlayPassThrough {
                            dispatchLinearSwipe(
                                startX = startX,
                                startY = centerY,
                                endX = targetX,
                                endY = centerY,
                                viewportWidth = vw,
                                viewportHeight = vh,
                                durationMs = 420L,
                            )
                        }
                        if (gestureOk) Triple(true, "gesture", null) else Triple(false, "none", gestureReason ?: "slider_failed")
                    }
                    if (BuildConfig.DEBUG) {
                        Log.i(
                            ACTION_LOG_TAG,
                            "action=adjust_slider method=$method ok=$ok reason=${failReason ?: "none"}",
                        )
                    }
                    emitActionResult(ok, failReason)
                    if (ok) {
                        needsPostActionInspect = true
                    }
                }
                ActionKind.TAP -> {
                    val bounds = allowed.bounds
                    if (bounds == null || actionMsg.targetElementId == null) {
                        emitActionResult(false, "missing_bounds")
                        return
                    }
                    // Brief 120ms highlight preview so the user sees every automatic tap clearly.
                    overlayManager?.showHighlight(
                        HighlightMessage(
                            requestId = "auto_${actionMsg.requestId}",
                            controlId = actionMsg.targetElementId,
                            screenRev = currentRev,
                            goalRev = actionMsg.goalRev,
                            guidanceRev = actionMsg.guidanceRev,
                            cueLabel = actionMsg.cueLabel.ifBlank { allowed.label },
                        ),
                        SaathiSessionState.latestUniversalExtraction,
                        SaathiSessionState.latestExtraction,
                    )
                    delay(120L)
                    // Re-check generation, screenRev, windowId, mode, pause, privacy, and bounds after preview.
                    if (!revalidateBeforeDispatch(bounds)) {
                        overlayManager?.clearHighlightSync()
                        emitActionResult(false, "cancelled_during_preview")
                        return
                    }
                    val beforeSig = quickVisibleTreeSignature()
                    val cx = edgeSafeTapX(bounds, vw)
                    val cy = (bounds.top + bounds.bottom) / 2f
                    val gestureStartElapsedMs = SystemClock.elapsedRealtime()
                    val (gestureOk, gestureReason) = withOverlayPassThrough {
                        dispatchTapGesture(
                            x = cx,
                            y = cy,
                            viewportWidth = vw,
                            viewportHeight = vh,
                        )
                    }
                    val needsBackup = if (gestureOk) {
                        if (lastEventElapsedRealtimeMs > gestureStartElapsedMs) {
                            false
                        } else {
                            delay(80L)
                            if (lastEventElapsedRealtimeMs > gestureStartElapsedMs) {
                                false
                            } else {
                                val afterSig = quickVisibleTreeSignature()
                                beforeSig != 0 && afterSig == beforeSig
                            }
                        }
                    } else {
                        true
                    }
                    val (tapOk, method, tapReason) = when {
                        gestureOk && !needsBackup -> Triple(true, "gesture", null)
                        clickNodeAtBounds(bounds, vw, vh) ->
                            Triple(true, if (gestureOk) "gesture+node_click" else "node_click", null)
                        gestureOk -> Triple(true, "gesture_no_shift", null)
                        else -> Triple(false, "none", gestureReason ?: "tap_failed")
                    }
                    if (BuildConfig.DEBUG) {
                        Log.i(
                            ACTION_LOG_TAG,
                            "action=tap method=$method ok=$tapOk reason=${tapReason ?: "none"}",
                        )
                    }
                    emitActionResult(tapOk, tapReason)
                    if (tapOk) needsPostActionInspect = true
                }
                ActionKind.LONG_PRESS -> {
                    val bounds = allowed.bounds
                    if (bounds == null || actionMsg.targetElementId == null) {
                        emitActionResult(false, "missing_bounds")
                        return
                    }
                    overlayManager?.showHighlight(
                        HighlightMessage(
                            requestId = "auto_${actionMsg.requestId}",
                            controlId = actionMsg.targetElementId,
                            screenRev = currentRev,
                            goalRev = actionMsg.goalRev,
                            guidanceRev = actionMsg.guidanceRev,
                            cueLabel = actionMsg.cueLabel.ifBlank { "Hold ${allowed.label}" },
                        ),
                        SaathiSessionState.latestUniversalExtraction,
                        SaathiSessionState.latestExtraction,
                    )
                    delay(100L)
                    if (!revalidateBeforeDispatch(bounds)) {
                        overlayManager?.clearHighlightSync()
                        emitActionResult(false, "cancelled_during_preview")
                        return
                    }
                    val cx = edgeSafeTapX(bounds, vw)
                    val cy = (bounds.top + bounds.bottom) / 2f
                    val (holdOk, holdReason) = withOverlayPassThrough {
                        dispatchTapGesture(
                            x = cx,
                            y = cy,
                            viewportWidth = vw,
                            viewportHeight = vh,
                            durationMs = 650L,
                        )
                    }
                    emitActionResult(holdOk, if (holdOk) null else holdReason ?: "long_press_failed")
                    if (holdOk) needsPostActionInspect = true
                }
                ActionKind.TYPE_TEXT -> {
                    val bounds = allowed.bounds
                    val text = actionMsg.text?.trim().orEmpty()
                    if (bounds == null || text.isEmpty()) {
                        emitActionResult(false, "missing_text_or_bounds")
                        return
                    }
                    if (!revalidateBeforeDispatch(bounds)) {
                        emitActionResult(false, "stale_screen_rev")
                        return
                    }
                    val writeResult = setTextOnUniqueEditableNodeAtBounds(
                        target = bounds,
                        text = text,
                        submit = actionMsg.submit,
                    )
                    if (BuildConfig.DEBUG) {
                        Log.i(ACTION_LOG_TAG, "action=type_text ok=${writeResult.first} reason=${writeResult.second ?: "none"}")
                    }
                    emitActionResult(writeResult.first, writeResult.second)
                    if (writeResult.first) {
                        needsPostActionInspect = true
                    }
                }
            }
        } finally {
            SaathiSessionState.inFlightAutoAction.set(false)
            SaathiSessionState.setActiveActionLabel(null)
            pushActorStateToOverlay()
            val capturedDuringAction = pendingPostActionObservation
            pendingPostActionObservation = null
            val shouldInspect = needsPostActionInspect || pendingInspectAfterAction
            pendingInspectAfterAction = false
            if (capturedDuringAction != null) {
                if (capturedDuringAction.semanticHash != SaathiSessionState.lastSentUniversalHash) {
                    overlayManager?.clearHighlight()
                    val sent = SaathiSessionState.send(capturedDuringAction.observation)
                    if (sent) {
                        SaathiSessionState.lastSentUniversalHash = capturedDuringAction.semanticHash
                    } else {
                        scheduleInspection(delayMs = 0L)
                    }
                }
            } else if (shouldInspect) {
                if (needsPostActionInspect) {
                    SaathiSessionState.lastObservedUniversalHash = null
                    SaathiSessionState.lastSentUniversalHash = null
                    SaathiSessionState.lastUniversalLayoutHash = null
                }
                val settleDelayMs = if (actionMsg.action == ActionKind.TYPE_TEXT) 140L else 80L
                scheduleInspection(delayMs = settleDelayMs)
            }
        }
    }

    private fun launchSafeAppByName(rawAppName: String): Boolean {
        val key = rawAppName.trim().lowercase()
        if (key in setOf("play store", "google play", "playstore", "google play store")) {
            val playIntent = packageManager.getLaunchIntentForPackage("com.android.vending")
            if (playIntent != null) {
                return try {
                    startActivity(playIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                    true
                } catch (_: RuntimeException) {
                    false
                }
            }
        }
        val settingsAction = when (key) {
            "settings", "system settings", "phone settings" -> Settings.ACTION_SETTINGS
            "bluetooth", "bluetooth settings" -> Settings.ACTION_BLUETOOTH_SETTINGS
            "wifi", "wi-fi", "wi-fi settings", "wifi settings" -> Settings.ACTION_WIFI_SETTINGS
            "display", "display settings" -> Settings.ACTION_DISPLAY_SETTINGS
            "accessibility", "accessibility settings" -> Settings.ACTION_ACCESSIBILITY_SETTINGS
            "sound", "sound settings" -> Settings.ACTION_SOUND_SETTINGS
            else -> null
        }
        if (settingsAction != null) {
            return try {
                startActivity(Intent(settingsAction).addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
                true
            } catch (_: RuntimeException) {
                false
            }
        }

        val launcherIntent = Intent(Intent.ACTION_MAIN).addCategory(Intent.CATEGORY_LAUNCHER)
        val activities = try {
            packageManager.queryIntentActivities(launcherIntent, 0)
        } catch (_: RuntimeException) {
            emptyList()
        }
        val candidates = activities.map { ri ->
            AppNameMatcher.AppCandidate(
                label = ri.loadLabel(packageManager).toString().trim(),
                packageName = ri.activityInfo.packageName,
            )
        }
        val match = AppNameMatcher.findBestMatch(rawAppName, candidates) ?: return false

        val pkg = match.packageName
        if (pkg == packageName) return false
        if (LocalPrivacyGuard.isBankingOrPaymentPackage(pkg) ||
            LocalPrivacyGuard.isPasswordManagerPackage(pkg) ||
            LocalPrivacyGuard.isAuthenticatorPackage(pkg)
        ) {
            return false
        }
        val launchIntent = packageManager.getLaunchIntentForPackage(pkg) ?: return false
        return try {
            startActivity(launchIntent.addFlags(Intent.FLAG_ACTIVITY_NEW_TASK))
            true
        } catch (_: RuntimeException) {
            false
        }
    }

    private fun edgeSafeTapX(bounds: LocalBounds, viewportWidth: Int): Float {
        var cx = (bounds.left + bounds.right) / 2f
        val minSafe = (bounds.left + 8f).coerceAtMost((bounds.right - 1f).coerceAtLeast(bounds.left.toFloat()))
        val maxSafe = (bounds.right - 8f).coerceAtLeast((bounds.left + 1f).coerceAtMost(bounds.right.toFloat()))
        if (bounds.right >= viewportWidth - 4 && bounds.left <= viewportWidth - 64) {
            cx = minOf(cx, (viewportWidth - 48).toFloat()).coerceIn(minSafe, maxSafe)
        } else if (bounds.left <= 4 && bounds.right >= 64) {
            cx = maxOf(cx, 48f).coerceIn(minSafe, maxSafe)
        }
        return cx
    }

    private fun clickNodeAtBounds(
        target: LocalBounds,
        viewportWidth: Int,
        viewportHeight: Int,
    ): Boolean {
        val root = findBestActiveRootNode() ?: return false
        return try {
            val match = findBestNodeMatchingBounds(root, target, requireEditable = false)
                ?: return false
            if (match.isPassword) return false
            val targetArea = ((target.right - target.left).coerceAtLeast(1).toLong()) *
                ((target.bottom - target.top).coerceAtLeast(1).toLong())
            val maxContainerHeight = (viewportHeight * 0.65f).toInt().coerceAtLeast(1)
            val maxAllowedArea = (targetArea * 5L).coerceAtLeast(1L)
            val currRect = Rect()
            var curr: AccessibilityNodeInfo? = match
            var hops = 0
            while (curr != null && hops < 4) {
                if (curr.isEnabled && curr.isClickable) {
                    curr.getBoundsInScreen(currRect)
                    val currArea = currRect.width().coerceAtLeast(1).toLong() *
                        currRect.height().coerceAtLeast(1).toLong()
                    val oversized = currRect.height() > maxContainerHeight ||
                        (currRect.width() >= viewportWidth && currRect.height() > maxContainerHeight / 2) ||
                        currArea > maxAllowedArea
                    if (!oversized && curr.performAction(AccessibilityNodeInfo.ACTION_CLICK)) {
                        return true
                    }
                }
                curr = curr.parent
                hops += 1
            }
            false
        } catch (_: RuntimeException) {
            false
        } finally {
            recycleSafely(root)
        }
    }

    private fun performScrollableNodeAction(forward: Boolean): Boolean {
        val root = findBestActiveWindowRoot()?.root ?: return false
        val targetActionId = if (forward) {
            AccessibilityNodeInfo.ACTION_SCROLL_FORWARD
        } else {
            AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
        }
        return try {
            var bestNode: AccessibilityNodeInfo? = null
            var bestArea = 0L
            val rect = Rect()
            val stack = ArrayDeque<AccessibilityNodeInfo>()
            stack.addLast(root)
            var visited = 0
            while (stack.isNotEmpty() && visited < 400) {
                val node = stack.removeLast()
                visited += 1
                if (!node.isVisibleToUser || !node.isEnabled || node.isPassword) {
                    if (node !== root) recycleSafely(node)
                    continue
                }
                val supportsScroll = node.isScrollable ||
                    node.actionList.any { it.id == targetActionId }
                if (supportsScroll) {
                    node.getBoundsInScreen(rect)
                    val area = rect.width().coerceAtLeast(0).toLong() *
                        rect.height().coerceAtLeast(0).toLong()
                    if (area > bestArea) {
                        if (bestNode != null && bestNode !== root) recycleSafely(bestNode)
                        bestNode = node
                        bestArea = area
                    }
                }
                val childCount = node.childCount.coerceAtMost(64)
                for (i in 0 until childCount) {
                    node.getChild(i)?.let { stack.addLast(it) }
                }
                if (node !== root && node !== bestNode) {
                    recycleSafely(node)
                }
            }
            bestNode?.performAction(targetActionId) == true
        } catch (_: RuntimeException) {
            false
        } finally {
            recycleSafely(root)
        }
    }

    private fun setTextOnUniqueEditableNodeAtBounds(
        target: LocalBounds,
        text: String,
        submit: Boolean = false,
    ): Pair<Boolean, String?> {
        val root = findBestActiveRootNode() ?: return false to "element_not_found"
        var uniqueNodeToRecycle: AccessibilityNodeInfo? = null
        return try {
            when (val matchResult = findUniqueEditableNodeAtBounds(root, target)) {
                EditableMatchResult.NotFound -> false to "element_not_found"
                EditableMatchResult.Ambiguous -> false to "ambiguous_target"
                is EditableMatchResult.Unique -> {
                    val match = matchResult.item
                    if (match !== root) {
                        uniqueNodeToRecycle = match
                    }
                    if (match.isPassword) return false to "privacy_blocked"
                    match.performAction(AccessibilityNodeInfo.ACTION_FOCUS)
                    match.performAction(AccessibilityNodeInfo.ACTION_CLICK)
                    val args = Bundle().apply {
                        putCharSequence(AccessibilityNodeInfo.ACTION_ARGUMENT_SET_TEXT_CHARSEQUENCE, text)
                    }
                    val setOk = match.performAction(AccessibilityNodeInfo.ACTION_SET_TEXT, args)
                    if (setOk && submit && Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                        match.performAction(AccessibilityNodeInfo.AccessibilityAction.ACTION_IME_ENTER.id)
                    }
                    if (setOk) true to null else false to "type_failed"
                }
            }
        } catch (_: RuntimeException) {
            false to "type_failed"
        } finally {
            uniqueNodeToRecycle?.let { recycleSafely(it) }
            recycleSafely(root)
        }
    }

    private fun findUniqueEditableNodeAtBounds(
        root: AccessibilityNodeInfo,
        target: LocalBounds,
    ): EditableMatchResult<AccessibilityNodeInfo> {
        val candidates = mutableListOf<EditableTargetMatcher.Candidate<AccessibilityNodeInfo>>()
        val collectedNodes = mutableListOf<AccessibilityNodeInfo>()
        val rect = Rect()
        val stack = ArrayDeque<AccessibilityNodeInfo>()
        stack.addLast(root)
        var visited = 0

        while (stack.isNotEmpty() && visited < 400) {
            val node = stack.removeLast()
            visited += 1
            if (node.isEditable && !node.isPassword) {
                node.getBoundsInScreen(rect)
                candidates.add(
                    EditableTargetMatcher.Candidate(
                        item = node,
                        bounds = LocalBounds(rect.left, rect.top, rect.right, rect.bottom),
                        visible = node.isVisibleToUser,
                        enabled = node.isEnabled,
                        editable = node.isEditable,
                        password = node.isPassword,
                    )
                )
                collectedNodes.add(node)
            }
            val childCount = node.childCount.coerceAtMost(64)
            for (i in 0 until childCount) {
                node.getChild(i)?.let { stack.addLast(it) }
            }
            if (node !== root && node !in collectedNodes) {
                recycleSafely(node)
            }
        }

        val result = EditableTargetMatcher.findUnique(candidates, target)
        val keep = (result as? EditableMatchResult.Unique)?.item
        for (node in collectedNodes) {
            if (node !== root && node !== keep) {
                recycleSafely(node)
            }
        }
        return result
    }

    private fun findBestNodeMatchingBounds(
        root: AccessibilityNodeInfo,
        target: LocalBounds,
        requireEditable: Boolean,
    ): AccessibilityNodeInfo? {
        val tcx = (target.left + target.right) / 2
        val tcy = (target.top + target.bottom) / 2
        var bestNode: AccessibilityNodeInfo? = null
        var bestScore = Int.MAX_VALUE
        val rect = Rect()
        val stack = ArrayDeque<AccessibilityNodeInfo>()
        stack.addLast(root)
        var visited = 0

        while (stack.isNotEmpty() && visited < 400) {
            val node = stack.removeLast()
            visited += 1
            if (!node.isVisibleToUser || !node.isEnabled || node.isPassword) {
                if (node !== root) recycleSafely(node)
                continue
            }
            if (!requireEditable || node.isEditable) {
                node.getBoundsInScreen(rect)
                if (rect.width() > 0 && rect.height() > 0) {
                    val dist = abs(rect.left - target.left) +
                        abs(rect.top - target.top) +
                        abs(rect.right - target.right) +
                        abs(rect.bottom - target.bottom)
                    val containsCenter = rect.contains(tcx, tcy)
                    val score = if (containsCenter) dist else dist + 1000
                    if (score < bestScore && (dist <= 160 || containsCenter)) {
                        if (bestNode != null && bestNode !== root) recycleSafely(bestNode)
                        bestNode = node
                        bestScore = score
                    }
                }
            }
            val childCount = node.childCount.coerceAtMost(64)
            for (i in 0 until childCount) {
                node.getChild(i)?.let { stack.addLast(it) }
            }
            if (node !== root && node !== bestNode) {
                recycleSafely(node)
            }
        }
        return bestNode
    }

    private fun hasGestureCapability(): Boolean {
        val caps = serviceInfo?.capabilities ?: 0
        return (caps and AccessibilityServiceInfo.CAPABILITY_CAN_PERFORM_GESTURES) != 0
    }

    private suspend fun <T> withOverlayPassThrough(block: suspend () -> T): T =
        touchPassThroughGate.run(block)

    private suspend fun dispatchTapGesture(
        x: Float,
        y: Float,
        viewportWidth: Int,
        viewportHeight: Int,
        durationMs: Long = 60L,
    ): Pair<Boolean, String?> {
        if (!hasGestureCapability()) return false to "gesture_capability_missing"
        val maxX = (viewportWidth - 1).coerceAtLeast(1).toFloat()
        val maxY = (viewportHeight - 1).coerceAtLeast(1).toFloat()
        val safeX = x.coerceIn(1f, maxX)
        val safeY = y.coerceIn(1f, maxY)
        val result = withTimeoutOrNull((durationMs + 2500L).coerceAtLeast(2500L)) {
            suspendCancellableCoroutine<Pair<Boolean, String?>> { cont ->
                val path = Path().apply {
                    moveTo(safeX, safeY)
                }
                val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs.coerceIn(40L, 1200L))
                val gesture = GestureDescription.Builder().addStroke(stroke).build()
                val accepted = try {
                    dispatchGesture(
                        gesture,
                        object : GestureResultCallback() {
                            override fun onCompleted(gestureDescription: GestureDescription?) {
                                if (cont.isActive) cont.resume(true to null)
                            }

                            override fun onCancelled(gestureDescription: GestureDescription?) {
                                if (cont.isActive) cont.resume(false to "gesture_cancelled")
                            }
                        },
                        Handler(Looper.getMainLooper()),
                    )
                } catch (_: RuntimeException) {
                    false
                }
                if (!accepted && cont.isActive) {
                    cont.resume(false to "gesture_not_accepted")
                }
            }
        }
        return result ?: (false to "gesture_timeout")
    }

    private fun findLargestScrollableBounds(): Rect? {
        val root = findBestActiveWindowRoot()?.root ?: return null
        return try {
            var bestRect: Rect? = null
            var bestArea = 0L
            val rect = Rect()
            val stack = ArrayDeque<AccessibilityNodeInfo>()
            stack.addLast(root)
            var visited = 0
            while (stack.isNotEmpty() && visited < 400) {
                val node = stack.removeLast()
                visited += 1
                if (!node.isVisibleToUser || !node.isEnabled || node.isPassword) {
                    if (node !== root) recycleSafely(node)
                    continue
                }
                val supportsScroll = node.isScrollable ||
                    node.actionList.any {
                        it.id == AccessibilityNodeInfo.ACTION_SCROLL_FORWARD ||
                            it.id == AccessibilityNodeInfo.ACTION_SCROLL_BACKWARD
                    }
                if (supportsScroll) {
                    node.getBoundsInScreen(rect)
                    if (rect.width() >= 200 && rect.height() >= 200) {
                        val area = rect.width().toLong() * rect.height().toLong()
                        if (area > bestArea) {
                            bestArea = area
                            bestRect = Rect(rect)
                        }
                    }
                }
                val childCount = node.childCount.coerceAtMost(64)
                for (i in 0 until childCount) {
                    node.getChild(i)?.let { stack.addLast(it) }
                }
                if (node !== root) recycleSafely(node)
            }
            bestRect
        } catch (_: RuntimeException) {
            null
        } finally {
            recycleSafely(root)
        }
    }

    private fun quickVisibleTreeSignature(): Int {
        val root = findBestActiveWindowRoot()?.root ?: return 0
        return try {
            var sig = 17
            val rect = Rect()
            val stack = ArrayDeque<AccessibilityNodeInfo>()
            stack.addLast(root)
            var visited = 0
            while (stack.isNotEmpty() && visited < 180) {
                val node = stack.removeLast()
                visited += 1
                if (node.isVisibleToUser && !node.isPassword) {
                    node.getBoundsInScreen(rect)
                    sig = 31 * sig + rect.left
                    sig = 31 * sig + rect.top
                    sig = 31 * sig + rect.right
                    sig = 31 * sig + rect.bottom
                    node.text?.let { sig = 31 * sig + it.hashCode() }
                    node.contentDescription?.let { sig = 31 * sig + it.hashCode() }
                }
                val childCount = node.childCount.coerceAtMost(48)
                for (i in 0 until childCount) {
                    node.getChild(i)?.let { stack.addLast(it) }
                }
                if (node !== root) recycleSafely(node)
            }
            if (sig == 0) 1 else sig
        } catch (_: RuntimeException) {
            0
        } finally {
            recycleSafely(root)
        }
    }

    private fun readSliderFractionAtBounds(target: LocalBounds): Float? {
        val root = findBestActiveWindowRoot()?.root ?: return null
        return try {
            val match = findBestNodeMatchingBounds(root, target, requireEditable = false)
                ?: return null
            val range = match.rangeInfo ?: return null
            val span = range.max - range.min
            if (span <= 0f) null else ((range.current - range.min) / span).coerceIn(0f, 1f)
        } catch (_: RuntimeException) {
            null
        } finally {
            recycleSafely(root)
        }
    }

    private fun setSliderProgressOnNode(target: LocalBounds, targetPct: Int): Boolean {
        val root = findBestActiveWindowRoot()?.root ?: return false
        return try {
            val match = findBestNodeMatchingBounds(root, target, requireEditable = false)
                ?: return false
            if (match.isPassword) return false
            val range = match.rangeInfo ?: return false
            val span = range.max - range.min
            if (span <= 0f) return false
            val targetVal = range.min + span * (targetPct.coerceIn(0, 100) / 100f)
            val args = Bundle().apply {
                putFloat(AccessibilityNodeInfo.ACTION_ARGUMENT_PROGRESS_VALUE, targetVal)
            }
            match.performAction(
                AccessibilityNodeInfo.AccessibilityAction.ACTION_SET_PROGRESS.id,
                args,
            )
        } catch (_: RuntimeException) {
            false
        } finally {
            recycleSafely(root)
        }
    }

    private suspend fun dispatchLinearSwipe(
        startX: Float,
        startY: Float,
        endX: Float,
        endY: Float,
        viewportWidth: Int,
        viewportHeight: Int,
        durationMs: Long = 280L,
    ): Pair<Boolean, String?> {
        if (!hasGestureCapability()) return false to "gesture_capability_missing"
        val maxX = (viewportWidth - 1).coerceAtLeast(1).toFloat()
        val maxY = (viewportHeight - 1).coerceAtLeast(1).toFloat()
        val safeStartX = startX.coerceIn(1f, maxX)
        val safeStartY = startY.coerceIn(1f, maxY)
        val safeEndX = endX.coerceIn(1f, maxX)
        val safeEndY = endY.coerceIn(1f, maxY)
        val result = withTimeoutOrNull(2500L) {
            suspendCancellableCoroutine<Pair<Boolean, String?>> { cont ->
                val path = Path().apply {
                    moveTo(safeStartX, safeStartY)
                    lineTo(safeEndX, safeEndY)
                }
                val stroke = GestureDescription.StrokeDescription(path, 0L, durationMs)
                val gesture = GestureDescription.Builder().addStroke(stroke).build()
                val accepted = try {
                    dispatchGesture(
                        gesture,
                        object : GestureResultCallback() {
                            override fun onCompleted(gestureDescription: GestureDescription?) {
                                if (cont.isActive) cont.resume(true to null)
                            }

                            override fun onCancelled(gestureDescription: GestureDescription?) {
                                if (cont.isActive) cont.resume(false to "gesture_cancelled")
                            }
                        },
                        Handler(Looper.getMainLooper()),
                    )
                } catch (_: RuntimeException) {
                    false
                }
                if (!accepted && cont.isActive) {
                    cont.resume(false to "gesture_not_accepted")
                }
            }
        }
        return result ?: (false to "gesture_timeout")
    }

    private fun openHumanIntervention() {
        cancelPendingAutoAction("human_help_requested")
        if (SaathiSessionState.executionMode.value == ExecutionMode.AUTO) {
            handoffAutoToGuide()
        } else {
            val gen = SaathiSessionState.nextPlaybackGen()
            SaathiSessionState.audioInterruptHandler?.invoke(gen)
            SaathiSessionState.screenRepository.bumpGeneration("human_help_requested")
        }
        val intent = Intent(this, com.saathi.app.MainActivity::class.java).apply {
            addFlags(Intent.FLAG_ACTIVITY_NEW_TASK or Intent.FLAG_ACTIVITY_SINGLE_TOP)
            putExtra(com.saathi.app.MainActivity.EXTRA_OPEN_SCREEN, com.saathi.app.MainActivity.SCREEN_ARG_HUMAN_HELP)
        }
        startActivity(intent)
    }

    private fun refreshWindowMetadata() {
        val appWindows = try {
            windows
        } catch (_: RuntimeException) {
            null
        } ?: return
        val candidates = mutableListOf<WindowCandidate>()
        val overlayIds = mutableSetOf<Int>()
        for (win in appWindows) {
            if (win.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) {
                overlayIds.add(win.id)
            }
            val root = try {
                win.root
            } catch (_: RuntimeException) {
                null
            }
            val pkg = try {
                root?.packageName?.toString()
            } catch (_: RuntimeException) {
                null
            }
            root?.let { recycleSafely(it) }
            candidates.add(
                WindowCandidate(
                    windowId = win.id,
                    type = win.type,
                    packageName = pkg,
                    layer = win.layer,
                    isActive = win.isActive,
                    isFocused = win.isFocused,
                    hasRoot = root != null,
                )
            )
        }
        lastSelfOverlayWindowIds = overlayIds
        val selection = ScreenStateRepository.selectTargetWindow(
            candidates = candidates,
            selfPackageName = packageName,
            systemUiPackage = SYSTEM_UI_PACKAGE,
        )
        lastKeyboardVisible = selection.keyboardVisible
        lastImePackages = selection.imePackages
    }

    private data class SelectedWindowRoot(
        val root: AccessibilityNodeInfo,
        val windowId: Int,
        val windowType: Int,
        val keyboardVisible: Boolean,
    )

    private fun findBestActiveWindowRoot(): SelectedWindowRoot? {
        val appWindows = try {
            windows
        } catch (_: RuntimeException) {
            null
        }
        if (!appWindows.isNullOrEmpty()) {
            val candidates = mutableListOf<WindowCandidate>()
            val rootsById = HashMap<Int, AccessibilityNodeInfo>()
            val overlayIds = mutableSetOf<Int>()
            for (win in appWindows) {
                if (win.type == AccessibilityWindowInfo.TYPE_ACCESSIBILITY_OVERLAY) {
                    overlayIds.add(win.id)
                }
                val candRoot = try {
                    win.root
                } catch (_: RuntimeException) {
                    null
                }
                val candPkg = try {
                    candRoot?.packageName?.toString()
                } catch (_: RuntimeException) {
                    null
                }
                if (candRoot != null) {
                    rootsById[win.id] = candRoot
                }
                candidates.add(
                    WindowCandidate(
                        windowId = win.id,
                        type = win.type,
                        packageName = candPkg,
                        layer = win.layer,
                        isActive = win.isActive,
                        isFocused = win.isFocused,
                        hasRoot = candRoot != null,
                    )
                )
            }
            lastSelfOverlayWindowIds = overlayIds
            val selection = ScreenStateRepository.selectTargetWindow(
                candidates = candidates,
                selfPackageName = packageName,
                systemUiPackage = SYSTEM_UI_PACKAGE,
            )
            lastKeyboardVisible = selection.keyboardVisible
            lastImePackages = selection.imePackages

            val chosen = selection.selected
            val chosenId = chosen?.windowId
            val chosenRoot = if (chosenId != null) rootsById.remove(chosenId) else null
            // Recycle every non-selected root immediately so zero nodes leak.
            for (unused in rootsById.values) {
                recycleSafely(unused)
            }
            if (chosenRoot != null && chosenId != null) {
                return SelectedWindowRoot(
                    root = chosenRoot,
                    windowId = chosenId,
                    windowType = chosen.type,
                    keyboardVisible = selection.keyboardVisible,
                )
            }
        }

        val fallback = findBestActiveRootNode() ?: return null
        val fallbackPkg = try {
            fallback.packageName?.toString()
        } catch (_: RuntimeException) {
            null
        }
        if (!fallbackPkg.isNullOrBlank() && fallbackPkg in lastImePackages) {
            recycleSafely(fallback)
            return null
        }
        if (fallbackPkg == packageName && fallback.windowId in lastSelfOverlayWindowIds) {
            recycleSafely(fallback)
            return null
        }
        return SelectedWindowRoot(
            root = fallback,
            windowId = fallback.windowId,
            windowType = AccessibilityWindowInfo.TYPE_APPLICATION,
            keyboardVisible = lastKeyboardVisible,
        )
    }

    private fun findBestActiveRootNode(): AccessibilityNodeInfo? {
        val activeRoot = try {
            rootInActiveWindow
        } catch (_: RuntimeException) {
            null
        }
        val activePkg = try {
            activeRoot?.packageName?.toString()
        } catch (_: RuntimeException) {
            null
        }
        val activeChildCount = try {
            activeRoot?.childCount ?: 0
        } catch (_: RuntimeException) {
            0
        }
        if (activeRoot != null &&
            activeChildCount > 0 &&
            (activePkg != packageName || activeRoot.windowId !in lastSelfOverlayWindowIds) &&
            activePkg != SYSTEM_UI_PACKAGE
        ) {
            return activeRoot
        }

        val appWindows = try {
            windows
        } catch (_: RuntimeException) {
            null
        }
        if (!appWindows.isNullOrEmpty()) {
            var bestRoot: AccessibilityNodeInfo? = null
            var bestChildren = -1
            var bestFocused = false
            var bestIsSelf = true
            for (win in appWindows) {
                if (win.type != AccessibilityWindowInfo.TYPE_APPLICATION) continue
                val candidate = try {
                    win.root
                } catch (_: RuntimeException) {
                    null
                } ?: continue
                val candPkg = try {
                    candidate.packageName?.toString()
                } catch (_: RuntimeException) {
                    null
                }
                if (candPkg == SYSTEM_UI_PACKAGE) {
                    recycleSafely(candidate)
                    continue
                }
                val candChildren = try {
                    candidate.childCount
                } catch (_: RuntimeException) {
                    0
                }
                val candFocused = win.isFocused || win.isActive
                val candIsSelf = candPkg == packageName
                val isBetter = bestRoot == null ||
                    (candFocused && !bestFocused) ||
                    (candFocused == bestFocused && !candIsSelf && bestIsSelf) ||
                    (candFocused == bestFocused && candIsSelf == bestIsSelf && candChildren > bestChildren)
                if (isBetter) {
                    bestRoot?.let { recycleSafely(it) }
                    bestRoot = candidate
                    bestChildren = candChildren
                    bestFocused = candFocused
                    bestIsSelf = candIsSelf
                } else {
                    recycleSafely(candidate)
                }
            }
            if (bestRoot != null && (activeRoot == null || bestChildren > activeChildCount || activePkg == SYSTEM_UI_PACKAGE || (activePkg == packageName && activeRoot.windowId in lastSelfOverlayWindowIds))) {
                activeRoot?.let { recycleSafely(it) }
                return bestRoot
            }
            bestRoot?.let { recycleSafely(it) }
        }
        if (activeRoot != null && activePkg == packageName && activeRoot.windowId in lastSelfOverlayWindowIds) {
            recycleSafely(activeRoot)
            return null
        }
        return activeRoot
    }

    private fun evaluateWindowSecurity(
        windowInfo: AccessibilityWindowInfo?,
        rootNode: AccessibilityNodeInfo?,
        packageName: String?,
        activityName: String?,
    ): WindowSecurityState {
        val dataSensitive = if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.UPSIDE_DOWN_CAKE) {
            try {
                rootNode?.isAccessibilityDataSensitive == true
            } catch (_: RuntimeException) {
                false
            }
        } else {
            false
        }
        val effectivePkg = packageName ?: try {
            windowInfo?.root?.let { r ->
                val p = r.packageName?.toString()
                recycleSafely(r)
                p
            }
        } catch (_: RuntimeException) {
            null
        }
        return WindowSecurityClassifier.classify(
            packageName = effectivePkg,
            activityName = activityName,
            accessibilityDataSensitive = dataSensitive,
            flagSecure = false,
            keyguardLocked = isDeviceLocked(),
            hasRootNode = rootNode != null,
        )
    }

    private fun verifyCurrentWindowIsSafe(): Boolean {
        val rootNode = findBestActiveRootNode()
            ?: return true // No third-party window visible (e.g., user is inside Saathi itself).

        val rootPkg = try {
            rootNode.packageName?.toString()
        } catch (_: RuntimeException) {
            null
        }
        val activity = lastActivityName.takeIf { lastActivityPackage == rootPkg }
        val securityState = evaluateWindowSecurity(
            windowInfo = null,
            rootNode = rootNode,
            packageName = rootPkg,
            activityName = activity,
        )
        val snapshotTree = try {
            snapshotFromNode(rootNode, parent = null, depth = 0, maxDepth = 28)
        } finally {
            recycleSafely(rootNode)
        }

        if (snapshotTree.packageName == packageName) {
            return true
        }

        val verdict = LocalPrivacyGuard.evaluate(
            packageName = snapshotTree.packageName,
            root = snapshotTree,
            isSecureWindow = securityState == WindowSecurityState.KNOWN_SECURE,
            activityName = lastActivityName.takeIf { lastActivityPackage == snapshotTree.packageName },
            windowSecurityState = securityState,
        )
        return !verdict.isBlocked
    }

    private fun schedulePrivacySafeOrbCheck(delayMs: Long = 250L) {
        privacySafeCheckJob?.cancel()
        privacySafeCheckJob = scope.launch {
            delay(delayMs)
            if (!SaathiSessionState.sessionActive.value || !SaathiSessionState.privacyRestricted.value) {
                return@launch
            }
            val safe = !isDeviceLocked() && verifyCurrentWindowIsSafe()
            overlayManager?.updateControlPill(visible = safe, isPaused = true)
            if (safe) {
                pushActorStateToOverlay()
            }
        }
    }

    private fun triggerPrivacyLock(verdict: com.saathi.app.privacy.PrivacyVerdict) {
        debounceJob?.cancel()
        privacySafeCheckJob?.cancel()
        overlayManager?.clearHighlight()
        overlayManager?.updateControlPill(visible = false, isPaused = true)
        if (SaathiSessionState.privacyRestricted.value) {
            return
        }
        if (BuildConfig.DEBUG) {
            Log.i(PRIVACY_LOG_TAG, "locked reason=${verdict.reasonCode}")
        }
        SaathiSessionState.enterPrivacyMode(verdict)
        SaathiSessionState.voicePreviewHandler?.invoke(
            verdict.userMessage,
            SaathiSessionState.locale.value,
            SaathiSessionState.speechRate.value,
        )
    }

    private fun isDeviceLocked(): Boolean {
        val km = getSystemService(Context.KEYGUARD_SERVICE) as? KeyguardManager
        return km?.isKeyguardLocked == true
    }

    private fun enterSmartSleepFromAccessibility() {
        debounceJob?.cancel()
        privacySafeCheckJob?.cancel()
        cancelPendingAutoAction("screen_locked")
        overlayManager?.clearHighlight()
        // Hide overlay strictly while lockscreen is up so it never obscures PIN/biometric entry.
        overlayManager?.updateControlPill(visible = false, isPaused = true)
        SaathiSessionState.enterSmartSleep()
        SaathiSessionState.send(PauseMessage(PauseReason.SCREEN_LOCKED))
        SaathiSessionState.sessionPauseHandler?.invoke(PauseReason.SCREEN_LOCKED)
    }

    private fun restoreSleepingPillIfSafe() {
        if (!SaathiSessionState.sessionActive.value || SaathiSessionState.privacyRestricted.value) {
            return
        }
        val rootNode = try {
            rootInActiveWindow
        } catch (_: RuntimeException) {
            null
        }
        val rootPkg = try {
            rootNode?.packageName?.toString()
        } catch (_: RuntimeException) {
            null
        }
        val activity = lastActivityName.takeIf { lastActivityPackage == rootPkg }
        val securityState = evaluateWindowSecurity(
            windowInfo = null,
            rootNode = rootNode,
            packageName = rootPkg,
            activityName = activity,
        )
        rootNode?.let { recycleSafely(it) }
        if (rootPkg == packageName) {
            overlayManager?.updateControlPill(
                visible = false,
                isPaused = SaathiSessionState.pausedReason.value != null,
            )
            return
        }
        if (!verifyCurrentWindowIsSafe()) {
            val verdict = LocalPrivacyGuard.evaluate(
                packageName = rootPkg,
                root = null,
                isSecureWindow = securityState == WindowSecurityState.KNOWN_SECURE,
                activityName = activity,
                windowSecurityState = securityState,
            )
            if (verdict.isBlocked) {
                triggerPrivacyLock(verdict)
                return
            }
        }
        val isPaused = SaathiSessionState.pausedReason.value != null
        overlayManager?.updateControlPill(visible = true, isPaused = isPaused)
        pushActorStateToOverlay()
    }

    private fun handleImmediatePause(reason: PauseReason) {
        if (reason == PauseReason.SCREEN_LOCKED) {
            enterSmartSleepFromAccessibility()
            return
        }
        debounceJob?.cancel()
        overlayManager?.clearHighlight()
        overlayManager?.updateControlPill(
            visible = reason == PauseReason.USER_PAUSE,
            isPaused = true,
        )
        SaathiSessionState.setPaused(reason)
        SaathiSessionState.send(PauseMessage(reason))
        SaathiSessionState.sessionPauseHandler?.invoke(reason)
    }

    private fun readViewportSize(): Pair<Int, Int> {
        return try {
            val wm = getSystemService(Context.WINDOW_SERVICE) as WindowManager
            if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
                val bounds = wm.currentWindowMetrics.bounds
                bounds.width().coerceAtLeast(1) to bounds.height().coerceAtLeast(1)
            } else {
                val dm = resources.displayMetrics
                dm.widthPixels.coerceAtLeast(1) to dm.heightPixels.coerceAtLeast(1)
            }
        } catch (_: RuntimeException) {
            val dm = resources.displayMetrics
            dm.widthPixels.coerceAtLeast(1) to dm.heightPixels.coerceAtLeast(1)
        }
    }

    private fun resolveAppLabel(pkg: String?): String? {
        if (pkg.isNullOrBlank()) return null
        return try {
            val info = packageManager.getApplicationInfo(pkg, 0)
            packageManager.getApplicationLabel(info).toString().take(64)
        } catch (_: PackageManager.NameNotFoundException) {
            null
        } catch (_: RuntimeException) {
            null
        }
    }

    private fun readCheckedState(node: AccessibilityNodeInfo): Boolean {
        return if (Build.VERSION.SDK_INT >= 36) {
            node.checked == AccessibilityNodeInfo.CHECKED_STATE_TRUE
        } else {
            @Suppress("DEPRECATION")
            node.isChecked
        }
    }

    private fun snapshotFromNode(
        node: AccessibilityNodeInfo,
        parent: ImmutableNodeSnapshot?,
        depth: Int,
        maxDepth: Int,
        remainingNodes: IntArray = intArrayOf(700),
        allowSelfPackage: Boolean = false,
    ): ImmutableNodeSnapshot {
        remainingNodes[0] -= 1
        val rect = Rect()
        node.getBoundsInScreen(rect)
        val children = mutableListOf<NodeSnapshot>()
        val isRedactedField = node.isPassword
        val snapshot = ImmutableNodeSnapshot(
            packageName = node.packageName?.toString(),
            className = node.className?.toString(),
            viewIdResourceName = node.viewIdResourceName,
            text = if (isRedactedField) null else node.text?.toString(),
            contentDescription = if (isRedactedField) null else node.contentDescription?.toString(),
            isEnabled = node.isEnabled,
            isChecked = readCheckedState(node),
            isCheckable = node.isCheckable,
            isSelected = node.isSelected,
            isVisibleToUser = node.isVisibleToUser,
            isClickable = node.isClickable,
            isEditable = node.isEditable,
            isPassword = node.isPassword,
            boundsInScreen = LocalBounds(rect.left, rect.top, rect.right, rect.bottom),
            children = children,
            parent = parent,
        )

        if (remainingNodes[0] > 0 && depth < maxDepth && !node.isPassword && (allowSelfPackage || node.packageName?.toString() != packageName)) {
            val childCount = node.childCount.coerceAtMost(80)
            for (i in 0 until childCount) {
                if (remainingNodes[0] <= 0) break
                val child = node.getChild(i) ?: continue
                try {
                    children.add(
                        snapshotFromNode(
                            child,
                            snapshot,
                            depth + 1,
                            maxDepth,
                            remainingNodes,
                            allowSelfPackage = allowSelfPackage,
                        )
                    )
                } finally {
                    recycleSafely(child)
                }
            }
        }
        return snapshot
    }

    private fun recycleSafely(node: AccessibilityNodeInfo) {
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.TIRAMISU) {
            @Suppress("DEPRECATION")
            try {
                node.recycle()
            } catch (_: IllegalStateException) {
                // Node already recycled.
            }
        }
    }

    private fun registerScreenOffReceiver() {
        if (screenOffReceiverRegistered) return
        val filter = IntentFilter().apply {
            addAction(Intent.ACTION_SCREEN_OFF)
            addAction(Intent.ACTION_USER_PRESENT)
        }
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(screenOffReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver(screenOffReceiver, filter)
        }
        screenOffReceiverRegistered = true
    }

    private fun cleanup() {
        debounceJob?.cancel()
        nullRootRetryJob?.cancel()
        nullRootRetryCount = 0
        pendingInspectAfterAction = false
        pendingPostActionObservation = null
        lastEventElapsedRealtimeMs = 0L
        lastMeasuredEventElapsedMs = 0L
        inspectionCoalescer.reset()
        emptyFallbackJob?.cancel()
        privacySafeCheckJob?.cancel()
        actionDedupeTracker.clear()
        cancelPendingAutoAction("service_destroyed")
        overlayManager?.removeAll()
        overlayManager = null
        SaathiSessionState.setAccessibilityEnabled(false)
        SaathiSessionState.setInClockForeground(false)
        SaathiSessionState.highlightRenderer = null
        SaathiSessionState.highlightClearer = null
        SaathiSessionState.actionExecutor = null
        SaathiSessionState.cancelPendingActionsHandler = null
        SaathiSessionState.resetActionDedupeHandler = null
        SaathiSessionState.autoInterruptHandoffHandler = null
        SaathiSessionState.forceInspectHandler = null
        SaathiSessionState.safeResumeVerifier = null
        if (screenOffReceiverRegistered) {
            try {
                unregisterReceiver(screenOffReceiver)
            } catch (_: IllegalArgumentException) {
                // Already unregistered.
            }
            screenOffReceiverRegistered = false
        }
        scope.cancel()
    }

    private data class ImmutableNodeSnapshot(
        override val packageName: String?,
        override val className: String?,
        override val viewIdResourceName: String?,
        override val text: String?,
        override val contentDescription: String?,
        override val isEnabled: Boolean,
        override val isChecked: Boolean,
        override val isCheckable: Boolean,
        override val isSelected: Boolean,
        override val isVisibleToUser: Boolean,
        override val isClickable: Boolean,
        override val isEditable: Boolean,
        override val isPassword: Boolean,
        override val boundsInScreen: LocalBounds,
        override val children: List<NodeSnapshot>,
        override val parent: NodeSnapshot?,
    ) : NodeSnapshot

    companion object {
        private const val SYSTEM_UI_PACKAGE = "com.android.systemui"
        private const val ACTION_LOG_TAG = "SaathiAction"
        private const val PRIVACY_LOG_TAG = "SaathiPrivacy"
        private const val MAX_NULL_ROOT_RETRIES = 2
        private const val NULL_ROOT_RETRY_DELAY_MS = 180L
    }
}
