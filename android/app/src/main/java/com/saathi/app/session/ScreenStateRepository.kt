package com.saathi.app.session

import com.saathi.app.accessibility.LocalBounds
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.ScreenObservationMessage
import com.saathi.app.protocol.UiElement
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow

/**
 * Immutable normalized snapshot of the active target application window.
 *
 * Strictly zero live `AccessibilityNodeInfo` references are retained inside a snapshot.
 */
data class ScreenSnapshot(
    val sessionId: String,
    val sessionGeneration: Int,
    val screenRevision: Int,
    val windowId: Int,
    val packageName: String,
    val activityName: String?,
    val capturedAtElapsedRealtime: Long,
    val visibleElements: List<UiElement>,
    val localBoundsMap: Map<String, LocalBounds>,
    val screenWidth: Int,
    val screenHeight: Int,
    val orientation: Int,
    val keyboardVisible: Boolean,
    val semanticFingerprint: String,
    val privacyVerdict: PrivacyVerdict,
    val observation: ScreenObservationMessage,
)

/**
 * Pure JVM-testable descriptor of a window reported by `AccessibilityService.windows`.
 */
data class WindowCandidate(
    val windowId: Int,
    val type: Int,
    val packageName: String?,
    val layer: Int,
    val isActive: Boolean,
    val isFocused: Boolean,
    val hasRoot: Boolean,
)

/**
 * Selection outcome isolating the true target app window from IME/keyboard,
 * Saathi's own overlays, and SystemUI chrome.
 */
data class WindowSelectionResult(
    val selected: WindowCandidate?,
    val keyboardVisible: Boolean,
    val imePackages: Set<String>,
)

/**
 * Privacy-preserving diagnostic metadata (zero raw screen text, coordinates, or PII).
 */
data class DiagnosticsSnapshot(
    val sessionGeneration: Int,
    val screenRevision: Int,
    val observationAgeMs: Long,
    val keyboardVisible: Boolean,
    val snapshotsAccepted: Long,
    val snapshotsRejectedStale: Long,
    val responsesAccepted: Long,
    val responsesRejectedStale: Long,
)

/**
 * Authoritative single source of truth for immutable screen state, session generation,
 * stale-snapshot / out-of-order-response rejection, and observation-source freshness checks.
 */
class ScreenStateRepository {

    private val lock = Any()

    @Volatile
    private var currentSessionId: String = ""

    @Volatile
    private var currentGeneration: Int = 1

    @Volatile
    private var lastAcceptedRequestId: Long = 0L

    @Volatile
    private var snapshotsAccepted: Long = 0L

    @Volatile
    private var snapshotsRejectedStale: Long = 0L

    @Volatile
    private var responsesAccepted: Long = 0L

    @Volatile
    private var responsesRejectedStale: Long = 0L

    @Volatile
    private var lastKeyboardVisible: Boolean = false

    @Volatile
    private var lastGenerationReason: String = "init"

    private val _latestSnapshot = MutableStateFlow<ScreenSnapshot?>(null)
    val latestSnapshot: StateFlow<ScreenSnapshot?> = _latestSnapshot.asStateFlow()

    val sessionGeneration: Int
        get() = currentGeneration

    val latestAcceptedRequestId: Long
        get() = lastAcceptedRequestId

    val generationReason: String
        get() = lastGenerationReason

    fun startNewSession(sessionId: String) {
        synchronized(lock) {
            currentSessionId = sessionId
            currentGeneration += 1
            lastGenerationReason = "session_start"
            lastAcceptedRequestId = 0L
            lastKeyboardVisible = false
            _latestSnapshot.value = null
        }
    }

    fun bumpGeneration(reason: String): Int {
        synchronized(lock) {
            currentGeneration += 1
            lastGenerationReason = reason
            lastAcceptedRequestId = 0L
            return currentGeneration
        }
    }

    fun currentSessionId(): String = currentSessionId

