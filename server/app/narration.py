"""Real-time narration lifecycle, semantic deduplication, turn ownership,
streaming transcript merging, and privacy-safe pipeline latency tracking.

Privacy invariant: diagnostic summaries contain only numeric counts and
latency percentiles (zero raw transcripts, UI labels, or PII).
"""

from __future__ import annotations

from collections import deque
from dataclasses import dataclass, field
from enum import Enum, IntEnum
import math
import re
import time
import uuid


class NarrationCategory(str, Enum):
    INITIAL_ACK = "INITIAL_ACK"
    INITIAL_ACKNOWLEDGMENT = "INITIAL_ACK"
    MILESTONE_UPDATE = "MILESTONE_UPDATE"
    PROGRESS_UPDATE = "PROGRESS_UPDATE"
    ACTION_PROGRESS = "PROGRESS_UPDATE"
    ACTION_RESULT = "ACTION_RESULT"
    CLARIFICATION = "CLARIFICATION"
    HUMAN_INTERVENTION = "HUMAN_INTERVENTION"
    ERROR_RECOVERY = "ERROR_RECOVERY"
    SAFETY_WARNING = "SAFETY_WARNING"
    VERIFIED_COMPLETION = "VERIFIED_COMPLETION"
    TASK_COMPLETION = "VERIFIED_COMPLETION"
    GUIDE_STEP = "GUIDE_STEP"
    GUIDE_INSTRUCTION = "GUIDE_STEP"
    USER_REQUESTED_REPEAT = "USER_REQUESTED_REPEAT"

    def to_envelope_category_code(self) -> int:
        return to_envelope_category_code(self)


class NarrationPriority(IntEnum):
    LOW = 1
    NORMAL = 2
    HIGH = 3
    CRITICAL = 4


class ExpiryPolicy(str, Enum):
    ON_ACTION_COMPLETE = "ON_ACTION_COMPLETE"
    ON_SCREEN_CHANGE = "ON_SCREEN_CHANGE"
    ON_GOAL_CHANGE = "ON_GOAL_CHANGE"
    ON_MODE_CHANGE = "ON_MODE_CHANGE"
    TTL_ONLY = "TTL_ONLY"
    NEVER = "NEVER"

    def to_envelope_expiry_code(self) -> int:
        return to_envelope_expiry_code(self)


_ENVELOPE_CATEGORY_CODES: dict[NarrationCategory, int] = {
    NarrationCategory.INITIAL_ACK: 1,
    NarrationCategory.PROGRESS_UPDATE: 2,
    NarrationCategory.MILESTONE_UPDATE: 2,
    NarrationCategory.ACTION_RESULT: 3,
    NarrationCategory.GUIDE_STEP: 4,
    NarrationCategory.CLARIFICATION: 5,
    NarrationCategory.HUMAN_INTERVENTION: 5,
    NarrationCategory.ERROR_RECOVERY: 6,
    NarrationCategory.SAFETY_WARNING: 7,
    NarrationCategory.VERIFIED_COMPLETION: 8,
    NarrationCategory.USER_REQUESTED_REPEAT: 9,
}

_ENVELOPE_EXPIRY_CODES: dict[ExpiryPolicy, int] = {
    ExpiryPolicy.ON_ACTION_COMPLETE: 1,
    ExpiryPolicy.ON_SCREEN_CHANGE: 2,
    ExpiryPolicy.ON_GOAL_CHANGE: 3,
    ExpiryPolicy.ON_MODE_CHANGE: 4,
    ExpiryPolicy.TTL_ONLY: 5,
    ExpiryPolicy.NEVER: 5,
}


def to_envelope_category_code(category: NarrationCategory | str) -> int:
    """Map any NarrationCategory (legacy or v1 alias) to locked SAAT v1 code 1..9."""
    if isinstance(category, NarrationCategory):
        return _ENVELOPE_CATEGORY_CODES.get(category, 2)
    key = (category or "").strip().upper()
    alias_map: dict[str, int] = {
        "INITIAL_ACK": 1,
        "INITIAL_ACKNOWLEDGMENT": 1,
        "PROGRESS_UPDATE": 2,
        "ACTION_PROGRESS": 2,
        "MILESTONE_UPDATE": 2,
        "ACTION_RESULT": 3,
        "GUIDE_STEP": 4,
        "GUIDE_INSTRUCTION": 4,
        "CLARIFICATION": 5,
        "HUMAN_INTERVENTION": 5,
        "ERROR_RECOVERY": 6,
        "SAFETY_WARNING": 7,
        "VERIFIED_COMPLETION": 8,
        "TASK_COMPLETION": 8,
        "USER_REQUESTED_REPEAT": 9,
    }
    return alias_map.get(key, 2)


