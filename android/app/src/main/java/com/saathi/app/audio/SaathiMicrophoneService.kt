package com.saathi.app.audio

import android.Manifest
import android.annotation.SuppressLint
import android.app.Notification
import android.app.NotificationChannel
import android.app.NotificationManager
import android.app.PendingIntent
import android.app.Service
import android.content.BroadcastReceiver
import android.content.Context
import android.content.Intent
import android.content.IntentFilter
import android.content.pm.PackageManager
import android.content.pm.ServiceInfo
import android.media.AudioAttributes
import android.media.AudioDeviceCallback
import android.media.AudioDeviceInfo
import android.media.AudioFocusRequest
import android.media.AudioFormat
import android.media.AudioManager
import android.media.AudioRecord
import android.media.AudioTrack
import android.media.MediaRecorder
import android.media.audiofx.AcousticEchoCanceler
import android.os.Build
import android.os.Bundle
import android.os.Handler
import android.os.IBinder
import android.os.Looper
import android.os.SystemClock
import android.speech.RecognitionListener
import android.speech.RecognizerIntent
import android.speech.SpeechRecognizer
import android.speech.tts.TextToSpeech
import android.speech.tts.UtteranceProgressListener
import androidx.core.app.NotificationCompat
import androidx.core.app.ServiceCompat
import androidx.core.content.ContextCompat
import com.saathi.app.MainActivity
import com.saathi.app.R
import com.saathi.app.error.SaathiErrorCatalog
import com.saathi.app.languages.LanguageRegistry
import com.saathi.app.network.NetworkMonitor
import com.saathi.app.network.NetworkState
import com.saathi.app.network.SaathiWsClient
import com.saathi.app.privacy.LocalPrivacyGuard
import com.saathi.app.protocol.AUDIO_INPUT_SAMPLE_RATE_HZ
import com.saathi.app.protocol.AUDIO_OUTPUT_SAMPLE_RATE_HZ
import com.saathi.app.protocol.AgentGuidanceMessage
import com.saathi.app.protocol.AgentMode
import com.saathi.app.protocol.ActionResultMessage
import com.saathi.app.protocol.AudioEndMessage
import com.saathi.app.protocol.ClearHighlightMessage
import com.saathi.app.protocol.ClientKind
import com.saathi.app.protocol.ErrorMessage
import com.saathi.app.protocol.ExecutionMode
import com.saathi.app.protocol.ExecutionModeMessage
import com.saathi.app.protocol.GoalMessage
import com.saathi.app.protocol.GoalSpec
import com.saathi.app.protocol.HighlightMessage
import com.saathi.app.protocol.HighlightResultMessage
import com.saathi.app.protocol.HintMessage
import com.saathi.app.protocol.InterruptMessage
import com.saathi.app.protocol.InterruptReason
import com.saathi.app.protocol.PauseMessage
import com.saathi.app.protocol.PauseReason
import com.saathi.app.protocol.PerformActionMessage
import com.saathi.app.protocol.ResumeMessage
import com.saathi.app.protocol.ServerMessage
import com.saathi.app.protocol.SessionPhase
import com.saathi.app.protocol.SessionReadyMessage
import com.saathi.app.protocol.SessionStateMessage
import com.saathi.app.protocol.SessionStatus
import com.saathi.app.protocol.StartMessage
import com.saathi.app.protocol.StateMessage
import com.saathi.app.protocol.StopMessage
import com.saathi.app.protocol.StoppedMessage
import com.saathi.app.protocol.TaskCompletedMessage
import com.saathi.app.protocol.TaskIntentMessage
import com.saathi.app.protocol.TextInputMessage
import com.saathi.app.protocol.TranscriptMessage
import com.saathi.app.protocol.TypedErrorMessage
import com.saathi.app.protocol.VoiceConfigMessage
import com.saathi.app.session.SaathiSessionState
import com.saathi.app.ui.UiPreferences
import kotlinx.coroutines.CoroutineScope
import kotlinx.coroutines.Dispatchers
import kotlinx.coroutines.Job
import kotlinx.coroutines.SupervisorJob
import kotlinx.coroutines.cancel
import kotlinx.coroutines.channels.Channel
import kotlinx.coroutines.delay
import kotlinx.coroutines.flow.collectLatest
import kotlinx.coroutines.isActive
import kotlinx.coroutines.launch
import kotlinx.coroutines.withTimeoutOrNull
import java.util.Collections
import java.util.concurrent.atomic.AtomicBoolean
import java.util.concurrent.atomic.AtomicInteger
import java.util.concurrent.atomic.AtomicLong
import java.util.concurrent.atomic.AtomicReference

/**
 * Android 14/15 foreground microphone service (`foregroundServiceType="microphone"`).
 *
 * Resilience & privacy features:
 * - Audio focus management (pauses on phone calls / transient loss, ducks safely).
 * - Bluetooth SCO / headset disconnect fallback (`AudioDeviceCallback` + `ACTION_AUDIO_BECOMING_NOISY`).
 * - Echo-prevention gating during spoken output (both PCM AudioTrack and TTS), preserving barge-in.
 * - PIN/OTP microphone mute lock honoring `SaathiSessionState.micMutedForPrivacy`.
 * - Voice preview helper via TTS (`previewVoice`).
 * - Real-time `NetworkMonitor` + bounded jittered exponential backoff (`BackoffPolicy`: 1s -> 16s).
 * - Full Protocol v1 + v2 server message handling synced with `SessionStateMachine`.
 * - Never silently restarts microphone capture if `RECORD_AUDIO` permission was revoked.
 */
class SaathiMicrophoneService : Service(), SaathiWsClient.Listener {

    enum class VoiceOwner { NONE, PCM, TTS }

    private val scope = CoroutineScope(SupervisorJob() + Dispatchers.IO)
    private val wsClient = SaathiWsClient(this)
    private val vadGate = VadSilenceGate(rmsThreshold = 150.0, hangoverMs = 1_800L)
    private val jitterBuffer = AdaptiveJitterBuffer(
        targetMinMs = AdaptiveJitterBuffer.DEFAULT_TARGET_MIN_MS,
        targetMaxMs = AdaptiveJitterBuffer.DEFAULT_TARGET_MAX_MS,
        // Gemini Live delivers 2-5s bursts faster than real time; keep startup at
        // 40-100ms while absorbing full spoken turns without blacklisting active speech.
        adaptiveMaxMs = LIVE_BURST_ADAPTIVE_MAX_MS,
        maxWaitForTargetMs = 50L,
        elapsedMsProvider = { SystemClock.elapsedRealtime() },
    )
    private val playbackSignal = Channel<Unit>(capacity = Channel.CONFLATED)
    private val playbackWorkerRunning = AtomicBoolean(false)
    private val playbackGen = AtomicInteger(0)
    private val activeVoiceOwner = AtomicReference(VoiceOwner.NONE)
    private val cancelledNarrationIds: MutableSet<String> = Collections.synchronizedSet(
        object : LinkedHashSet<String>() {
            override fun add(element: String): Boolean {
                val added = super.add(element)
                while (size > MAX_CANCELLED_NARRATION_IDS) {
                    val iter = iterator()
                    if (iter.hasNext()) {
                        iter.next()
                        iter.remove()
                    }
                }
                return added
            }
        }
    )
    private val totalFramesWritten = AtomicLong(0L)
    private val lastGenerationStartElapsedMs = AtomicLong(0L)
    private val firstAudioRecordedForGen = AtomicInteger(-1)
    private val playbackStartRecordedForGen = AtomicInteger(-1)
    private val micRunning = AtomicBoolean(false)
    private val userStopped = AtomicBoolean(false)
    private val reconnectAttempts = AtomicInteger(0)
    private val pendingReconnectInspect = AtomicBoolean(false)
    private val wasDisconnected = AtomicBoolean(false)
    private val isTtsSpeaking = AtomicBoolean(false)
    private val hasAudioFocus = AtomicBoolean(false)
    private val pausedByAudioFocus = AtomicBoolean(false)
    private val ttsReady = AtomicBoolean(false)

    @Volatile
    private var lastAudioWriteElapsedMs: Long = 0L

    @Volatile
    private var currentNarrationCategoryName: String = "NONE"

    @Volatile
    private var currentSourceScreenVersion: Int = 0

    private lateinit var audioManager: AudioManager
    private lateinit var networkMonitor: NetworkMonitor
    private var audioFocusRequest: AudioFocusRequest? = null
    private var audioDeviceCallback: AudioDeviceCallback? = null

    private var audioRecord: AudioRecord? = null
    private var echoCanceler: AcousticEchoCanceler? = null
    private var audioTrack: AudioTrack? = null
    private var micJob: Job? = null
    private var playbackJob: Job? = null
    private var reconnectJob: Job? = null
    private var sleepSocketIdleJob: Job? = null
    private val sleptSocketClosed = AtomicBoolean(false)
    private val authRefreshAttempted = AtomicBoolean(false)
    private var tts: TextToSpeech? = null
    private var speechRecognizer: SpeechRecognizer? = null
    private var activeLocale: String = "te-IN"
    private var activeWsUrl: String = ""
    private var activeAuthToken: String? = null
    private var currentMode: AgentMode = AgentMode.AUTO
    private var screenOffReceiverRegistered = false
    private var noisyReceiverRegistered = false

