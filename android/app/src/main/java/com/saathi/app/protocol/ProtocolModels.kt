package com.saathi.app.protocol

import kotlinx.serialization.ExperimentalSerializationApi
import kotlinx.serialization.SerialName
import kotlinx.serialization.Serializable
import kotlinx.serialization.json.Json

const val CLOCK_PACKAGE_NAME: String = "com.google.android.deskclock"
val ALLOWED_CLOCK_PACKAGES: List<String> = listOf(
    "com.google.android.deskclock",
    "com.oneplus.deskclock",
    "com.coloros.alarmclock",
    "com.android.deskclock",
)
val ALLOWED_CLOCK_PACKAGE_SET: Set<String> = ALLOWED_CLOCK_PACKAGES.toSet()
const val AUDIO_INPUT_SAMPLE_RATE_HZ: Int = 16000
const val AUDIO_OUTPUT_SAMPLE_RATE_HZ: Int = 24000

@Serializable
enum class ClientKind {
    @SerialName("web_sim")
    WEB_SIM,

    @SerialName("android_clock")
    ANDROID_CLOCK,
}

@Serializable
enum class AgentMode {
    @SerialName("auto")
    AUTO,

    @SerialName("deterministic")
    DETERMINISTIC,

    @SerialName("gemini_live")
    GEMINI_LIVE,

    @SerialName("fixture")
    FIXTURE,
}

@Serializable
enum class LanguageSource {
    @SerialName("manual")
    MANUAL,

    @SerialName("spoken")
    SPOKEN,
}

@Serializable
enum class ScreenType {
    @SerialName("alarm_list")
    ALARM_LIST,

    @SerialName("timer")
    TIMER,

    @SerialName("alarm_edit")
    ALARM_EDIT,

    @SerialName("time_picker")
    TIME_PICKER,

    @SerialName("repeat")
    REPEAT,

    @SerialName("unknown")
    UNKNOWN,
}

@Serializable
enum class DayCode {
    @SerialName("SU")
    SU,

    @SerialName("MO")
    MO,

    @SerialName("TU")
    TU,

    @SerialName("WE")
    WE,

    @SerialName("TH")
    TH,

    @SerialName("FR")
    FR,

    @SerialName("SA")
    SA,
}

@Serializable
enum class ControlRole {
    @SerialName("button")
    BUTTON,

    @SerialName("tab")
    TAB,

    @SerialName("checkbox")
    CHECKBOX,

    @SerialName("switch")
    SWITCH,

    @SerialName("time_hour")
    TIME_HOUR,

    @SerialName("time_minute")
    TIME_MINUTE,

    @SerialName("period_am")
    PERIOD_AM,

    @SerialName("period_pm")
    PERIOD_PM,

    @SerialName("alarm_row")
    ALARM_ROW,

    @SerialName("back")
    BACK,

    @SerialName("save")
    SAVE,
}

@Serializable
enum class ControlKind {
    @SerialName("tab_alarm")
    TAB_ALARM,

    @SerialName("tab_timer")
    TAB_TIMER,

    @SerialName("add_alarm")
    ADD_ALARM,

    @SerialName("alarm_row")
    ALARM_ROW,

    @SerialName("hour_field")
    HOUR_FIELD,

    @SerialName("minute_field")
    MINUTE_FIELD,

    @SerialName("period_am")
    PERIOD_AM,

    @SerialName("period_pm")
    PERIOD_PM,

    @SerialName("day_SU")
    DAY_SU,

    @SerialName("day_MO")
    DAY_MO,

    @SerialName("day_TU")
    DAY_TU,

    @SerialName("day_WE")
    DAY_WE,

    @SerialName("day_TH")
    DAY_TH,

    @SerialName("day_FR")
    DAY_FR,

    @SerialName("day_SA")
    DAY_SA,

    @SerialName("enable_switch")
    ENABLE_SWITCH,

    @SerialName("save")
    SAVE,