def to_envelope_expiry_code(policy: ExpiryPolicy | str) -> int:
    """Map any ExpiryPolicy to locked SAAT v1 code 1..5."""
    if isinstance(policy, ExpiryPolicy):
        return _ENVELOPE_EXPIRY_CODES.get(policy, 1)
    key = (policy or "").strip().upper()
    alias_map: dict[str, int] = {
        "ON_ACTION_COMPLETE": 1,
        "ON_SCREEN_CHANGE": 2,
        "ON_GOAL_CHANGE": 3,
        "ON_MODE_CHANGE": 4,
        "TTL_ONLY": 5,
        "NEVER": 5,
    }
    return alias_map.get(key, 1)


PRESERVED_ON_SCREEN_CHANGE_CATEGORIES: frozenset[NarrationCategory] = frozenset(
    {
        NarrationCategory.SAFETY_WARNING,
        NarrationCategory.CLARIFICATION,
        NarrationCategory.HUMAN_INTERVENTION,
        NarrationCategory.VERIFIED_COMPLETION,
        NarrationCategory.USER_REQUESTED_REPEAT,
    }
)

CRITICAL_INTERRUPT_CATEGORIES: frozenset[NarrationCategory] = frozenset(
    {
        NarrationCategory.SAFETY_WARNING,
        NarrationCategory.VERIFIED_COMPLETION,
        NarrationCategory.ERROR_RECOVERY,
    }
)

REPLACEABLE_CATEGORIES: frozenset[NarrationCategory] = frozenset(
    {
        NarrationCategory.PROGRESS_UPDATE,
        NarrationCategory.GUIDE_STEP,
        NarrationCategory.INITIAL_ACK,
        NarrationCategory.MILESTONE_UPDATE,
        NarrationCategory.ACTION_RESULT,
    }
)

_RAW_ID_OR_DEBUG_RE = re.compile(
    r"(?:\b(?:el|ctrl|elem|node|view|btn|chk|txt|id)[_-]?[a-z0-9]*\d[a-z0-9_-]*\b"
    r"|\b[a-z0-9_.]+:id/[a-z0-9_]+\b"
    r"|\{[^}]*\}"
    r"|\[[^\]]*\]"
    r"|\b(?:debug|payload|tool_call|screenversion|guidancerev|playbackgen)\b)",
    re.IGNORECASE,
)


def _locale_lang(locale: str | None) -> str:
    low = (locale or "en-IN").strip().lower()
    if low.startswith("hi"):
        return "hi"
    if low.startswith("te"):
        return "te"
    return "en"


def _sanitize_spoken_fragment(value: str | None, *, max_len: int = 48) -> str:
    """Strip raw element IDs, tool payloads, and debug tokens before speech."""
    if not value:
        return ""
    cleaned = _RAW_ID_OR_DEBUG_RE.sub("", value)
    cleaned = _WS_RE.sub(" ", cleaned).strip(" ,.;:-_")
    return cleaned[:max_len].strip()