    private val audioFocusListener = AudioManager.OnAudioFocusChangeListener { focusChange ->
        when (focusChange) {
            AudioManager.AUDIOFOCUS_LOSS,
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT -> {
                hasAudioFocus.set(false)
                if (SaathiSessionState.sessionActive.value && SaathiSessionState.pausedReason.value == null) {
                    pausedByAudioFocus.set(true)
                    stopPcmMicCapture()
                    stopSpeechRecognizer()
                    interruptPlayback(playbackGen.incrementAndGet())
                    SaathiSessionState.transitionPhase(SessionPhase.PAUSED, reason = "audio_focus_lost")
                    SaathiSessionState.setStatus(SessionStatus.PAUSED)
                }
            }
            AudioManager.AUDIOFOCUS_LOSS_TRANSIENT_CAN_DUCK -> {
                audioTrack?.let { track ->
                    try {
                        track.setVolume(DUCK_VOLUME)
                    } catch (_: IllegalStateException) {
                        // Track released.
                    }
                }
            }
            AudioManager.AUDIOFOCUS_GAIN -> {
                hasAudioFocus.set(true)
                audioTrack?.let { track ->
                    try {
                        track.setVolume(1.0f)
                    } catch (_: IllegalStateException) {
                        // Track released.
                    }
                }
                if (pausedByAudioFocus.getAndSet(false) &&
                    SaathiSessionState.sessionActive.value &&
                    SaathiSessionState.pausedReason.value == null &&
                    !SaathiSessionState.privacyRestricted.value &&
                    !SaathiSessionState.micMutedForPrivacy.value &&
                    hasMicPermission()
                ) {
                    SaathiSessionState.transitionPhase(SessionPhase.LISTENING, reason = "audio_focus_regained")
                    SaathiSessionState.setStatus(SessionStatus.LISTENING)
                    startVoicePipelineForMode(currentMode)
                }
            }
        }
    }

