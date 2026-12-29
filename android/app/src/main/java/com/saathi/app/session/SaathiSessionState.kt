package com.saathi.app.session

import android.os.Build
import com.saathi.app.BuildConfig
import com.saathi.app.accessibility.ExtractionResult
import com.saathi.app.accessibility.UniversalExtractionResult
import com.saathi.app.audio.AudioDiagnosticsSnapshot
import com.saathi.app.audio.AudioDiagnosticsTracker
import com.saathi.app.audio.PipelineLatencyTracker
import com.saathi.app.audio.TranscriptStreamMerger
import com.saathi.app.error.SaathiError
import com.saathi.app.error.SaathiErrorCatalog
import com.saathi.app.languages.LanguageRegistry
import com.saathi.app.network.NetworkTransport
import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.privacy.PrivacyVerdict
import com.saathi.app.protocol.AgentGuidanceMessage
import com.saathi.app.protocol.AgentMode
import com.saathi.app.protocol.ClientMessage
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.GoalMessage
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.HintMessage
import com.saathi.app.protocol.PauseReason
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.PrivacyStateMessage
import com.saathi.app.protocol.SessionPhase
import com.saathi.app.protocol.SessionStatus
import com.saathi.app.protocol.TaskCompletedMessage
import com.saathi.app.protocol.TranscriptMessage
import com.saathi.app.protocol.TranscriptRole
import kotlinx.coroutines.flow.MutableStateFlow
import kotlinx.coroutines.flow.StateFlow
import kotlinx.coroutines.flow.asStateFlow
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger

/**
 * In-process state coordinator linking MainActivity, SaathiMicrophoneService,
 * SaathiAccessibilityService, and HighlightOverlayManager without static Activity leaks.
 *
 * Keeps ALL existing Protocol v1 properties/methods backward-compatible while exposing
 * Protocol v2 14-state lifecycle, typed errors, privacy mode, adaptive guidance,
 * completion state, network status, and voice configuration.
 */
object SaathiSessionState {
    /** Authoritative client-side 14-state lifecycle machine. */
    val stateMachine = SessionStateMachine()
    val sessionPhase: StateFlow<SessionPhase> = stateMachine.phase

    /** Authoritative immutable screen snapshot & generation repository. */
    val screenRepository = ScreenStateRepository()

    /** Thread-safe rolling latency telemetry tracker for screen sync, actions, and audio flush. */
    val latencyTracker = PipelineLatencyTracker()

    /** Privacy-safe real-time audio synchronization diagnostics (no audio/transcripts/UI text). */
    val audioDiagnosticsTracker = AudioDiagnosticsTracker()
    val audioDiagnostics: StateFlow<AudioDiagnosticsSnapshot> = audioDiagnosticsTracker.flow

    /** Negotiated binary audio framing protocol (0 = legacy raw PCM24k, 1 = SAAT v1 envelope). */
    val audioFrameProtocol = AtomicInteger(0)

    private val _activeNarrationId = MutableStateFlow<String?>(null)
    val activeNarrationId: MutableStateFlow<String?> = _activeNarrationId

    private val assistantTranscriptMerger = TranscriptStreamMerger()
    private val userTranscriptMerger = TranscriptStreamMerger()

    private val _sessionActive = MutableStateFlow(false)
    val sessionActive: StateFlow<Boolean> = _sessionActive.asStateFlow()

    private val _pausedReason = MutableStateFlow<PauseReason?>(null)
    val pausedReason: StateFlow<PauseReason?> = _pausedReason.asStateFlow()

    private val _status = MutableStateFlow(SessionStatus.DISCONNECTED)
    val status: StateFlow<SessionStatus> = _status.asStateFlow()

    private val _mode = MutableStateFlow(AgentMode.AUTO)
    val mode: StateFlow<AgentMode> = _mode.asStateFlow()

    private val _executionMode = MutableStateFlow(ExecutionMode.GUIDE)
    val executionMode: StateFlow<ExecutionMode> = _executionMode.asStateFlow()

    private val _locale = MutableStateFlow(LanguageRegistry.DEFAULT_LOCALE)
    val locale: StateFlow<String> = _locale.asStateFlow()