def build_action_result_narration(
    action: str,
    *,
    executed: bool,
    app_name: str | None = None,
    target_label: str | None = None,
    locale: str = "en-IN",
) -> str | None:
    """Concise result-oriented speech when an action completes before progress speech starts.

    Never emits raw element IDs, tool payloads, or debug tokens.
    """
    norm = (action or "").strip().lower()
    lang = _locale_lang(locale)
    clean_app = _sanitize_spoken_fragment(app_name)
    clean_lbl = _sanitize_spoken_fragment(target_label)
    lbl_low = clean_lbl.lower()

    if not executed:
        if norm == "open_app" and clean_app:
            if lang == "hi":
                return f"{clean_app} नहीं खुल पाया।"
            if lang == "te":
                return f"{clean_app} తెరవలేకపోయాను."
            return f"Could not open {clean_app}."
        if clean_lbl:
            if lang == "hi":
                return f"{clean_lbl} पूरा नहीं हो पाया।"
            if lang == "te":
                return f"{clean_lbl} పూర్తి కాలేదు."
            return f"Could not complete {clean_lbl}."
        if lang == "hi":
            return "यह कदम पूरा नहीं हो पाया।"
        if lang == "te":
            return "ఈ అడుగు పూర్తి కాలేదు."
        return "Could not complete that step."

    if norm == "open_app" and clean_app:
        if lang == "hi":
            return f"{clean_app} खोल दिया है।"
        if lang == "te":
            return f"{clean_app} తెరిచాను."
        return f"Opened {clean_app}."

    if norm == "type_text":
        if any(k in lbl_low for k in ("start", "origin", "pickup", "from")):
            if lang == "hi":
                return "शुरुआती जगह दर्ज कर दी है।"
            if lang == "te":
                return "ప్రారంభ స్థలాన్ని నమోదు చేశాను."
            return "Set your starting point."
        if lang == "hi":
            return "खोज दर्ज कर दी है।"
        if lang == "te":
            return "శోధనను నమోదు చేశాను."
        return "Entered the search details."

    if norm == "tap":
        if "walk" in lbl_low:
            if lang == "hi":
                return "पैदल चलने का रास्ता चुन लिया है।"
            if lang == "te":
                return "నడక మార్గాన్ని ఎంచుకున్నాను."
            return "Selected walking directions."
        if "driv" in lbl_low:
            if lang == "hi":
                return "गाड़ी का रास्ता चुन लिया है।"
            if lang == "te":
                return "డ్రైవింగ్ మార్గాన్ని ఎంచుకున్నాను."
            return "Selected driving directions."
        if any(k in lbl_low for k in ("transit", "bus", "metro")):
            if lang == "hi":
                return "बस या मेट्रो का रास्ता चुन लिया है।"
            if lang == "te":
                return "బస్సు లేదా మెట్రో మార్గాన్ని ఎంచుకున్నాను."
            return "Selected transit directions."
        if "direction" in lbl_low:
            if lang == "hi":
                return "रास्ता खोल दिया है।"
            if lang == "te":
                return "మార్గాలను తెరిచాను."
            return "Opened directions."
        if any(k in lbl_low for k in ("start location", "your location", "origin")):
            if lang == "hi":
                return "शुरुआती जगह बदल दी है।"
            if lang == "te":
                return "ప్రారంభ స్థలాన్ని మార్చాను."
            return "Updated your starting location."
        generic_fillers = {"tap", "button", "working", "working…", "ok", "item", "list", "continue"}
        if clean_lbl and len(clean_lbl) >= 2 and lbl_low not in generic_fillers:
            if lang == "hi":
                return f"{clean_lbl} चुन लिया है।"
            if lang == "te":
                return f"{clean_lbl} ఎంచుకున్నాను."
            return f"Tapped {clean_lbl}."

    if norm == "adjust_slider":
        if clean_lbl:
            if lang == "hi":
                return f"{clean_lbl} समायोजित कर दिया है।"
            if lang == "te":
                return f"{clean_lbl} సర్దుబాటు చేశాను."
            return f"Adjusted {clean_lbl}."
        if lang == "hi":
            return "स्लाइडर समायोजित कर दिया है।"
        if lang == "te":
            return "స్లైడర్ సర్దుబాటు చేశాను."
        return "Adjusted the slider."

    return None

ROUTINE_AUTO_ACTIONS: frozenset[str] = frozenset(
    {
        "open_app",
        "tap",
        "long_press",
        "scroll_down",
        "scroll_up",
        "swipe_left",
        "swipe_right",
        "type_text",
        "adjust_slider",
        "navigate_back",
        "go_home",
    }
)


@dataclass(frozen=True)
class NarrationRequest:
    session_id: str
    session_generation: int
    task_id: str | None
    goal_revision: int
    screen_revision: int
    action_id: str | None
    narration_id: str
    playback_generation: int
    creation_timestamp: float
    expiry_policy: ExpiryPolicy
    priority: NarrationPriority
    category: NarrationCategory
    expected_task_state: str
    text: str
    locale: str
    is_explicit_repeat: bool = False
    ttl_seconds: float = 12.0


@dataclass(frozen=True)
class NarrationLiveState:
    session_generation: int
    goal_revision: int
    screen_revision: int
    execution_mode: str
    paused: bool
    stopped: bool
    privacy_active: bool
    completed_goal_rev: int
    completed_action_ids: frozenset[str] = field(default_factory=frozenset)
    active_task_id: str | None = None
    latest_app_package: str | None = None
    now_mono: float = field(default_factory=time.monotonic)