    /**
     * Publishes an immutable [ScreenSnapshot], rejecting stale timestamps or regressed
     * screen revisions within the same session generation.
     */
    fun publish(snapshot: ScreenSnapshot): Boolean {
        synchronized(lock) {
            if (snapshot.sessionGeneration < currentGeneration) {
                snapshotsRejectedStale += 1L
                return false
            }
            val current = _latestSnapshot.value
            if (current != null && snapshot.sessionGeneration == current.sessionGeneration) {
                if (snapshot.capturedAtElapsedRealtime < current.capturedAtElapsedRealtime) {
                    snapshotsRejectedStale += 1L
                    return false
                }
                if (snapshot.screenRevision < current.screenRevision) {
                    snapshotsRejectedStale += 1L
                    return false
                }
            }
            if (snapshot.sessionGeneration > currentGeneration) {
                currentGeneration = snapshot.sessionGeneration
                lastAcceptedRequestId = 0L
            }
            lastKeyboardVisible = snapshot.keyboardVisible
            _latestSnapshot.value = snapshot
            snapshotsAccepted += 1L
            return true
        }
    }

    /**
     * Atomically updates local bounds (and optionally element metadata) for an already-committed
     * revision during a geometry-only relayout. Never advances `screenRevision` or stamps an
     * uncommitted `candidateRev`.
     */
    fun updateBoundsForCommittedRevision(
        committedRev: Int,
        windowId: Int,
        updatedBoundsMap: Map<String, LocalBounds>,
        updatedObservation: ScreenObservationMessage? = null,
    ): Boolean {
        synchronized(lock) {
            val current = _latestSnapshot.value ?: return false
            if (current.sessionGeneration != currentGeneration) return false
            if (current.screenRevision != committedRev) return false
            if (current.windowId != windowId) return false
            val committedObs = updatedObservation?.copy(screenVersion = committedRev) ?: current.observation
            _latestSnapshot.value = current.copy(
                localBoundsMap = updatedBoundsMap.toMap(),
                visibleElements = committedObs.elements,
                observation = committedObs,
            )
            return true
        }
    }

    /**
     * Validates that a model response matches the current session generation, exact current
     * screen revision, and has not arrived out of order behind a newer accepted request.
     */
    fun validateResponse(
        sessionGeneration: Int,
        screenRevision: Int,
        requestId: Long,
    ): Boolean {
        synchronized(lock) {
            val current = _latestSnapshot.value
            val valid = sessionGeneration == currentGeneration &&
                current != null &&
                screenRevision == current.screenRevision &&
                requestId >= lastAcceptedRequestId
            if (!valid) {
                responsesRejectedStale += 1L
                return false
            }
            lastAcceptedRequestId = requestId
            responsesAccepted += 1L
            return true
        }
    }

    fun diagnosticsSnapshot(nowElapsedRealtime: Long): DiagnosticsSnapshot {
        synchronized(lock) {
            val current = _latestSnapshot.value
            val ageMs = if (current != null && nowElapsedRealtime >= current.capturedAtElapsedRealtime) {
                nowElapsedRealtime - current.capturedAtElapsedRealtime
            } else {
                -1L
            }
            return DiagnosticsSnapshot(
                sessionGeneration = currentGeneration,
                screenRevision = current?.screenRevision ?: 0,
                observationAgeMs = ageMs,
                keyboardVisible = current?.keyboardVisible ?: lastKeyboardVisible,
                snapshotsAccepted = snapshotsAccepted,
                snapshotsRejectedStale = snapshotsRejectedStale,
                responsesAccepted = responsesAccepted,
                responsesRejectedStale = responsesRejectedStale,
            )
        }
    }

    fun clear() {
        synchronized(lock) {
            lastAcceptedRequestId = 0L
            lastKeyboardVisible = false
            _latestSnapshot.value = null
        }
    }