    private val _wsUrl = MutableStateFlow(resolveDefaultWsUrl())
    val wsUrl: StateFlow<String> = _wsUrl.asStateFlow()

    private val _voiceId = MutableStateFlow("Fola")
    val voiceId: StateFlow<String> = _voiceId.asStateFlow()

    private val _speechRate = MutableStateFlow(1.0f)
    val speechRate: StateFlow<Float> = _speechRate.asStateFlow()

    fun isEmulatorDevice(): Boolean {
        val fingerprint = Build.FINGERPRINT?.lowercase().orEmpty()
        val product = Build.PRODUCT?.lowercase().orEmpty()
        val model = Build.MODEL?.lowercase().orEmpty()
        return fingerprint.contains("generic") ||
            fingerprint.contains("emulator") ||
            product.contains("sdk_gphone") ||
            model.contains("emulator")
    }

    fun resolveDefaultWsUrl(): String {
        if (BuildConfig.HAS_CUSTOM_WS_URL) {
            return BuildConfig.DEFAULT_WS_URL
        }
        return if (isEmulatorDevice()) {
            BuildConfig.DEFAULT_WS_URL
        } else {
            "ws://127.0.0.1:8080/ws"
        }
    }

    private val _accessibilityEnabled = MutableStateFlow(false)
    val accessibilityEnabled: StateFlow<Boolean> = _accessibilityEnabled.asStateFlow()

    private val _micPermissionGranted = MutableStateFlow(false)
    val micPermissionGranted: StateFlow<Boolean> = _micPermissionGranted.asStateFlow()

    private val _inClockForeground = MutableStateFlow(false)
    val inClockForeground: StateFlow<Boolean> = _inClockForeground.asStateFlow()

    private val _latestHint = MutableStateFlow<HintMessage?>(null)
    val latestHint: StateFlow<HintMessage?> = _latestHint.asStateFlow()

    private val _latestGoal = MutableStateFlow<GoalMessage?>(null)
    val latestGoal: StateFlow<GoalMessage?> = _latestGoal.asStateFlow()

    private val _latestTranscript = MutableStateFlow<TranscriptMessage?>(null)
    val latestTranscript: StateFlow<TranscriptMessage?> = _latestTranscript.asStateFlow()

    private val _latestError = MutableStateFlow<String?>(null)
    val latestError: StateFlow<String?> = _latestError.asStateFlow()

    private val _typedError = MutableStateFlow<SaathiError?>(null)
    val typedError: StateFlow<SaathiError?> = _typedError.asStateFlow()

    private val _reconnectingAttempt = MutableStateFlow(0)
    val reconnectingAttempt: StateFlow<Int> = _reconnectingAttempt.asStateFlow()

    // Protocol v2 privacy & universal guidance state
    private val _privacyRestricted = MutableStateFlow(false)
    val privacyRestricted: StateFlow<Boolean> = _privacyRestricted.asStateFlow()

    private val _privacyReason = MutableStateFlow<String?>(null)
    val privacyReason: StateFlow<String?> = _privacyReason.asStateFlow()

    private val _privacyUserMessage = MutableStateFlow<String?>(null)
    val privacyUserMessage: StateFlow<String?> = _privacyUserMessage.asStateFlow()

    private val _micMutedForPrivacy = MutableStateFlow(false)
    val micMutedForPrivacy: StateFlow<Boolean> = _micMutedForPrivacy.asStateFlow()

    private val _latestGuidance = MutableStateFlow<AgentGuidanceMessage?>(null)
    val latestGuidance: StateFlow<AgentGuidanceMessage?> = _latestGuidance.asStateFlow()

    private val _latestCompletion = MutableStateFlow<TaskCompletedMessage?>(null)
    val latestCompletion: StateFlow<TaskCompletedMessage?> = _latestCompletion.asStateFlow()

    private val _networkOnline = MutableStateFlow(true)
    val networkOnline: StateFlow<Boolean> = _networkOnline.asStateFlow()

    private val _networkTransport = MutableStateFlow(NetworkTransport.NONE)
    val networkTransport: StateFlow<NetworkTransport> = _networkTransport.asStateFlow()

    private val _activeTaskIntent = MutableStateFlow<String?>(null)
    val activeTaskIntent: StateFlow<String?> = _activeTaskIntent.asStateFlow()