class NarrationCoordinator:
    """Classifies Auto actions and checks real-time narration relevance."""

    ROUTINE_AUTO_ACTIONS: frozenset[str] = ROUTINE_AUTO_ACTIONS

    def __init__(self) -> None:
        self.obsolete_narrations_cancelled: int = 0
        self.routine_narrations_suppressed: int = 0

    def next_narration_id(self) -> str:
        return f"nar_{uuid.uuid4().hex[:12]}"

    def classify_auto_step(
        self,
        action: str,
        *,
        is_first_step_for_goal: bool,
        is_long_wait: bool = False,
        is_caution: bool = False,
        is_error_recovery: bool = False,
        is_human_intervention: bool = False,
    ) -> NarrationCategory | None:
        if is_caution:
            return NarrationCategory.SAFETY_WARNING
        if is_human_intervention:
            return NarrationCategory.HUMAN_INTERVENTION
        if is_error_recovery:
            return NarrationCategory.ERROR_RECOVERY
        normalized = (action or "").strip().lower()
        if normalized == "complete":
            return NarrationCategory.VERIFIED_COMPLETION
        if normalized == "clarify":
            return NarrationCategory.CLARIFICATION
        if normalized == "wait" or is_long_wait:
            return NarrationCategory.PROGRESS_UPDATE
        if is_first_step_for_goal and normalized in self.ROUTINE_AUTO_ACTIONS:
            return NarrationCategory.INITIAL_ACK
        if normalized in self.ROUTINE_AUTO_ACTIONS:
            self.routine_narrations_suppressed += 1
            return None
        return None

    def record_cancelled(self, count: int = 1) -> None:
        if count > 0:
            self.obsolete_narrations_cancelled += count

    def record_routine_suppressed(self, count: int = 1) -> None:
        if count > 0:
            self.routine_narrations_suppressed += count

    def build_milestone_narration(
        self,
        action: str,
        *,
        app_name: str | None = None,
        text: str | None = None,
        target_label: str | None = None,
        cue_label: str | None = None,
        prev_milestone_group: str | None = None,
        locale: str = "en-IN",
    ) -> tuple[str | None, str | None]:
        """Prepare concise milestone narration during planning while grouping low-level gestures."""
        norm = (action or "").strip().lower()
        lang = _locale_lang(locale)
        lbl = _sanitize_spoken_fragment(target_label or cue_label, max_len=64)
        lbl_low = lbl.lower()

        if norm == "open_app" and app_name and app_name.strip():
            clean_app = _sanitize_spoken_fragment(app_name, max_len=48)
            if not clean_app:
                return None, prev_milestone_group
            group = f"open_app:{clean_app.lower()}"
            if prev_milestone_group == group:
                return None, group
            if lang == "hi":
                return f"{clean_app} खोल रहा हूँ।", group
            if lang == "te":
                return f"{clean_app} తెరుస్తున్నాను.", group
            return f"Opening {clean_app}.", group

        if norm == "type_text" and text and text.strip():
            clean_text = _sanitize_spoken_fragment(text, max_len=48)
            if not clean_text:
                return None, prev_milestone_group
            group = f"type:{clean_text.lower()}"
            if prev_milestone_group == group:
                return None, group
            if any(k in lbl_low for k in ("start", "origin", "pickup", "from")):
                if lang == "hi":
                    return f"शुरुआती जगह {clean_text} सेट कर रहा हूँ।", group
                if lang == "te":
                    return f"ప్రారంభ స్థలాన్ని {clean_text} గా సెట్ చేస్తున్నాను.", group
                return f"Setting starting point to {clean_text}.", group
            if lang == "hi":
                return f"{clean_text} खोज रहा हूँ।", group
            if lang == "te":
                return f"{clean_text} కోసం వెతుకుతున్నాను.", group
            return f"Looking for {clean_text}.", group

        if norm == "tap":
            if "walk" in lbl_low:
                group = "milestone:mode_walk"
                if prev_milestone_group == group:
                    return None, group
                if lang == "hi":
                    return "पैदल चलने का रास्ता चुन रहा हूँ।", group
                if lang == "te":
                    return "నడక మార్గాన్ని ఎంచుకుంటున్నాను.", group
                return "Selecting walking directions.", group
            if "driv" in lbl_low:
                group = "milestone:mode_drive"
                if prev_milestone_group == group:
                    return None, group
                if lang == "hi":
                    return "गाड़ी का रास्ता चुन रहा हूँ।", group
                if lang == "te":
                    return "డ్రైవింగ్ మార్గాన్ని ఎంచుకుంటున్నాను.", group
                return "Selecting driving directions.", group
            if any(k in lbl_low for k in ("transit", "bus", "metro")):
                group = "milestone:mode_transit"
                if prev_milestone_group == group:
                    return None, group
                if lang == "hi":
                    return "बस या मेट्रो का रास्ता चुन रहा हूँ।", group
                if lang == "te":
                    return "బస్సు లేదా మెట్రో మార్గాన్ని ఎంచుకుంటున్నాను.", group
                return "Selecting transit directions.", group
            if "direction" in lbl_low:
                group = "milestone:directions"
                if prev_milestone_group == group:
                    return None, group
                if lang == "hi":
                    return "रास्ता खोल रहा हूँ।", group
                if lang == "te":
                    return "మార్గాలను తెరుస్తున్నాను.", group
                return "Opening directions.", group
            if any(k in lbl_low for k in ("start location", "your location", "origin")):
                group = "milestone:origin"
                if prev_milestone_group == group:
                    return None, group
                if lang == "hi":
                    return "आपकी शुरुआती जगह बदल रहा हूँ।", group
                if lang == "te":
                    return "మీ ప్రారంభ స్థలాన్ని మారుస్తున్నాను.", group
                return "Changing your starting location.", group
            generic_fillers = {"tap", "button", "working", "working…", "ok", "item", "list", "continue"}
            if lbl and len(lbl) >= 2 and lbl_low not in generic_fillers:
                group = f"tap:{lbl_low}"
                if prev_milestone_group == group:
                    return None, group
                if lang == "hi":
                    return f"{lbl} पर टैप कर रहा हूँ।", group
                if lang == "te":
                    return f"{lbl} పై ట్యాప్ చేస్తున్నాను.", group
                return f"Tapping {lbl}.", group
            return None, prev_milestone_group

        # Rapid low-level gestures (scroll, swipe, slider, back, home, long_press) stay grouped/silent.
        return None, prev_milestone_group

    def build_action_result_narration(
        self,
        action: str,
        *,
        executed: bool,
        app_name: str | None = None,
        target_label: str | None = None,
        locale: str = "en-IN",
    ) -> str | None:
        return build_action_result_narration(
            action,
            executed=executed,
            app_name=app_name,
            target_label=target_label,
            locale=locale,
        )

    def is_still_relevant(
        self, req: NarrationRequest, live_state: NarrationLiveState
    ) -> tuple[bool, str]:
        if live_state.stopped:
            return False, "stopped"
        if live_state.privacy_active:
            return False, "privacy_active"
        if live_state.paused:
            return False, "paused"

        if req.session_generation != live_state.session_generation:
            return False, "stale_session_generation"

        # Completion narrations are allowed for the goal that just completed and
        # survive expected screen transitions while still within TTL.
        if req.category == NarrationCategory.VERIFIED_COMPLETION:
            if req.goal_revision < live_state.goal_revision:
                return False, "stale_goal_revision"
            if (
                req.expiry_policy != ExpiryPolicy.NEVER
                and (live_state.now_mono - req.creation_timestamp) > req.ttl_seconds
            ):
                return False, "ttl_expired"
            return True, "relevant"

        if req.goal_revision != live_state.goal_revision:
            return False, "stale_goal_revision"

        # If this goal has already completed, drop non-completion/non-safety narrations.
        if (
            live_state.completed_goal_rev >= 0
            and live_state.completed_goal_rev == req.goal_revision
            and req.category != NarrationCategory.SAFETY_WARNING
        ):
            return False, "goal_already_completed"

        if req.expiry_policy == ExpiryPolicy.ON_MODE_CHANGE:
            if req.expected_task_state in ("auto", "guide") and (
                live_state.execution_mode != req.expected_task_state
            ):
                return False, "mode_changed"

        if (
            req.expiry_policy == ExpiryPolicy.ON_ACTION_COMPLETE
            and req.category not in PRESERVED_ON_SCREEN_CHANGE_CATEGORIES
        ):
            if req.action_id and req.action_id in live_state.completed_action_ids:
                return False, "action_completed"
            if live_state.screen_revision > req.screen_revision:
                return False, "screen_advanced_after_action"

        if (
            req.category == NarrationCategory.INITIAL_ACK
            and live_state.screen_revision > req.screen_revision
        ):
            return False, "screen_advanced_for_initial_ack"

        if (
            req.expiry_policy == ExpiryPolicy.ON_SCREEN_CHANGE
            and req.category not in PRESERVED_ON_SCREEN_CHANGE_CATEGORIES
            and live_state.screen_revision > req.screen_revision
        ):
            return False, "screen_changed"

        if (
            req.expiry_policy == ExpiryPolicy.ON_GOAL_CHANGE
            and req.task_id is not None
            and live_state.active_task_id is not None
            and req.task_id != live_state.active_task_id
        ):
            return False, "task_changed"

        if (
            req.expiry_policy != ExpiryPolicy.NEVER
            and (live_state.now_mono - req.creation_timestamp) > req.ttl_seconds
        ):
            return False, "ttl_expired"

        return True, "relevant"

    def summary(self) -> dict[str, int]:
        return {
            "obsoleteNarrationsCancelled": self.obsolete_narrations_cancelled,
            "routineNarrationsSuppressed": self.routine_narrations_suppressed,
        }


