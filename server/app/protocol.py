"""Strict typed wire protocol models (Pydantic v2, extra='forbid').

All client and server frames adhere to the Saathi Shared Wire Protocol Contract.
No coordinates, personal alarm labels, raw accessibility trees, password fields,
notifications, screenshots, or secrets are accepted or emitted.
"""

from __future__ import annotations

import math
import re
from typing import Annotated, Literal, Union

from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, field_validator

from app.errors import ErrorCategoryLiteral
from app.state_machine import SessionPhaseLiteral


AUDIO_IN_HZ = 16000
AUDIO_OUT_HZ = 24000

DayCode = Literal["SU", "MO", "TU", "WE", "TH", "FR", "SA"]
CANONICAL_DAYS: tuple[DayCode, ...] = ("SU", "MO", "TU", "WE", "TH", "FR", "SA")
WEEKDAYS: tuple[DayCode, ...] = ("MO", "TU", "WE", "TH", "FR")

ScreenType = Literal[
    "alarm_list", "timer", "alarm_edit", "time_picker", "repeat", "unknown"
]
AppId = Literal[
    "saathi.web.sim_clock",
    "com.google.android.deskclock",
    "com.oneplus.deskclock",
    "com.coloros.alarmclock",
    "com.android.deskclock",
]
ClientKind = Literal["web_sim", "android_clock"]
StartMode = Literal["auto", "deterministic", "gemini_live"]
SessionMode = Literal["gemini_live", "deterministic", "fixture"]
LanguageSource = Literal["manual", "spoken"]
ControlRole = Literal[
    "button",
    "tab",
    "checkbox",
    "switch",
    "time_hour",
    "time_minute",
    "period_am",
    "period_pm",
    "alarm_row",
    "back",
    "save",
]
ControlKind = Literal[
    "tab_alarm",
    "tab_timer",
    "add_alarm",
    "alarm_row",
    "hour_field",
    "minute_field",
    "period_am",
    "period_pm",
    "day_SU",
    "day_MO",
    "day_TU",
    "day_WE",
    "day_TH",
    "day_FR",
    "day_SA",
    "enable_switch",
    "save",
    "back",
    "repeat_open",
    "other",
]
InterruptReason = Literal[
    "barge_in", "user_action", "language_change", "goal_change"
]
PauseReason = Literal[
    "left_clock", "permission_revoked", "screen_locked", "user_pause"
]
AgentStatus = Literal[
    "listening", "thinking", "speaking", "paused", "disconnected"
]
HintStatus = Literal["active", "completed", "clarify", "stuck"]

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_LOCALE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Za-z0-9]{2,8})*$")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"\+?\d[\d\s().-]{7,}\d")
_COORDS_RE = re.compile(r"\(\s*\d{1,5}\s*,\s*\d{1,5}\s*\)|\b\d{1,5}px\b")
_SENSITIVE_LABEL_TERMS = (
    "password",
    "passcode",
    "otp",
    "pin code",
    "secret",
    "api_key",
    "apikey",
    "bearer ",
    "aiza",
    "notification",
    "raw_tree",
    "accessibilitynodeinfo",
    "screenshot",
    "bounds=",
)
_PERSONAL_LABEL_TERMS = (
    "call mom",
    "call dad",
    "take medicine",
    "medicine",
    "pill",
    "doctor",
    "meeting",
    "birthday",
    "gym with",
    "pay rent",
    "flight to",
)


def _validate_safe_id(value: str, field_name: str) -> str:
    if not _SAFE_ID_RE.fullmatch(value):
        raise ValueError(f"{field_name} contains disallowed characters")
    return value


def _validate_locale(value: str) -> str:
    if not _LOCALE_RE.fullmatch(value):
        raise ValueError("locale must be a valid BCP-47 tag")
    return value


def _validate_safe_label(value: str | None) -> str | None:
    if value is None:
        return None
    if "\n" in value or "\r" in value or "\x00" in value:
        raise ValueError("label must not contain control characters")
    if len(value) > 64:
        raise ValueError("label exceeds maximum safe length (64)")
    lowered = value.lower()
    for term in _SENSITIVE_LABEL_TERMS:
        if term in lowered:
            raise ValueError("label contains disallowed sensitive content")
    for term in _PERSONAL_LABEL_TERMS:
        if term in lowered:
            raise ValueError("personal alarm labels are not permitted")
    if _EMAIL_RE.search(value) or _PHONE_RE.search(value) or _COORDS_RE.search(value):
        raise ValueError("label contains disallowed private or coordinate pattern")
    return value