    private val _activeActionLabel = MutableStateFlow<String?>(null)
    val activeActionLabel: StateFlow<String?> = _activeActionLabel.asStateFlow()

    private val _handoffBannerText = MutableStateFlow<String?>(null)
    val handoffBannerText: StateFlow<String?> = _handoffBannerText.asStateFlow()

    val inFlightAutoAction = AtomicBoolean(false)
    val hadUncertainActionOnDisconnect = AtomicBoolean(false)

    val screenRev = AtomicInteger(0)
    val goalRev = AtomicInteger(0)
    val guidanceRev = AtomicInteger(0)
    val playbackGen = AtomicInteger(0)

    @Volatile
    var latestExtraction: ExtractionResult? = null

    @Volatile
    var latestUniversalExtraction: UniversalExtractionResult? = null

    private val extractionHistoryLock = Any()
    private val recentUniversalExtractions = object : LinkedHashMap<Int, UniversalExtractionResult>(4, 0.75f, true) {
        override fun removeEldestEntry(eldest: MutableMap.MutableEntry<Int, UniversalExtractionResult>?): Boolean {
            return size > 3
        }
    }

    fun recordUniversalExtraction(result: UniversalExtractionResult) {
        latestUniversalExtraction = result
        synchronized(extractionHistoryLock) {
            recentUniversalExtractions[result.observation.screenVersion] = result
        }
    }

    fun findUniversalExtraction(screenVersion: Int): UniversalExtractionResult? {
        synchronized(extractionHistoryLock) {
            return recentUniversalExtractions[screenVersion]
        }
    }

    private fun clearUniversalExtractions() {
        latestUniversalExtraction = null
        synchronized(extractionHistoryLock) {
            recentUniversalExtractions.clear()
        }
    }

    @Volatile
    var lastSnapshotHash: String? = null

    @Volatile
    var lastObservedUniversalHash: String? = null

    @Volatile
    var lastSentUniversalHash: String? = null

    @Volatile
    var lastUniversalLayoutHash: String? = null

    /** True while Protocol v2 universal observations own screen guidance (suppresses duplicate v1 Clock controls). */
    @Volatile
    var v2ProtocolActive: Boolean = true

    @Volatile
    var messageSender: ((ClientMessage) -> Boolean)? = null

    @Volatile
    var highlightRenderer: ((HighlightMessage) -> Unit)? = null

    @Volatile
    var highlightClearer: ((String) -> Unit)? = null

    @Volatile
    var actionExecutor: ((PerformActionMessage) -> Unit)? = null

    @Volatile
    var cancelPendingActionsHandler: ((String) -> Unit)? = null

    @Volatile
    var resetActionDedupeHandler: (() -> Unit)? = null

    @Volatile
    var autoInterruptHandoffHandler: (() -> Unit)? = null

    @Volatile
    var audioInterruptHandler: ((Int) -> Unit)? = null

    @Volatile
    var sessionPauseHandler: ((PauseReason) -> Unit)? = null

    @Volatile
    var sessionStopHandler: ((String) -> Unit)? = null

    @Volatile
    var sessionResumeHandler: (() -> Unit)? = null

    @Volatile
    var forceInspectHandler: (() -> Unit)? = null

    /** Called by AccessibilityService to verify the current screen is safe before exiting Privacy Mode. */
    @Volatile
    var safeResumeVerifier: (() -> Boolean)? = null

    /** Wired by SaathiMicrophoneService to preview a selected voice preset via TTS. */
    @Volatile
    var voicePreviewHandler: ((text: String, locale: String, speechRate: Float) -> Unit)? = null

    fun setWsUrl(url: String) {
        _wsUrl.value = url.trim()
    }

    fun setLocale(newLocale: String) {
        _locale.value = LanguageRegistry.byLocale(newLocale).locale
    }

    fun setExecutionMode(newMode: ExecutionMode) {
        _executionMode.value = newMode
    }

    fun setActiveTaskIntent(intent: String?) {
        val cleaned = intent?.trim()?.take(400).orEmpty()
        if (cleaned.isEmpty() || LocalPrivacyGuard.isSensitiveText(cleaned)) {
            if (intent == null) {
                _activeTaskIntent.value = null
            }
            return
        }
        _activeTaskIntent.value = cleaned
    }