_PUNCT_RE = re.compile(r"[^\w\s]+", re.UNICODE)
_WS_RE = re.compile(r"\s+")


def normalize_instruction_text(text: str) -> str:
    lowered = (text or "").lower().strip()
    no_punct = _PUNCT_RE.sub(" ", lowered)
    return _WS_RE.sub(" ", no_punct).strip()


class SemanticDeduplicator:
    """Suppresses redundant instructions across unchanged screens and churn events."""

    def __init__(self) -> None:
        self.last_communicated_instruction: str | None = None
        self.last_target_identity: str | None = None
        self.last_category: NarrationCategory | None = None
        self.last_emitted_at: float = 0.0
        self.last_verified_user_action: str | None = None
        self.current_task_progress: str | None = None
        self.pending_clarification: str | None = None
        self.active_turn_id: str | None = None

    def _is_near_identical(self, norm_a: str, norm_b: str) -> bool:
        if not norm_a or not norm_b:
            return False
        if norm_a == norm_b:
            return True
        tokens_a = norm_a.split()
        tokens_b = norm_b.split()
        if len(tokens_a) < 3 or len(tokens_b) < 3:
            return False
        set_a = set(tokens_a)
        set_b = set(tokens_b)
        overlap = len(set_a & set_b) / float(len(set_a | set_b))
        return overlap >= 0.85

    def should_emit(
        self,
        instruction: str,
        *,
        target_identity: str | None = None,
        category: NarrationCategory = NarrationCategory.GUIDE_STEP,
        is_explicit_repeat: bool = False,
        window_seconds: float = 12.0,
        now_mono: float | None = None,
    ) -> bool:
        if is_explicit_repeat:
            return True
        now = time.monotonic() if now_mono is None else now_mono
        norm = normalize_instruction_text(instruction)
        if not norm:
            return False
        if self.last_emitted_at <= 0.0 or (now - self.last_emitted_at) > window_seconds:
            return True

        # Never suppress safety warnings or verified completions behind routine text.
        if category in (
            NarrationCategory.SAFETY_WARNING,
            NarrationCategory.VERIFIED_COMPLETION,
            NarrationCategory.HUMAN_INTERVENTION,
        ) and self.last_category != category:
            return True

        last_norm = normalize_instruction_text(self.last_communicated_instruction or "")
        if self._is_near_identical(norm, last_norm):
            return False

        if (
            target_identity is not None
            and self.last_target_identity is not None
            and target_identity == self.last_target_identity
            and category == self.last_category
        ):
            return False

        return True

    def record_emitted(
        self,
        instruction: str,
        *,
        target_identity: str | None = None,
        category: NarrationCategory = NarrationCategory.GUIDE_STEP,
        task_progress: str | None = None,
        pending_clarification: str | None = None,
        turn_id: str | None = None,
        now_mono: float | None = None,
    ) -> None:
        self.last_communicated_instruction = instruction
        self.last_target_identity = target_identity
        self.last_category = category
        self.last_emitted_at = time.monotonic() if now_mono is None else now_mono
        if task_progress is not None:
            self.current_task_progress = task_progress
        if pending_clarification is not None:
            self.pending_clarification = pending_clarification
        elif category != NarrationCategory.CLARIFICATION:
            self.pending_clarification = None
        if turn_id is not None:
            self.active_turn_id = turn_id

    def record_user_action(self, action_identity: str) -> None:
        self.last_verified_user_action = action_identity
        self.last_target_identity = None
        if self.pending_clarification:
            return
        self.last_communicated_instruction = None
        self.last_emitted_at = 0.0

    def reset_for_screen(self, *, preserve_clarification: bool = False) -> None:
        if preserve_clarification and self.pending_clarification:
            return
        self.last_communicated_instruction = None
        self.last_target_identity = None
        self.last_category = None
        self.last_emitted_at = 0.0

    def reset_for_goal(self) -> None:
        self.last_communicated_instruction = None
        self.last_target_identity = None
        self.last_category = None
        self.last_emitted_at = 0.0
        self.last_verified_user_action = None
        self.current_task_progress = None
        self.pending_clarification = None
        self.active_turn_id = None