def normalize_days(days: list[DayCode]) -> list[DayCode]:
    """Deduplicate and order days canonically SU..SA."""
    present = set(days)
    return [d for d in CANONICAL_DAYS if d in present]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


# ---------------------------------------------------------------------------
# Shared sub-models
# ---------------------------------------------------------------------------


class GoalSpec(StrictModel):
    hour24: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    days: list[DayCode] = Field(min_length=1, max_length=7)
    enabled: bool = True

    @field_validator("days")
    @classmethod
    def _clean_days(cls, v: list[DayCode]) -> list[DayCode]:
        return normalize_days(v)


class ControlItem(StrictModel):
    id: str = Field(min_length=1, max_length=64)
    role: ControlRole
    kind: ControlKind
    label: str | None = None
    checked: bool | None = None
    enabled: bool = True
    visible: bool = True
    selected: bool | None = None
    alarmId: str | None = None
    hour24: int | None = Field(default=None, ge=0, le=23)
    minute: int | None = Field(default=None, ge=0, le=59)
    days: list[DayCode] | None = None

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_safe_id(v, "control.id")

    @field_validator("alarmId")
    @classmethod
    def _check_alarm_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_safe_id(v, "control.alarmId")

    @field_validator("label")
    @classmethod
    def _check_label(cls, v: str | None) -> str | None:
        return _validate_safe_label(v)

    @field_validator("days")
    @classmethod
    def _clean_days(cls, v: list[DayCode] | None) -> list[DayCode] | None:
        if v is None:
            return None
        return normalize_days(v)


class PersistedAlarm(StrictModel):
    alarmId: str = Field(min_length=1, max_length=64)
    hour24: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    days: list[DayCode] = Field(default_factory=list, max_length=7)
    enabled: bool
    daysKnown: bool = True

    @field_validator("alarmId")
    @classmethod
    def _check_alarm_id(cls, v: str) -> str:
        return _validate_safe_id(v, "persistedAlarm.alarmId")

    @field_validator("days")
    @classmethod
    def _clean_days(cls, v: list[DayCode]) -> list[DayCode]:
        return normalize_days(v)


# ---------------------------------------------------------------------------
# Client -> Server messages
# ---------------------------------------------------------------------------


class StartMessage(StrictModel):
    type: Literal["start"] = "start"
    clientKind: ClientKind
    locale: str = "te-IN"
    micAvailable: bool = True
    goal: GoalSpec | None = None
    mode: StartMode = "auto"
    audioFrameProtocol: int = Field(default=0, ge=0, le=1)

    @field_validator("locale")
    @classmethod
    def _check_locale(cls, v: str) -> str:
        return _validate_locale(v)


class LanguageMessage(StrictModel):
    type: Literal["language"] = "language"
    locale: str
    source: LanguageSource = "manual"

    @field_validator("locale")
    @classmethod
    def _check_locale(cls, v: str) -> str:
        return _validate_locale(v)


class GoalUpdateMessage(StrictModel):
    type: Literal["goal_update"] = "goal_update"
    goalRev: int = Field(ge=0)
    hour24: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    days: list[DayCode] = Field(min_length=1, max_length=7)
    enabled: bool = True

    @field_validator("days")
    @classmethod
    def _clean_days(cls, v: list[DayCode]) -> list[DayCode]:
        return normalize_days(v)


class ControlsMessage(StrictModel):
    type: Literal["controls"] = "controls"
    screen: ScreenType
    screenRev: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    appId: AppId
    controls: list[ControlItem] = Field(default_factory=list, max_length=100)
    persistedAlarms: list[PersistedAlarm] = Field(default_factory=list, max_length=50)


class HighlightResultMessage(StrictModel):
    type: Literal["highlight_result"] = "highlight_result"
    requestId: str = Field(min_length=1, max_length=64)
    controlId: str = Field(min_length=1, max_length=64)
    screenRev: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    rendered: bool
    reason: str | None = Field(default=None, max_length=128)

    @field_validator("requestId", "controlId")
    @classmethod
    def _check_ids(cls, v: str) -> str:
        return _validate_safe_id(v, "highlight_result.id")