    @SerialName("back")
    BACK,

    @SerialName("repeat_open")
    REPEAT_OPEN,

    @SerialName("other")
    OTHER,
}

@Serializable
enum class InterruptReason {
    @SerialName("barge_in")
    BARGE_IN,

    @SerialName("user_action")
    USER_ACTION,

    @SerialName("language_change")
    LANGUAGE_CHANGE,

    @SerialName("goal_change")
    GOAL_CHANGE,
}

@Serializable
enum class PauseReason {
    @SerialName("left_clock")
    LEFT_CLOCK,

    @SerialName("permission_revoked")
    PERMISSION_REVOKED,

    @SerialName("screen_locked")
    SCREEN_LOCKED,

    @SerialName("user_pause")
    USER_PAUSE,
}

@Serializable
enum class SessionStatus {
    @SerialName("listening")
    LISTENING,

    @SerialName("thinking")
    THINKING,

    @SerialName("speaking")
    SPEAKING,

    @SerialName("paused")
    PAUSED,

    @SerialName("disconnected")
    DISCONNECTED,
}

@Serializable
enum class HintStatus {
    @SerialName("active")
    ACTIVE,

    @SerialName("completed")
    COMPLETED,

    @SerialName("clarify")
    CLARIFY,

    @SerialName("stuck")
    STUCK,
}

@Serializable
enum class TranscriptRole {
    @SerialName("user")
    USER,

    @SerialName("assistant")
    ASSISTANT,
}

@Serializable
data class GoalSpec(
    val hour24: Int,
    val minute: Int,
    val days: List<DayCode>,
    val enabled: Boolean = true,
) {
    init {
        require(hour24 in 0..23) { "hour24 must be in 0..23" }
        require(minute in 0..59) { "minute must be in 0..59" }
    }
}

/**
 * Strictly allowlisted UI control snapshot.
 * NEVER carries screen coordinates/Rect, personal alarm labels, arbitrary EditText content,
 * password values, notifications, raw accessibility trees, or screenshots.
 */
@Serializable
data class ControlItem(
    val id: String,
    val role: ControlRole,
    val kind: ControlKind,
    val label: String,
    val checked: Boolean? = null,
    val enabled: Boolean = true,
    val visible: Boolean = true,
    val selected: Boolean? = null,
    val alarmId: String? = null,
    val hour24: Int? = null,
    val minute: Int? = null,
    val days: List<DayCode>? = null,
)

@Serializable
data class PersistedAlarm(
    val alarmId: String,
    val hour24: Int,
    val minute: Int,
    val days: List<DayCode>,
    val enabled: Boolean,
    val daysKnown: Boolean,
)

@Serializable
sealed class ClientMessage

@Serializable
@SerialName("start")
data class StartMessage(
    val clientKind: ClientKind = ClientKind.ANDROID_CLOCK,
    val locale: String,
    val micAvailable: Boolean,
    val goal: GoalSpec? = null,
    val mode: AgentMode = AgentMode.AUTO,
    val audioFrameProtocol: Int = 0,
) : ClientMessage()

@Serializable
@SerialName("language")
data class LanguageMessage(
    val locale: String,
    val source: LanguageSource,
) : ClientMessage()

@Serializable
@SerialName("goal_update")
data class GoalUpdateMessage(
    val goalRev: Int,
    val hour24: Int,
    val minute: Int,
    val days: List<DayCode>,
    val enabled: Boolean = true,
) : ClientMessage()

@Serializable
@SerialName("controls")
data class ControlsMessage(
    val screen: ScreenType,
    val screenRev: Int,
    val goalRev: Int,
    val guidanceRev: Int,
    val appId: String = CLOCK_PACKAGE_NAME,
    val controls: List<ControlItem>,
    val persistedAlarms: List<PersistedAlarm>,
) : ClientMessage()