TurnKey = tuple[int, int, int]  # (goal_rev, screen_version, turn_seq)


class TurnResponderGuard:
    """Enforces single-responder ownership per (goal_rev, screen_version, turn_seq)."""

    VALID_OWNERS: frozenset[str] = frozenset(
        {"gemini_live", "deterministic", "auto_planner"}
    )

    def __init__(self, max_entries: int = 256) -> None:
        self._owners: dict[TurnKey, str] = {}
        self._max_entries = max(16, max_entries)

    def claim_turn(self, key: TurnKey, owner: str) -> bool:
        if owner not in self.VALID_OWNERS:
            raise ValueError(f"invalid_turn_owner:{owner}")
        existing = self._owners.get(key)
        if existing is not None:
            return existing == owner
        self._owners[key] = owner
        while len(self._owners) > self._max_entries:
            oldest = next(iter(self._owners))
            self._owners.pop(oldest, None)
        return True

    def current_owner(self, key: TurnKey) -> str | None:
        return self._owners.get(key)

    def reset(self) -> None:
        self._owners.clear()


_NO_SPACE_BEFORE: frozenset[str] = frozenset(".,!?;:)'\"।?")
_NO_SPACE_AFTER: frozenset[str] = frozenset("('\"-")


def _normalize_spaces(text: str) -> str:
    return _WS_RE.sub(" ", text).strip()