class InterruptMessage(StrictModel):
    type: Literal["interrupt"] = "interrupt"
    reason: InterruptReason
    playbackGen: int = Field(ge=0)


class TextInputMessage(StrictModel):
    type: Literal["text_input"] = "text_input"
    text: str = Field(min_length=1, max_length=400)
    screenRev: int = Field(ge=0)
    goalRev: int = Field(ge=0)

    @field_validator("text")
    @classmethod
    def _check_text(cls, v: str) -> str:
        if "\x00" in v:
            raise ValueError("text contains null byte")
        return v


class RepeatMessage(StrictModel):
    type: Literal["repeat"] = "repeat"
    screenRev: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)


class PauseMessage(StrictModel):
    type: Literal["pause"] = "pause"
    reason: PauseReason


class ResumeMessage(StrictModel):
    type: Literal["resume"] = "resume"
    reason: Literal["user_resume"] = "user_resume"


class StopMessage(StrictModel):
    type: Literal["stop"] = "stop"
    reason: Literal["user_stop"] = "user_stop"


# ---------------------------------------------------------------------------
# Protocol v2: Universal app-agnostic models & validators
# ---------------------------------------------------------------------------

ElementRole = Literal[
    "button",
    "switch",
    "checkbox",
    "tab",
    "text_field",
    "list_item",
    "slider",
    "link",
    "dialog",
    "menu",
    "heading",
    "icon",
    "other",
]
Orientation = Literal["portrait", "landscape"]
SafetyClassification = Literal["safe", "caution", "privacy_blocked", "refused"]

_APP_PACKAGE_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*(\.[A-Za-z0-9_]+)*$")
_RESOURCE_ID_RE = re.compile(r"^[A-Za-z0-9_.:/$()-]{1,160}$")
_SECRET_KEY_RE = re.compile(
    r"(AIza[0-9A-Za-z_\-]{8,}|sk-[0-9A-Za-z_\-]{8,}|Bearer\s+\S+|-----BEGIN\s+[A-Z ]*KEY-----)",
    re.IGNORECASE,
)
_V2_SENSITIVE_TERMS = (
    "passcode",
    "otp",
    "pin code",
    "cvv",
    "api_key",
    "apikey",
    "private key",
    "raw_tree",
    "accessibilitynodeinfo",
    "bounds=",
)
_V2_CREDENTIAL_PHRASE_RE = re.compile(
    r"(?:password\s*[:=]|(?:enter|confirm|current|new|my|your)\s+password\b|"
    r"\bpassword\s+is\b|\bsecret\s*[:=]|(?:my|your|app|client)\s+secret\b)",
    re.IGNORECASE,
)


def _validate_v2_secret_free(value: str, field_name: str, max_len: int) -> str:
    if "\x00" in value or "\r" in value or "\n" in value:
        raise ValueError(f"{field_name} must not contain control characters")
    if len(value) > max_len:
        raise ValueError(f"{field_name} exceeds maximum length ({max_len})")
    lowered = value.lower()
    if (
        "api_key" in lowered
        or "apikey" in lowered
        or "bearer " in lowered
        or "aiza" in lowered
        or _SECRET_KEY_RE.search(value)
    ):
        raise ValueError(f"{field_name} contains disallowed secret material")
    if _EMAIL_RE.search(value) or _PHONE_RE.search(value):
        raise ValueError(f"{field_name} contains disallowed private contact pattern")
    return value


def _validate_v2_safe_text(
    value: str | None, field_name: str, max_len: int
) -> str | None:
    if value is None:
        return None
    cleaned = _validate_v2_secret_free(value, field_name, max_len)
    lowered = cleaned.lower()
    for term in _V2_SENSITIVE_TERMS:
        if term in lowered:
            raise ValueError(f"{field_name} contains disallowed sensitive content")
    if _V2_CREDENTIAL_PHRASE_RE.search(cleaned):
        raise ValueError(f"{field_name} contains disallowed credential phrase")
    return cleaned


def _validate_bounds_norm(value: list[float] | None) -> list[float] | None:
    if value is None:
        return None
    if len(value) != 4:
        raise ValueError("boundsNorm must contain exactly 4 floats [x1, y1, x2, y2]")
    for coord in value:
        if not math.isfinite(coord) or coord < 0.0 or coord > 1.0:
            raise ValueError("boundsNorm values must be finite numbers in [0.0, 1.0]")
    if value[2] < value[0] or value[3] < value[1]:
        raise ValueError("boundsNorm must satisfy x2 >= x1 and y2 >= y1")
    return value