@Serializable
@SerialName("highlight_result")
data class HighlightResultMessage(
    val requestId: String,
    val controlId: String,
    val screenRev: Int,
    val goalRev: Int,
    val guidanceRev: Int,
    val rendered: Boolean,
    val reason: String? = null,
) : ClientMessage()

@Serializable
@SerialName("interrupt")
data class InterruptMessage(
    val reason: InterruptReason,
    val playbackGen: Int,
) : ClientMessage()

@Serializable
@SerialName("text_input")
data class TextInputMessage(
    val text: String,
    val screenRev: Int,
    val goalRev: Int,
) : ClientMessage()

@Serializable
@SerialName("repeat")
data class RepeatMessage(
    val screenRev: Int,
    val goalRev: Int,
    val guidanceRev: Int,
) : ClientMessage()

@Serializable
@SerialName("pause")
data class PauseMessage(
    val reason: PauseReason,
) : ClientMessage()

@Serializable
@SerialName("resume")
data class ResumeMessage(
    val reason: String = "user_resume",
) : ClientMessage()

@Serializable
@SerialName("stop")
data class StopMessage(
    val reason: String = "user_stop",
) : ClientMessage()

// ---------------------------------------------------------------------------
// Protocol v2: Universal app-agnostic enums & models
// ---------------------------------------------------------------------------

@Serializable
enum class ElementRole {
    @SerialName("button")
    BUTTON,

    @SerialName("switch")
    SWITCH,

    @SerialName("checkbox")
    CHECKBOX,

    @SerialName("tab")
    TAB,

    @SerialName("text_field")
    TEXT_FIELD,

    @SerialName("list_item")
    LIST_ITEM,

    @SerialName("slider")
    SLIDER,

    @SerialName("link")
    LINK,

    @SerialName("dialog")
    DIALOG,

    @SerialName("menu")
    MENU,

    @SerialName("heading")
    HEADING,

    @SerialName("icon")
    ICON,

    @SerialName("other")
    OTHER,
}

@Serializable
enum class Orientation {
    @SerialName("portrait")
    PORTRAIT,

    @SerialName("landscape")
    LANDSCAPE,
}

@Serializable
enum class SafetyClassification {
    @SerialName("safe")
    SAFE,

    @SerialName("caution")
    CAUTION,

    @SerialName("privacy_blocked")
    PRIVACY_BLOCKED,

    @SerialName("refused")
    REFUSED,
}

@Serializable
enum class ErrorCategory {
    @SerialName("recoverable")
    RECOVERABLE,

    @SerialName("retryable")
    RETRYABLE,

    @SerialName("user_action_required")
    USER_ACTION_REQUIRED,

    @SerialName("permission")
    PERMISSION,

    @SerialName("authentication")
    AUTHENTICATION,

    @SerialName("connectivity")
    CONNECTIVITY,

    @SerialName("model")
    MODEL,

    @SerialName("safety")
    SAFETY,

    @SerialName("fatal")
    FATAL,
}

@Serializable
enum class SessionPhase {
    @SerialName("IDLE")
    IDLE,

    @SerialName("INITIALIZING")
    INITIALIZING,

    @SerialName("CONNECTING")
    CONNECTING,

    @SerialName("CONNECTED")
    CONNECTED,

    @SerialName("LISTENING")
    LISTENING,

    @SerialName("PROCESSING")
    PROCESSING,

    @SerialName("SPEAKING")
    SPEAKING,

    @SerialName("WAITING_FOR_USER")
    WAITING_FOR_USER,

    @SerialName("RECONNECTING")
    RECONNECTING,

    @SerialName("OFFLINE")
    OFFLINE,

    @SerialName("PAUSED")
    PAUSED,

    @SerialName("PRIVACY_RESTRICTED")
    PRIVACY_RESTRICTED,

    @SerialName("FAILED")
    FAILED,

    @SerialName("TERMINATED")
    TERMINATED,
}

/**
 * Protocol v2 sanitized, app-agnostic UI element derived from the accessibility tree.
 * Never carries raw pixel coordinates, passwords, OTPs, emails, phone numbers, or API keys.
 */