class TranscriptStreamMerger:
    """Merges streaming transcript updates without duplicating cumulative prefixes
    or repeated chunks while preserving intentional repetition (e.g. 'no, no').
    """

    def __init__(self) -> None:
        self._current: str = ""

    def current_text(self) -> str:
        return self._current

    def reset(self) -> None:
        self._current = ""

    def ingest(self, chunk: str, *, final: bool = False) -> tuple[str, bool]:
        incoming = _normalize_spaces(chunk or "")
        if not incoming:
            out = self._current
            if final:
                self._current = ""
            return out, False

        prev = self._current
        if not prev:
            self._current = incoming
            out = self._current
            if final:
                self._current = ""
            return out, True

        prev_low = prev.lower()
        inc_low = incoming.lower()

        # 1. Identical duplicate update
        if inc_low == prev_low:
            if final:
                self._current = ""
            return prev, False

        # 2. Cumulative prefix replacement ("Tap" -> "Tap the" -> "Tap the button")
        if inc_low.startswith(prev_low):
            self._current = incoming
            out = self._current
            if final:
                self._current = ""
            return out, True

        # 3. Incoming is a stale shorter prefix of what we already have
        #    Only treat as stale prefix when it's multi-word or longer than 3 chars
        #    and matches at a word boundary, so short intentional repeats like "no"
        #    in "no, no" still append cleanly.
        if (
            prev_low.startswith(inc_low)
            and (" " in inc_low or len(inc_low) > 3)
            and (len(prev_low) == len(inc_low) or prev_low[len(inc_low)] in " .,!?;:")
        ):
            if final:
                self._current = ""
            return prev, False

        # 4. Boundary overlap ("Tap the" + "the button" -> "Tap the button")
        prev_words = prev.split(" ")
        inc_words = incoming.split(" ")
        prev_words_low = [w.lower() for w in prev_words]
        inc_words_low = [w.lower() for w in inc_words]
        max_overlap = min(len(prev_words), len(inc_words))
        overlap = 0
        for k in range(max_overlap, 0, -1):
            if prev_words_low[-k:] == inc_words_low[:k]:
                # Avoid swallowing a single-word intentional repeat when the
                # entire incoming chunk equals the single trailing word AND
                # looks like a deliberate repeat token ("no", "yes", "wait", "stop").
                if (
                    k == 1
                    and len(inc_words) == 1
                    and len(prev_words) == 1
                    and inc_words_low[0] == prev_words_low[0]
                ):
                    continue
                overlap = k
                break

        if overlap > 0:
            merged_words = prev_words + inc_words[overlap:]
            merged = _normalize_spaces(" ".join(merged_words))
        else:
            # 5. Incremental token append
            needs_space = (
                incoming[0] not in _NO_SPACE_BEFORE
                and prev[-1] not in _NO_SPACE_AFTER
            )
            merged = _normalize_spaces(prev + (" " if needs_space else "") + incoming)

        changed = merged != prev
        self._current = merged
        if final:
            self._current = ""
        return merged, changed


class PipelineLatencyTracker:
    """Rolling-window latency tracker (zero PII) for real-time sync diagnostics."""

    METRIC_NAMES: tuple[str, ...] = (
        "obs_to_plan_ms",
        "planner_inference_ms",
        "action_validate_to_dispatch_ms",
        "interrupt_to_silence_ms",
        "obs_to_first_audio_ms",
    )

    def __init__(self, max_samples: int = 256) -> None:
        self._max_samples = max(16, max_samples)
        self._samples: dict[str, deque[float]] = {
            name: deque(maxlen=self._max_samples) for name in self.METRIC_NAMES
        }

    def record(self, metric: str, ms: float) -> None:
        if metric not in self._samples:
            return
        if not math.isfinite(ms) or ms < 0.0:
            return
        self._samples[metric].append(float(ms))

    def _stats(self, values: deque[float]) -> dict[str, float | int]:
        if not values:
            return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
        ordered = sorted(values)
        n = len(ordered)
        p50 = ordered[int(round(0.50 * (n - 1)))]
        p95 = ordered[int(round(0.95 * (n - 1)))]
        return {
            "count": n,
            "p50_ms": round(p50, 2),
            "p95_ms": round(p95, 2),
            "max_ms": round(ordered[-1], 2),
        }

    def summary(self) -> dict[str, dict[str, float | int]]:
        return {name: self._stats(self._samples[name]) for name in self.METRIC_NAMES}