    fun setActiveActionLabel(label: String?) {
        _activeActionLabel.value = label?.trim()?.take(48)?.ifBlank { null }
    }

    fun setHandoffBannerText(text: String?) {
        _handoffBannerText.value = text?.trim()?.take(64)?.ifBlank { null }
    }

    fun setVoiceConfig(voiceId: String, speechRate: Float) {
        _voiceId.value = voiceId.trim().take(64).ifBlank { "Fola" }
        _speechRate.value = if (speechRate.isFinite()) speechRate.coerceIn(0.5f, 2.0f) else 1.0f
    }

    fun setAccessibilityEnabled(enabled: Boolean) {
        _accessibilityEnabled.value = enabled
    }

    fun setMicPermissionGranted(granted: Boolean) {
        _micPermissionGranted.value = granted
    }

    fun setInClockForeground(inClock: Boolean) {
        _inClockForeground.value = inClock
    }

    fun setNetworkState(online: Boolean, transport: NetworkTransport) {
        _networkOnline.value = online
        _networkTransport.value = transport
        if (!online && _sessionActive.value) {
            stateMachine.transition(SessionPhase.OFFLINE, reason = "network_lost")
            _status.value = SessionStatus.DISCONNECTED
            _typedError.value = SaathiErrorCatalog.fromCode("OFFLINE")
            _latestError.value = _typedError.value?.userMessage
        }
    }

    fun transitionPhase(toPhase: SessionPhase, reason: String = ""): Boolean {
        val changed = stateMachine.transition(toPhase, reason = reason)
        if (changed) {
            _status.value = stateMachine.toLegacyStatus()
        }
        return changed
    }

    fun setSessionActive(active: Boolean) {
        _pausedReason.value = null
        _privacyRestricted.value = false
        _privacyReason.value = null
        _privacyUserMessage.value = null
        _micMutedForPrivacy.value = false
        _sessionActive.value = active
        if (active) {
            screenRepository.startNewSession("session_${System.currentTimeMillis()}")
            if (stateMachine.currentPhase == SessionPhase.TERMINATED ||
                stateMachine.currentPhase == SessionPhase.FAILED
            ) {
                stateMachine.reset()
            }
            if (stateMachine.currentPhase == SessionPhase.IDLE) {
                stateMachine.transition(SessionPhase.INITIALIZING, reason = "session_started")
            }
        } else {
            screenRepository.bumpGeneration("session_stopped")
            screenRepository.clear()
            stateMachine.transition(SessionPhase.TERMINATED, reason = "session_stopped")
            stateMachine.reset()
            _status.value = SessionStatus.DISCONNECTED
            _activeTaskIntent.value = null
            _activeActionLabel.value = null
            _handoffBannerText.value = null
            assistantTranscriptMerger.reset()
            userTranscriptMerger.reset()
            audioDiagnosticsTracker.reset()
            audioFrameProtocol.set(0)
            activeNarrationId.value = null
            inFlightAutoAction.set(false)
            hadUncertainActionOnDisconnect.set(false)
            lastSnapshotHash = null
            lastObservedUniversalHash = null
            lastSentUniversalHash = null
            lastUniversalLayoutHash = null
            latestExtraction = null
            clearUniversalExtractions()
            highlightClearer?.invoke("session_stopped")
        }
    }

    fun setPaused(reason: PauseReason?) {
        _pausedReason.value = reason
        if (reason != null) {
            stateMachine.transition(SessionPhase.PAUSED, reason = reason.name.lowercase())
            _status.value = SessionStatus.PAUSED
            val gen = playbackGen.incrementAndGet()
            audioInterruptHandler?.invoke(gen)
            highlightClearer?.invoke(reason.name.lowercase())
        } else if (!_privacyRestricted.value && stateMachine.currentPhase == SessionPhase.PAUSED) {
            stateMachine.transition(SessionPhase.LISTENING, reason = "user_resume")
            _status.value = SessionStatus.LISTENING
        }
    }