@Serializable
data class UiElement(
    val id: String,
    val parentId: String? = null,
    val childIds: List<String> = emptyList(),
    val text: String? = null,
    val contentDescription: String? = null,
    val resourceId: String? = null,
    val role: ElementRole = ElementRole.OTHER,
    val boundsNorm: List<Float>? = null,
    val clickable: Boolean = false,
    val scrollable: Boolean = false,
    val checkable: Boolean = false,
    val checked: Boolean? = null,
    val enabled: Boolean = true,
    val selected: Boolean? = null,
    val visible: Boolean = true,
    val sensitiveRedacted: Boolean = false,
) {
    init {
        if (boundsNorm != null) {
            require(boundsNorm.size == 4) { "boundsNorm must contain exactly 4 floats" }
            require(boundsNorm.all { it.isFinite() && it in 0.0f..1.0f }) {
                "boundsNorm values must be finite numbers in [0.0, 1.0]"
            }
            require(boundsNorm[2] >= boundsNorm[0] && boundsNorm[3] >= boundsNorm[1]) {
                "boundsNorm must satisfy x2 >= x1 and y2 >= y1"
            }
        }
    }
}

@Serializable
@SerialName("screen_observation")
data class ScreenObservationMessage(
    val appPackage: String,
    val appLabel: String? = null,
    val activityName: String? = null,
    val screenTitle: String? = null,
    val screenVersion: Int,
    val timestampMs: Long,
    val viewportWidth: Int,
    val viewportHeight: Int,
    val orientation: Orientation = Orientation.PORTRAIT,
    val elements: List<UiElement> = emptyList(),
    val sensitiveDetected: Boolean = false,
    val visualFallbackAllowed: Boolean = false,
    val visualSummary: String? = null,
    val goalRev: Int = 0,
    val guidanceRev: Int = 0,
) : ClientMessage() {
    init {
        require(screenVersion >= 0) { "screenVersion must be >= 0" }
        require(timestampMs >= 0L) { "timestampMs must be >= 0" }
        require(viewportWidth > 0) { "viewportWidth must be > 0" }
        require(viewportHeight > 0) { "viewportHeight must be > 0" }
        require(elements.size <= 200) { "elements exceeds max allowed count (200)" }
    }
}

@Serializable
@SerialName("task_intent")
data class TaskIntentMessage(
    val intentText: String,
    val locale: String = "en-IN",
    val screenVersion: Int,
    val goalRev: Int = 0,
    val resumedAfterDisconnect: Boolean = false,
) : ClientMessage() {
    init {
        require(intentText.isNotBlank() && intentText.length <= 400) {
            "intentText must be 1..400 characters"
        }
        require(screenVersion >= 0) { "screenVersion must be >= 0" }
    }
}

@Serializable
@SerialName("privacy_state")
data class PrivacyStateMessage(
    val active: Boolean,
    val reason: String,
    val micMuted: Boolean,
    val userConfirmedResume: Boolean = false,
) : ClientMessage() {
    init {
        require(reason.isNotBlank() && reason.length <= 128) {
            "privacy_state.reason must be 1..128 characters"
        }
    }
}

@Serializable
@SerialName("voice_config")
data class VoiceConfigMessage(
    val locale: String,
    val voiceId: String,
    val speechRate: Float,
) : ClientMessage() {
    init {
        require(voiceId.isNotBlank() && voiceId.length <= 64) {
            "voice_config.voiceId must be 1..64 characters"
        }
        require(speechRate.isFinite() && speechRate in 0.5f..2.0f) {
            "voice_config.speechRate must be in [0.5, 2.0]"
        }
    }
}

@Serializable
sealed class ServerMessage

@Serializable
@SerialName("session_ready")
data class SessionReadyMessage(
    val sessionId: String,
    val modelId: String,
    val mode: AgentMode,
    val locale: String,
    val audioInHz: Int,
    val audioOutHz: Int,
    val fixtureMode: Boolean = false,
    val audioFrameProtocol: Int = 0,
) : ServerMessage()