class HumanCommandKind(str, Enum):
    STOP = "stop"
    WAIT = "wait"
    CONTINUE = "continue"
    TAKE_OVER = "take_over"
    WHAT_IS_LEFT = "what_is_left"
    CORRECTION = "correction"
    SHOW_ME = "show_me"
    DO_IT_FOR_ME = "do_it_for_me"


@dataclass(frozen=True)
class ParsedHumanCommand:
    kind: HumanCommandKind
    raw_text: str


_HI_SHOW_ME_RE = re.compile(
    r"\b(?:show\s+me\s+instead|guide\s+me\s+instead|just\s+show\s+me)\b", re.IGNORECASE
)
_HI_DO_IT_FOR_ME_RE = re.compile(
    r"\b(?:do\s+it\s+for\s+me|you\s+do\s+it|switch\s+to\s+auto(?:\s+mode)?)\b", re.IGNORECASE
)
_HI_WHAT_LEFT_RE = re.compile(
    r"\b(?:what(?:'s|\s+is)\s+(?:left|remaining)|how\s+many\s+steps?\s+left|what\s+else\s+is\s+left)\b",
    re.IGNORECASE,
)
_HI_TAKE_OVER_RE = re.compile(
    r"\b(?:i(?:'ll|\s+will)\s+do\s+(?:this|it)|let\s+me\s+do\s+(?:this|it)|take\s+over|my\s+turn)\b",
    re.IGNORECASE,
)
_HI_STOP_RE = re.compile(
    r"^\s*(?:stop|cancel|end\s+(?:session|guidance)|quit|stop\s+(?:auto|now|please))\s*[.!?]*$",
    re.IGNORECASE,
)
_HI_WAIT_RE = re.compile(
    r"^\s*(?:wait|hold\s+on|pause|one\s+second|just\s+a\s+moment|wait\s+a\s+second)(?:\s+please)?\s*[.!?]*$",
    re.IGNORECASE,
)
_HI_CONTINUE_RE = re.compile(
    r"^\s*(?:continue|resume|go\s+ahead|keep\s+going|carry\s+on)(?:\s+please)?\s*[.!?]*$",
    re.IGNORECASE,
)
_HI_CORRECTION_RE = re.compile(
    r"\b(?:actually[,\s]+(?:change|make|use|set|go)|change\s+(?:it|that|the\s+(?:starting\s+(?:location|point)|origin|destination|mode|time))\s+to|instead\s+(?:use|go\s+to|search|select))\b",
    re.IGNORECASE,
)


def parse_human_intervention_command(text: str) -> ParsedHumanCommand | None:
    """Recognize the 8 universal human-intervention commands without false positives."""
    cleaned = (text or "").strip()
    if not cleaned:
        return None
    if _HI_SHOW_ME_RE.search(cleaned):
        return ParsedHumanCommand(HumanCommandKind.SHOW_ME, cleaned)
    if _HI_DO_IT_FOR_ME_RE.search(cleaned):
        return ParsedHumanCommand(HumanCommandKind.DO_IT_FOR_ME, cleaned)
    if _HI_WHAT_LEFT_RE.search(cleaned):
        return ParsedHumanCommand(HumanCommandKind.WHAT_IS_LEFT, cleaned)
    if _HI_TAKE_OVER_RE.search(cleaned):
        return ParsedHumanCommand(HumanCommandKind.TAKE_OVER, cleaned)
    if _HI_STOP_RE.match(cleaned):
        return ParsedHumanCommand(HumanCommandKind.STOP, cleaned)
    if _HI_WAIT_RE.match(cleaned):
        return ParsedHumanCommand(HumanCommandKind.WAIT, cleaned)
    if _HI_CONTINUE_RE.match(cleaned):
        return ParsedHumanCommand(HumanCommandKind.CONTINUE, cleaned)
    if _HI_CORRECTION_RE.search(cleaned):
        return ParsedHumanCommand(HumanCommandKind.CORRECTION, cleaned)
    return None