def _validate_app_package(value: str) -> str:
    if len(value) > 128 or not _APP_PACKAGE_RE.fullmatch(value):
        raise ValueError("appPackage must be a valid dotted package identifier")
    return value


def _validate_resource_id(value: str | None, field_name: str) -> str | None:
    if value is None:
        return None
    if not _RESOURCE_ID_RE.fullmatch(value):
        raise ValueError(f"{field_name} contains disallowed characters")
    return value


class UiElement(StrictModel):
    """Sanitized, app-agnostic UI element from an accessibility tree."""

    id: str = Field(min_length=1, max_length=64)
    parentId: str | None = None
    childIds: list[str] = Field(default_factory=list, max_length=64)
    text: str | None = None
    contentDescription: str | None = None
    resourceId: str | None = None
    role: ElementRole = "other"
    boundsNorm: list[float] | None = None
    clickable: bool = False
    scrollable: bool = False
    checkable: bool = False
    checked: bool | None = None
    enabled: bool = True
    selected: bool | None = None
    visible: bool = True
    sensitiveRedacted: bool = False

    @field_validator("id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        return _validate_safe_id(v, "element.id")

    @field_validator("parentId")
    @classmethod
    def _check_parent_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_safe_id(v, "element.parentId")

    @field_validator("childIds")
    @classmethod
    def _check_child_ids(cls, v: list[str]) -> list[str]:
        return [_validate_safe_id(cid, "element.childIds") for cid in v]

    @field_validator("text")
    @classmethod
    def _check_text(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "element.text", 160)

    @field_validator("contentDescription")
    @classmethod
    def _check_content_desc(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "element.contentDescription", 160)

    @field_validator("resourceId")
    @classmethod
    def _check_resource_id(cls, v: str | None) -> str | None:
        return _validate_resource_id(v, "element.resourceId")

    @field_validator("boundsNorm")
    @classmethod
    def _check_bounds(cls, v: list[float] | None) -> list[float] | None:
        return _validate_bounds_norm(v)


class ScreenObservationMessage(StrictModel):
    """Protocol v2 generic screen observation snapshot (client -> server)."""

    type: Literal["screen_observation"] = "screen_observation"
    appPackage: str = Field(min_length=1, max_length=128)
    appLabel: str | None = None
    activityName: str | None = None
    screenTitle: str | None = None
    screenVersion: int = Field(ge=0)
    timestampMs: int = Field(ge=0)
    viewportWidth: int = Field(gt=0)
    viewportHeight: int = Field(gt=0)
    orientation: Orientation = "portrait"
    elements: list[UiElement] = Field(default_factory=list, max_length=200)
    sensitiveDetected: bool = False
    visualFallbackAllowed: bool = False
    visualSummary: str | None = None
    goalRev: int = Field(default=0, ge=0)
    guidanceRev: int = Field(default=0, ge=0)

    @field_validator("appPackage")
    @classmethod
    def _check_package(cls, v: str) -> str:
        return _validate_app_package(v)

    @field_validator("appLabel")
    @classmethod
    def _check_app_label(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "screen_observation.appLabel", 64)

    @field_validator("activityName")
    @classmethod
    def _check_activity(cls, v: str | None) -> str | None:
        return _validate_resource_id(v, "screen_observation.activityName")

    @field_validator("screenTitle")
    @classmethod
    def _check_screen_title(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "screen_observation.screenTitle", 128)

    @field_validator("visualSummary")
    @classmethod
    def _check_visual_summary(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "screen_observation.visualSummary", 400)


class TaskIntentMessage(StrictModel):
    """Protocol v2 user goal/intent utterance (client -> server)."""

    type: Literal["task_intent"] = "task_intent"
    intentText: str = Field(min_length=1, max_length=400)
    locale: str = "en-IN"
    screenVersion: int = Field(ge=0)
    goalRev: int = Field(default=0, ge=0)
    resumedAfterDisconnect: bool = False

    @field_validator("intentText")
    @classmethod
    def _check_intent_text(cls, v: str) -> str:
        cleaned = _validate_v2_safe_text(v, "task_intent.intentText", 400)
        assert cleaned is not None
        return cleaned

    @field_validator("locale")
    @classmethod
    def _check_locale(cls, v: str) -> str:
        return _validate_locale(v)


class PrivacyStateMessage(StrictModel):
    """Protocol v2 privacy/sensitive-screen state sync (client -> server)."""

    type: Literal["privacy_state"] = "privacy_state"
    active: bool
    reason: str = Field(min_length=1, max_length=128)
    micMuted: bool
    userConfirmedResume: bool = False

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _validate_v2_secret_free(v, "privacy_state.reason", 128)


class VoiceConfigMessage(StrictModel):
    """Protocol v2 voice preference update (client -> server)."""

    type: Literal["voice_config"] = "voice_config"
    locale: str
    voiceId: str = Field(min_length=1, max_length=64)
    speechRate: float = Field(ge=0.5, le=2.0)

    @field_validator("locale")
    @classmethod
    def _check_locale(cls, v: str) -> str:
        return _validate_locale(v)

    @field_validator("voiceId")
    @classmethod
    def _check_voice_id(cls, v: str) -> str:
        return _validate_safe_id(v, "voice_config.voiceId")


ExecutionMode = Literal["guide", "auto"]
ActionKind = Literal[
    "tap",
    "long_press",
    "scroll_down",
    "scroll_up",
    "swipe_left",
    "swipe_right",
    "adjust_slider",
    "navigate_back",
    "go_home",
    "open_app",
    "type_text",
]


class ExecutionModeMessage(StrictModel):
    """Protocol v2 assistance execution mode switch (client -> server)."""

    type: Literal["execution_mode"] = "execution_mode"
    executionMode: ExecutionMode


class ActionResultMessage(StrictModel):
    """Protocol v2 result ACK after attempting an Auto Mode action (client -> server)."""

    type: Literal["action_result"] = "action_result"
    requestId: str = Field(min_length=1, max_length=64)
    action: ActionKind
    targetElementId: str | None = Field(default=None, max_length=64)
    screenVersion: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    executed: bool
    reason: str | None = Field(default=None, max_length=128)

    @field_validator("requestId")
    @classmethod
    def _check_request_id(cls, v: str) -> str:
        return _validate_safe_id(v, "action_result.requestId")

    @field_validator("targetElementId")
    @classmethod
    def _check_target_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_safe_id(v, "action_result.targetElementId")

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_v2_secret_free(v, "action_result.reason", 128)


class AudioEndMessage(StrictModel):
    """Protocol v2 explicit end-of-utterance signal (client -> server)."""

    type: Literal["audio_end"] = "audio_end"
    reason: str = Field(default="vad_silence", max_length=64)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str) -> str:
        return _validate_safe_id(v, "audio_end.reason")