@Serializable
@SerialName("state")
data class StateMessage(
    val status: SessionStatus,
    val playbackGen: Int,
) : ServerMessage()

@Serializable
@SerialName("goal")
data class GoalMessage(
    val goalRev: Int,
    val hour24: Int,
    val minute: Int,
    val days: List<DayCode>,
    val enabled: Boolean,
    val confirmed: Boolean,
) : ServerMessage()

@Serializable
@SerialName("hint")
data class HintMessage(
    val guidanceRev: Int,
    val screenRev: Int,
    val goalRev: Int,
    val locale: String,
    val text: String,
    val speak: Boolean,
    val playbackGen: Int,
    val status: HintStatus,
) : ServerMessage()

@Serializable
@SerialName("highlight")
data class HighlightMessage(
    val requestId: String,
    val controlId: String,
    val screenRev: Int,
    val goalRev: Int,
    val guidanceRev: Int,
    val cueLabel: String,
) : ServerMessage()

@Serializable
@SerialName("clear_highlight")
data class ClearHighlightMessage(
    val reason: String,
    val screenRev: Int,
    val guidanceRev: Int,
    val playbackGen: Int,
) : ServerMessage()

@Serializable
@SerialName("transcript")
data class TranscriptMessage(
    val role: TranscriptRole,
    val text: String,
    val final: Boolean,
) : ServerMessage()

@Serializable
@SerialName("error")
data class ErrorMessage(
    val code: String,
    val message: String,
    val recoverable: Boolean,
) : ServerMessage()

@Serializable
@SerialName("stopped")
data class StoppedMessage(
    val reason: String,
) : ServerMessage()

// ---------------------------------------------------------------------------
// Protocol v2: Server -> Client messages
// ---------------------------------------------------------------------------

@Serializable
@SerialName("session_state")
data class SessionStateMessage(
    val phase: SessionPhase,
    val reason: String? = null,
    val transitionSeq: Int,
    val playbackGen: Int,
) : ServerMessage() {
    init {
        require(transitionSeq >= 0) { "transitionSeq must be >= 0" }
        require(playbackGen >= 0) { "playbackGen must be >= 0" }
    }
}

@Serializable
@SerialName("typed_error")
data class TypedErrorMessage(
    val diagnosticCode: String,
    val category: ErrorCategory,
    val userMessage: String,
    val recoveryAction: String,
    val retryable: Boolean,
    val retryAfterMs: Int? = null,
    val targetUiState: String,
) : ServerMessage()

@Serializable
@SerialName("agent_guidance")
data class AgentGuidanceMessage(
    val currentGoal: String,
    val screenInterpretation: String,
    val recommendedAction: String,
    val targetElementId: String? = null,
    val supportingEvidence: List<String> = emptyList(),
    val expectedNextState: String,
    val verificationCriteria: String,
    val clarificationNeeded: Boolean = false,
    val clarificationQuestion: String? = null,
    val spokenInstruction: String,
    val safetyClassification: SafetyClassification = SafetyClassification.SAFE,
    val screenVersion: Int,
    val guidanceRev: Int,
    val routingLevel: Int,
    val playbackGen: Int,
    val cueLabel: String? = null,
    val highlightRendered: Boolean = false,
) : ServerMessage() {
    init {
        require(screenVersion >= 0) { "screenVersion must be >= 0" }
        require(guidanceRev >= 0) { "guidanceRev must be >= 0" }
        require(routingLevel in 0..3) { "routingLevel must be in 0..3" }
        require(playbackGen >= 0) { "playbackGen must be >= 0" }
    }
}