    /**
     * Puts an active session into Smart Sleep on screen lock:
     * - cancels pending Auto actions and clears in-flight state,
     * - steps AUTO safely down to GUIDE so nothing auto-taps on unlock,
     * - preserves `sessionActive` and `activeTaskIntent` so the user can resume in 1 tap.
     */
    fun enterSmartSleep() {
        val hadInFlightAction = inFlightAutoAction.getAndSet(false)
        cancelPendingActionsHandler?.invoke("screen_locked")
        _activeActionLabel.value = null
        if (_executionMode.value == ExecutionMode.AUTO && hadInFlightAction) {
            hadUncertainActionOnDisconnect.set(true)
            _executionMode.value = ExecutionMode.GUIDE
        }
        setPaused(PauseReason.SCREEN_LOCKED)
    }

    /**
     * Immediately locks Saathi into Privacy Mode (independent of any LLM or server frame).
     */
    fun enterPrivacyMode(verdict: PrivacyVerdict) {
        if (!verdict.isBlocked) return
        _privacyRestricted.value = true
        _privacyReason.value = verdict.reasonCode
        _privacyUserMessage.value = verdict.userMessage
        _micMutedForPrivacy.value = verdict.muteMic
        _latestError.value = verdict.userMessage
        _typedError.value = SaathiErrorCatalog.fromCode(
            if (verdict.reasonCode.contains("pin") ||
                verdict.reasonCode.contains("otp") ||
                verdict.reasonCode.contains("password")
            ) {
                "PRIVACY_PIN_OTP"
            } else {
                "PRIVACY_BLOCKED"
            },
            overrideMessage = verdict.userMessage,
        )
        lastSnapshotHash = null
        lastObservedUniversalHash = null
        lastSentUniversalHash = null
        lastUniversalLayoutHash = null
        latestExtraction = null
        clearUniversalExtractions()
        screenRepository.bumpGeneration("privacy_lock")
        screenRepository.clear()

        val gen = playbackGen.incrementAndGet()
        audioInterruptHandler?.invoke(gen)
        highlightClearer?.invoke("privacy_${verdict.reasonCode}")
        stateMachine.transition(SessionPhase.PRIVACY_RESTRICTED, reason = verdict.reasonCode)
        _status.value = SessionStatus.PAUSED

        send(
            PrivacyStateMessage(
                active = true,
                reason = verdict.reasonCode,
                micMuted = verdict.muteMic,
                userConfirmedResume = false,
            )
        )
    }

    /**
     * Explicit user confirmation required to exit Privacy Mode.
     * Also verifies the current foreground screen is safe via [safeResumeVerifier] when attached.
     *
     * Returns `true` if Privacy Mode was safely cleared; `false` if the screen is still private.
     */
    fun confirmSafeResume(): Boolean {
        if (!_privacyRestricted.value) {
            sessionResumeHandler?.invoke()
            return true
        }
        val verifier = safeResumeVerifier
        if (verifier != null && !verifier.invoke()) {
            return false
        }
        val previousReason = _privacyReason.value ?: "safe_resume"
        _privacyRestricted.value = false
        _privacyReason.value = null
        _privacyUserMessage.value = null
        _micMutedForPrivacy.value = false
        _pausedReason.value = null
        _typedError.value = null
        _latestError.value = null

        stateMachine.transition(SessionPhase.LISTENING, reason = "user_confirmed_safe_resume")
        _status.value = SessionStatus.LISTENING

        send(
            PrivacyStateMessage(
                active = false,
                reason = previousReason,
                micMuted = false,
                userConfirmedResume = true,
            )
        )
        sessionResumeHandler?.invoke()
        forceInspectHandler?.invoke()
        return true
    }

    fun setStatus(newStatus: SessionStatus) {
        _status.value = newStatus
        if (!_privacyRestricted.value) {
            when (newStatus) {
                SessionStatus.LISTENING -> stateMachine.transition(SessionPhase.LISTENING, reason = "status_listening")
                SessionStatus.THINKING -> stateMachine.transition(SessionPhase.PROCESSING, reason = "status_thinking")
                SessionStatus.SPEAKING -> stateMachine.transition(SessionPhase.SPEAKING, reason = "status_speaking")
                SessionStatus.PAUSED -> stateMachine.transition(SessionPhase.PAUSED, reason = "status_paused")
                SessionStatus.DISCONNECTED -> {
                    if (_sessionActive.value) {
                        val next = if (_networkOnline.value) SessionPhase.RECONNECTING else SessionPhase.OFFLINE
                        stateMachine.transition(next, reason = "status_disconnected")
                    }
                }
            }
        }
    }