    companion object {
        // Mirror android.view.accessibility.AccessibilityWindowInfo constants so unit tests run on pure JVM.
        const val WINDOW_TYPE_APPLICATION = 1
        const val WINDOW_TYPE_INPUT_METHOD = 2
        const val WINDOW_TYPE_SYSTEM = 3
        const val WINDOW_TYPE_ACCESSIBILITY_OVERLAY = 4

        /**
         * Rejects incompatible combinations such as an older screenshot paired with a newer
         * accessibility snapshot (Test 11).
         */
        fun validateObservationSources(
            accessibilityCapturedAtMs: Long,
            screenshotCapturedAtMs: Long?,
            maxDriftMs: Long = 500L,
        ): Boolean {
            if (screenshotCapturedAtMs == null) return true
            return screenshotCapturedAtMs >= accessibilityCapturedAtMs - maxDriftMs
        }

        /**
         * Picks the active target application window (including dialogs and bottom sheets
         * rendered at higher layers) while ignoring IME/keyboard windows, Saathi's own
         * overlay, and SystemUI chrome.
         */
        fun selectTargetWindow(
            candidates: List<WindowCandidate>,
            selfPackageName: String,
            systemUiPackage: String = "com.android.systemui",
        ): WindowSelectionResult {
            val imePackages = linkedSetOf<String>()
            var keyboardVisible = false
            for (win in candidates) {
                if (win.type == WINDOW_TYPE_INPUT_METHOD) {
                    keyboardVisible = true
                    if (!win.packageName.isNullOrBlank()) {
                        imePackages.add(win.packageName)
                    }
                }
            }

            val eligible = candidates.filter { win ->
                win.hasRoot &&
                    win.type != WINDOW_TYPE_INPUT_METHOD &&
                    win.type != WINDOW_TYPE_ACCESSIBILITY_OVERLAY &&
                    (win.packageName != selfPackageName || win.type == WINDOW_TYPE_APPLICATION) &&
                    (win.packageName.isNullOrBlank() || win.packageName !in imePackages)
            }

            val nonSystemUiApp = eligible.filter {
                it.type == WINDOW_TYPE_APPLICATION && it.packageName != systemUiPackage
            }
            val pool = when {
                nonSystemUiApp.isNotEmpty() -> nonSystemUiApp
                eligible.any { it.packageName != systemUiPackage } ->
                    eligible.filter { it.packageName != systemUiPackage }
                else -> emptyList()
            }

            val selected = pool.sortedWith(
                compareByDescending<WindowCandidate> { it.isFocused && it.isActive }
                    .thenByDescending { it.isActive }
                    .thenByDescending { it.isFocused }
                    .thenByDescending { it.packageName != selfPackageName }
                    .thenByDescending { it.layer }
            ).firstOrNull()

            return WindowSelectionResult(
                selected = selected,
                keyboardVisible = keyboardVisible,
                imePackages = imePackages,
            )
        }
    }
}

/**
 * Pure JVM-testable coalescing window limiter ensuring rapid `TYPE_WINDOW_CONTENT_CHANGED`
 * bursts can never starve observation past [maxCoalesceWaitMs].
 */
class InspectionCoalescer(
    val maxCoalesceWaitMs: Long = DEFAULT_MAX_COALESCE_WAIT_MS,
) {
    private val lock = Any()
    private var firstPendingAtMs: Long? = null

    fun nextDelayMs(nowMs: Long, requestedDelayMs: Long): Long {
        val safeRequested = requestedDelayMs.coerceIn(0L, maxCoalesceWaitMs)
        synchronized(lock) {
            val first = firstPendingAtMs
            if (first == null) {
                firstPendingAtMs = nowMs
                return safeRequested
            }
            val elapsed = (nowMs - first).coerceAtLeast(0L)
            val remaining = (maxCoalesceWaitMs - elapsed).coerceAtLeast(0L)
            return minOf(safeRequested, remaining)
        }
    }

    fun markStarted() {
        synchronized(lock) {
            firstPendingAtMs = null
        }
    }

    fun reset() {
        synchronized(lock) {
            firstPendingAtMs = null
        }
    }

    companion object {
        const val DEFAULT_MAX_COALESCE_WAIT_MS = 320L
    }
}