@Serializable
@SerialName("task_completed")
data class TaskCompletedMessage(
    val summary: String,
    val verifiedEvidence: List<String> = emptyList(),
    val totalSteps: Int,
    val routingLevelsUsed: List<Int> = emptyList(),
    val suggestedNextStep: String? = null,
    val offerPrompt: String? = null,
) : ServerMessage() {
    init {
        require(totalSteps >= 0) { "totalSteps must be >= 0" }
        require(routingLevelsUsed.all { it in 0..3 }) {
            "routingLevelsUsed entries must be in 0..3"
        }
    }
}

@Serializable
enum class ExecutionMode {
    @SerialName("guide")
    GUIDE,

    @SerialName("auto")
    AUTO,
}

@Serializable
enum class ActionKind {
    @SerialName("tap")
    TAP,

    @SerialName("long_press")
    LONG_PRESS,

    @SerialName("scroll_down")
    SCROLL_DOWN,

    @SerialName("scroll_up")
    SCROLL_UP,

    @SerialName("swipe_left")
    SWIPE_LEFT,

    @SerialName("swipe_right")
    SWIPE_RIGHT,

    @SerialName("adjust_slider")
    ADJUST_SLIDER,

    @SerialName("navigate_back")
    NAVIGATE_BACK,

    @SerialName("go_home")
    GO_HOME,

    @SerialName("open_app")
    OPEN_APP,

    @SerialName("type_text")
    TYPE_TEXT,
}

@Serializable
@SerialName("execution_mode")
data class ExecutionModeMessage(
    val executionMode: ExecutionMode,
) : ClientMessage()

@Serializable
@SerialName("action_result")
data class ActionResultMessage(
    val requestId: String,
    val action: ActionKind,
    val targetElementId: String? = null,
    val screenVersion: Int,
    val goalRev: Int,
    val guidanceRev: Int,
    val executed: Boolean,
    val reason: String? = null,
) : ClientMessage() {
    init {
        require(requestId.isNotBlank() && requestId.length <= 64) {
            "action_result.requestId must be 1..64 characters"
        }
        require(screenVersion >= 0) { "screenVersion must be >= 0" }
        require(goalRev >= 0) { "goalRev must be >= 0" }
        require(guidanceRev >= 0) { "guidanceRev must be >= 0" }
    }
}

@Serializable
@SerialName("audio_end")
data class AudioEndMessage(
    val reason: String = "vad_silence",
) : ClientMessage()

@Serializable
@SerialName("perform_action")
data class PerformActionMessage(
    val requestId: String,
    val action: ActionKind,
    val targetElementId: String? = null,
    val text: String? = null,
    val appName: String? = null,
    val submit: Boolean = false,
    val sliderPercent: Int? = null,
    val screenVersion: Int,
    val goalRev: Int,
    val guidanceRev: Int,
    val cueLabel: String = "Working…",
) : ServerMessage() {
    init {
        require(requestId.isNotBlank() && requestId.length <= 64) {
            "perform_action.requestId must be 1..64 characters"
        }
        require(sliderPercent == null || sliderPercent in 0..100) {
            "sliderPercent must be 0..100"
        }
        require(screenVersion >= 0) { "screenVersion must be >= 0" }
        require(goalRev >= 0) { "goalRev must be >= 0" }
        require(guidanceRev >= 0) { "guidanceRev must be >= 0" }
    }
}

object SaathiJson {
    @OptIn(ExperimentalSerializationApi::class)
    val strict: Json = Json {
        classDiscriminator = "type"
        encodeDefaults = true
        explicitNulls = true
        ignoreUnknownKeys = false
        isLenient = false
    }

    fun encodeClientMessage(message: ClientMessage): String =
        strict.encodeToString(ClientMessage.serializer(), message)

    fun decodeClientMessage(raw: String): ClientMessage =
        strict.decodeFromString(ClientMessage.serializer(), raw)

    fun encodeServerMessage(message: ServerMessage): String =
        strict.encodeToString(ServerMessage.serializer(), message)

    fun decodeServerMessage(raw: String): ServerMessage =
        strict.decodeFromString(ServerMessage.serializer(), raw)
}