    fun setMode(newMode: AgentMode) {
        _mode.value = newMode
    }

    fun setLatestHint(hint: HintMessage?) {
        _latestHint.value = hint
    }

    fun setLatestGoal(goal: GoalMessage?) {
        _latestGoal.value = goal
        if (goal != null) {
            goalRev.set(goal.goalRev)
        }
    }

    fun setLatestTranscript(transcript: TranscriptMessage?) {
        if (transcript == null) {
            assistantTranscriptMerger.reset()
            userTranscriptMerger.reset()
            _latestTranscript.value = null
            return
        }
        val merger = when (transcript.role) {
            TranscriptRole.ASSISTANT -> assistantTranscriptMerger
            TranscriptRole.USER -> userTranscriptMerger
        }
        val merged = merger.ingest(transcript.text, isFinal = transcript.final)
        val current = _latestTranscript.value
        if (!merged.changed &&
            current != null &&
            current.role == transcript.role &&
            current.final == transcript.final &&
            current.text == merged.text
        ) {
            return
        }
        _latestTranscript.value = transcript.copy(text = merged.text)
    }

    fun setLatestGuidance(guidance: AgentGuidanceMessage?) {
        _latestGuidance.value = guidance
        if (guidance != null) {
            guidanceRev.set(guidance.guidanceRev)
            if (guidance.currentGoal.isNotBlank()) {
                setActiveTaskIntent(guidance.currentGoal)
            }
        }
    }

    fun setLatestCompletion(completion: TaskCompletedMessage?) {
        _latestCompletion.value = completion
        if (completion != null && !_privacyRestricted.value) {
            _activeTaskIntent.value = null
            _activeActionLabel.value = null
            _handoffBannerText.value = null
            assistantTranscriptMerger.reset()
            userTranscriptMerger.reset()
            audioDiagnosticsTracker.reset()
            audioFrameProtocol.set(0)
            activeNarrationId.value = null
            inFlightAutoAction.set(false)
            hadUncertainActionOnDisconnect.set(false)
            stateMachine.transition(SessionPhase.WAITING_FOR_USER, reason = "task_completed")
            _status.value = SessionStatus.LISTENING
        }
    }

    fun setLatestError(message: String?) {
        _latestError.value = message
        if (message == null) {
            _typedError.value = null
        }
    }

    fun setTypedError(error: SaathiError?) {
        _typedError.value = error
        _latestError.value = error?.userMessage
    }

    fun setReconnectingAttempt(attempt: Int) {
        _reconnectingAttempt.value = attempt.coerceAtLeast(0)
        if (attempt > 0 && !_privacyRestricted.value && _sessionActive.value) {
            stateMachine.transition(SessionPhase.RECONNECTING, reason = "reconnect_attempt_$attempt")
        }
    }

    fun nextPlaybackGen(): Int = playbackGen.incrementAndGet()

    fun send(message: ClientMessage): Boolean = messageSender?.invoke(message) ?: false

    fun resetRevisions() {
        screenRev.set(0)
        goalRev.set(0)
        guidanceRev.set(0)
        playbackGen.set(0)
        lastSnapshotHash = null
        lastObservedUniversalHash = null
        lastSentUniversalHash = null
        lastUniversalLayoutHash = null
        latestExtraction = null
        clearUniversalExtractions()
        screenRepository.clear()
        _latestHint.value = null
        _latestGoal.value = null
        _latestTranscript.value = null
        assistantTranscriptMerger.reset()
        userTranscriptMerger.reset()
        audioDiagnosticsTracker.reset()
        audioFrameProtocol.set(0)
        activeNarrationId.value = null
        _latestGuidance.value = null
        _latestCompletion.value = null
        _latestError.value = null
        _typedError.value = null
        _reconnectingAttempt.value = 0
        _privacyRestricted.value = false
        _privacyReason.value = null
        _privacyUserMessage.value = null
        _micMutedForPrivacy.value = false
        _activeTaskIntent.value = null
        _activeActionLabel.value = null
        _handoffBannerText.value = null
        inFlightAutoAction.set(false)
        hadUncertainActionOnDisconnect.set(false)
    }
}