class PerformActionMessage(StrictModel):
    """Protocol v2 Auto Mode action request (server -> client)."""

    type: Literal["perform_action"] = "perform_action"
    requestId: str = Field(min_length=1, max_length=64)
    action: ActionKind
    targetElementId: str | None = Field(default=None, max_length=64)
    text: str | None = Field(default=None, max_length=160)
    appName: str | None = Field(default=None, max_length=64)
    submit: bool = False
    sliderPercent: int | None = Field(default=None, ge=0, le=100)
    screenVersion: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    cueLabel: str = Field(default="Working…", max_length=64)

    @field_validator("requestId")
    @classmethod
    def _check_request_id(cls, v: str) -> str:
        return _validate_safe_id(v, "perform_action.requestId")

    @field_validator("targetElementId")
    @classmethod
    def _check_target_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_safe_id(v, "perform_action.targetElementId")

    @field_validator("text")
    @classmethod
    def _check_text(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "perform_action.text", 160)

    @field_validator("appName")
    @classmethod
    def _check_app_name(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "perform_action.appName", 64)

    @field_validator("cueLabel")
    @classmethod
    def _check_cue_label(cls, v: str) -> str:
        return _validate_v2_secret_free(v, "perform_action.cueLabel", 64)


# ---------------------------------------------------------------------------
# Protocol v2: Server -> Client messages
# ---------------------------------------------------------------------------