    private val screenOffReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            when (intent?.action) {
                Intent.ACTION_SCREEN_OFF -> {
                    if (SaathiSessionState.sessionActive.value && !userStopped.get()) {
                        enterSmartSleep()
                    }
                }
                Intent.ACTION_USER_PRESENT -> {
                    sleepSocketIdleJob?.cancel()
                    sleepSocketIdleJob = null
                }
            }
        }
    }

    private val noisyReceiver = object : BroadcastReceiver() {
        override fun onReceive(context: Context?, intent: Intent?) {
            if (intent?.action == AudioManager.ACTION_AUDIO_BECOMING_NOISY) {
                // Headset / Bluetooth disconnected: stop output immediately instead of blasting speaker.
                interruptPlayback(playbackGen.incrementAndGet())
                SaathiSessionState.setLatestError(
                    SaathiErrorCatalog.fromCode(
                        "CONN_DROPPED",
                        overrideMessage = "Audio output disconnected. Switched safely to paused playback.",
                    ).userMessage
                )
            }
        }
    }

    override fun onBind(intent: Intent?): IBinder? = null

    override fun onCreate() {
        super.onCreate()
        audioManager = getSystemService(Context.AUDIO_SERVICE) as AudioManager
        networkMonitor = NetworkMonitor(this)
        createNotificationChannel()
        registerScreenOffReceiver()
        registerNoisyReceiver()
        registerAudioDeviceCallback()
        initTts()
        startAudioPlaybackLoop()

        networkMonitor.start { previous, current ->
            handleNetworkTransition(previous, current)
        }

        // Immediately mute/stop microphone capture whenever Privacy Mode locks the mic.
        scope.launch {
            SaathiSessionState.micMutedForPrivacy.collectLatest { muted ->
                if (muted) {
                    stopPcmMicCapture()
                    stopSpeechRecognizer()
                    interruptPlayback(playbackGen.incrementAndGet())
                }
            }
        }
        // Keep activeLocale synced with any manual UI or server-driven language switch
        // so reconnects never revert to an outdated locale.
        scope.launch {
            SaathiSessionState.locale.collectLatest { loc ->
                if (loc.isNotBlank()) {
                    activeLocale = loc
                }
            }
        }

        SaathiSessionState.messageSender = { msg -> wsClient.send(msg) }
        SaathiSessionState.audioInterruptHandler = { gen -> interruptPlayback(gen) }
        SaathiSessionState.sessionPauseHandler = { reason -> pauseSession(reason) }
        SaathiSessionState.sessionStopHandler = { reason -> stopSessionAndSelf(reason) }
        SaathiSessionState.sessionResumeHandler = { resumeSession() }
        SaathiSessionState.voicePreviewHandler = { text, locale, rate ->
            previewVoice(text, locale, rate)
        }
    }

    override fun onStartCommand(intent: Intent?, flags: Int, startId: Int): Int {
        when (intent?.action) {
            ACTION_STOP -> {
                stopSessionAndSelf("user_stop")
                return START_NOT_STICKY
            }
            ACTION_PAUSE -> {
                pauseSession(PauseReason.USER_PAUSE)
                return START_NOT_STICKY
            }
            ACTION_RESUME -> {
                if (SaathiSessionState.privacyRestricted.value) {
                    SaathiSessionState.confirmSafeResume()
                } else {
                    resumeSession()
                }
                return START_NOT_STICKY
            }
            ACTION_START -> {
                if (!hasMicPermission()) {
                    val micErr = SaathiErrorCatalog.fromCode("MIC_DENIED")
                    SaathiSessionState.setTypedError(micErr)
                    stopSelf()
                    return START_NOT_STICKY
                }
                val wsUrl = intent.getStringExtra(EXTRA_WS_URL) ?: SaathiSessionState.wsUrl.value
                val incomingAuthToken = intent.getStringExtra(EXTRA_AUTH_TOKEN)
                val incomingLocale = intent.getStringExtra(EXTRA_LOCALE) ?: SaathiSessionState.locale.value
                val voiceId = intent.getStringExtra(EXTRA_VOICE_ID) ?: SaathiSessionState.voiceId.value
                val speechRate = if (intent.hasExtra(EXTRA_SPEECH_RATE)) {
                    intent.getFloatExtra(EXTRA_SPEECH_RATE, SaathiSessionState.speechRate.value)
                } else {
                    SaathiSessionState.speechRate.value
                }
                if (SaathiSessionState.sessionActive.value &&
                    wsClient.isConnected() &&
                    activeWsUrl == wsUrl &&
                    activeAuthToken == incomingAuthToken &&
                    !sleptSocketClosed.get()
                ) {
                    if (SaathiSessionState.voiceId.value != voiceId ||
                        kotlin.math.abs(SaathiSessionState.speechRate.value - speechRate) >= 0.001f
                    ) {
                        SaathiSessionState.setVoiceConfig(voiceId, speechRate)
                    }
                    if (SaathiSessionState.pausedReason.value != null &&
                        !SaathiSessionState.privacyRestricted.value
                    ) {
                        resumeSession()
                    }
                    return START_NOT_STICKY
                }
                userStopped.set(false)
                pausedByAudioFocus.set(false)
                reconnectAttempts.set(0)
                pendingReconnectInspect.set(false)
                reconnectJob?.cancel()
                authRefreshAttempted.set(false)
                sleepSocketIdleJob?.cancel()
                sleepSocketIdleJob = null
                sleptSocketClosed.set(false)
                activeWsUrl = wsUrl
                activeAuthToken = incomingAuthToken
                activeLocale = incomingLocale
                SaathiSessionState.setWsUrl(wsUrl)
                SaathiSessionState.setLocale(activeLocale)
                SaathiSessionState.setVoiceConfig(voiceId, speechRate)

                try {
                    startAsForeground(isPaused = false)
                } catch (_: SecurityException) {
                    val micErr = SaathiErrorCatalog.fromCode("MIC_DENIED")
                    SaathiSessionState.setTypedError(micErr)
                    stopSelf()
                    return START_NOT_STICKY
                }

                SaathiSessionState.resetRevisions()
                cancelledNarrationIds.clear()
                jitterBuffer.reset()
                activeVoiceOwner.set(VoiceOwner.NONE)
                firstAudioRecordedForGen.set(-1)
                playbackStartRecordedForGen.set(-1)
                lastGenerationStartElapsedMs.set(SystemClock.elapsedRealtime())
                currentNarrationCategoryName = "NONE"
                currentSourceScreenVersion = 0
                SaathiSessionState.setPaused(null)
                SaathiSessionState.setSessionActive(true)
                SaathiSessionState.transitionPhase(SessionPhase.CONNECTING, reason = "ws_connect")
                SaathiSessionState.setStatus(SessionStatus.THINKING)

                val net = networkMonitor.readCurrentNetworkState()
                SaathiSessionState.setNetworkState(net.isOnline, net.transport)
                if (!net.isOnline) {
                    val offlineErr = SaathiErrorCatalog.fromCode("OFFLINE")
                    SaathiSessionState.setTypedError(offlineErr)
                    SaathiSessionState.transitionPhase(SessionPhase.OFFLINE, reason = "start_offline")
                    updateNotification(isPaused = true)
                } else {
                    wsClient.connect(wsUrl, authToken = activeAuthToken)
                }
            }
        }
        return START_NOT_STICKY
    }

    /**
     * Public helper to preview the configured voice preset & speech rate via TTS.
     */
    fun previewVoice(text: String, localeTag: String, speechRate: Float = SaathiSessionState.speechRate.value) {
        if (!ttsReady.get() || text.isBlank()) return
        val engine = tts ?: return
        acquireVoiceOwner(VoiceOwner.TTS)
        TtsVoiceMapper.applyToEngine(
            engine = engine,
            localeTag = localeTag,
            voiceId = SaathiSessionState.voiceId.value,
            userSpeechRate = SaathiSessionState.speechRate.value,
        )
        isTtsSpeaking.set(true)
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "saathi_preview_${System.currentTimeMillis()}")
    }

    // ---- NetworkMonitor ----

    private fun handleNetworkTransition(previous: NetworkState, current: NetworkState) {
        SaathiSessionState.setNetworkState(current.isOnline, current.transport)
        if (!SaathiSessionState.sessionActive.value || userStopped.get()) return

        if (!current.isOnline) {
            // Avoid reconnect storms while completely offline.
            reconnectJob?.cancel()
            stopPcmMicCapture()
            stopSpeechRecognizer()
            SaathiSessionState.setReconnectingAttempt(0)
            SaathiSessionState.transitionPhase(SessionPhase.OFFLINE, reason = "network_lost")
            SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("OFFLINE"))
            updateNotification(isPaused = true)
            return
        }

        val cameOnline = !previous.isOnline && current.isOnline
        val switchedTransport = previous.isOnline && current.isOnline && previous.transport != current.transport
        if ((cameOnline || switchedTransport) &&
            SaathiSessionState.pausedReason.value == null &&
            !SaathiSessionState.privacyRestricted.value &&
            activeWsUrl.isNotBlank()
        ) {
            reconnectJob?.cancel()
            reconnectAttempts.set(0)
            pendingReconnectInspect.set(true)
            SaathiSessionState.setTypedError(null)
            SaathiSessionState.transitionPhase(SessionPhase.RECONNECTING, reason = "network_recovered")
            wsClient.connect(activeWsUrl, authToken = activeAuthToken)
        }
    }

    // ---- WebSocket Listener ----

    override fun onOpen() {
        authRefreshAttempted.set(false)
        SaathiSessionState.transitionPhase(SessionPhase.CONNECTED, reason = "ws_open")
        val confirmedGoal = SaathiSessionState.latestGoal.value
            ?.takeIf { it.confirmed }
            ?.let { GoalSpec(it.hour24, it.minute, it.days, it.enabled) }
        val currentLocale = SaathiSessionState.locale.value.ifBlank { activeLocale }
        activeLocale = currentLocale

        if (wasDisconnected.get() &&
            SaathiSessionState.hadUncertainActionOnDisconnect.getAndSet(false)
        ) {
            // Never replay an uncertain Auto Mode action after disconnect: step down to Guide Me.
            UiPreferences.saveExecutionMode(this, ExecutionMode.GUIDE)
            SaathiSessionState.setExecutionMode(ExecutionMode.GUIDE)
            SaathiSessionState.setHandoffBannerText(getString(R.string.overlay_reconnected_your_turn))
        }

        SaathiSessionState.send(
            StartMessage(
                clientKind = ClientKind.ANDROID_CLOCK,
                locale = currentLocale,
                micAvailable = hasMicPermission() && !SaathiSessionState.micMutedForPrivacy.value,
                goal = confirmedGoal,
                mode = AgentMode.AUTO,
                audioFrameProtocol = AudioEnvelope.AUDIO_FRAME_PROTOCOL_V1,
            )
        )
        SaathiSessionState.send(
            VoiceConfigMessage(
                locale = currentLocale,
                voiceId = SaathiSessionState.voiceId.value,
                speechRate = SaathiSessionState.speechRate.value,
            )
        )
        SaathiSessionState.send(
            ExecutionModeMessage(
                executionMode = SaathiSessionState.executionMode.value,
            )
        )
    }

    override fun onServerMessage(message: ServerMessage) {
        when (message) {
            is SessionReadyMessage -> {
                reconnectAttempts.set(0)
                reconnectJob?.cancel()
                resetPlaybackForNewSession()
                SaathiSessionState.resetActionDedupeHandler?.invoke()
                SaathiSessionState.setReconnectingAttempt(0)
                SaathiSessionState.setTypedError(null)
                currentMode = message.mode
                activeLocale = message.locale
                SaathiSessionState.audioFrameProtocol.set(message.audioFrameProtocol)
                SaathiSessionState.setMode(message.mode)
                SaathiSessionState.setLocale(message.locale)
                LanguageRegistry.saveLocale(this, message.locale)
                if (!SaathiSessionState.privacyRestricted.value && SaathiSessionState.pausedReason.value == null) {
                    SaathiSessionState.transitionPhase(SessionPhase.LISTENING, reason = "session_ready")
                    SaathiSessionState.setStatus(SessionStatus.LISTENING)
                    updateNotification(isPaused = false)
                    startVoicePipelineForMode(message.mode)
                    pendingReconnectInspect.set(false)
                    SaathiSessionState.forceInspectHandler?.invoke()
                    if (wasDisconnected.getAndSet(false)) {
                        val savedIntent = SaathiSessionState.activeTaskIntent.value
                        if (!savedIntent.isNullOrBlank() &&
                            !SaathiSessionState.privacyRestricted.value &&
                            !LocalPrivacyGuard.isSensitiveText(savedIntent)
                        ) {
                            scope.launch {
                                delay(300L)
                                if (SaathiSessionState.sessionActive.value &&
                                    !SaathiSessionState.privacyRestricted.value &&
                                    wsClient.isConnected()
                                ) {
                                    SaathiSessionState.send(
                                        TaskIntentMessage(
                                            intentText = savedIntent,
                                            locale = SaathiSessionState.locale.value.ifBlank { activeLocale },
                                            screenVersion = SaathiSessionState.screenRev.get(),
                                            goalRev = SaathiSessionState.goalRev.incrementAndGet(),
                                            resumedAfterDisconnect = true,
                                        )
                                    )
                                }
                            }
                        }
                    }
                }
            }
            is SessionStateMessage -> {
                val prevGen = playbackGen.get()
                val reasonKey = message.reason?.trim()?.lowercase()
                val shouldInterrupt = reasonKey == "handoff_to_guide" ||
                    reasonKey == "mode_switch" ||
                    (message.playbackGen > prevGen && reasonKey != null && shouldInterruptAudioForClearReason(reasonKey))
                if (shouldInterrupt) {
                    interruptPlayback(maxOf(prevGen + 1, message.playbackGen))
                    if (reasonKey == "goal_change" || reasonKey == "mode_switch") {
                        SaathiSessionState.cancelPendingActionsHandler?.invoke(reasonKey)
                    }
                } else {
                    if (message.playbackGen > prevGen) {
                        lastGenerationStartElapsedMs.set(SystemClock.elapsedRealtime())
                    }
                    playbackGen.set(maxOf(prevGen, message.playbackGen))
                    SaathiSessionState.playbackGen.set(playbackGen.get())
                }
                SaathiSessionState.stateMachine.applyServerState(message)
                SaathiSessionState.setStatus(SaathiSessionState.stateMachine.toLegacyStatus())
                if (message.reason == "handoff_to_guide") {
                    SaathiSessionState.cancelPendingActionsHandler?.invoke("handoff_to_guide")
                    UiPreferences.saveExecutionMode(this, ExecutionMode.GUIDE)
                    SaathiSessionState.setExecutionMode(ExecutionMode.GUIDE)
                    SaathiSessionState.setHandoffBannerText(getString(R.string.overlay_handoff_your_turn))
                }
            }
            is TypedErrorMessage -> {
                val err = SaathiErrorCatalog.fromWireMessage(message)
                SaathiSessionState.setTypedError(err)
                if (!err.retryable && err.targetUiState == "PAUSED") {
                    pauseSession(PauseReason.USER_PAUSE)
                }
            }
            is AgentGuidanceMessage -> {
                if (message.playbackGen < playbackGen.get()) return
                if (SaathiSessionState.privacyRestricted.value) return
                val repo = SaathiSessionState.screenRepository
                if (repo.latestSnapshot.value != null &&
                    !repo.validateResponse(
                        sessionGeneration = repo.sessionGeneration,
                        screenRevision = message.screenVersion,
                        requestId = message.guidanceRev.toLong(),
                    )
                ) {
                    return
                }
                SaathiSessionState.guidanceRev.set(message.guidanceRev)
                SaathiSessionState.setLatestGuidance(message)
                if (currentMode != AgentMode.GEMINI_LIVE && message.spokenInstruction.isNotBlank()) {
                    speakDeterministicHint(message.spokenInstruction, activeLocale, message.playbackGen)
                }
            }
            is TaskCompletedMessage -> {
                SaathiSessionState.setLatestCompletion(message)
                if (currentMode != AgentMode.GEMINI_LIVE && message.summary.isNotBlank()) {
                    speakDeterministicHint(message.summary, activeLocale, playbackGen.get())
                }
            }
            is StateMessage -> {
                if (message.playbackGen != playbackGen.get()) {
                    if (message.playbackGen > playbackGen.get()) {
                        lastGenerationStartElapsedMs.set(SystemClock.elapsedRealtime())
                    }
                    playbackGen.set(message.playbackGen)
                    SaathiSessionState.playbackGen.set(message.playbackGen)
                }
                SaathiSessionState.setStatus(message.status)
            }
            is GoalMessage -> {
                SaathiSessionState.setLatestGoal(message)
            }
            is HintMessage -> {
                if (message.playbackGen < playbackGen.get()) return
                if (SaathiSessionState.privacyRestricted.value) return
                SaathiSessionState.guidanceRev.set(message.guidanceRev)
                SaathiSessionState.setLatestHint(message)
                if (message.locale.isNotBlank() && message.locale != activeLocale) {
                    activeLocale = message.locale
                    SaathiSessionState.setLocale(message.locale)
                    LanguageRegistry.saveLocale(this, message.locale)
                }
                if (message.speak && currentMode != AgentMode.GEMINI_LIVE) {
                    speakDeterministicHint(message.text, message.locale, message.playbackGen)
                }
            }
            is HighlightMessage -> {
                if (!SaathiSessionState.privacyRestricted.value) {
                    val repo = SaathiSessionState.screenRepository
                    if (repo.latestSnapshot.value != null &&
                        !repo.validateResponse(
                            sessionGeneration = repo.sessionGeneration,
                            screenRevision = message.screenRev,
                            requestId = message.guidanceRev.toLong(),
                        )
                    ) {
                        SaathiSessionState.send(
                            HighlightResultMessage(
                                requestId = message.requestId,
                                controlId = message.controlId,
                                screenRev = message.screenRev,
                                goalRev = message.goalRev,
                                guidanceRev = message.guidanceRev,
                                rendered = false,
                                reason = "stale_screen_rev",
                            )
                        )
                        return
                    }
                    SaathiSessionState.highlightRenderer?.invoke(message)
                }
            }
            is PerformActionMessage -> {
                if (SaathiSessionState.privacyRestricted.value) {
                    SaathiSessionState.send(
                        ActionResultMessage(
                            requestId = message.requestId,
                            action = message.action,
                            targetElementId = message.targetElementId,
                            screenVersion = message.screenVersion,
                            goalRev = message.goalRev,
                            guidanceRev = message.guidanceRev,
                            executed = false,
                            reason = "privacy_restricted",
                        )
                    )
                } else {
                    val repo = SaathiSessionState.screenRepository
                    if (repo.latestSnapshot.value != null &&
                        !repo.validateResponse(
                            sessionGeneration = repo.sessionGeneration,
                            screenRevision = message.screenVersion,
                            requestId = message.guidanceRev.toLong(),
                        )
                    ) {
                        SaathiSessionState.send(
                            ActionResultMessage(
                                requestId = message.requestId,
                                action = message.action,
                                targetElementId = message.targetElementId,
                                screenVersion = message.screenVersion,
                                goalRev = message.goalRev,
                                guidanceRev = message.guidanceRev,
                                executed = false,
                                reason = "stale_screen_rev",
                            )
                        )
                        return
                    }
                    val executor = SaathiSessionState.actionExecutor
                    if (executor != null) {
                        executor.invoke(message)
                    } else {
                        SaathiSessionState.send(
                            ActionResultMessage(
                                requestId = message.requestId,
                                action = message.action,
                                targetElementId = message.targetElementId,
                                screenVersion = message.screenVersion,
                                goalRev = message.goalRev,
                                guidanceRev = message.guidanceRev,
                                executed = false,
                                reason = "accessibility_unavailable",
                            )
                        )
                    }
                }
            }
            is ClearHighlightMessage -> {
                if (shouldInterruptAudioForClearReason(message.reason) &&
                    message.playbackGen >= playbackGen.get()
                ) {
                    interruptPlayback(message.playbackGen)
                }
                SaathiSessionState.highlightClearer?.invoke(message.reason)
            }
            is TranscriptMessage -> {
                SaathiSessionState.setLatestTranscript(message)
            }
            is ErrorMessage -> {
                val mapped = SaathiErrorCatalog.fromCode(message.code, overrideMessage = message.message)
                SaathiSessionState.setTypedError(mapped)
                if (!message.recoverable) {
                    pauseSession(PauseReason.USER_PAUSE)
                }
            }
            is StoppedMessage -> {
                userStopped.set(true)
                cleanupAndStopSelf()
            }
        }
    }

    private fun currentPlaybackLiveState(): PlaybackLiveState {
        val cancelledCopy = synchronized(cancelledNarrationIds) {
            if (cancelledNarrationIds.isEmpty()) emptySet() else cancelledNarrationIds.toSet()
        }
        return PlaybackLiveState(
            activePlaybackGen = playbackGen.get(),
            activeGoalRev = SaathiSessionState.goalRev.get(),
            activeScreenRev = SaathiSessionState.screenRev.get(),
            paused = SaathiSessionState.pausedReason.value != null,
            privacyRestricted = SaathiSessionState.privacyRestricted.value ||
                SaathiSessionState.micMutedForPrivacy.value,
            stopped = userStopped.get() || !SaathiSessionState.sessionActive.value,
            cancelledNarrationIds = cancelledCopy,
        )
    }

    override fun onAudioChunk(pcm24kLeMono: ByteArray) {
        // Gate 1: WebSocket reception — fast, non-blocking decode + relevance validation.
        if (currentMode != AgentMode.GEMINI_LIVE) return
        if (pcm24kLeMono.isEmpty()) return

        val liveState = currentPlaybackLiveState()
        if (liveState.stopped || liveState.paused || liveState.privacyRestricted) {
            jitterBuffer.recordStaleRejected()
            publishAudioDiagnostics(force = false)
            return
        }

        val decoded = AudioEnvelope.decode(pcm24kLeMono)
        if (decoded == null) {
            // Malformed SAAT v1 envelope — reject strictly without overwriting generation.
            jitterBuffer.recordStaleRejected()
            publishAudioDiagnostics(force = false)
            return
        }

        // Preserve original generation for framed SAAT v1 packets; only stamp legacy raw frames.
        val envelope = if (decoded.isLegacyRaw) {
            decoded.copy(playbackGeneration = liveState.activePlaybackGen)
        } else {
            decoded
        }

        val nowElapsed = SystemClock.elapsedRealtime()
        val (relevant, _) = jitterBuffer.checkRelevance(envelope, liveState)
        if (!relevant) {
            jitterBuffer.recordStaleRejected()
            publishAudioDiagnostics(nowElapsed = nowElapsed, force = false)
            return
        }

        if (firstAudioRecordedForGen.getAndSet(envelope.playbackGeneration) != envelope.playbackGeneration) {
            val startAt = lastGenerationStartElapsedMs.get()
            if (startAt > 0L) {
                SaathiSessionState.audioDiagnosticsTracker.recordLatencyMetrics(
                    firstAudioChunkLatencyMs = (nowElapsed - startAt).coerceAtLeast(0L),
                    nowElapsedMs = nowElapsed,
                )
            }
        }

        // Gate 2: Jitter buffer insertion (time-bounded 40-100ms target, 200ms adaptive max).
        val enqueueResult = jitterBuffer.enqueue(envelope, liveState)
        if (enqueueResult.accepted) {
            currentNarrationCategoryName = envelope.narrationCategory.name
            currentSourceScreenVersion = envelope.sourceScreenVersion
            val narrationIdOrNull = envelope.narrationId.ifEmpty { null }
            SaathiSessionState.activeNarrationId.value = narrationIdOrNull
            SaathiSessionState.audioDiagnosticsTracker.recordNarrationContext(
                category = currentNarrationCategoryName,
                narrationId = narrationIdOrNull,
                playbackGeneration = envelope.playbackGeneration,
                activeScreenVersion = liveState.activeScreenRev,
                sourceScreenVersion = envelope.sourceScreenVersion,
                nowElapsedMs = nowElapsed,
            )
            playbackSignal.trySend(Unit)
        }
        publishAudioDiagnostics(nowElapsed = nowElapsed, force = enqueueResult.cancelledUtterance)
    }

    private fun startAudioPlaybackLoop() {
        playbackJob?.cancel()
        if (!playbackWorkerRunning.compareAndSet(false, true)) {
            return
        }
        playbackJob = scope.launch(Dispatchers.IO) {
            try {
                while (isActive) {
                    val liveState = currentPlaybackLiveState()
                    val dequeue = jitterBuffer.dequeueNext(
                        liveState = liveState,
                        forceFlush = false,
                        markPlayed = false,
                    )

                    if (dequeue.waitingForTargetBuffer) {
                        withTimeoutOrNull(JITTER_POLL_WAIT_MS) {
                            playbackSignal.receive()
                        }
                        continue
                    }

                    val envelope = dequeue.envelope
                    if (envelope == null) {
                        if (dequeue.rejectedReason != null) {
                            publishAudioDiagnostics(force = true)
                        } else if (activeVoiceOwner.get() == VoiceOwner.PCM &&
                            computeAudioTrackPendingMs() <= 0.5
                        ) {
                            activeVoiceOwner.compareAndSet(VoiceOwner.PCM, VoiceOwner.NONE)
                            publishAudioDiagnostics(force = false)
                        }
                        playbackSignal.receive()
                        continue
                    }

                    // Gate 3: Immediately before AudioTrack.write — re-validate live state.
                    val preWriteState = currentPlaybackLiveState()
                    val (stillValid, _) = jitterBuffer.checkRelevance(envelope, preWriteState)
                    if (!stillValid) {
                        jitterBuffer.cancelUtterance(
                            narrationId = envelope.narrationId.ifEmpty { null },
                            playbackGeneration = envelope.playbackGeneration,
                        )
                        jitterBuffer.recordStaleRejected()
                        publishAudioDiagnostics(force = true)
                        continue
                    }

                    if (!hasAudioFocus.get()) {
                        requestAudioFocus()
                    }
                    // Enforce single-voice exclusivity: PCM preempts TTS cleanly.
                    acquireVoiceOwner(VoiceOwner.PCM)
                    val track = ensureAudioTrack() ?: continue

                    val expectedGen = envelope.playbackGeneration
                    val expectedNarrationId = envelope.narrationId.ifEmpty { null }
                    val pcm = envelope.pcm
                    val nowBeforeWrite = SystemClock.elapsedRealtime()
                    val written = try {
                        lastAudioWriteElapsedMs = nowBeforeWrite
                        writePcmFully(
                            totalBytes = pcm.size,
                            isCancelled = {
                                val st = currentPlaybackLiveState()
                                st.stopped || st.paused || st.privacyRestricted ||
                                    st.activePlaybackGen != expectedGen ||
                                    (expectedNarrationId != null && expectedNarrationId in st.cancelledNarrationIds)
                            },
                        ) { offset, remaining ->
                            track.write(pcm, offset, remaining)
                        }
                    } catch (_: IllegalStateException) {
                        0
                    }

                    val nowAfterWrite = SystemClock.elapsedRealtime()
                    if (written > 0) {
                        lastAudioWriteElapsedMs = nowAfterWrite
                        // 16-bit mono PCM = 2 bytes per frame.
                        totalFramesWritten.addAndGet((written / 2).toLong())
                        jitterBuffer.recordChunkPlayed()
                        if (playbackStartRecordedForGen.get() != expectedGen) {
                            playbackStartRecordedForGen.set(expectedGen)
                            val genStart = lastGenerationStartElapsedMs.get()
                            val startLatency = if (genStart > 0L) (nowAfterWrite - genStart).coerceAtLeast(0L) else 0L
                            SaathiSessionState.audioDiagnosticsTracker.recordLatencyMetrics(
                                playbackStartLatencyMs = startLatency,
                                nowElapsedMs = nowAfterWrite,
                            )
                        }
                    } else {
                        jitterBuffer.recordStaleRejected()
                    }
                    publishAudioDiagnostics(nowElapsed = nowAfterWrite, force = false)
                }
            } finally {
                playbackWorkerRunning.set(false)
            }
        }
    }

    private fun acquireVoiceOwner(owner: VoiceOwner) {
        val prev = activeVoiceOwner.getAndSet(owner)
        if (prev == owner) return
        when (owner) {
            VoiceOwner.PCM -> {
                if (prev == VoiceOwner.TTS) {
                    isTtsSpeaking.set(false)
                    tts?.stop()
                }
            }
            VoiceOwner.TTS -> {
                if (prev == VoiceOwner.PCM) {
                    jitterBuffer.clearAll(countAsCancellation = true)
                    flushAudioTrack()
                }
            }
            VoiceOwner.NONE -> Unit
        }
    }

    private fun computeAudioTrackPendingMs(): Double {
        val track = audioTrack ?: return 0.0
        return try {
            if (track.state != AudioTrack.STATE_INITIALIZED) return 0.0
            val headFrames = track.playbackHeadPosition.toLong() and 0xFFFF_FFFFL
            val writtenFrames = totalFramesWritten.get()
            val bufFrames = track.bufferSizeInFrames.toLong().coerceAtLeast(0L)
            val pendingFrames = (writtenFrames - headFrames).coerceIn(0L, bufFrames)
            (pendingFrames.toDouble() / AUDIO_OUTPUT_SAMPLE_RATE_HZ.toDouble()) * 1000.0
        } catch (_: IllegalStateException) {
            0.0
        }
    }

    private fun readTrackUnderrunCount(): Long {
        val track = audioTrack ?: return 0L
        if (Build.VERSION.SDK_INT < Build.VERSION_CODES.N) return 0L
        return try {
            if (track.state == AudioTrack.STATE_INITIALIZED) {
                track.underrunCount.toLong().coerceAtLeast(0L)
            } else {
                0L
            }
        } catch (_: IllegalStateException) {
            0L
        }
    }

    private fun publishAudioDiagnostics(
        nowElapsed: Long = SystemClock.elapsedRealtime(),
        force: Boolean = false,
    ) {
        val pendingMs = computeAudioTrackPendingMs()
        val underruns = jitterBuffer.underruns + readTrackUnderrunCount()
        SaathiSessionState.audioDiagnosticsTracker.recordBufferMetrics(
            bufferedAudioMs = jitterBuffer.bufferedMs(),
            audioTrackPendingMs = pendingMs,
            chunksReceived = jitterBuffer.chunksReceived,
            chunksPlayed = jitterBuffer.chunksPlayed,
            cancelledUtterances = jitterBuffer.cancelledUtterances,
            stalePacketsRejected = jitterBuffer.stalePacketsRejected,
            audioUnderruns = underruns,
            nowElapsedMs = nowElapsed,
            forcePublish = force,
        )
        SaathiSessionState.audioDiagnosticsTracker.recordNarrationContext(
            category = currentNarrationCategoryName,
            narrationId = SaathiSessionState.activeNarrationId.value,
            playbackGeneration = playbackGen.get(),
            activeScreenVersion = SaathiSessionState.screenRev.get(),
            sourceScreenVersion = currentSourceScreenVersion,
            nowElapsedMs = nowElapsed,
            forcePublish = force,
        )
    }

    private fun flushAudioTrack() {
        lastAudioWriteElapsedMs = 0L
        totalFramesWritten.set(0L)
        audioTrack?.let { track ->
            try {
                track.pause()
                track.flush()
                track.play()
            } catch (_: IllegalStateException) {
                // Track being released.
            }
        }
    }

    override fun onClosed(reason: String) {
        if (!SaathiSessionState.sessionActive.value || userStopped.get()) return
        if (sleptSocketClosed.get()) {
            // Intentional idle close during Smart Sleep: keep session warm for 1-tap Resume.
            return
        }
        if (SaathiWsClient.isAuthExpiredReason(reason)) {
            handleAuthExpiredClose()
            return
        }
        handleUnexpectedDisconnect()
        interruptPlayback(playbackGen.incrementAndGet())
        SaathiSessionState.highlightClearer?.invoke("ws_closed")
        if (SaathiSessionState.pausedReason.value == null && !SaathiSessionState.privacyRestricted.value) {
            scheduleReconnect("CONN_DROPPED")
        } else {
            SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
        }
    }

    private fun handleAuthExpiredClose() {
        interruptPlayback(playbackGen.incrementAndGet())
        SaathiSessionState.highlightClearer?.invoke("auth_expired")
        SaathiSessionState.cancelPendingActionsHandler?.invoke("auth_expired")
        stopPcmMicCapture()
        stopSpeechRecognizer()
        val token = activeAuthToken
        if (!token.isNullOrBlank() &&
            activeWsUrl.isNotBlank() &&
            authRefreshAttempted.compareAndSet(false, true)
        ) {
            scope.launch(Dispatchers.IO) {
                val refreshed = wsClient.refreshAuthToken(activeWsUrl, token)
                if (refreshed != null &&
                    SaathiSessionState.sessionActive.value &&
                    !userStopped.get()
                ) {
                    activeAuthToken = refreshed
                    UiPreferences.saveSessionAuthToken(this@SaathiMicrophoneService, refreshed)
                    wsClient.connect(activeWsUrl, authToken = refreshed)
                } else {
                    emitAuthExpiredError()
                }
            }
            return
        }
        emitAuthExpiredError()
    }

    private fun emitAuthExpiredError() {
        activeAuthToken = null
        UiPreferences.saveSessionAuthToken(this, null)
        SaathiSessionState.setReconnectingAttempt(0)
        SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("AUTH_EXPIRED"))
        SaathiSessionState.transitionPhase(SessionPhase.FAILED, reason = "auth_expired")
        SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
        updateNotification(isPaused = true)
    }

    override fun onFailure(message: String) {
        if (sleptSocketClosed.get() && SaathiSessionState.sessionActive.value && !userStopped.get()) {
            return
        }
        interruptPlayback(playbackGen.incrementAndGet())
        SaathiSessionState.highlightClearer?.invoke("ws_error")
        if (!SaathiSessionState.sessionActive.value || userStopped.get()) {
            SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
            return
        }
        handleUnexpectedDisconnect()
        if (SaathiSessionState.pausedReason.value == null && !SaathiSessionState.privacyRestricted.value) {
            scheduleReconnect("CONN_DROPPED")
        } else {
            SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
        }
    }

    private fun handleUnexpectedDisconnect() {
        val firstDisconnectEvent = !wasDisconnected.getAndSet(true)
        val hadInFlight = SaathiSessionState.inFlightAutoAction.getAndSet(false)
        SaathiSessionState.cancelPendingActionsHandler?.invoke("connection_lost")
        if (hadInFlight) {
            SaathiSessionState.hadUncertainActionOnDisconnect.set(true)
        }
        if (firstDisconnectEvent &&
            ttsReady.get() &&
            !SaathiSessionState.privacyRestricted.value &&
            !SaathiSessionState.micMutedForPrivacy.value
        ) {
            previewVoice(getString(R.string.disconnect_spoken_notice), activeLocale, SaathiSessionState.speechRate.value)
        }
    }

    private fun scheduleReconnect(errorCode: String) {
        if (reconnectJob?.isActive == true) return
        val net = networkMonitor.readCurrentNetworkState()
        SaathiSessionState.setNetworkState(net.isOnline, net.transport)
        if (!net.isOnline) {
            SaathiSessionState.transitionPhase(SessionPhase.OFFLINE, reason = "reconnect_offline")
            SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("OFFLINE"))
            updateNotification(isPaused = true)
            return
        }

        val nextAttempt = reconnectAttempts.incrementAndGet()
        val backoffMs = wsClient.backoffPolicy.delayForAttempt(nextAttempt)
        if (backoffMs == null || activeWsUrl.isBlank()) {
            pendingReconnectInspect.set(false)
            SaathiSessionState.setReconnectingAttempt(0)
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode(errorCode))
            pauseSession(PauseReason.USER_PAUSE)
            return
        }

        pendingReconnectInspect.set(true)
        stopPcmMicCapture()
        stopSpeechRecognizer()
        SaathiSessionState.setStatus(SessionStatus.DISCONNECTED)
        SaathiSessionState.setReconnectingAttempt(nextAttempt)
        SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode(errorCode))
        updateNotification(isPaused = true)

        reconnectJob = scope.launch {
            delay(backoffMs)
            if (isActive &&
                SaathiSessionState.sessionActive.value &&
                !userStopped.get() &&
                SaathiSessionState.pausedReason.value == null &&
                !SaathiSessionState.privacyRestricted.value &&
                networkMonitor.readCurrentNetworkState().isOnline
            ) {
                wsClient.connect(activeWsUrl, authToken = activeAuthToken)
            }
        }
    }

    // ---- Session Control ----

    private fun startVoicePipelineForMode(mode: AgentMode) {
        // Never start capture if permission was revoked or mic is locked for privacy.
        if (!hasMicPermission()) {
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("MIC_DENIED"))
            return
        }
        if (SaathiSessionState.micMutedForPrivacy.value || SaathiSessionState.privacyRestricted.value) {
            return
        }
        requestAudioFocus()
        when (mode) {
            AgentMode.GEMINI_LIVE -> {
                stopSpeechRecognizer()
                startPcmMicCapture()
            }
            AgentMode.DETERMINISTIC, AgentMode.FIXTURE, AgentMode.AUTO -> {
                stopPcmMicCapture()
                startSpeechRecognizer()
            }
        }
    }

    private fun enterSmartSleep() {
        if (SaathiSessionState.pausedReason.value == PauseReason.SCREEN_LOCKED &&
            sleepSocketIdleJob?.isActive == true
        ) {
            return
        }
        reconnectJob?.cancel()
        reconnectAttempts.set(0)
        pausedByAudioFocus.set(false)
        SaathiSessionState.setReconnectingAttempt(0)
        stopPcmMicCapture()
        stopSpeechRecognizer()
        interruptPlayback(playbackGen.incrementAndGet())
        abandonAudioFocus()
        SaathiSessionState.enterSmartSleep()
        if (wsClient.isConnected()) {
            wsClient.send(PauseMessage(PauseReason.SCREEN_LOCKED))
        }
        updateNotification(isPaused = true, isSleeping = true)
        sleepSocketIdleJob?.cancel()
        sleepSocketIdleJob = scope.launch {
            delay(SLEEP_IDLE_SOCKET_MS)
            if (isActive &&
                SaathiSessionState.sessionActive.value &&
                SaathiSessionState.pausedReason.value == PauseReason.SCREEN_LOCKED &&
                !userStopped.get()
            ) {
                sleptSocketClosed.set(true)
                wsClient.close("smart_sleep_idle")
            }
        }
    }

    private fun pauseSession(reason: PauseReason) {
        if (reason == PauseReason.SCREEN_LOCKED) {
            enterSmartSleep()
            return
        }
        reconnectJob?.cancel()
        sleepSocketIdleJob?.cancel()
        sleepSocketIdleJob = null
        reconnectAttempts.set(0)
        pausedByAudioFocus.set(false)
        SaathiSessionState.setReconnectingAttempt(0)
        stopPcmMicCapture()
        stopSpeechRecognizer()
        interruptPlayback(playbackGen.incrementAndGet())
        abandonAudioFocus()
        SaathiSessionState.setPaused(reason)
        wsClient.send(PauseMessage(reason))
        updateNotification(isPaused = true)
    }

    private fun resumeSession() {
        if (!SaathiSessionState.sessionActive.value) return
        if (SaathiSessionState.privacyRestricted.value) {
            // Require explicit confirmSafeResume() flow to exit privacy lock.
            return
        }
        if (!hasMicPermission()) {
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("MIC_DENIED"))
            return
        }
        sleepSocketIdleJob?.cancel()
        sleepSocketIdleJob = null
        reconnectAttempts.set(0)
        pausedByAudioFocus.set(false)
        SaathiSessionState.setReconnectingAttempt(0)
        SaathiSessionState.setPaused(null)
        SaathiSessionState.setTypedError(null)
        if (!wsClient.isConnected() && activeWsUrl.isNotBlank()) {
            if (!networkMonitor.readCurrentNetworkState().isOnline) {
                SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("OFFLINE"))
                SaathiSessionState.transitionPhase(SessionPhase.OFFLINE, reason = "resume_offline")
                return
            }
            if (sleptSocketClosed.getAndSet(false)) {
                wasDisconnected.set(true)
            } else if (!SaathiSessionState.activeTaskIntent.value.isNullOrBlank()) {
                wasDisconnected.set(true)
            }
            SaathiSessionState.transitionPhase(SessionPhase.CONNECTING, reason = "resume_reconnect")
            SaathiSessionState.setStatus(SessionStatus.THINKING)
            wsClient.connect(activeWsUrl, authToken = activeAuthToken)
            updateNotification(isPaused = false)
            return
        }
        SaathiSessionState.transitionPhase(SessionPhase.LISTENING, reason = "user_resume")
        SaathiSessionState.setStatus(SessionStatus.LISTENING)
        wsClient.send(ResumeMessage("user_resume"))
        updateNotification(isPaused = false)
        startVoicePipelineForMode(currentMode)
        SaathiSessionState.forceInspectHandler?.invoke()
    }

    private fun stopSessionAndSelf(reason: String) {
        userStopped.set(true)
        reconnectJob?.cancel()
        sleepSocketIdleJob?.cancel()
        sleepSocketIdleJob = null
        sleptSocketClosed.set(false)
        SaathiSessionState.setReconnectingAttempt(0)
        wsClient.send(StopMessage(reason))
        cleanupAndStopSelf()
    }

    private fun cleanupAndStopSelf() {
        SaathiSessionState.setSessionActive(false)
        SaathiSessionState.setReconnectingAttempt(0)
        reconnectJob?.cancel()
        sleepSocketIdleJob?.cancel()
        sleepSocketIdleJob = null
        sleptSocketClosed.set(false)
        stopPcmMicCapture()
        stopSpeechRecognizer()
        interruptPlayback(playbackGen.incrementAndGet())
        abandonAudioFocus()
        playbackJob?.cancel()
        playbackJob = null
        playbackWorkerRunning.set(false)
        jitterBuffer.clearAll(countAsCancellation = false)
        activeVoiceOwner.set(VoiceOwner.NONE)
        wsClient.close("session_stopped")
        ServiceCompat.stopForeground(this, ServiceCompat.STOP_FOREGROUND_REMOVE)
        stopSelf()
    }

    // ---- Audio Focus & Device Fallback ----

    private fun requestAudioFocus(): Boolean {
        val attrs = AudioAttributes.Builder()
            .setUsage(AudioAttributes.USAGE_VOICE_COMMUNICATION)
            .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
            .build()
        val req = AudioFocusRequest.Builder(AudioManager.AUDIOFOCUS_GAIN_TRANSIENT_MAY_DUCK)
            .setAudioAttributes(attrs)
            .setAcceptsDelayedFocusGain(true)
            .setOnAudioFocusChangeListener(audioFocusListener, Handler(Looper.getMainLooper()))
            .build()
        audioFocusRequest = req
        val result = audioManager.requestAudioFocus(req)
        val granted = result == AudioManager.AUDIOFOCUS_REQUEST_GRANTED
        hasAudioFocus.set(granted)
        return granted
    }

    private fun abandonAudioFocus() {
        audioFocusRequest?.let { req ->
            try {
                audioManager.abandonAudioFocusRequest(req)
            } catch (_: RuntimeException) {
                // Already abandoned.
            }
        }
        audioFocusRequest = null
        hasAudioFocus.set(false)
    }

    private fun registerAudioDeviceCallback() {
        val cb = object : AudioDeviceCallback() {
            override fun onAudioDevicesRemoved(removedDevices: Array<out AudioDeviceInfo>?) {
                if (removedDevices.isNullOrEmpty()) return
                val lostHeadset = removedDevices.any { dev ->
                    dev.type == AudioDeviceInfo.TYPE_BLUETOOTH_SCO ||
                        dev.type == AudioDeviceInfo.TYPE_BLUETOOTH_A2DP ||
                        dev.type == AudioDeviceInfo.TYPE_WIRED_HEADSET ||
                        dev.type == AudioDeviceInfo.TYPE_WIRED_HEADPHONES ||
                        (Build.VERSION.SDK_INT >= Build.VERSION_CODES.S &&
                            dev.type == AudioDeviceInfo.TYPE_BLE_HEADSET)
                }
                if (lostHeadset && micRunning.get() && hasMicPermission() &&
                    !SaathiSessionState.micMutedForPrivacy.value &&
                    SaathiSessionState.pausedReason.value == null
                ) {
                    // Restart capture cleanly onto built-in microphone fallback.
                    stopPcmMicCapture()
                    scope.launch {
                        delay(150L)
                        if (SaathiSessionState.sessionActive.value &&
                            SaathiSessionState.pausedReason.value == null &&
                            !SaathiSessionState.micMutedForPrivacy.value &&
                            hasMicPermission() &&
                            currentMode == AgentMode.GEMINI_LIVE
                        ) {
                            startPcmMicCapture()
                        }
                    }
                }
            }
        }
        audioDeviceCallback = cb
        audioManager.registerAudioDeviceCallback(cb, Handler(Looper.getMainLooper()))
    }

    // ---- AudioRecord (16 kHz, VAD-gated) & AudioTrack (24 kHz) ----

    @SuppressLint("MissingPermission")
    private fun startPcmMicCapture() {
        if (micRunning.get() || !hasMicPermission() || SaathiSessionState.micMutedForPrivacy.value) {
            return
        }
        val minBuf = AudioRecord.getMinBufferSize(
            AUDIO_INPUT_SAMPLE_RATE_HZ,
            AudioFormat.CHANNEL_IN_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        if (minBuf <= 0) return
        val bufferSize = maxOf(minBuf, PCM_16K_FRAME_BYTES * 4)

        val record = try {
            AudioRecord(
                MediaRecorder.AudioSource.VOICE_COMMUNICATION,
                AUDIO_INPUT_SAMPLE_RATE_HZ,
                AudioFormat.CHANNEL_IN_MONO,
                AudioFormat.ENCODING_PCM_16BIT,
                bufferSize,
            )
        } catch (_: SecurityException) {
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("MIC_DENIED"))
            return
        }

        if (record.state != AudioRecord.STATE_INITIALIZED) {
            record.release()
            return
        }

        if (AcousticEchoCanceler.isAvailable()) {
            echoCanceler = try {
                AcousticEchoCanceler.create(record.audioSessionId)?.apply { enabled = true }
            } catch (_: RuntimeException) {
                null
            }
        }

        vadGate.reset()
        audioRecord = record
        micRunning.set(true)
        record.startRecording()

        micJob = scope.launch {
            val frame = ByteArray(PCM_16K_FRAME_BYTES)
            val preRoll = ArrayDeque<ByteArray>(10)
            var wasInSpeech = false
            while (isActive &&
                micRunning.get() &&
                SaathiSessionState.pausedReason.value == null &&
                !SaathiSessionState.micMutedForPrivacy.value
            ) {
                val read = record.read(frame, 0, frame.size)
                if (read > 0) {
                    val nowMs = System.currentTimeMillis()
                    val nowElapsedMs = SystemClock.elapsedRealtime()
                    // Echo-prevention gate during BOTH PCM output and TTS output while preserving barge-in.
                    val isSpeakingOutput = isTtsSpeaking.get() ||
                        jitterBuffer.bufferedMs() > 0.0 ||
                        computeAudioTrackPendingMs() > 20.0 ||
                        (lastAudioWriteElapsedMs > 0L && (nowElapsedMs - lastAudioWriteElapsedMs) < LOUDSPEAKER_ECHO_GUARD_MS)
                    val multiplier = if (isSpeakingOutput) ECHO_BARGE_IN_MULTIPLIER else 1.0
                    when (vadGate.evaluate(frame, read, nowMs = nowMs, thresholdMultiplier = multiplier)) {
                        VadDecision.SPEECH -> {
                            val chunk = if (read == frame.size) frame.copyOf() else frame.copyOf(read)
                            if (!wasInSpeech) {
                                wasInSpeech = true
                                while (preRoll.isNotEmpty()) {
                                    wsClient.sendAudioChunk(preRoll.removeFirst())
                                }
                                if (SaathiSessionState.status.value == SessionStatus.THINKING) {
                                    SaathiSessionState.transitionPhase(SessionPhase.LISTENING, reason = "user_speaking")
                                    SaathiSessionState.setStatus(SessionStatus.LISTENING)
                                }
                            }
                            wsClient.sendAudioChunk(chunk)
                        }
                        VadDecision.SILENCE_EDGE -> {
                            wasInSpeech = false
                            preRoll.clear()
                            wsClient.send(AudioEndMessage())
                            if (SaathiSessionState.sessionActive.value &&
                                SaathiSessionState.pausedReason.value == null &&
                                !SaathiSessionState.privacyRestricted.value
                            ) {
                                SaathiSessionState.transitionPhase(
                                    SessionPhase.PROCESSING,
                                    reason = "user_utterance_ended",
                                )
                                SaathiSessionState.setStatus(SessionStatus.THINKING)
                            }
                        }
                        VadDecision.SILENT -> {
                            wasInSpeech = false
                            val copy = if (read == frame.size) frame.copyOf() else frame.copyOf(read)
                            if (preRoll.size >= 10) preRoll.removeFirst()
                            preRoll.addLast(copy)
                        }
                    }
                }
            }
        }
    }

    private fun stopPcmMicCapture() {
        micRunning.set(false)
        micJob?.cancel()
        micJob = null
        vadGate.reset()
        echoCanceler?.release()
        echoCanceler = null
        audioRecord?.let { rec ->
            try {
                rec.stop()
            } catch (_: IllegalStateException) {
                // Already stopped.
            }
            rec.release()
        }
        audioRecord = null
    }

    private fun ensureAudioTrack(): AudioTrack? {
        audioTrack?.let {
            if (it.state == AudioTrack.STATE_INITIALIZED) {
                if (it.playState != AudioTrack.PLAYSTATE_PLAYING) {
                    try {
                        it.play()
                    } catch (_: IllegalStateException) {
                        // Track being released.
                    }
                }
                return it
            }
        }
        val minBuf = AudioTrack.getMinBufferSize(
            AUDIO_OUTPUT_SAMPLE_RATE_HZ,
            AudioFormat.CHANNEL_OUT_MONO,
            AudioFormat.ENCODING_PCM_16BIT,
        )
        if (minBuf <= 0) return null
        val builder = AudioTrack.Builder()
            .setAudioAttributes(
                AudioAttributes.Builder()
                    .setUsage(AudioAttributes.USAGE_MEDIA)
                    .setContentType(AudioAttributes.CONTENT_TYPE_SPEECH)
                    .build()
            )
            .setAudioFormat(
                AudioFormat.Builder()
                    .setEncoding(AudioFormat.ENCODING_PCM_16BIT)
                    .setSampleRate(AUDIO_OUTPUT_SAMPLE_RATE_HZ)
                    .setChannelMask(AudioFormat.CHANNEL_OUT_MONO)
                    .build()
            )
            .setTransferMode(AudioTrack.MODE_STREAM)
            .setBufferSizeInBytes(minBuf)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.O) {
            builder.setPerformanceMode(AudioTrack.PERFORMANCE_MODE_LOW_LATENCY)
        }
        val track = builder.build()
        totalFramesWritten.set(0L)
        track.play()
        audioTrack = track
        return track
    }

    private fun resetPlaybackForNewSession() {
        val startMs = SystemClock.elapsedRealtime()
        playbackGen.set(0)
        SaathiSessionState.playbackGen.set(0)
        cancelledNarrationIds.clear()
        firstAudioRecordedForGen.set(-1)
        playbackStartRecordedForGen.set(-1)
        lastGenerationStartElapsedMs.set(startMs)
        activeVoiceOwner.set(VoiceOwner.NONE)
        isTtsSpeaking.set(false)
        jitterBuffer.reset()
        SaathiSessionState.activeNarrationId.value = null
        currentNarrationCategoryName = "NONE"
        currentSourceScreenVersion = 0
        tts?.stop()
        flushAudioTrack()
        playbackSignal.trySend(Unit)
        publishAudioDiagnostics(nowElapsed = startMs, force = true)
    }

    private fun interruptPlayback(newGen: Int) {
        val startMs = SystemClock.elapsedRealtime()
        val prevNarrationId = SaathiSessionState.activeNarrationId.value
        if (!prevNarrationId.isNullOrEmpty()) {
            cancelledNarrationIds.add(prevNarrationId)
        }
        playbackGen.set(newGen)
        SaathiSessionState.playbackGen.set(newGen)
        lastGenerationStartElapsedMs.set(startMs)
        activeVoiceOwner.set(VoiceOwner.NONE)
        isTtsSpeaking.set(false)
        jitterBuffer.clearAll(countAsCancellation = true)
        SaathiSessionState.activeNarrationId.value = null
        currentNarrationCategoryName = "NONE"
        tts?.stop()
        flushAudioTrack()
        playbackSignal.trySend(Unit)
        publishAudioDiagnostics(nowElapsed = startMs, force = true)
        SaathiSessionState.latencyTracker.recordAudioInterrupt(
            (SystemClock.elapsedRealtime() - startMs).coerceAtLeast(0L)
        )
    }

    // ---- Deterministic Local Voice Mode (TTS + SpeechRecognizer) ----

    private fun initTts() {
        tts = TextToSpeech(this) { status ->
            val ok = status == TextToSpeech.SUCCESS
            ttsReady.set(ok)
            if (ok) {
                tts?.setOnUtteranceProgressListener(object : UtteranceProgressListener() {
                    override fun onStart(utteranceId: String?) {
                        isTtsSpeaking.set(true)
                        activeVoiceOwner.set(VoiceOwner.TTS)
                    }

                    override fun onDone(utteranceId: String?) {
                        isTtsSpeaking.set(false)
                        activeVoiceOwner.compareAndSet(VoiceOwner.TTS, VoiceOwner.NONE)
                    }

                    @Deprecated("Deprecated in Java")
                    override fun onError(utteranceId: String?) {
                        isTtsSpeaking.set(false)
                        activeVoiceOwner.compareAndSet(VoiceOwner.TTS, VoiceOwner.NONE)
                    }

                    override fun onError(utteranceId: String?, errorCode: Int) {
                        isTtsSpeaking.set(false)
                        activeVoiceOwner.compareAndSet(VoiceOwner.TTS, VoiceOwner.NONE)
                    }
                })
            }
        }
    }

    private fun speakDeterministicHint(text: String, localeTag: String, expectedGen: Int) {
        if (!ttsReady.get()) return
        if (playbackGen.get() != expectedGen) return
        if (SaathiSessionState.privacyRestricted.value) return
        val engine = tts ?: return
        acquireVoiceOwner(VoiceOwner.TTS)
        TtsVoiceMapper.applyToEngine(
            engine = engine,
            localeTag = localeTag,
            voiceId = SaathiSessionState.voiceId.value,
            userSpeechRate = SaathiSessionState.speechRate.value,
        )
        if (playbackGen.get() != expectedGen) {
            activeVoiceOwner.compareAndSet(VoiceOwner.TTS, VoiceOwner.NONE)
            return
        }
        isTtsSpeaking.set(true)
        engine.speak(text, TextToSpeech.QUEUE_FLUSH, null, "saathi_$expectedGen")
    }

    private fun startSpeechRecognizer() {
        if (!SpeechRecognizer.isRecognitionAvailable(this) ||
            !hasMicPermission() ||
            SaathiSessionState.micMutedForPrivacy.value
        ) {
            return
        }
        scope.launch(Dispatchers.Main) {
            if (!hasMicPermission() || SaathiSessionState.micMutedForPrivacy.value) return@launch
            stopSpeechRecognizerInternal()
            val recognizer = SpeechRecognizer.createSpeechRecognizer(this@SaathiMicrophoneService)
            recognizer.setRecognitionListener(object : RecognitionListener {
                override fun onReadyForSpeech(params: Bundle?) = Unit
                override fun onBeginningOfSpeech() {
                    val gen = playbackGen.incrementAndGet()
                    interruptPlayback(gen)
                    wsClient.send(InterruptMessage(InterruptReason.BARGE_IN, gen))
                }
                override fun onRmsChanged(rmsdB: Float) = Unit
                override fun onBufferReceived(buffer: ByteArray?) = Unit
                override fun onEndOfSpeech() = Unit
                override fun onError(error: Int) = Unit
                override fun onResults(results: Bundle?) {
                    val matches = results?.getStringArrayList(SpeechRecognizer.RESULTS_RECOGNITION)
                    val utterance = matches?.firstOrNull()?.trim().orEmpty()
                    if (utterance.isNotEmpty() && !SaathiSessionState.micMutedForPrivacy.value) {
                        wsClient.send(
                            TextInputMessage(
                                text = utterance,
                                screenRev = SaathiSessionState.screenRev.get(),
                                goalRev = SaathiSessionState.goalRev.get(),
                            )
                        )
                    }
                    if (SaathiSessionState.sessionActive.value &&
                        SaathiSessionState.pausedReason.value == null &&
                        !SaathiSessionState.micMutedForPrivacy.value &&
                        hasMicPermission() &&
                        currentMode != AgentMode.GEMINI_LIVE
                    ) {
                        listenAgain(recognizer)
                    }
                }
                override fun onPartialResults(partialResults: Bundle?) = Unit
                override fun onEvent(eventType: Int, params: Bundle?) = Unit
            })
            speechRecognizer = recognizer
            listenAgain(recognizer)
        }
    }

    private fun listenAgain(recognizer: SpeechRecognizer) {
        if (!hasMicPermission() || SaathiSessionState.micMutedForPrivacy.value) return
        val intent = Intent(RecognizerIntent.ACTION_RECOGNIZE_SPEECH).apply {
            putExtra(RecognizerIntent.EXTRA_LANGUAGE_MODEL, RecognizerIntent.LANGUAGE_MODEL_FREE_FORM)
            putExtra(RecognizerIntent.EXTRA_LANGUAGE, activeLocale)
            putExtra(RecognizerIntent.EXTRA_PARTIAL_RESULTS, false)
        }
        try {
            recognizer.startListening(intent)
        } catch (_: SecurityException) {
            SaathiSessionState.setTypedError(SaathiErrorCatalog.fromCode("MIC_DENIED"))
        }
    }

    private fun stopSpeechRecognizer() {
        scope.launch(Dispatchers.Main) {
            stopSpeechRecognizerInternal()
        }
    }

    private fun stopSpeechRecognizerInternal() {
        speechRecognizer?.let { rec ->
            try {
                rec.stopListening()
                rec.cancel()
                rec.destroy()
            } catch (_: RuntimeException) {
                // Already destroyed.
            }
        }
        speechRecognizer = null
    }

    // ---- Notifications ----

    private fun startAsForeground(isPaused: Boolean) {
        val notification = buildNotification(isPaused)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.R) {
            ServiceCompat.startForeground(
                this,
                NOTIFICATION_ID,
                notification,
                ServiceInfo.FOREGROUND_SERVICE_TYPE_MICROPHONE,
            )
        } else {
            startForeground(NOTIFICATION_ID, notification)
        }
    }

    private fun updateNotification(isPaused: Boolean, isSleeping: Boolean = false) {
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.notify(NOTIFICATION_ID, buildNotification(isPaused, isSleeping))
    }

    private fun buildNotification(isPaused: Boolean, isSleeping: Boolean = false): Notification {
        val openAppIntent = PendingIntent.getActivity(
            this,
            0,
            Intent(this, MainActivity::class.java),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val stopIntent = PendingIntent.getService(
            this,
            1,
            Intent(this, SaathiMicrophoneService::class.java).setAction(ACTION_STOP),
            PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
        )
        val builder = NotificationCompat.Builder(this, CHANNEL_ID)
            .setSmallIcon(android.R.drawable.ic_btn_speak_now)
            .setContentTitle(getString(R.string.notif_title))
            .setContentText(
                getString(
                    when {
                        isSleeping -> R.string.notif_text_sleeping
                        isPaused -> R.string.notif_text_paused
                        else -> R.string.notif_text_listening
                    }
                )
            )
            .setContentIntent(openAppIntent)
            .setOngoing(true)
            .addAction(android.R.drawable.ic_menu_close_clear_cancel, getString(R.string.btn_stop), stopIntent)

        if (isPaused) {
            val resumeIntent = PendingIntent.getService(
                this,
                2,
                Intent(this, SaathiMicrophoneService::class.java).setAction(ACTION_RESUME),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            builder.addAction(android.R.drawable.ic_media_play, getString(R.string.btn_resume), resumeIntent)
        } else {
            val pauseIntent = PendingIntent.getService(
                this,
                3,
                Intent(this, SaathiMicrophoneService::class.java).setAction(ACTION_PAUSE),
                PendingIntent.FLAG_IMMUTABLE or PendingIntent.FLAG_UPDATE_CURRENT,
            )
            builder.addAction(android.R.drawable.ic_media_pause, getString(R.string.btn_pause), pauseIntent)
        }
        return builder.build()
    }

    private fun createNotificationChannel() {
        val channel = NotificationChannel(
            CHANNEL_ID,
            getString(R.string.notif_channel_name),
            NotificationManager.IMPORTANCE_LOW,
        ).apply {
            description = getString(R.string.notif_channel_desc)
        }
        val nm = getSystemService(Context.NOTIFICATION_SERVICE) as NotificationManager
        nm.createNotificationChannel(channel)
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

    private fun registerNoisyReceiver() {
        if (noisyReceiverRegistered) return
        val filter = IntentFilter(AudioManager.ACTION_AUDIO_BECOMING_NOISY)
        if (Build.VERSION.SDK_INT >= Build.VERSION_CODES.TIRAMISU) {
            registerReceiver(noisyReceiver, filter, Context.RECEIVER_NOT_EXPORTED)
        } else {
            registerReceiver(noisyReceiver, filter)
        }
        noisyReceiverRegistered = true
    }

    private fun hasMicPermission(): Boolean =
        ContextCompat.checkSelfPermission(this, Manifest.permission.RECORD_AUDIO) ==
            PackageManager.PERMISSION_GRANTED

    override fun onDestroy() {
        userStopped.set(true)
        reconnectJob?.cancel()
        sleepSocketIdleJob?.cancel()
        sleepSocketIdleJob = null
        sleptSocketClosed.set(false)
        networkMonitor.stop()
        audioDeviceCallback?.let { cb ->
            audioManager.unregisterAudioDeviceCallback(cb)
        }
        audioDeviceCallback = null
        SaathiSessionState.setSessionActive(false)
        SaathiSessionState.setReconnectingAttempt(0)
        stopPcmMicCapture()
        stopSpeechRecognizerInternal()
        interruptPlayback(playbackGen.incrementAndGet())
        abandonAudioFocus()
        playbackJob?.cancel()
        playbackJob = null
        playbackWorkerRunning.set(false)
        playbackSignal.close()
        jitterBuffer.reset()
        cancelledNarrationIds.clear()
        activeVoiceOwner.set(VoiceOwner.NONE)
        audioTrack?.release()
        audioTrack = null
        tts?.shutdown()
        tts = null
        wsClient.shutdown()
        if (screenOffReceiverRegistered) {
            try {
                unregisterReceiver(screenOffReceiver)
            } catch (_: IllegalArgumentException) {
                // Already unregistered.
            }
            screenOffReceiverRegistered = false
        }
        if (noisyReceiverRegistered) {
            try {
                unregisterReceiver(noisyReceiver)
            } catch (_: IllegalArgumentException) {
                // Already unregistered.
            }
            noisyReceiverRegistered = false
        }
        SaathiSessionState.messageSender = null
        SaathiSessionState.audioInterruptHandler = null
        SaathiSessionState.sessionPauseHandler = null
        SaathiSessionState.sessionStopHandler = null
        SaathiSessionState.sessionResumeHandler = null
        SaathiSessionState.voicePreviewHandler = null
        scope.cancel()
        super.onDestroy()
    }

    companion object {
        const val ACTION_START = "com.saathi.app.ACTION_START"
        const val ACTION_PAUSE = "com.saathi.app.ACTION_PAUSE"
        const val ACTION_STOP = "com.saathi.app.ACTION_STOP"
        const val ACTION_RESUME = "com.saathi.app.ACTION_RESUME"
        const val EXTRA_WS_URL = "ws_url"
        const val EXTRA_LOCALE = "locale"
        const val EXTRA_AUTH_TOKEN = "auth_token"
        const val EXTRA_VOICE_ID = "extra_voice_id"
        const val EXTRA_SPEECH_RATE = "extra_speech_rate"

        private const val CHANNEL_ID = "saathi_active_guidance"
        private const val NOTIFICATION_ID = 4101
        private const val PCM_16K_FRAME_BYTES = 640 // 20 ms at 16 kHz, 16-bit mono
        private const val LOUDSPEAKER_ECHO_GUARD_MS = 450L
        private const val SLEEP_IDLE_SOCKET_MS = 300_000L
        private const val ECHO_BARGE_IN_MULTIPLIER = 4.0
        private const val DUCK_VOLUME = 0.3f
        private const val JITTER_POLL_WAIT_MS = 10L
        private const val LIVE_BURST_ADAPTIVE_MAX_MS = 15_000.0
        private const val MAX_CANCELLED_NARRATION_IDS = 128

        private val AUDIO_INTERRUPTING_CLEAR_REASONS: Set<String> = setOf(
            "barge_in",
            "user_stop",
            "user_pause",
            "language_change",
            "privacy_blocked",
            "goal_change",
            "permission_revoked",
            "screen_locked",
            "session_closed",
            "narration_cancelled",
            "handoff_to_guide",
            "mode_switch",
            "action_completed_obsolete_audio",
            "auto_loop_stopped",
            "takeover",
        )

        /**
         * Returns true ONLY for explicit audio-stopping reasons.
         * Visual-only ring clears (`screen_change`, `no_target`, `task_completed`,
         * `highlight_timeout`) must NEVER flush active spoken audio mid-sentence.
         */
        fun shouldInterruptAudioForClearReason(reason: String): Boolean =
            reason.trim().lowercase() in AUDIO_INTERRUPTING_CLEAR_REASONS
    }
}