class SessionStateMessage(StrictModel):
    """Authoritative 14-state lifecycle frame (server -> client)."""

    type: Literal["session_state"] = "session_state"
    phase: SessionPhaseLiteral
    reason: str | None = Field(default=None, max_length=128)
    transitionSeq: int = Field(ge=0)
    playbackGen: int = Field(ge=0)

    @field_validator("reason")
    @classmethod
    def _check_reason(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_v2_secret_free(v, "session_state.reason", 128)


class TypedErrorMessage(StrictModel):
    """Structured error frame backed by ERROR_CATALOG (server -> client)."""

    type: Literal["typed_error"] = "typed_error"
    diagnosticCode: str = Field(min_length=1, max_length=64)
    category: ErrorCategoryLiteral
    userMessage: str = Field(min_length=1, max_length=320)
    recoveryAction: str = Field(min_length=1, max_length=320)
    retryable: bool
    retryAfterMs: int | None = Field(default=None, ge=0)
    targetUiState: str = Field(min_length=1, max_length=64)

    @field_validator("diagnosticCode", "targetUiState")
    @classmethod
    def _check_code(cls, v: str) -> str:
        return _validate_safe_id(v, "typed_error.code")

    @field_validator("userMessage", "recoveryAction")
    @classmethod
    def _check_msgs(cls, v: str) -> str:
        return _validate_v2_secret_free(v, "typed_error.message", 320)


class AgentGuidanceMessage(StrictModel):
    """Protocol v2 adaptive-routed guidance frame (server -> client)."""

    type: Literal["agent_guidance"] = "agent_guidance"
    currentGoal: str = Field(min_length=1, max_length=400)
    screenInterpretation: str = Field(min_length=1, max_length=400)
    recommendedAction: str = Field(min_length=1, max_length=400)
    targetElementId: str | None = None
    supportingEvidence: list[str] = Field(default_factory=list, max_length=20)
    expectedNextState: str = Field(min_length=1, max_length=320)
    verificationCriteria: str = Field(min_length=1, max_length=320)
    clarificationNeeded: bool = False
    clarificationQuestion: str | None = None
    spokenInstruction: str = Field(default="", max_length=400)
    safetyClassification: SafetyClassification = "safe"
    screenVersion: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    routingLevel: int = Field(ge=0, le=3)
    playbackGen: int = Field(ge=0)
    cueLabel: str | None = None
    highlightRendered: bool = False

    @field_validator("targetElementId")
    @classmethod
    def _check_target_id(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_safe_id(v, "agent_guidance.targetElementId")

    @field_validator("supportingEvidence")
    @classmethod
    def _check_evidence(cls, v: list[str]) -> list[str]:
        return [
            _validate_v2_secret_free(item, "agent_guidance.supportingEvidence", 200)
            for item in v
        ]

    @field_validator("clarificationQuestion")
    @classmethod
    def _check_clarification(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_v2_secret_free(v, "agent_guidance.clarificationQuestion", 320)

    @field_validator("cueLabel")
    @classmethod
    def _check_cue_label(cls, v: str | None) -> str | None:
        if v is None:
            return None
        return _validate_v2_secret_free(v, "agent_guidance.cueLabel", 64)


class TaskCompletedMessage(StrictModel):
    """Protocol v2 verified task completion frame (server -> client)."""

    type: Literal["task_completed"] = "task_completed"
    summary: str = Field(min_length=1, max_length=400)
    verifiedEvidence: list[str] = Field(default_factory=list, max_length=30)
    totalSteps: int = Field(ge=0)
    routingLevelsUsed: list[int] = Field(default_factory=list, max_length=100)
    suggestedNextStep: str | None = Field(default=None, max_length=320)
    offerPrompt: str | None = Field(default=None, max_length=400)

    @field_validator("summary")
    @classmethod
    def _check_summary(cls, v: str) -> str:
        return _validate_v2_secret_free(v, "task_completed.summary", 400)

    @field_validator("suggestedNextStep")
    @classmethod
    def _check_suggested_next_step(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "task_completed.suggestedNextStep", 320)

    @field_validator("offerPrompt")
    @classmethod
    def _check_offer_prompt(cls, v: str | None) -> str | None:
        return _validate_v2_safe_text(v, "task_completed.offerPrompt", 400)

    @field_validator("verifiedEvidence")
    @classmethod
    def _check_verified_evidence(cls, v: list[str]) -> list[str]:
        return [
            _validate_v2_secret_free(item, "task_completed.verifiedEvidence", 200)
            for item in v
        ]

    @field_validator("routingLevelsUsed")
    @classmethod
    def _check_routing_levels(cls, v: list[int]) -> list[int]:
        for level in v:
            if level < 0 or level > 3:
                raise ValueError("routingLevelsUsed entries must be in 0..3")
        return v


ClientMessage = Annotated[
    Union[
        # Protocol v1 (Clock regression-compatible)
        StartMessage,
        LanguageMessage,
        GoalUpdateMessage,
        ControlsMessage,
        HighlightResultMessage,
        InterruptMessage,
        TextInputMessage,
        RepeatMessage,
        PauseMessage,
        ResumeMessage,
        StopMessage,
        # Protocol v2 (Universal app-agnostic guidance)
        ScreenObservationMessage,
        TaskIntentMessage,
        PrivacyStateMessage,
        VoiceConfigMessage,
        ExecutionModeMessage,
        ActionResultMessage,
        AudioEndMessage,
    ],
    Field(discriminator="type"),
]

_CLIENT_MESSAGE_ADAPTER: TypeAdapter[ClientMessage] = TypeAdapter(ClientMessage)


def parse_client_message(raw_json: str | bytes) -> ClientMessage:
    """Strictly parse and allowlist-validate a client JSON frame."""
    return _CLIENT_MESSAGE_ADAPTER.validate_json(raw_json)


def parse_client_dict(data: dict[str, object]) -> ClientMessage:
    """Strictly parse and allowlist-validate a client JSON object."""
    return _CLIENT_MESSAGE_ADAPTER.validate_python(data)


# ---------------------------------------------------------------------------
# Server -> Client messages
# ---------------------------------------------------------------------------


class SessionReadyMessage(StrictModel):
    type: Literal["session_ready"] = "session_ready"
    sessionId: str
    modelId: str
    mode: SessionMode
    locale: str
    audioInHz: int = AUDIO_IN_HZ
    audioOutHz: int = AUDIO_OUT_HZ
    fixtureMode: bool = False
    audioFrameProtocol: int = Field(default=0, ge=0, le=1)


class StateMessage(StrictModel):
    type: Literal["state"] = "state"
    status: AgentStatus
    playbackGen: int = Field(ge=0)


class GoalMessage(StrictModel):
    type: Literal["goal"] = "goal"
    goalRev: int = Field(ge=0)
    hour24: int = Field(ge=0, le=23)
    minute: int = Field(ge=0, le=59)
    days: list[DayCode]
    enabled: bool
    confirmed: bool


class HintMessage(StrictModel):
    type: Literal["hint"] = "hint"
    guidanceRev: int = Field(ge=0)
    screenRev: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    locale: str
    text: str
    speak: bool
    playbackGen: int = Field(ge=0)
    status: HintStatus


class HighlightMessage(StrictModel):
    type: Literal["highlight"] = "highlight"
    requestId: str
    controlId: str
    screenRev: int = Field(ge=0)
    goalRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    cueLabel: str


class ClearHighlightMessage(StrictModel):
    type: Literal["clear_highlight"] = "clear_highlight"
    reason: str
    screenRev: int = Field(ge=0)
    guidanceRev: int = Field(ge=0)
    playbackGen: int = Field(ge=0)


class TranscriptMessage(StrictModel):
    type: Literal["transcript"] = "transcript"
    role: Literal["user", "assistant"]
    text: str
    final: bool = True


class ErrorMessage(StrictModel):
    type: Literal["error"] = "error"
    code: str
    message: str
    recoverable: bool = True


class StoppedMessage(StrictModel):
    type: Literal["stopped"] = "stopped"
    reason: str


ServerMessage = Annotated[
    Union[
        # Protocol v1 (Clock regression-compatible)
        SessionReadyMessage,
        StateMessage,
        GoalMessage,
        HintMessage,
        HighlightMessage,
        ClearHighlightMessage,
        TranscriptMessage,
        ErrorMessage,
        StoppedMessage,
        # Protocol v2 (Universal app-agnostic guidance)
        SessionStateMessage,
        TypedErrorMessage,
        AgentGuidanceMessage,
        TaskCompletedMessage,
        PerformActionMessage,
    ],
    Field(discriminator="type"),
]

_SERVER_MESSAGE_ADAPTER: TypeAdapter[ServerMessage] = TypeAdapter(ServerMessage)


def validate_server_message(msg: ServerMessage) -> dict[str, object]:
    """Re-validate outbound server frame against strict allowlist schema."""
    validated = _SERVER_MESSAGE_ADAPTER.validate_python(msg.model_dump())
    return validated.model_dump()
