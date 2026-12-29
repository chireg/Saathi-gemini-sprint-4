"""Per-WebSocket isolated SessionController with revision-bound attribution
and rendered-first highlight handshake.

Privacy invariant: raw audio, transcripts, text_input, and UI labels are NEVER logged.
"""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import inspect
import logging
import re
import time
import uuid
from collections import deque
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Literal

from pydantic import ValidationError

from app.agent.auto_planner import ActionHistoryItem, AutoPlanStep, AutoStepPlanner
from app.agent.target_resolver import SharedTargetResolver
from app.agent.task_state import TaskStateManager
from app.audio_envelope import (
    AUDIO_FRAME_PROTOCOL_V1,
    AudioFormatCode,
    ExpiryPolicyCode,
    NarrationCategoryCode,
    encode_audio_envelope,
)
from app.config import Settings
from app.domain import SaathiDomainState, validate_highlight
from app.errors import SaathiError, log_safe_error, make_error, to_wire_message
from app.gemini_adapter import (
    DeterministicGuideAdapter,
    FixtureLiveAdapter,
    GeminiLiveAdapter,
    HighlightOutcome,
    LiveAgentAdapter,
)
from app.languages import render_template, resolve_locale
from app.metrics import MetricsRegistry
from app.narration import (
    ExpiryPolicy,
    HumanCommandKind,
    NarrationCategory,
    NarrationCoordinator,
    NarrationLiveState,
    NarrationPriority,
    NarrationRequest,
    PRESERVED_ON_SCREEN_CHANGE_CATEGORIES,
    PipelineLatencyTracker,
    SemanticDeduplicator,
    TurnResponderGuard,
    build_action_result_narration,
    normalize_instruction_text,
    parse_human_intervention_command,
    to_envelope_category_code,
    to_envelope_expiry_code,
)
from app.protocol import (
    AUDIO_IN_HZ,
    AUDIO_OUT_HZ,
    ActionKind,
    ActionResultMessage,
    AgentGuidanceMessage,
    AudioEndMessage,
    ClearHighlightMessage,
    ClientMessage,
    ControlsMessage,
    ErrorMessage,
    ExecutionMode,
    ExecutionModeMessage,
    GoalMessage,
    GoalSpec,
    GoalUpdateMessage,
    HighlightMessage,
    HighlightResultMessage,
    HintMessage,
    HintStatus,
    InterruptMessage,
    LanguageMessage,
    LanguageSource,
    PauseMessage,
    PerformActionMessage,
    PrivacyStateMessage,
    RepeatMessage,
    ResumeMessage,
    ScreenObservationMessage,
    ServerMessage,
    SessionReadyMessage,
    StartMessage,
    StateMessage,
    StopMessage,
    StoppedMessage,
    TaskCompletedMessage,
    TaskIntentMessage,
    TextInputMessage,
    TranscriptMessage,
    VoiceConfigMessage,
    parse_client_message,
    validate_server_message,
)
from app.state_machine import (
    DuplicateSessionGuard,
    SessionPhase,
    SessionStateMachine,
)


logger = logging.getLogger("saathi.session")

SendJsonFn = Callable[[dict[str, object]], Awaitable[None]]
SendBytesFn = Callable[[bytes], Awaitable[None]]


@dataclass
class PendingHighlight:
    request_id: str
    control_id: str
    screen_rev: int
    goal_rev: int
    guidance_rev: int
    future: asyncio.Future[HighlightOutcome]


ActionStatus = Literal[
    "requested",
    "dispatched",
    "acknowledged",
    "verified",
    "failed",
    "unknown",
]

_ACTION_LEDGER_MAX_ENTRIES: int = 100
_UNKNOWN_OUTCOME_REASONS: frozenset[str] = frozenset(
    {
        "connection_lost",
        "action_timeout",
        "session_closed",
        "screen_locked",
        "superseded_unacknowledged",
        "postcondition_not_met",
    }
)


@dataclass(frozen=True)
class ActionOutcome:
    executed: bool
    reason: str | None = None


@dataclass
class ActionLedgerEntry:
    request_id: str
    action: ActionKind
    target_element_id: str | None
    screen_version: int
    goal_rev: int
    guidance_rev: int
    status: ActionStatus
    reason: str | None
    created_at: float
    updated_at: float
    source_app: str | None = None
    expected_app_name: str | None = None
    source_semantic_sig: tuple | None = None


@dataclass(frozen=True)
class PendingNextStepOffer:
    suggested_goal: str
    offer_prompt: str
    source_app: str
    created_at: float


_OFFER_TTL_SECONDS: float = 90.0
_LIVE_TURN_DEDUPE_SECONDS: float = 10.0
_INTENT_DEDUPE_SECONDS: float = 2.0
_INTERACTIVE_ROLES: frozenset[str] = frozenset(
    {"button", "switch", "checkbox", "text_field", "tab", "list_item", "heading"}
)


def _semantic_screen_signature(obs: ScreenObservationMessage) -> tuple:
    """Stable semantic signature over visible interactive/selected elements to block churn re-prompts."""
    items: list[tuple] = []
    for el in obs.elements:
        if not el.visible:
            continue
        if (
            el.clickable
            or el.checkable
            or el.selected is True
            or el.role in _INTERACTIVE_ROLES
        ):
            items.append(
                (
                    el.role,
                    (el.text or "").strip(),
                    (el.contentDescription or "").strip(),
                    el.checked,
                    el.selected,
                    el.enabled,
                )
            )
            if len(items) >= 64:
                break
    return (obs.appPackage, obs.screenTitle or "", tuple(items))
_PROGRESS_TEXT_RE = re.compile(
    r"\b(?:downloading|installing|pending|updating|preparing)\b|\b\d{1,3}\s*%",
    re.IGNORECASE,
)
_CANCEL_LABEL_RE = re.compile(r"^\s*cancel\s*$", re.IGNORECASE)
_READY_ACTION_RE = re.compile(r"^\s*(?:open|install|play|update|get|done)\s*$", re.IGNORECASE)


def _is_loading_or_splash_screen(obs: ScreenObservationMessage) -> bool:
    """Detect empty, loading, or splash screens (<=2 elements, <=1 labeled)."""
    if len(obs.elements) > 2:
        return False
    labeled_count = 0
    for el in obs.elements:
        if not el.visible or el.sensitiveRedacted:
            continue
        if (el.text or "").strip() or (el.contentDescription or "").strip():
            labeled_count += 1
    return labeled_count <= 1


def _is_download_progress_screen(obs: ScreenObservationMessage) -> bool:
    """Detect active app download/install progress (Cancel visible, no Open/Install yet)."""
    has_progress_text = False
    has_cancel = False
    has_ready_action = False
    for el in obs.elements:
        if not el.visible:
            continue
        blob = " ".join(p for p in (el.text, el.contentDescription) if p).strip()
        if not blob:
            continue
        if _PROGRESS_TEXT_RE.search(blob):
            has_progress_text = True
        if el.enabled and _CANCEL_LABEL_RE.search(blob):
            has_cancel = True
        if el.enabled and _READY_ACTION_RE.search(blob):
            has_ready_action = True
    return has_progress_text and has_cancel and not has_ready_action


@dataclass
class PendingAction:
    request_id: str
    action: ActionKind
    target_element_id: str | None
    screen_version: int
    goal_rev: int
    guidance_rev: int
    future: asyncio.Future[ActionOutcome]


_BLOCKED_OPEN_APP_TOKENS: tuple[str, ...] = (
    "bank",
    "upi",
    "paytm",
    "phonepe",
    "gpay",
    "google pay",
    "wallet",
    "password",
    "authenticator",
    "1password",
    "bitwarden",
    "bhim",
    "yono",
    "imobile",
    "paisa",
    "payzapp",
    "paypal",
    "razorpay",
)


class DailyLiveQuotaTracker:
    """In-memory UTC-day counter capping Gemini Live sessions per day."""

    def __init__(self) -> None:
        self._utc_day: date = datetime.now(timezone.utc).date()
        self._count: int = 0

    def _roll_if_needed(self) -> None:
        today = datetime.now(timezone.utc).date()
        if today != self._utc_day:
            self._utc_day = today
            self._count = 0

    def current_count(self) -> int:
        self._roll_if_needed()
        return self._count

    def try_consume(self, limit: int) -> bool:
        self._roll_if_needed()
        if self._count >= limit:
            return False
        self._count += 1
        return True

    def reset(self) -> None:
        self._utc_day = datetime.now(timezone.utc).date()
        self._count = 0


def create_adapter(
    settings: Settings,
    requested_mode: str = "auto",
    *,
    genai_client: Any | None = None,
) -> LiveAgentAdapter:
    resolved = settings.resolve_mode(requested_mode)  # type: ignore[arg-type]
    if resolved == "fixture":
        return FixtureLiveAdapter(allow_fixture_mode=settings.allow_fixture_mode)
    if resolved == "gemini_live":
        api_key = settings.raw_gemini_api_key()
        if api_key is not None:
            return GeminiLiveAdapter(
                api_key=api_key,
                model_id=settings.gemini_live_model,
                voice_id=settings.default_voice_id,
                tool_profile="generic_v2",
                audio_queue_maxsize=settings.audio_queue_maxsize,
                event_queue_maxsize=settings.queue_maxsize,
                genai_client=genai_client,
                enable_session_resumption=settings.enable_session_resumption,
            )
    return DeterministicGuideAdapter()


class SessionController:
    """Isolated controller for a single WebSocket client session."""

    def __init__(
        self,
        *,
        settings: Settings,
        send_json: SendJsonFn,
        send_bytes: SendBytesFn,
        adapter: LiveAgentAdapter | None = None,
        live_quota_tracker: DailyLiveQuotaTracker | None = None,
        metrics: MetricsRegistry | None = None,
        user_id: str | None = None,
        duplicate_guard: DuplicateSessionGuard | None = None,
        generic_runtime: Any | None = None,
        auto_planner: Any | None = None,
        genai_client: Any | None = None,
    ) -> None:
        self.session_id = uuid.uuid4().hex[:16]
        self._settings = settings
        self._send_json = send_json
        self._send_bytes = send_bytes
        self._adapter = adapter
        self._genai_client = genai_client
        self._live_quota_tracker = live_quota_tracker or DailyLiveQuotaTracker()
        self.metrics = metrics or MetricsRegistry()
        self.user_id = user_id
        self._duplicate_guard = duplicate_guard
        self._generic_runtime = generic_runtime
        self.state_machine = SessionStateMachine(
            SessionPhase.IDLE, session_id=self.session_id
        )
        self.domain = SaathiDomainState()
        self.playback_gen: int = 0
        self.started: bool = False
        self.paused: bool = False
        self.stopped: bool = False
        self.privacy_active: bool = False
        self.privacy_reason: str | None = None
        self._v2_active: bool = False
        self._protocol_owner: Literal["none", "v1_clock", "v2_universal"] = "none"
        self._transport_closed: bool = False
        self.mic_available: bool = True
        self.voice_id: str = settings.default_voice_id
        self.speech_rate: float = 1.0
        self.latest_v2_obs: ScreenObservationMessage | None = None
        self._highest_accepted_screen_version: int = 0
        self._pending_latest_obs: ScreenObservationMessage | None = None
        self._obs_event: asyncio.Event = asyncio.Event()
        self._recent_v2_obs: dict[int, ScreenObservationMessage] = {}
        self.latest_intent: TaskIntentMessage | None = None
        self._v2_guidance_rev: int = 0
        self._v2_step_count: int = 0
        self._routing_levels_used: list[int] = []
        self._last_v2_guidance: AgentGuidanceMessage | None = None
        self._last_spoken_v2_key: tuple[str, str | None, str, str] | None = None
        self._last_spoken_v2_at: float = 0.0
        self._v2_completed_once: bool = False
        self._last_completed_goal_rev: int = -1
        self._last_guide_target_sig: tuple[str, str, str] | None = None
        self._active_guide_highlight: tuple[str, str, str, str, bool | None, bool | None] | None = None
        self._explicit_locale: str | None = None
        self._last_live_turn_key: tuple[str, int, str] | None = None
        self._last_live_turn_sig: tuple | None = None
        self._last_live_turn_at: float = 0.0
        self._last_sent_live_context_ver: int = -1
        self._last_intent_dedupe: tuple[str, float] | None = None
        self._req_seq: int = 0
        self._pending_highlights: dict[str, PendingHighlight] = {}
        self.execution_mode: ExecutionMode = "guide"
        self._pending_actions: dict[str, PendingAction] = {}
        self.action_ledger: dict[str, ActionLedgerEntry] = {}
        self._auto_action_count: int = 0
        self._max_auto_actions_per_task: int = 12
        self._auto_planner: Any | None = auto_planner
        self._auto_planner_task: asyncio.Task[None] | None = None
        self._auto_action_history: list[ActionHistoryItem] = []
        self._auto_subgoals_done: list[str] = []
        self._auto_remaining_subgoals: list[str] = []
        self._auto_loop_signatures: set[tuple] = set()
        self._auto_failed_replans_on_ver: tuple[int, int] = (-1, 0)
        self._last_auto_narration_at: float = 0.0
        self._auto_initial_ack_sent_goal_rev: int = -1
        self._last_milestone_group: str | None = None
        self._auto_dispatched_screen_vers: deque[int] = deque(maxlen=64)
        self.task_state = TaskStateManager()
        self.narration = NarrationCoordinator()
        self.deduplicator = SemanticDeduplicator()
        self.turn_guard = TurnResponderGuard()
        self.latency_tracker = PipelineLatencyTracker()
        self._completed_action_ids: set[str] = set()
        self._completed_action_order: deque[str] = deque(maxlen=128)
        self._obs_received_mono: float = 0.0
        self._last_semantic_screen_sig: tuple | None = None
        self._guide_inactivity_task: asyncio.Task[None] | None = None
        self._guide_inactivity_fired_screen_ver: int = -1
        self._active_turn_seq: int = 0
        self._pending_next_step: PendingNextStepOffer | None = None
        self._notified_progress_app: str | None = None
        self._session_generation: int = 1
        self._planner_request_seq: int = 0
        self._latest_accepted_request_id: int = 0
        self._diag_responses_accepted: int = 0
        self._diag_responses_rejected_stale: int = 0
        self._diag_last_planner_latency_ms: float = 0.0
        self._diag_actions_dispatched: int = 0
        self._diag_actions_verified: int = 0
        self._diag_recovery_attempts: int = 0
        self._diag_window_id: int | None = None
        self._diag_event_time_ms: int | None = None
        self._diag_scheduled_at_ms: int | None = None
        self._diag_captured_at_ms: int | None = None
        self._diag_observed_rev: int | None = None
        self._diag_published_rev: int | None = None
        self._diag_dedupe_decision: str = "none"
        self._diag_socket_gen: int = 0
        self._diag_send_ok: bool = True
        self._diag_queued_ver: int | None = None
        self._diag_processed_ver: int | None = None
        self._diag_model_request_id: int = 0
        self._diag_acceptance_reason: str = "none"
        self._audio_frame_protocol: int = 0
        self._diag_audio_chunks_sent: int = 0
        self._diag_audio_bytes_sent: int = 0
        self._diag_stale_packets_rejected_server: int = 0
        self._diag_last_action_exec_ms: float = 0.0
        self._diag_last_narration_to_action_skew_ms: float = 0.0
        self._diag_active_narration_id: str | None = None
        self._diag_active_narration_category: str | None = None
        self._diag_active_source_screen_ver: int = 0
        self._diag_audio_seq_fallback: int = 0
        self._diag_last_audio_turn_id: str = ""
        self._diag_emitted_audio_narration_ids: deque[str] = deque(maxlen=64)
        self._diag_last_narration_started_mono_ms: float = 0.0
        self._outbound_lock = asyncio.Lock()
        self._inbound_queue: asyncio.Queue[ClientMessage] = asyncio.Queue(
            maxsize=settings.queue_maxsize
        )
        self._audio_in_queue: asyncio.Queue[bytes] = asyncio.Queue(
            maxsize=settings.audio_queue_maxsize
        )
        self._worker_task: asyncio.Task[None] | None = None
        self._audio_task: asyncio.Task[None] | None = None
        self._deferred_v2_obs_task: asyncio.Task[None] | None = None

    # ------------------------------------------------------------------
    # Outbound helpers (strictly allowlist-validated)
    # ------------------------------------------------------------------

    @staticmethod
    def _is_disconnect_error(exc: BaseException) -> bool:
        if isinstance(exc, (ConnectionError, RuntimeError)):
            return True
        name = type(exc).__name__.lower()
        return "disconnect" in name or "closed" in name

    async def _emit(self, message: ServerMessage) -> None:
        if self._transport_closed:
            return
        payload = validate_server_message(message)
        async with self._outbound_lock:
            if self._transport_closed:
                return
            try:
                await self._send_json(payload)
                self._diag_send_ok = True
            except Exception as exc:
                self._diag_send_ok = False
                if self._is_disconnect_error(exc):
                    self._transport_closed = True
                    self.stopped = True
                    return
                raise

    def bump_playback_gen(self) -> int:
        self.playback_gen += 1
        return self.playback_gen

    def _bump_session_generation(self, reason: str = "") -> int:
        _ = reason
        self._session_generation += 1
        self._latest_accepted_request_id = 0
        self._cancel_auto_planner_task()
        self._cancel_deferred_v2_obs()
        return self._session_generation

    def _next_planner_request_seq(self) -> int:
        self._planner_request_seq += 1
        self._diag_model_request_id = self._planner_request_seq
        return self._planner_request_seq

    def _validate_and_accept_response(
        self,
        *,
        session_gen: int,
        req_seq: int,
        obs_version: int,
        goal_rev: int,
    ) -> bool:
        reject_reason: str | None = None
        if self.stopped:
            reject_reason = "stopped"
        elif self.privacy_active:
            reject_reason = "privacy_active"
        elif session_gen != self._session_generation:
            reject_reason = "stale_session_gen"
        elif goal_rev != self.domain.goal_rev:
            reject_reason = "stale_goal_rev"
        elif req_seq < self._latest_accepted_request_id:
            reject_reason = "out_of_order_req"
        elif (
            self.latest_v2_obs is not None
            and self.latest_v2_obs.screenVersion != obs_version
        ):
            reject_reason = "stale_screen_version"
        if reject_reason is not None:
            self._diag_responses_rejected_stale += 1
            self._diag_acceptance_reason = reject_reason
            return False
        if req_seq > self._latest_accepted_request_id:
            self._latest_accepted_request_id = req_seq
        self._diag_responses_accepted += 1
        self._diag_acceptance_reason = "accepted"
        return True

    @staticmethod
    def validate_observation_source_freshness(
        accessibility_ts_ms: int,
        screenshot_ts_ms: int | None,
        max_drift_ms: int = 500,
    ) -> bool:
        if screenshot_ts_ms is None:
            return True
        return screenshot_ts_ms >= accessibility_ts_ms - max_drift_ms

    def get_diagnostics_snapshot(self) -> dict[str, object]:
        return {
            "sessionGeneration": self._session_generation,
            "windowId": self._diag_window_id,
            "eventTimeMs": self._diag_event_time_ms,
            "scheduledAtMs": self._diag_scheduled_at_ms,
            "capturedAtMs": self._diag_captured_at_ms,
            "observedRev": self._diag_observed_rev,
            "publishedRev": self._diag_published_rev,
            "dedupeDecision": self._diag_dedupe_decision,
            "socketGen": self._diag_socket_gen,
            "sendOk": self._diag_send_ok,
            "queuedVer": self._diag_queued_ver,
            "processedVer": self._diag_processed_ver,
            "modelRequestId": self._diag_model_request_id,
            "acceptanceReason": self._diag_acceptance_reason,
            "protocolOwner": self._protocol_owner,
            "lastScreenVersion": (
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else self._current_screen_rev()
            ),
            "responsesAccepted": self._diag_responses_accepted,
            "responsesRejectedStale": self._diag_responses_rejected_stale,
            "lastPlannerLatencyMs": round(self._diag_last_planner_latency_ms, 2),
            "actionsDispatched": self._diag_actions_dispatched,
            "actionsVerified": self._diag_actions_verified,
            "recoveryAttempts": self._diag_recovery_attempts,
            "phase": self.state_machine.current_phase.value,
            "narration": self.narration.summary(),
            "latency": self.latency_tracker.summary(),
            "audio": {
                "audio_frame_protocol": self._audio_frame_protocol,
                "chunks_sent": self._diag_audio_chunks_sent,
                "bytes_sent": self._diag_audio_bytes_sent,
                "stale_packets_rejected_server": self._diag_stale_packets_rejected_server,
                "obsolete_narrations_cancelled": self.narration.obsolete_narrations_cancelled,
                "routine_narrations_suppressed": self.narration.routine_narrations_suppressed,
                "playback_generation": self.playback_gen,
                "active_narration_id": self._diag_active_narration_id,
                "active_narration_category": self._diag_active_narration_category,
                "source_screen_version": self._diag_active_source_screen_ver,
                "active_screen_version": (
                    self.latest_v2_obs.screenVersion
                    if self.latest_v2_obs is not None
                    else self._current_screen_rev()
                ),
                "last_action_exec_ms": round(self._diag_last_action_exec_ms, 2),
                "last_narration_to_action_skew_ms": round(
                    self._diag_last_narration_to_action_skew_ms, 2
                ),
                "enable_versioned_audio_framing": self._settings.enable_versioned_audio_framing,
                "enable_time_bounded_audio": self._settings.enable_time_bounded_audio,
                "enable_step_narration": self._settings.enable_step_narration,
            },
            "taskState": {
                "active": bool(self.task_state.task.requirements),
                "verifiedCount": sum(
                    1
                    for r in self.task_state.task.requirements
                    if not r.is_constraint and r.status == "verified"
                ),
                "pendingCount": sum(
                    1
                    for r in self.task_state.task.requirements
                    if not r.is_constraint and r.status != "verified"
                ),
                "replanCount": self.task_state.recovery.replan_count,
                "manualUserActions": self.task_state.working.manual_user_actions_count,
            },
        }

    def record_completed_action(self, action_id: str | None) -> None:
        if not action_id:
            return
        if action_id in self._completed_action_ids:
            return
        if len(self._completed_action_order) >= self._completed_action_order.maxlen:  # type: ignore[operator]
            oldest = self._completed_action_order.popleft()
            self._completed_action_ids.discard(oldest)
        self._completed_action_order.append(action_id)
        self._completed_action_ids.add(action_id)

    def get_narration_live_state(self) -> NarrationLiveState:
        return NarrationLiveState(
            session_generation=self._session_generation,
            goal_revision=self.domain.goal_rev,
            screen_revision=(
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else self._current_screen_rev()
            ),
            execution_mode=self.execution_mode,
            paused=self.paused,
            stopped=self.stopped,
            privacy_active=self.privacy_active,
            completed_goal_rev=self._last_completed_goal_rev,
            completed_action_ids=frozenset(self._completed_action_ids),
            active_task_id=(
                f"g{self.domain.goal_rev}"
                if self.latest_intent is not None
                else None
            ),
            latest_app_package=(
                self.latest_v2_obs.appPackage
                if self.latest_v2_obs is not None
                else None
            ),
            now_mono=time.monotonic(),
        )

    def build_narration_request(
        self,
        *,
        text: str,
        category: NarrationCategory,
        expiry_policy: ExpiryPolicy,
        priority: NarrationPriority = NarrationPriority.NORMAL,
        action_id: str | None = None,
        screen_revision: int | None = None,
        expected_task_state: str | None = None,
        is_explicit_repeat: bool = False,
        ttl_seconds: float = 12.0,
    ) -> NarrationRequest:
        s_rev = (
            screen_revision
            if screen_revision is not None
            else (
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else self._current_screen_rev()
            )
        )
        return NarrationRequest(
            session_id=self.session_id,
            session_generation=self._session_generation,
            task_id=(
                f"g{self.domain.goal_rev}"
                if self.latest_intent is not None or category == NarrationCategory.VERIFIED_COMPLETION
                else None
            ),
            goal_revision=self.domain.goal_rev,
            screen_revision=s_rev,
            action_id=action_id,
            narration_id=self.narration.next_narration_id(),
            playback_generation=self.playback_gen,
            creation_timestamp=time.monotonic(),
            expiry_policy=expiry_policy,
            priority=priority,
            category=category,
            expected_task_state=(expected_task_state or self.execution_mode),
            text=(text or "")[:400],
            locale=self.domain.locale,
            is_explicit_repeat=is_explicit_repeat,
            ttl_seconds=ttl_seconds,
        )

    async def _cancel_adapter_narrations(
        self,
        reason: str,
        *,
        preserve_categories: frozenset[NarrationCategory] | None = None,
        emit_clear: bool = False,
    ) -> int:
        if self._adapter is None:
            return 0
        cancel_fn = getattr(self._adapter, "cancel_narrations", None)
        if not callable(cancel_fn):
            return 0
        sig = inspect.signature(cancel_fn)
        if "preserve_categories" in sig.parameters:
            cancelled = int(
                cancel_fn(reason, preserve_categories=preserve_categories) or 0
            )
        else:
            cancelled = int(cancel_fn(reason) or 0)
        if cancelled > 0 and emit_clear:
            screen_ver = (
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else self._current_screen_rev()
            )
            await self.emit_clear_highlight(
                "narration_cancelled", screen_ver, self._v2_guidance_rev
            )
        return cancelled

    async def _wait_for_fresh_observation(
        self, since_ver: int, timeout_s: float = 0.22
    ) -> bool:
        def _has_newer() -> bool:
            if (
                self._pending_latest_obs is not None
                and self._pending_latest_obs.screenVersion > since_ver
            ):
                return True
            if (
                self.latest_v2_obs is not None
                and self.latest_v2_obs.screenVersion > since_ver
            ):
                return True
            return False

        if _has_newer():
            return True
        deadline = time.monotonic() + max(0.01, timeout_s)
        while time.monotonic() < deadline:
            if self.stopped or self.paused or self.privacy_active:
                return False
            remaining = max(0.005, deadline - time.monotonic())
            self._obs_event.clear()
            if _has_newer():
                return True
            try:
                await asyncio.wait_for(self._obs_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                return _has_newer()
            if _has_newer():
                return True
        return _has_newer()

    def _cancel_guide_inactivity_checkin(self) -> None:
        task = self._guide_inactivity_task
        self._guide_inactivity_task = None
        if task is not None and not task.done():
            task.cancel()

    def _schedule_guide_inactivity_checkin(
        self,
        obs: ScreenObservationMessage,
        guidance_msg: AgentGuidanceMessage,
    ) -> None:
        self._cancel_guide_inactivity_checkin()
        if (
            self.execution_mode != "guide"
            or self.paused
            or self.stopped
            or self.privacy_active
            or self._guide_inactivity_fired_screen_ver == obs.screenVersion
        ):
            return
        expected_ver = obs.screenVersion
        expected_goal_rev = self.domain.goal_rev
        delay_s = max(0.05, float(self._settings.guide_inactivity_seconds))

        async def _checkin() -> None:
            try:
                await asyncio.sleep(delay_s)
            except asyncio.CancelledError:
                return
            self._guide_inactivity_task = None
            if (
                self.stopped
                or self.paused
                or self.privacy_active
                or self.execution_mode != "guide"
                or self.latest_intent is None
                or self.latest_v2_obs is None
                or self.latest_v2_obs.screenVersion != expected_ver
                or self.domain.goal_rev != expected_goal_rev
                or self._guide_inactivity_fired_screen_ver == expected_ver
            ):
                return
            self._guide_inactivity_fired_screen_ver = expected_ver
            self._v2_guidance_rev += 1
            checkin_text = (
                "Take your time. Say 'repeat that' or 'explain it differently' if you'd like help."
            )
            checkin_msg = guidance_msg.model_copy(
                update={
                    "guidanceRev": self._v2_guidance_rev,
                    "spokenInstruction": checkin_text,
                    "recommendedAction": "inactivity_checkin",
                    "playbackGen": self.playback_gen,
                    "clarificationNeeded": False,
                    "clarificationQuestion": None,
                }
            )
            self._last_v2_guidance = checkin_msg
            await self._emit(checkin_msg)
            if (
                self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_guidance")
            ):
                n_req = self.build_narration_request(
                    text=checkin_text,
                    category=NarrationCategory.CLARIFICATION,
                    expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                    priority=NarrationPriority.NORMAL,
                    screen_revision=expected_ver,
                )
                await self._call_adapter_v2_guidance(
                    checkin_msg, completed=False, auto_executed=False, narration_req=n_req
                )

        self._guide_inactivity_task = asyncio.create_task(
            _checkin(), name=f"guide-checkin-{self.session_id}"
        )

    async def _call_adapter_v2_guidance(
        self,
        guidance_msg: AgentGuidanceMessage,
        *,
        completed: bool = False,
        auto_executed: bool = False,
        narration_req: NarrationRequest | None = None,
        rephrase: bool = False,
    ) -> None:
        if (
            self._adapter is None
            or self._adapter.mode != "gemini_live"
            or not hasattr(self._adapter, "on_v2_guidance")
        ):
            return
        sig = inspect.signature(self._adapter.on_v2_guidance)
        extra_kw: dict[str, object] = {}
        if "completed" in sig.parameters:
            extra_kw["completed"] = completed
        if "auto_executed" in sig.parameters:
            extra_kw["auto_executed"] = auto_executed
        if "narration_req" in sig.parameters and narration_req is not None:
            extra_kw["narration_req"] = narration_req
        if "rephrase" in sig.parameters and rephrase:
            extra_kw["rephrase"] = rephrase
        await self._adapter.on_v2_guidance(
            guidance_msg, self.domain.locale, **extra_kw
        )

    async def request_auto_mode_from_voice(self) -> bool:
        if not self._settings.allow_auto_mode:
            await self.emit_transcript(
                role="assistant",
                text="Auto Mode is turned off right now. I will keep guiding you step by step.",
                final=True,
            )
            return False
        await self._handle_execution_mode(
            ExecutionModeMessage(executionMode="auto")
        )
        return self.execution_mode == "auto"

    def _record_action_ledger(
        self,
        *,
        request_id: str,
        action: ActionKind,
        target_element_id: str | None,
        screen_version: int,
        goal_rev: int,
        guidance_rev: int,
        status: ActionStatus,
        reason: str | None = None,
        source_app: str | None = None,
        expected_app_name: str | None = None,
        source_semantic_sig: tuple | None = None,
    ) -> ActionLedgerEntry:
        now = time.time()
        entry = ActionLedgerEntry(
            request_id=request_id,
            action=action,
            target_element_id=target_element_id,
            screen_version=screen_version,
            goal_rev=goal_rev,
            guidance_rev=guidance_rev,
            status=status,
            reason=reason,
            created_at=now,
            updated_at=now,
            source_app=source_app,
            expected_app_name=expected_app_name,
            source_semantic_sig=source_semantic_sig,
        )
        self.action_ledger[request_id] = entry
        while len(self.action_ledger) > _ACTION_LEDGER_MAX_ENTRIES:
            oldest_key = next(iter(self.action_ledger))
            self.action_ledger.pop(oldest_key, None)
        return entry

    def _update_action_ledger(
        self,
        request_id: str,
        status: ActionStatus,
        reason: str | None = None,
    ) -> None:
        entry = self.action_ledger.get(request_id)
        if entry is None:
            return
        entry.status = status
        entry.reason = reason
        entry.updated_at = time.time()

    def get_action_ledger_snapshot(self) -> list[dict[str, object]]:
        return [
            {
                "requestId": entry.request_id,
                "action": entry.action,
                "targetElementId": entry.target_element_id,
                "screenVersion": entry.screen_version,
                "goalRev": entry.goal_rev,
                "guidanceRev": entry.guidance_rev,
                "status": entry.status,
                "reason": entry.reason,
                "sourceApp": entry.source_app,
                "expectedAppName": entry.expected_app_name,
                "createdAt": entry.created_at,
                "updatedAt": entry.updated_at,
            }
            for entry in self.action_ledger.values()
        ]

    def _cancel_pending_actions(self, reason: str) -> None:
        cancel_status: ActionStatus = (
            "unknown" if reason in _UNKNOWN_OUTCOME_REASONS else "failed"
        )
        for req_id, pending in list(self._pending_actions.items()):
            self._update_action_ledger(req_id, cancel_status, reason=reason)
            if not pending.future.done():
                pending.future.set_result(
                    ActionOutcome(executed=False, reason=reason)
                )
            self._pending_actions.pop(req_id, None)

    def _cancel_deferred_v2_obs(self) -> None:
        task = self._deferred_v2_obs_task
        self._deferred_v2_obs_task = None
        if task is not None and not task.done():
            task.cancel()

    async def _sync_live_screen_context(self, obs: ScreenObservationMessage) -> None:
        if (
            self._adapter is None
            or self._adapter.mode != "gemini_live"
            or not hasattr(self._adapter, "on_v2_screen_context")
            or obs.sensitiveDetected
            or self._last_sent_live_context_ver == obs.screenVersion
        ):
            return
        self._last_sent_live_context_ver = obs.screenVersion
        fn = self._adapter.on_v2_screen_context
        if (
            (self.is_auto_planner_active() or self.is_structured_guide_active())
            and "compact" in inspect.signature(fn).parameters
        ):
            await fn(obs, compact=True)
            return
        await fn(obs)

    def _cancel_auto_planner_task(self) -> None:
        task = self._auto_planner_task
        self._auto_planner_task = None
        if task is not None and not task.done():
            task.cancel()

    def _reset_auto_planner_state(self) -> None:
        self._cancel_auto_planner_task()
        self._auto_action_history.clear()
        self._auto_subgoals_done.clear()
        self._auto_remaining_subgoals.clear()
        self._auto_loop_signatures.clear()
        self._auto_failed_replans_on_ver = (-1, 0)
        self._last_auto_narration_at = 0.0
        self._last_milestone_group = None
        self._auto_dispatched_screen_vers.clear()

    def is_auto_planner_active(self) -> bool:
        if self.execution_mode != "auto" or not self._settings.allow_auto_mode:
            return False
        if self._auto_planner is not None:
            return True
        return (
            self._settings.resolve_mode("auto") == "gemini_live"
            and self._settings.raw_gemini_api_key() is not None
            and isinstance(self._adapter, GeminiLiveAdapter)
        )

    def _ensure_auto_planner(self) -> Any | None:
        if not self.is_auto_planner_active():
            return None
        if self._auto_planner is None:
            api_key = self._settings.raw_gemini_api_key()
            if api_key is None:
                return None
            self._auto_planner = AutoStepPlanner(
                api_key=api_key,
                model_id=self._settings.primary_agent_model,
                thinking_level="MINIMAL",
                genai_client=self._genai_client,
            )
        return self._auto_planner

    def is_structured_guide_active(self) -> bool:
        if self.execution_mode != "guide":
            return False
        if self._auto_planner is not None:
            return True
        return (
            self._settings.resolve_mode("auto") == "gemini_live"
            and self._settings.raw_gemini_api_key() is not None
            and isinstance(self._adapter, GeminiLiveAdapter)
        )

    def _ensure_guide_planner(self) -> Any | None:
        if not self.is_structured_guide_active():
            return None
        if self._auto_planner is None:
            api_key = self._settings.raw_gemini_api_key()
            if api_key is None:
                return None
            self._auto_planner = AutoStepPlanner(
                api_key=api_key,
                model_id=self._settings.primary_agent_model,
                thinking_level="MINIMAL",
                genai_client=self._genai_client,
            )
        return self._auto_planner

    def _make_active_guide_highlight_sig(
        self, app_package: str, el: Any
    ) -> tuple[str, str, str, str, bool | None, bool | None]:
        norm_label = (
            ((el.text or "") + " " + (el.contentDescription or ""))
            .strip()
            .lower()
        )
        return (
            app_package,
            el.id,
            str(el.role or ""),
            norm_label,
            el.checked,
            el.selected,
        )

    def _is_active_guide_highlight_still_valid(
        self, obs: ScreenObservationMessage
    ) -> bool:
        if self.execution_mode != "guide" or self._active_guide_highlight is None:
            return False
        app_pkg, el_id, role, norm_label, checked, selected = (
            self._active_guide_highlight
        )
        if obs.appPackage != app_pkg:
            return False
        for el in obs.elements:
            if el.id != el_id:
                continue
            if not el.visible or not el.enabled or el.sensitiveRedacted:
                return False
            el_norm_label = (
                ((el.text or "") + " " + (el.contentDescription or ""))
                .strip()
                .lower()
            )
            return (
                str(el.role or "") == role
                and el_norm_label == norm_label
                and el.checked == checked
                and el.selected == selected
            )
        return False

    def _schedule_deferred_v2_step(
        self, expected_ver: int, delay_s: float = 0.0
    ) -> None:
        self._cancel_deferred_v2_obs()

        async def _runner() -> None:
            try:
                if delay_s > 0.0:
                    await asyncio.sleep(delay_s)
            except asyncio.CancelledError:
                return
            self._deferred_v2_obs_task = None
            obs = self.latest_v2_obs
            if (
                self.stopped
                or self.paused
                or self.privacy_active
                or self._pending_actions
                or self.latest_intent is None
                or obs is None
                or obs.sensitiveDetected
                or obs.screenVersion != expected_ver
            ):
                return
            await self._run_v2_guidance_step(
                obs, emit_screen_context_if_local=True
            )

        self._deferred_v2_obs_task = asyncio.create_task(
            _runner(), name=f"deferred-v2-obs-{self.session_id}"
        )

    def _cancel_pending_highlights(
        self, reason: str, *, cancel_actions: bool = True
    ) -> None:
        for req_id, pending in list(self._pending_highlights.items()):
            if not pending.future.done():
                pending.future.set_result(
                    HighlightOutcome(rendered=False, reason=reason)
                )
            self._pending_highlights.pop(req_id, None)
        if cancel_actions:
            self._cancel_pending_actions(reason)

    def _clear_inbound_and_audio_queues(self) -> None:
        self._pending_latest_obs = None
        self._obs_event.clear()
        while not self._inbound_queue.empty():
            try:
                self._inbound_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
        while not self._audio_in_queue.empty():
            try:
                self._audio_in_queue.get_nowait()
            except asyncio.QueueEmpty:
                break

    async def _transition_phase(
        self,
        to_phase: SessionPhase,
        reason: str = "",
        *,
        emit_wire: bool | None = None,
    ) -> bool:
        prev = self.state_machine.current_phase
        changed = self.state_machine.transition(to_phase, reason, strict=False)
        if changed:
            self.metrics.record_transition(prev.value, to_phase.value)
            should_emit = self._v2_active if emit_wire is None else emit_wire
            if should_emit and not self._transport_closed:
                await self._emit(
                    self.state_machine.to_wire_message(
                        playback_gen=self.playback_gen
                    )
                )
        return changed

    async def _ensure_connected_phase(self, *, emit_wire: bool | None = None) -> None:
        phase = self.state_machine.current_phase
        if phase == SessionPhase.IDLE:
            await self._transition_phase(
                SessionPhase.INITIALIZING, "session_init", emit_wire=emit_wire
            )
            phase = self.state_machine.current_phase
        if phase == SessionPhase.INITIALIZING:
            await self._transition_phase(
                SessionPhase.CONNECTING, "transport_ready", emit_wire=emit_wire
            )
            phase = self.state_machine.current_phase
        if phase == SessionPhase.CONNECTING:
            await self._transition_phase(
                SessionPhase.CONNECTED, "session_connected", emit_wire=emit_wire
            )

    def _current_screen_rev(self) -> int:
        return (
            self.domain.observed_screen.screenRev
            if self.domain.observed_screen is not None
            else 0
        )

    def _configure_runtime_for_live_mode(self) -> None:
        if (
            self._generic_runtime is not None
            and self._adapter is not None
            and self._adapter.mode == "gemini_live"
            and hasattr(self._generic_runtime, "router")
        ):
            self._generic_runtime.router.routing_mode = "local_only"

    def _ensure_generic_runtime(self) -> Any | None:
        if self._generic_runtime is not None:
            self._configure_runtime_for_live_mode()
            return self._generic_runtime
        try:
            from app.agent.router import AdaptiveRouter  # type: ignore[import-not-found]
            from app.agent.runtime import GenericAgentRuntime  # type: ignore[import-not-found]

            api_key = (
                self._settings.raw_gemini_api_key()
                if self._settings.resolve_mode("auto") == "gemini_live"
                else None
            )
            router = AdaptiveRouter(
                l1_model=self._settings.primary_agent_model,
                l2_model=self._settings.optional_tiebreaker_model,
                l3_model=self._settings.gemini_live_model,
                api_key=api_key,
                genai_client=self._genai_client,
            )
            self._generic_runtime = GenericAgentRuntime(router=router)
            self._configure_runtime_for_live_mode()
            return self._generic_runtime
        except Exception:
            return None

    # ------------------------------------------------------------------
    # SessionHooks implementation for adapters
    # ------------------------------------------------------------------

    def get_domain_state(self) -> SaathiDomainState:
        return self.domain

    def get_v2_observation(self) -> ScreenObservationMessage | None:
        return self.latest_v2_obs

    def get_playback_gen(self) -> int:
        return self.playback_gen

    def is_stale_revision(
        self, *, screen_rev: int, goal_rev: int, guidance_rev: int
    ) -> bool:
        if self.stopped:
            return True
        if goal_rev != self.domain.goal_rev:
            return True
        if guidance_rev != self.domain.guidance_rev:
            return True
        if (
            self.domain.observed_screen is not None
            and screen_rev != self.domain.observed_screen.screenRev
        ):
            return True
        return False

    async def emit_state(self, status: str) -> None:
        await self._emit(
            StateMessage(status=status, playbackGen=self.playback_gen)  # type: ignore[arg-type]
        )

    async def emit_goal(
        self, goal: GoalSpec, goal_rev: int, *, confirmed: bool = True
    ) -> None:
        await self._emit(
            GoalMessage(
                goalRev=goal_rev,
                hour24=goal.hour24,
                minute=goal.minute,
                days=goal.days,
                enabled=goal.enabled,
                confirmed=confirmed,
            )
        )

    async def emit_hint(
        self,
        *,
        guidance_rev: int,
        screen_rev: int,
        goal_rev: int,
        locale: str,
        text: str,
        speak: bool,
        status: HintStatus,
    ) -> int | None:
        # Strict revision-bound attribution: discard stale hints, NEVER re-stamp.
        if self.is_stale_revision(
            screen_rev=screen_rev,
            goal_rev=goal_rev,
            guidance_rev=guidance_rev,
        ):
            logger.debug(
                "session=%s dropped_stale_hint g=%d goal=%d s=%d",
                self.session_id,
                guidance_rev,
                goal_rev,
                screen_rev,
            )
            return None

        pgen = self.bump_playback_gen() if speak else self.playback_gen
        await self._emit(
            HintMessage(
                guidanceRev=guidance_rev,
                screenRev=screen_rev,
                goalRev=goal_rev,
                locale=locale,
                text=text,
                speak=speak,
                playbackGen=pgen,
                status=status,
            )
        )
        return pgen

    async def emit_transcript(
        self, *, role: str, text: str, final: bool = True
    ) -> None:
        await self._emit(
            TranscriptMessage(role=role, text=text, final=final)  # type: ignore[arg-type]
        )

    async def emit_audio_out(
        self,
        *,
        pcm_24k: bytes,
        playback_gen: int,
        narration_req: NarrationRequest | None = None,
        turn_id: str | None = None,
        sequence_number: int | None = None,
        action_id: str | None = None,
        source_screen_version: int | None = None,
    ) -> bool:
        async with self._outbound_lock:
            if (
                self.stopped
                or self.paused
                or self.privacy_active
                or self._transport_closed
            ):
                self._diag_stale_packets_rejected_server += 1
                return False
            if playback_gen != self.playback_gen:
                self._diag_stale_packets_rejected_server += 1
                return False
            if narration_req is not None:
                relevant, _reason = self.narration.is_still_relevant(
                    narration_req, self.get_narration_live_state()
                )
                if not relevant:
                    self._diag_stale_packets_rejected_server += 1
                    return False

            eff_turn_id = (
                turn_id
                if turn_id is not None
                else (self._diag_last_audio_turn_id or f"turn_g{max(0, playback_gen)}")
            )
            eff_narration_id = (
                narration_req.narration_id
                if narration_req is not None
                else f"live_{eff_turn_id}"
            )
            eff_action_id = (
                action_id
                if action_id is not None
                else (
                    (narration_req.action_id or "")
                    if narration_req is not None
                    else ""
                )
            )
            eff_goal_rev = max(
                0,
                narration_req.goal_revision
                if narration_req is not None
                else self.domain.goal_rev,
            )
            eff_src_screen_ver = max(
                0,
                source_screen_version
                if source_screen_version is not None
                else (
                    narration_req.screen_revision
                    if narration_req is not None
                    else (
                        self.latest_v2_obs.screenVersion
                        if self.latest_v2_obs is not None
                        else self._current_screen_rev()
                    )
                ),
            )
            if sequence_number is not None:
                eff_seq = max(0, int(sequence_number))
            else:
                if eff_turn_id != self._diag_last_audio_turn_id:
                    self._diag_audio_seq_fallback = 0
                eff_seq = self._diag_audio_seq_fallback
                self._diag_audio_seq_fallback += 1
            self._diag_last_audio_turn_id = eff_turn_id

            if (
                self._audio_frame_protocol == AUDIO_FRAME_PROTOCOL_V1
                and self._settings.enable_versioned_audio_framing
            ):
                cat_code = (
                    NarrationCategoryCode(
                        to_envelope_category_code(narration_req.category)
                    )
                    if narration_req is not None
                    else NarrationCategoryCode.GUIDE_INSTRUCTION
                )
                exp_code = (
                    ExpiryPolicyCode(
                        to_envelope_expiry_code(narration_req.expiry_policy)
                    )
                    if narration_req is not None
                    else ExpiryPolicyCode.ON_GOAL_CHANGE
                )
                payload = encode_audio_envelope(
                    protocol_version=AUDIO_FRAME_PROTOCOL_V1,
                    session_id=self.session_id,
                    turn_id=eff_turn_id,
                    narration_id=eff_narration_id,
                    action_id=eff_action_id,
                    goal_revision=eff_goal_rev,
                    source_screen_version=eff_src_screen_ver,
                    playback_generation=max(0, int(playback_gen)),
                    sequence_number=eff_seq,
                    narration_category=cat_code,
                    audio_format=AudioFormatCode.PCM_24K_MONO_S16LE,
                    expiry_policy=exp_code,
                    pcm=pcm_24k,
                )
            else:
                payload = pcm_24k

            try:
                await self._send_bytes(payload)
            except Exception as exc:
                if self._is_disconnect_error(exc):
                    self._transport_closed = True
                    self.stopped = True
                    return False
                raise

            self._diag_audio_chunks_sent += 1
            self._diag_audio_bytes_sent += len(payload)
            if eff_narration_id:
                self._diag_active_narration_id = eff_narration_id
                if eff_narration_id not in self._diag_emitted_audio_narration_ids:
                    self._diag_emitted_audio_narration_ids.append(eff_narration_id)
                    self._diag_last_narration_started_mono_ms = time.monotonic() * 1000.0
            if narration_req is not None:
                self._diag_active_narration_category = narration_req.category.value
            self._diag_active_source_screen_ver = eff_src_screen_ver
            return True

    async def emit_clear_highlight(
        self, reason: str, screen_rev: int, guidance_rev: int
    ) -> None:
        await self._emit(
            ClearHighlightMessage(
                reason=reason,
                screenRev=screen_rev,
                guidanceRev=guidance_rev,
                playbackGen=self.playback_gen,
            )
        )

    async def emit_error(
        self, code: str, message: str, *, recoverable: bool = True
    ) -> None:
        await self._emit(
            ErrorMessage(code=code, message=message, recoverable=recoverable)
        )

    async def emit_typed_error(
        self,
        diagnostic_code: str,
        override_message: str | None = None,
        **safe_context: object,
    ) -> SaathiError:
        err = make_error(
            diagnostic_code,
            override_message=override_message,
            **safe_context,
        )
        self.metrics.record_error(err.diagnostic_code)
        log_safe_error(logger, self.session_id, err)
        await self._emit(to_wire_message(err))
        return err

    async def request_highlight(
        self,
        *,
        control_id: str,
        screen_rev: int,
        goal_rev: int,
        guidance_rev: int,
        cue_label: str,
    ) -> HighlightOutcome:
        if self.paused or self.stopped:
            return HighlightOutcome(rendered=False, reason="session_inactive")

        obs = self.domain.observed_screen
        if obs is None:
            return HighlightOutcome(rendered=False, reason="no_observation")

        ok, reason = validate_highlight(
            obs,
            control_id,
            screen_rev,
            goal_rev,
            guidance_rev,
            self.domain.goal_rev,
            self.domain.guidance_rev,
        )
        if not ok:
            return HighlightOutcome(rendered=False, reason=reason)

        self._req_seq += 1
        req_id = f"req_{self._req_seq}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[HighlightOutcome] = loop.create_future()
        self._pending_highlights[req_id] = PendingHighlight(
            request_id=req_id,
            control_id=control_id,
            screen_rev=screen_rev,
            goal_rev=goal_rev,
            guidance_rev=guidance_rev,
            future=fut,
        )

        await self._emit(
            HighlightMessage(
                requestId=req_id,
                controlId=control_id,
                screenRev=screen_rev,
                goalRev=goal_rev,
                guidanceRev=guidance_rev,
                cueLabel=cue_label,
            )
        )

        try:
            outcome = await asyncio.wait_for(
                fut, timeout=self._settings.highlight_timeout_seconds
            )
        except asyncio.TimeoutError:
            self._pending_highlights.pop(req_id, None)
            await self.emit_clear_highlight(
                "highlight_timeout", screen_rev, guidance_rev
            )
            return HighlightOutcome(rendered=False, reason="highlight_timeout")
        finally:
            self._pending_highlights.pop(req_id, None)

        return outcome

    @staticmethod
    def _is_ambiguous_target(
        obs: ScreenObservationMessage, target_el: Any
    ) -> bool:
        """Return True if >1 visible enabled element shares the exact label + role."""
        target_label = (
            (target_el.text or target_el.contentDescription or "")
            .strip()
            .lower()
        )
        if not target_label:
            return False
        matches = 0
        for el in obs.elements:
            if not el.visible or not el.enabled:
                continue
            el_label = (
                (el.text or el.contentDescription or "").strip().lower()
            )
            if el.role == target_el.role and el_label == target_label:
                matches += 1
                if matches > 1:
                    return True
        return False

    @staticmethod
    def _verify_action_postcondition(
        entry: ActionLedgerEntry, obs: ScreenObservationMessage
    ) -> Literal["verified", "unknown", "pending"]:
        """Evidence-based postcondition check for an acknowledged action."""
        if obs.screenVersion <= entry.screen_version:
            return "pending"
        if entry.action == "open_app":
            expected = (entry.expected_app_name or "").strip().lower()
            if not expected:
                return "unknown"
            expected_norm = expected.replace(" ", "")
            label = (obs.appLabel or "").strip().lower()
            label_norm = label.replace(" ", "")
            pkg_segments = [seg for seg in obs.appPackage.lower().split(".") if seg]
            if (
                expected in label
                or expected_norm in label_norm
                or any(seg == expected_norm or expected_norm in seg for seg in pkg_segments)
            ):
                return "verified"
            return "unknown"
        if entry.action in ("navigate_back", "go_home"):
            if entry.source_app is not None and obs.appPackage != entry.source_app:
                return "verified"
            if (
                entry.source_semantic_sig is not None
                and _semantic_screen_signature(obs) != entry.source_semantic_sig
            ):
                return "verified"
            return "pending"
        # Targeted / scroll / swipe actions require same source_app with changed semantic signature.
        if entry.source_app is None:
            return "unknown"
        if obs.appPackage != entry.source_app:
            return "unknown"
        if entry.source_semantic_sig is None:
            return "unknown"
        if _semantic_screen_signature(obs) != entry.source_semantic_sig:
            return "verified"
        return "pending"

    async def _fail_closed_policy_error(self, exc: Exception) -> ActionOutcome:
        logger.warning(
            "session=%s policy_check_failed type=%s",
            self.session_id,
            type(exc).__name__,
        )
        self._diag_acceptance_reason = "policy_check_error"
        await self.emit_typed_error("POLICY_CHECK_FAILED")
        await self.handoff_auto_to_guide("policy_check_error")
        return ActionOutcome(executed=False, reason="policy_check_error")

    async def request_v2_action(
        self,
        *,
        action: ActionKind,
        target_element_id: str | None = None,
        text: str | None = None,
        app_name: str | None = None,
        submit: bool = False,
        slider_percent: int | None = None,
        screen_version: int = 0,
        guidance_rev: int = 0,
        cue_label: str = "Working…",
        source_obs: ScreenObservationMessage | None = None,
    ) -> ActionOutcome:
        _ = source_obs
        t_val_start = time.perf_counter()
        if not self._settings.allow_auto_mode:
            self._diag_acceptance_reason = "auto_mode_disabled_by_server"
            return ActionOutcome(executed=False, reason="auto_mode_disabled_by_server")
        if self.execution_mode != "auto":
            self._diag_acceptance_reason = "auto_mode_disabled"
            return ActionOutcome(executed=False, reason="auto_mode_disabled")
        if self.paused or self.stopped or self.privacy_active:
            self._diag_acceptance_reason = "session_inactive"
            return ActionOutcome(executed=False, reason="session_inactive")
        if self._auto_action_count >= self._max_auto_actions_per_task:
            self._diag_acceptance_reason = "auto_step_limit_reached"
            return ActionOutcome(executed=False, reason="auto_step_limit_reached")

        obs = self.latest_v2_obs
        if obs is not None and screen_version != obs.screenVersion:
            self._diag_acceptance_reason = "stale_screen_version"
            return ActionOutcome(executed=False, reason="stale_screen_version")

        effective_screen_ver = max(0, screen_version)
        effective_target_id = target_element_id
        expected_app_name: str | None = None

        if action == "open_app":
            cleaned_app = (app_name or "").strip()
            if not cleaned_app:
                self._diag_acceptance_reason = "missing_app_name"
                return ActionOutcome(executed=False, reason="missing_app_name")
            lowered_app = cleaned_app.lower()
            if any(tok in lowered_app for tok in _BLOCKED_OPEN_APP_TOKENS):
                self._diag_acceptance_reason = "privacy_blocked_app"
                return ActionOutcome(executed=False, reason="privacy_blocked_app")
            try:
                from app.agent.grounding import _SENSITIVE_APP_PACKAGE_RE

                if _SENSITIVE_APP_PACKAGE_RE.search(lowered_app):
                    self._diag_acceptance_reason = "privacy_blocked_app"
                    return ActionOutcome(executed=False, reason="privacy_blocked_app")
            except Exception as exc:
                return await self._fail_closed_policy_error(exc)
            effective_target_id = None
            expected_app_name = cleaned_app[:64]
        elif action in (
            "go_home",
            "navigate_back",
            "scroll_down",
            "scroll_up",
            "swipe_left",
            "swipe_right",
        ):
            effective_target_id = None
        elif action in ("tap", "long_press", "type_text", "adjust_slider"):
            active_intent_text = (
                self.latest_intent.intentText
                if self.latest_intent is not None
                else None
            )
            if self._settings.enable_shared_target_resolver:
                res = SharedTargetResolver.resolve(
                    obs,
                    effective_target_id,
                    screen_version=screen_version,
                    intent_text=active_intent_text,
                    check_ambiguity=(action != "adjust_slider"),
                    check_caution=True,
                    check_navigation_block=True,
                )
                if not res.ok:
                    if res.policy_error is not None:
                        return await self._fail_closed_policy_error(res.policy_error)
                    self._diag_acceptance_reason = res.reason or "element_not_found"
                    return ActionOutcome(
                        executed=False, reason=res.reason or "element_not_found"
                    )
            else:
                if obs is None:
                    self._diag_acceptance_reason = "no_observation"
                    return ActionOutcome(executed=False, reason="no_observation")
                if not effective_target_id:
                    self._diag_acceptance_reason = "missing_target_element"
                    return ActionOutcome(executed=False, reason="missing_target_element")
                target_el = next(
                    (el for el in obs.elements if el.id == effective_target_id), None
                )
                if target_el is None:
                    self._diag_acceptance_reason = "element_not_found"
                    return ActionOutcome(executed=False, reason="element_not_found")
                if not target_el.visible:
                    self._diag_acceptance_reason = "element_not_visible"
                    return ActionOutcome(executed=False, reason="element_not_visible")
                if not target_el.enabled:
                    self._diag_acceptance_reason = "element_disabled"
                    return ActionOutcome(executed=False, reason="element_disabled")
                if target_el.sensitiveRedacted:
                    self._diag_acceptance_reason = "privacy_blocked"
                    return ActionOutcome(executed=False, reason="privacy_blocked")
                if action != "adjust_slider" and self._is_ambiguous_target(obs, target_el):
                    self._diag_acceptance_reason = "ambiguous_target"
                    return ActionOutcome(executed=False, reason="ambiguous_target")
                try:
                    from app.agent.grounding import (
                        is_caution_element,
                        should_block_start_navigation,
                    )

                    if is_caution_element(target_el) or should_block_start_navigation(
                        target_el, active_intent_text
                    ):
                        self._diag_acceptance_reason = "caution_confirmation_required"
                        return ActionOutcome(
                            executed=False, reason="caution_confirmation_required"
                        )
                except Exception as exc:
                    return await self._fail_closed_policy_error(exc)
            if action == "type_text" and not (text or "").strip():
                self._diag_acceptance_reason = "missing_text"
                return ActionOutcome(executed=False, reason="missing_text")

        self._diag_acceptance_reason = "accepted"
        self._auto_dispatched_screen_vers.append(effective_screen_ver)
        self._req_seq += 1
        req_id = f"act_{self.session_id[:6]}_{self._req_seq}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[ActionOutcome] = loop.create_future()
        goal_rev = self.domain.goal_rev
        source_app = obs.appPackage if obs is not None else None
        source_semantic_sig = _semantic_screen_signature(obs) if obs is not None else None
        self._pending_actions[req_id] = PendingAction(
            request_id=req_id,
            action=action,
            target_element_id=effective_target_id,
            screen_version=effective_screen_ver,
            goal_rev=goal_rev,
            guidance_rev=guidance_rev,
            future=fut,
        )
        self._record_action_ledger(
            request_id=req_id,
            action=action,
            target_element_id=effective_target_id,
            screen_version=effective_screen_ver,
            goal_rev=goal_rev,
            guidance_rev=guidance_rev,
            status="requested",
            source_app=source_app,
            expected_app_name=expected_app_name,
            source_semantic_sig=source_semantic_sig,
        )

        logger.info(
            "session=%s perform_action_req req=%s action=%s target=%s ver=%d",
            self.session_id,
            req_id,
            action,
            effective_target_id,
            effective_screen_ver,
        )
        effective_slider_pct = (
            max(0, min(100, int(slider_percent)))
            if action == "adjust_slider" and slider_percent is not None
            else (75 if action == "adjust_slider" else None)
        )
        self._update_action_ledger(req_id, "dispatched")
        self._diag_actions_dispatched += 1
        self.latency_tracker.record(
            "action_validate_to_dispatch_ms",
            (time.perf_counter() - t_val_start) * 1000.0,
        )
        await self._emit(
            PerformActionMessage(
                requestId=req_id,
                action=action,
                targetElementId=effective_target_id,
                text=(text.strip()[:160] if text and action == "type_text" else None),
                appName=(app_name.strip()[:64] if app_name and action == "open_app" else None),
                submit=bool(submit),
                sliderPercent=effective_slider_pct,
                screenVersion=effective_screen_ver,
                goalRev=goal_rev,
                guidanceRev=guidance_rev,
                cueLabel=(cue_label or "Working…")[:64],
            )
        )
        if self._transport_closed and not fut.done():
            self._update_action_ledger(req_id, "unknown", reason="connection_lost")
            fut.set_result(ActionOutcome(executed=False, reason="connection_lost"))

        preserve_auto_speech = PRESERVED_ON_SCREEN_CHANGE_CATEGORIES | frozenset(
            {
                NarrationCategory.MILESTONE_UPDATE,
                NarrationCategory.ACTION_RESULT,
                NarrationCategory.INITIAL_ACK,
            }
        )
        try:
            outcome = await asyncio.wait_for(fut, timeout=4.5)
        except asyncio.TimeoutError:
            self._pending_actions.pop(req_id, None)
            self.record_completed_action(req_id)
            self._update_action_ledger(req_id, "unknown", reason="action_timeout")
            await self._cancel_adapter_narrations(
                "action_completed_obsolete_audio",
                preserve_categories=preserve_auto_speech,
                emit_clear=False,
            )
            logger.info(
                "session=%s perform_action_done req=%s action=%s executed=False reason=action_timeout",
                self.session_id,
                req_id,
                action,
            )
            return ActionOutcome(executed=False, reason="action_timeout")
        finally:
            self._pending_actions.pop(req_id, None)

        self.record_completed_action(req_id)
        await self._cancel_adapter_narrations(
            "action_completed_obsolete_audio",
            preserve_categories=preserve_auto_speech,
            emit_clear=False,
        )
        logger.info(
            "session=%s perform_action_done req=%s action=%s executed=%s reason=%s",
            self.session_id,
            req_id,
            action,
            outcome.executed,
            outcome.reason,
        )
        if outcome.executed:
            self._auto_action_count += 1
        if (
            not self._pending_actions
            and self.latest_v2_obs is not None
            and self.latest_v2_obs.screenVersion > effective_screen_ver
            and self.latest_intent is not None
            and not self.paused
            and not self.stopped
            and not self.privacy_active
        ):
            self._schedule_deferred_v2_step(
                expected_ver=self.latest_v2_obs.screenVersion, delay_s=0.0
            )
        return outcome

    async def _handle_action_result(self, msg: ActionResultMessage) -> None:
        logger.info(
            "session=%s action_result req=%s action=%s executed=%s reason=%s",
            self.session_id,
            msg.requestId,
            msg.action,
            msg.executed,
            msg.reason,
        )
        pending = self._pending_actions.get(msg.requestId)
        if pending is None:
            return
        self.record_completed_action(msg.requestId)
        if pending.action != msg.action:
            self._update_action_ledger(msg.requestId, "failed", reason="action_mismatch")
            if not pending.future.done():
                pending.future.set_result(
                    ActionOutcome(executed=False, reason="action_mismatch")
                )
            return
        if not msg.executed:
            result_status: ActionStatus = (
                "unknown" if msg.reason in _UNKNOWN_OUTCOME_REASONS else "failed"
            )
            self._update_action_ledger(msg.requestId, result_status, reason=msg.reason)
        else:
            entry = self.action_ledger.get(msg.requestId)
            if entry is not None and entry.status == "dispatched":
                entry.status = "acknowledged"
                entry.reason = msg.reason
                entry.updated_at = time.time()
        if not pending.future.done():
            pending.future.set_result(
                ActionOutcome(executed=msg.executed, reason=msg.reason)
            )

    async def _emit_handoff_state(self) -> None:
        changed = await self._transition_phase(
            SessionPhase.WAITING_FOR_USER, "handoff_to_guide", emit_wire=True
        )
        if not changed:
            wire_msg = self.state_machine.to_wire_message(
                playback_gen=self.playback_gen
            ).model_copy(update={"reason": "handoff_to_guide"})
            await self._emit(wire_msg)

    async def _handle_execution_mode(self, msg: ExecutionModeMessage) -> None:
        self._v2_active = True
        prev_mode = self.execution_mode
        if not self._settings.allow_auto_mode and msg.executionMode == "auto":
            self.execution_mode = "guide"
            self._cancel_auto_planner_task()
            self._cancel_pending_actions("auto_mode_disabled_by_server")
            logger.info(
                "session=%s execution_mode_blocked_by_server prev=%s",
                self.session_id,
                prev_mode,
            )
            wire_msg = self.state_machine.to_wire_message(
                playback_gen=self.playback_gen
            ).model_copy(update={"reason": "auto_mode_disabled_by_server"})
            await self._emit(wire_msg)
            if self._adapter is not None and hasattr(
                self._adapter, "on_execution_mode_changed"
            ):
                await self._adapter.on_execution_mode_changed("guide")
            return
        if prev_mode == msg.executionMode:
            return
        self.execution_mode = msg.executionMode
        logger.info(
            "session=%s execution_mode=%s prev=%s",
            self.session_id,
            self.execution_mode,
            prev_mode,
        )
        if prev_mode == "auto" and self.execution_mode == "guide":
            self._cancel_guide_inactivity_checkin()
            self._cancel_auto_planner_task()
            self._cancel_pending_actions("handoff_to_guide")
            await self._cancel_adapter_narrations("handoff_to_guide")
            self._last_live_turn_sig = None
            self._last_live_turn_at = 0.0
            has_active_goal = (
                self.latest_intent is not None
                and not self._v2_completed_once
                and self._last_completed_goal_rev != self.domain.goal_rev
            )
            if has_active_goal:
                await self._emit_handoff_state()
                if self._adapter is not None and hasattr(
                    self._adapter, "on_execution_mode_changed"
                ):
                    sig = inspect.signature(self._adapter.on_execution_mode_changed)
                    if "handed_off" in sig.parameters:
                        await self._adapter.on_execution_mode_changed(
                            "guide",
                            handed_off=True,
                            active_goal=self.latest_intent.intentText,
                        )
                    else:
                        await self._adapter.on_execution_mode_changed("guide")
                return
        elif self.execution_mode == "guide":
            self._cancel_guide_inactivity_checkin()
            self._cancel_auto_planner_task()
            self._cancel_pending_actions("switched_to_guide")
            await self._cancel_adapter_narrations("mode_switch")
        if self._adapter is not None and hasattr(
            self._adapter, "on_execution_mode_changed"
        ):
            await self._adapter.on_execution_mode_changed(self.execution_mode)
        if (
            prev_mode != "auto"
            and self.execution_mode == "auto"
            and self.latest_intent is not None
            and self.latest_v2_obs is not None
            and not self.privacy_active
            and not self.paused
        ):
            await self._run_v2_guidance_step(self.latest_v2_obs, force_refresh=True)

    async def handoff_auto_to_guide(self, reason: str = "user_handoff") -> bool:
        """Cancel pending Auto actions, switch to Guide Me, and preserve the user's goal."""
        _ = reason
        self._cancel_guide_inactivity_checkin()
        self._bump_session_generation(f"handoff:{reason}")
        self._cancel_pending_actions("handoff_to_guide")
        self._cancel_pending_highlights("handoff_to_guide")
        self._active_guide_highlight = None
        await self._cancel_adapter_narrations("handoff_to_guide")
        self.execution_mode = "guide"
        self.deduplicator.reset_for_screen(preserve_clarification=True)
        self._last_live_turn_sig = None
        self._last_live_turn_at = 0.0
        self.bump_playback_gen()
        await self._emit_handoff_state()
        screen_ver = (
            self.latest_v2_obs.screenVersion
            if self.latest_v2_obs is not None
            else self._current_screen_rev()
        )
        await self.emit_clear_highlight(
            "handoff_to_guide", screen_ver, self._v2_guidance_rev
        )
        if self._adapter is not None and hasattr(
            self._adapter, "on_execution_mode_changed"
        ):
            sig = inspect.signature(self._adapter.on_execution_mode_changed)
            if "handed_off" in sig.parameters:
                await self._adapter.on_execution_mode_changed(
                    "guide",
                    handed_off=True,
                    active_goal=(
                        self.latest_intent.intentText
                        if self.latest_intent is not None
                        else None
                    ),
                )
            else:
                await self._adapter.on_execution_mode_changed("guide")
        return True

    async def request_v2_highlight(
        self,
        *,
        element_id: str,
        screen_version: int,
        guidance_rev: int,
        cue_label: str,
        source_obs: ScreenObservationMessage | None = None,
    ) -> HighlightOutcome:
        _ = source_obs
        if self.paused or self.stopped or self.privacy_active:
            self._diag_acceptance_reason = "session_inactive"
            return HighlightOutcome(rendered=False, reason="session_inactive")

        obs = self.latest_v2_obs
        if obs is None:
            self._diag_acceptance_reason = "no_observation"
            return HighlightOutcome(rendered=False, reason="no_observation")
        if obs.screenVersion != screen_version:
            self._diag_acceptance_reason = "stale_screen_version"
            return HighlightOutcome(rendered=False, reason="stale_screen_version")

        if self._settings.enable_shared_target_resolver:
            res = SharedTargetResolver.resolve(
                obs,
                element_id,
                screen_version=screen_version,
                check_ambiguity=True,
                check_caution=True,
                check_navigation_block=False,
            )
            if not res.ok:
                if res.policy_error is not None:
                    await self._fail_closed_policy_error(res.policy_error)
                    return HighlightOutcome(rendered=False, reason="policy_check_error")
                self._diag_acceptance_reason = res.reason or "element_not_found"
                return HighlightOutcome(
                    rendered=False, reason=res.reason or "element_not_found"
                )
        else:
            target_el = None
            for el in obs.elements:
                if el.id == element_id:
                    target_el = el
                    break
            if target_el is None:
                self._diag_acceptance_reason = "element_not_found"
                return HighlightOutcome(rendered=False, reason="element_not_found")
            if not target_el.visible:
                self._diag_acceptance_reason = "element_not_visible"
                return HighlightOutcome(rendered=False, reason="element_not_visible")
            if not target_el.enabled:
                self._diag_acceptance_reason = "element_disabled"
                return HighlightOutcome(rendered=False, reason="element_disabled")
            if self._is_ambiguous_target(obs, target_el):
                self._diag_acceptance_reason = "ambiguous_target"
                return HighlightOutcome(rendered=False, reason="ambiguous_target")
            try:
                from app.agent.grounding import is_caution_element

                if is_caution_element(target_el):
                    self._diag_acceptance_reason = "caution_confirmation_required"
                    return HighlightOutcome(
                        rendered=False, reason="caution_confirmation_required"
                    )
            except Exception as exc:
                await self._fail_closed_policy_error(exc)
                return HighlightOutcome(rendered=False, reason="policy_check_error")

        self._diag_acceptance_reason = "accepted"

        self._req_seq += 1
        req_id = f"req_{self._req_seq}"
        loop = asyncio.get_running_loop()
        fut: asyncio.Future[HighlightOutcome] = loop.create_future()
        goal_rev = self.domain.goal_rev
        self._pending_highlights[req_id] = PendingHighlight(
            request_id=req_id,
            control_id=element_id,
            screen_rev=screen_version,
            goal_rev=goal_rev,
            guidance_rev=guidance_rev,
            future=fut,
        )

        logger.info(
            "session=%s highlight_req req=%s el=%s ver=%d g=%d",
            self.session_id,
            req_id,
            element_id,
            screen_version,
            guidance_rev,
        )
        await self._emit(
            HighlightMessage(
                requestId=req_id,
                controlId=element_id,
                screenRev=screen_version,
                goalRev=goal_rev,
                guidanceRev=guidance_rev,
                cueLabel=(cue_label or "Tap here")[:64],
            )
        )

        try:
            outcome = await asyncio.wait_for(
                fut, timeout=self._settings.highlight_timeout_seconds
            )
        except asyncio.TimeoutError:
            self._pending_highlights.pop(req_id, None)
            await self.emit_clear_highlight(
                "highlight_timeout", screen_version, guidance_rev
            )
            logger.info(
                "session=%s highlight_done req=%s el=%s ver=%d rendered=False reason=highlight_timeout",
                self.session_id,
                req_id,
                element_id,
                screen_version,
            )
            return HighlightOutcome(rendered=False, reason="highlight_timeout")
        finally:
            self._pending_highlights.pop(req_id, None)

        logger.info(
            "session=%s highlight_done req=%s el=%s ver=%d rendered=%s reason=%s",
            self.session_id,
            req_id,
            element_id,
            screen_version,
            outcome.rendered,
            outcome.reason,
        )
        return outcome

    async def apply_v2_intent(
        self,
        intent_text: str,
        locale: str | None = None,
        *,
        suppress_live_prompt: bool = False,
    ) -> dict[str, object]:
        cleaned = (
            intent_text.replace("\r", " ")
            .replace("\n", " ")
            .replace("\x00", "")
            .strip()[:400]
        )
        if not cleaned:
            return {"accepted": False, "reason": "empty_intent"}

        try:
            candidate_loc = resolve_locale(locale or self.domain.locale).code
        except Exception:
            candidate_loc = self.domain.locale
        resolved = self._explicit_locale or candidate_loc
        self.domain.set_locale(resolved)

        prev_intent = (
            self.latest_intent.intentText
            if self.latest_intent is not None
            else None
        )
        # Prevent double-fire from _flush_user_transcript + set_task_goal within 3s
        # from bumping goal_rev and cancelling active narration (allow repeated gestures).
        is_gesture_repeat = bool(
            re.search(
                r"\b(?:scroll|swipe|go\s+back|navigate\s+back|back|home|up|down|left|right|louder|quieter|brighter|dimmer)\b",
                cleaned,
                re.IGNORECASE,
            )
        )
        if (
            prev_intent
            and not is_gesture_repeat
            and not self._v2_completed_once
            and self._last_intent_dedupe is not None
            and (time.monotonic() - self._last_intent_dedupe[1]) < 3.0
            and (
                cleaned.lower() == prev_intent.lower()
                or (len(cleaned) >= 6 and cleaned.lower() in prev_intent.lower())
            )
        ):
            return {
                "accepted": True,
                "deduped": True,
                "intentText": prev_intent,
                "goalRev": self.domain.goal_rev,
                "hasObservation": self.latest_v2_obs is not None,
                "screenVersion": (
                    self.latest_v2_obs.screenVersion
                    if self.latest_v2_obs is not None
                    else 0
                ),
                "executionMode": self.execution_mode,
            }
        if prev_intent != cleaned or self._v2_completed_once:
            self.domain.goal_rev += 1
            self._cancel_guide_inactivity_checkin()
            self._cancel_pending_highlights("goal_change")
            await self._cancel_adapter_narrations("goal_change")
            self.deduplicator.reset_for_goal()
            self._auto_initial_ack_sent_goal_rev = -1
            self._guide_inactivity_fired_screen_ver = -1

        self._v2_completed_once = False
        self._last_completed_goal_rev = -1
        self._last_guide_target_sig = None
        self._active_guide_highlight = None
        self._last_spoken_v2_key = None
        self._last_live_turn_key = None
        self._last_live_turn_sig = None
        self._last_live_turn_at = 0.0
        self._last_intent_dedupe = (cleaned, time.monotonic())

        screen_ver = (
            self.latest_v2_obs.screenVersion
            if self.latest_v2_obs is not None
            else 0
        )
        try:
            self.latest_intent = TaskIntentMessage(
                intentText=cleaned,
                locale=resolved,
                screenVersion=screen_ver,
                goalRev=self.domain.goal_rev,
            )
        except ValidationError:
            return {"accepted": False, "reason": "unsafe_intent"}

        self._v2_active = True
        self._protocol_owner = "v2_universal"
        self._v2_step_count = 0
        self._auto_action_count = 0
        self._reset_auto_planner_state()
        self._pending_next_step = None
        self._notified_progress_app = None
        self._routing_levels_used = []
        if self._settings.enable_task_state_manager and (
            prev_intent != cleaned
            or self._v2_completed_once
            or not self.task_state.task.requirements
        ):
            self.task_state.start_task(
                cleaned,
                goal_rev=self.domain.goal_rev,
                locale=resolved,
                execution_mode=self.execution_mode,
            )
        logger.info(
            "session=%s v2_intent goal_rev=%d len=%d mode=%s",
            self.session_id,
            self.domain.goal_rev,
            len(cleaned),
            self.execution_mode,
        )

        runtime = self._ensure_generic_runtime()
        if runtime is not None and hasattr(runtime, "handle_intent"):
            try:
                sig = inspect.signature(runtime.handle_intent)
                kwargs: dict[str, object] = {}
                if "locale" in sig.parameters:
                    kwargs["locale"] = resolved
                if "goal_rev" in sig.parameters:
                    kwargs["goal_rev"] = self.domain.goal_rev
                runtime.handle_intent(cleaned, **kwargs)
            except Exception:
                logger.warning(
                    "session=%s generic_runtime_intent_error", self.session_id
                )

        step_guidance: AgentGuidanceMessage | None = None
        completed = False
        if (
            self.latest_v2_obs is not None
            and not self.latest_v2_obs.sensitiveDetected
            and not self.privacy_active
        ):
            step_guidance, completed = await self._run_v2_guidance_step(
                self.latest_v2_obs,
                suppress_live_prompt=suppress_live_prompt,
            )

        return {
            "accepted": True,
            "intentText": cleaned,
            "goalRev": self.domain.goal_rev,
            "hasObservation": self.latest_v2_obs is not None,
            "appLabel": (
                self.latest_v2_obs.appLabel or self.latest_v2_obs.appPackage
                if self.latest_v2_obs is not None
                else None
            ),
            "screenTitle": (
                self.latest_v2_obs.screenTitle
                if self.latest_v2_obs is not None
                else None
            ),
            "screenVersion": screen_ver,
            "verifiedStepInstruction": (
                step_guidance.spokenInstruction if step_guidance is not None else None
            ),
            "recommendedAction": (
                step_guidance.recommendedAction if step_guidance is not None else None
            ),
            "cueLabel": step_guidance.cueLabel if step_guidance is not None else None,
            "highlightRendered": (
                step_guidance.highlightRendered if step_guidance is not None else False
            ),
            "completed": completed,
            "executionMode": self.execution_mode,
        }

    async def repeat_v2_guidance(self, rephrase: bool = False) -> None:
        if self.privacy_active or self.stopped:
            return
        self._cancel_guide_inactivity_checkin()
        if self.latest_v2_obs is not None and self.latest_intent is not None:
            self._last_spoken_v2_key = None
            await self._run_v2_guidance_step(
                self.latest_v2_obs,
                force_refresh=True,
                is_explicit_repeat=True,
                rephrase=rephrase,
            )
            return
        if (
            self._v2_active
            and self._last_v2_guidance is not None
            and self._adapter is not None
            and self._adapter.mode == "gemini_live"
            and hasattr(self._adapter, "on_v2_guidance")
        ):
            n_req = self.build_narration_request(
                text=self._last_v2_guidance.spokenInstruction,
                category=NarrationCategory.GUIDE_STEP,
                expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                priority=NarrationPriority.HIGH,
                is_explicit_repeat=True,
            )
            await self._call_adapter_v2_guidance(
                self._last_v2_guidance,
                completed=False,
                narration_req=n_req,
                rephrase=rephrase,
            )

    async def cancel_v2_intent(self, reason: str = "user_stop") -> None:
        self.latest_intent = None
        self._v2_completed_once = False
        self._last_completed_goal_rev = -1
        self._last_guide_target_sig = None
        self._active_guide_highlight = None
        self._auto_action_count = 0
        self._auto_initial_ack_sent_goal_rev = -1
        self._guide_inactivity_fired_screen_ver = -1
        self._pending_next_step = None
        self._notified_progress_app = None
        self._last_spoken_v2_key = None
        self._last_live_turn_key = None
        self._last_live_turn_sig = None
        self._last_live_turn_at = 0.0
        self.deduplicator.reset_for_goal()
        self._cancel_guide_inactivity_checkin()
        self._cancel_deferred_v2_obs()
        self._reset_auto_planner_state()
        self._cancel_pending_actions(reason)
        self._cancel_pending_highlights(reason)
        await self._cancel_adapter_narrations(reason)
        self.task_state.clear()
        runtime = self._generic_runtime
        if runtime is not None and hasattr(runtime, "clear_active_task"):
            try:
                runtime.clear_active_task()
            except Exception:
                pass
        screen_ver = (
            self.latest_v2_obs.screenVersion
            if self.latest_v2_obs is not None
            else self._current_screen_rev()
        )
        await self.emit_clear_highlight(reason, screen_ver, self._v2_guidance_rev)

    def has_pending_next_step(self) -> bool:
        offer = self._pending_next_step
        if offer is None:
            return False
        if (time.monotonic() - offer.created_at) > _OFFER_TTL_SECONDS:
            self._pending_next_step = None
            return False
        return True

    def dismiss_pending_next_step(self) -> None:
        self._pending_next_step = None

    async def accept_pending_next_step(self) -> dict[str, object]:
        if not self.has_pending_next_step():
            return {"accepted": False, "reason": "no_pending_offer"}
        offer = self._pending_next_step
        assert offer is not None
        self._pending_next_step = None
        return await self.apply_v2_intent(offer.suggested_goal)

    async def complete_v2_task(
        self,
        summary: str,
        evidence: list[str] | None = None,
        *,
        suggested_next_step: str | None = None,
        offer_prompt: str | None = None,
    ) -> dict[str, object]:
        cleaned_summary = (
            summary.replace("\r", " ")
            .replace("\n", " ")
            .replace("\x00", "")
            .strip()[:400]
            or "Task completed."
        )
        cleaned_evidence = [
            str(e).replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()[:200]
            for e in (evidence or [])[:20]
            if str(e).strip()
        ]
        cleaned_next = (
            suggested_next_step.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()[:320]
            if suggested_next_step and suggested_next_step.strip()
            else None
        )
        cleaned_offer = (
            offer_prompt.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()[:400]
            if offer_prompt and offer_prompt.strip()
            else None
        )
        screen_ver = (
            self.latest_v2_obs.screenVersion
            if self.latest_v2_obs is not None
            else self._current_screen_rev()
        )
        if (
            self.latest_intent is None
            and self._last_completed_goal_rev == self.domain.goal_rev
        ):
            return {
                "completed": True,
                "alreadyCompleted": True,
                "summary": cleaned_summary,
            }
        source_app = (
            self.latest_v2_obs.appPackage
            if self.latest_v2_obs is not None
            else ""
        )
        self._v2_guidance_rev += 1
        self._cancel_guide_inactivity_checkin()
        await self._cancel_adapter_narrations("task_completed")
        await self.emit_clear_highlight(
            "task_completed", screen_ver, self._v2_guidance_rev
        )
        completed_msg = TaskCompletedMessage(
            summary=cleaned_summary,
            verifiedEvidence=cleaned_evidence,
            totalSteps=max(1, self._v2_step_count),
            routingLevelsUsed=list(self._routing_levels_used) or [3],
            suggestedNextStep=cleaned_next,
            offerPrompt=cleaned_offer,
        )
        self.metrics.record_task_completed(cost_usd=0.0)
        await self._emit(completed_msg)
        self._last_completed_goal_rev = self.domain.goal_rev
        self._last_guide_target_sig = None
        self._active_guide_highlight = None
        self._auto_initial_ack_sent_goal_rev = -1
        self._guide_inactivity_fired_screen_ver = -1
        self.deduplicator.reset_for_goal()
        self.latest_intent = None
        self._v2_completed_once = True
        self._auto_action_count = 0
        self._reset_auto_planner_state()
        self.task_state.clear()
        self._notified_progress_app = None
        self._last_spoken_v2_key = None
        self._last_live_turn_key = None
        self._last_live_turn_sig = None
        self._last_live_turn_at = 0.0
        logger.info(
            "session=%s v2_task_complete ver=%d evidence_count=%d",
            self.session_id,
            screen_ver,
            len(cleaned_evidence),
        )
        if cleaned_next is not None:
            self._pending_next_step = PendingNextStepOffer(
                suggested_goal=cleaned_next,
                offer_prompt=cleaned_offer or cleaned_summary,
                source_app=source_app,
                created_at=time.monotonic(),
            )
        else:
            self._pending_next_step = None
        runtime = self._generic_runtime
        if runtime is not None and hasattr(runtime, "clear_active_task"):
            try:
                runtime.clear_active_task()
            except Exception:
                pass
        await self._transition_phase(
            SessionPhase.CONNECTED, "task_completed", emit_wire=True
        )
        return {
            "completed": True,
            "summary": cleaned_summary,
            "hasNextStepOffer": cleaned_next is not None,
        }

    async def apply_goal_proposal(
        self,
        goal: GoalSpec,
        *,
        source_screen_rev: int | None = None,
        source_goal_rev: int | None = None,
    ) -> tuple[bool, int]:
        _ = source_screen_rev
        # If a tool proposal references an older goal_rev than current, reject stale update.
        if source_goal_rev is not None and source_goal_rev < self.domain.goal_rev:
            return False, self.domain.goal_rev

        self.bump_playback_gen()
        self._cancel_pending_highlights("goal_change")
        new_rev = self.domain.update_goal(goal)
        await self.emit_clear_highlight(
            "goal_change", self._current_screen_rev(), self.domain.guidance_rev
        )
        await self.emit_goal(goal, new_rev, confirmed=True)
        return True, new_rev

    async def apply_language_change(
        self, locale: str, *, source: LanguageSource = "spoken"
    ) -> None:
        resolved = resolve_locale(locale).code
        if resolved == self.domain.locale and self._explicit_locale == resolved:
            return
        self.bump_playback_gen()
        self._cancel_pending_highlights("language_change")
        self.domain.set_locale(resolved)
        self._explicit_locale = resolved
        if self._generic_runtime is not None and hasattr(
            self._generic_runtime, "memory"
        ):
            self._generic_runtime.memory.locale = resolved
        if self.latest_intent is not None:
            self.latest_intent = self.latest_intent.model_copy(
                update={"locale": resolved}
            )
        await self.emit_clear_highlight(
            "language_change", self._current_screen_rev(), self.domain.guidance_rev
        )
        if self._adapter is not None and self._adapter.mode == "gemini_live":
            cur_srev = (
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else self._current_screen_rev()
            )
            g_rev = self.domain.next_guidance_rev()
            await self._emit(
                HintMessage(
                    guidanceRev=g_rev,
                    screenRev=cur_srev,
                    goalRev=self.domain.goal_rev,
                    locale=resolved,
                    text=render_template(resolved, "language_switched"),
                    speak=False,
                    playbackGen=self.playback_gen,
                    status="active",
                )
            )
        if self._adapter is not None:
            await self._adapter.on_language_changed(resolved, source)

    # ------------------------------------------------------------------
    # Inbound frame handling
    # ------------------------------------------------------------------

    async def handle_raw_text(self, raw_json: str) -> None:
        if len(raw_json.encode("utf-8")) > self._settings.max_json_bytes:
            self.metrics.record_error("INVALID_PAYLOAD")
            if self._v2_active:
                await self.emit_typed_error(
                    "INVALID_PAYLOAD",
                    "Message exceeds maximum allowed size.",
                )
            else:
                await self.emit_error(
                    "payload_too_large",
                    "Message exceeds maximum allowed size.",
                    recoverable=True,
                )
            return
        try:
            msg = parse_client_message(raw_json)
        except ValidationError:
            self.metrics.record_error("INVALID_PAYLOAD")
            logger.debug("session=%s rejected_invalid_frame", self.session_id)
            if self._v2_active:
                await self.emit_typed_error("INVALID_PAYLOAD")
            else:
                await self.emit_error(
                    "invalid_message",
                    "Frame rejected by strict wire protocol allowlist.",
                    recoverable=True,
                )
            return

        self.metrics.record_message()

        # Handle highlight_result immediately (never block behind worker awaiting it!).
        if isinstance(msg, HighlightResultMessage):
            await self._handle_highlight_result(msg)
            return

        # Handle action_result immediately (never block behind worker awaiting it!).
        if isinstance(msg, ActionResultMessage):
            await self._handle_action_result(msg)
            return

        # Handle interrupt immediately to abort stale playback & pending highlight waits.
        if isinstance(msg, InterruptMessage):
            await self._handle_interrupt(msg)
            return

        # Handle explicit end-of-utterance signal immediately to trigger server VAD with zero queue lag.
        if isinstance(msg, AudioEndMessage):
            if self._adapter is not None and not self.paused and not self.privacy_active:
                await self._adapter.send_audio_end()
            return

        # Handle privacy-active signals immediately so queued observations never leak upstream.
        if isinstance(msg, PrivacyStateMessage) and msg.active:
            self._v2_active = True
            await self._enter_privacy_mode(msg.reason, mic_muted=msg.micMuted)
            return

        if isinstance(msg, ScreenObservationMessage) and msg.sensitiveDetected:
            self._v2_active = True
            self._protocol_owner = "v2_universal"
            self._diag_event_time_ms = msg.timestampMs
            self._diag_captured_at_ms = msg.timestampMs
            self._diag_scheduled_at_ms = int(time.time() * 1000)
            self._diag_observed_rev = msg.screenVersion
            if msg.screenVersion >= self._highest_accepted_screen_version:
                self._highest_accepted_screen_version = msg.screenVersion
                self.latest_v2_obs = msg
                self._diag_published_rev = msg.screenVersion
            await self._enter_privacy_mode(
                "sensitive_screen_detected", mic_muted=True
            )
            return

        if isinstance(msg, TaskIntentMessage):
            self._v2_active = True
            self._protocol_owner = "v2_universal"

        # Separate monotonic observation slot from ordered control command queue.
        if isinstance(msg, ScreenObservationMessage):
            self._v2_active = True
            self._protocol_owner = "v2_universal"
            self._diag_event_time_ms = msg.timestampMs
            self._diag_captured_at_ms = msg.timestampMs
            self._diag_scheduled_at_ms = int(time.time() * 1000)
            self._diag_observed_rev = msg.screenVersion
            if msg.screenVersion < self._highest_accepted_screen_version:
                self._diag_dedupe_decision = "rejected_stale"
                self._diag_acceptance_reason = "stale_screen_version"
                await self.emit_typed_error(
                    "STALE_SCREEN",
                    screen_version=msg.screenVersion,
                    expected_screen_version=self._highest_accepted_screen_version,
                )
                return
            if msg.screenVersion == self._highest_accepted_screen_version and (
                self._pending_latest_obs is not None
                or (
                    self.latest_v2_obs is not None
                    and self.latest_v2_obs.screenVersion == msg.screenVersion
                )
            ):
                self._diag_dedupe_decision = "duplicate_version"
            elif self._pending_latest_obs is not None:
                self._diag_dedupe_decision = "coalesced_replaced"
            else:
                self._diag_dedupe_decision = "accepted_new"
            self._highest_accepted_screen_version = msg.screenVersion
            self._pending_latest_obs = msg
            self._diag_published_rev = msg.screenVersion
            self._diag_queued_ver = msg.screenVersion
            self._diag_acceptance_reason = "queued"
            self._obs_event.set()
            self._ensure_workers()
            return

        # Ensure background worker is running for serialized control processing.
        self._ensure_workers()
        if self._inbound_queue.full():
            try:
                self._inbound_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        await self._inbound_queue.put(msg)

    async def handle_raw_bytes(self, pcm_16k: bytes) -> None:
        if self.stopped or self.paused or self.privacy_active:
            return
        if len(pcm_16k) > self._settings.max_audio_bytes:
            self.metrics.record_error("INVALID_PAYLOAD")
            await self.emit_error(
                "audio_frame_too_large",
                "Audio chunk exceeds maximum allowed size.",
                recoverable=True,
            )
            return
        self._ensure_workers()
        if self._audio_in_queue.full():
            try:
                self._audio_in_queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        await self._audio_in_queue.put(pcm_16k)

    def _ensure_workers(self) -> None:
        if self._worker_task is None or self._worker_task.done():
            self._worker_task = asyncio.create_task(
                self._message_loop(), name=f"saathi-msg-{self.session_id}"
            )
        if self._audio_task is None or self._audio_task.done():
            self._audio_task = asyncio.create_task(
                self._audio_loop(), name=f"saathi-aud-{self.session_id}"
            )

    async def _safe_dispatch_message(self, msg: ClientMessage) -> None:
        try:
            await self._dispatch_message(msg)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            if self._is_disconnect_error(exc):
                self._transport_closed = True
                self.stopped = True
                return
            logger.exception(
                "session=%s message_dispatch_error type=%s",
                self.session_id,
                msg.type,
            )
            if not self._transport_closed:
                try:
                    await self.emit_error(
                        "internal_error",
                        "Unexpected server error processing message.",
                        recoverable=True,
                    )
                except Exception:
                    self._transport_closed = True
                    self.stopped = True

    async def _message_loop(self) -> None:
        while not self.stopped and not self._transport_closed:
            # 1. Always drain ordered control messages first (FIFO).
            drained_control = False
            while (
                not self._inbound_queue.empty()
                and not self.stopped
                and not self._transport_closed
            ):
                try:
                    ctrl_msg = self._inbound_queue.get_nowait()
                except asyncio.QueueEmpty:
                    break
                drained_control = True
                await self._safe_dispatch_message(ctrl_msg)
            if self.stopped or self._transport_closed:
                break

            # 2. Process the newest pending observation after control messages.
            if self._pending_latest_obs is not None:
                obs = self._pending_latest_obs
                self._pending_latest_obs = None
                self._obs_event.clear()
                if self.stopped or (self.paused and not self.privacy_active):
                    continue
                self._diag_processed_ver = obs.screenVersion
                await self._safe_dispatch_message(obs)
                continue

            if drained_control:
                continue

            self._obs_event.clear()
            get_task = asyncio.create_task(self._inbound_queue.get())
            obs_task = asyncio.create_task(self._obs_event.wait())
            try:
                done, pending = await asyncio.wait(
                    {get_task, obs_task},
                    return_when=asyncio.FIRST_COMPLETED,
                )
            except asyncio.CancelledError:
                for task in (get_task, obs_task):
                    if not task.done():
                        task.cancel()
                        try:
                            await task
                        except asyncio.CancelledError:
                            pass
                raise
            for task in pending:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

            if get_task in done:
                await self._safe_dispatch_message(get_task.result())

    async def _audio_loop(self) -> None:
        while not self.stopped:
            chunk = await self._audio_in_queue.get()
            if (
                self._adapter is not None
                and not self.paused
                and not self.privacy_active
            ):
                await self._adapter.send_audio(chunk)

    async def _dispatch_message(self, msg: ClientMessage) -> None:
        if isinstance(msg, StartMessage):
            await self._handle_start(msg)
        elif isinstance(msg, LanguageMessage):
            await self.apply_language_change(msg.locale, source=msg.source)
        elif isinstance(msg, GoalUpdateMessage):
            await self._handle_goal_update(msg)
        elif isinstance(msg, ControlsMessage):
            await self._handle_controls(msg)
        elif isinstance(msg, TextInputMessage):
            await self._handle_text_input(msg)
        elif isinstance(msg, RepeatMessage):
            await self._handle_repeat(msg)
        elif isinstance(msg, PauseMessage):
            await self._handle_pause(msg)
        elif isinstance(msg, ResumeMessage):
            await self._handle_resume(msg)
        elif isinstance(msg, StopMessage):
            await self._handle_stop(msg)
        elif isinstance(msg, ScreenObservationMessage):
            await self._handle_screen_observation(msg)
        elif isinstance(msg, TaskIntentMessage):
            await self._handle_task_intent(msg)
        elif isinstance(msg, PrivacyStateMessage):
            await self._handle_privacy_state(msg)
        elif isinstance(msg, VoiceConfigMessage):
            await self._handle_voice_config(msg)
        elif isinstance(msg, ExecutionModeMessage):
            await self._handle_execution_mode(msg)

    async def _handle_start(self, msg: StartMessage) -> None:
        self.mic_available = msg.micAvailable
        self._audio_frame_protocol = (
            AUDIO_FRAME_PROTOCOL_V1
            if (
                getattr(msg, "audioFrameProtocol", 0) >= AUDIO_FRAME_PROTOCOL_V1
                and self._settings.enable_versioned_audio_framing
            )
            else 0
        )
        locale_entry = resolve_locale(msg.locale)
        self.domain.set_locale(locale_entry.code)
        if msg.goal is not None:
            self.domain.update_goal(msg.goal, new_goal_rev=1)

        if self._adapter is None:
            self._adapter = create_adapter(
                self._settings, msg.mode, genai_client=self._genai_client
            )
        self._configure_runtime_for_live_mode()

        self.started = True
        self.paused = False
        self.stopped = False
        self._highest_accepted_screen_version = 0
        self._pending_latest_obs = None
        self._obs_event.clear()
        self._diag_queued_ver = None
        self._diag_processed_ver = None
        await self._ensure_connected_phase(emit_wire=False)

        if self._adapter.mode == "gemini_live":
            fallback_msg: str | None = None
            if not self._live_quota_tracker.try_consume(
                self._settings.max_live_sessions_per_day
            ):
                fallback_msg = (
                    "Daily Gemini Live session limit reached. "
                    "Switched to Local Voice Mode."
                )
            else:
                try:
                    await self._adapter.start(self, self.domain)
                except Exception:
                    logger.warning(
                        "session=%s gemini_live_startup_failed_falling_back",
                        self.session_id,
                    )
                    try:
                        await self._adapter.stop()
                    except Exception:
                        pass
                    fallback_msg = (
                        "Gemini Live is temporarily unavailable (quota or connection limit). "
                        "Switched to Local Voice Mode."
                    )

            if fallback_msg is not None:
                self._adapter = DeterministicGuideAdapter()
                await self.emit_error(
                    "live_quota_fallback",
                    fallback_msg,
                    recoverable=True,
                )
                await self._emit(
                    SessionReadyMessage(
                        sessionId=self.session_id,
                        modelId=self._adapter.model_id,
                        mode=self._adapter.mode,
                        locale=locale_entry.code,
                        audioInHz=AUDIO_IN_HZ,
                        audioOutHz=AUDIO_OUT_HZ,
                        fixtureMode=self._adapter.fixture_mode,
                        audioFrameProtocol=self._audio_frame_protocol,
                    )
                )
                if self.domain.confirmed_goal is not None:
                    await self.emit_goal(
                        self.domain.confirmed_goal,
                        self.domain.goal_rev,
                        confirmed=True,
                    )
                await self._adapter.start(self, self.domain)
            else:
                await self._emit(
                    SessionReadyMessage(
                        sessionId=self.session_id,
                        modelId=self._adapter.model_id,
                        mode=self._adapter.mode,
                        locale=locale_entry.code,
                        audioInHz=AUDIO_IN_HZ,
                        audioOutHz=AUDIO_OUT_HZ,
                        fixtureMode=self._adapter.fixture_mode,
                        audioFrameProtocol=self._audio_frame_protocol,
                    )
                )
                if self.domain.confirmed_goal is not None:
                    await self.emit_goal(
                        self.domain.confirmed_goal,
                        self.domain.goal_rev,
                        confirmed=True,
                    )
        else:
            await self._emit(
                SessionReadyMessage(
                    sessionId=self.session_id,
                    modelId=self._adapter.model_id,
                    mode=self._adapter.mode,
                    locale=locale_entry.code,
                    audioInHz=AUDIO_IN_HZ,
                    audioOutHz=AUDIO_OUT_HZ,
                    fixtureMode=self._adapter.fixture_mode,
                    audioFrameProtocol=self._audio_frame_protocol,
                )
            )
            if self.domain.confirmed_goal is not None:
                await self.emit_goal(
                    self.domain.confirmed_goal, self.domain.goal_rev, confirmed=True
                )
            await self._adapter.start(self, self.domain)

        if not msg.micAvailable:
            # Explicit non-blocking notice: text fallback works cleanly.
            await self.emit_error(
                "mic_unavailable",
                "Microphone unavailable. Type or use quick phrases to continue.",
                recoverable=True,
            )

    async def _handle_goal_update(self, msg: GoalUpdateMessage) -> None:
        goal = GoalSpec(
            hour24=msg.hour24,
            minute=msg.minute,
            days=msg.days,
            enabled=msg.enabled,
        )
        self.bump_playback_gen()
        self._cancel_pending_highlights("goal_change")
        new_rev = self.domain.update_goal(goal, new_goal_rev=msg.goalRev)
        await self.emit_clear_highlight(
            "goal_change", self._current_screen_rev(), self.domain.guidance_rev
        )
        await self.emit_goal(goal, new_rev, confirmed=True)
        if self._adapter is not None and not self.paused:
            await self._adapter.on_goal_updated(goal, new_rev)

    async def _handle_controls(self, msg: ControlsMessage) -> None:
        # Single protocol owner: ignore legacy Clock controls once v2 owns the session.
        if self._protocol_owner == "v2_universal" or self._v2_active:
            logger.debug(
                "session=%s ignored_legacy_controls_v2_owner s=%d",
                self.session_id,
                msg.screenRev,
            )
            return
        self._protocol_owner = "v1_clock"

        # Reject stale screen revisions strictly older than latest observed.
        if (
            self.domain.observed_screen is not None
            and msg.screenRev < self.domain.observed_screen.screenRev
        ):
            logger.debug(
                "session=%s ignored_stale_controls s=%d",
                self.session_id,
                msg.screenRev,
            )
            return

        prev_screen_rev = (
            self.domain.observed_screen.screenRev
            if self.domain.observed_screen is not None
            else -1
        )
        is_duplicate, _ = self.domain.record_observation(msg)

        if is_duplicate:
            logger.debug(
                "session=%s suppressed_duplicate_controls s=%d",
                self.session_id,
                msg.screenRev,
            )
            return

        if msg.screenRev != prev_screen_rev:
            self.bump_playback_gen()
            self._cancel_pending_highlights("screen_change", cancel_actions=False)
            await self.emit_clear_highlight(
                "screen_change", msg.screenRev, self.domain.guidance_rev
            )

        if self._adapter is not None and not self.paused:
            await self._adapter.on_controls(msg, is_duplicate=False)

    async def _handle_highlight_result(self, msg: HighlightResultMessage) -> None:
        pending = self._pending_highlights.get(msg.requestId)
        if pending is None:
            # Late or duplicate highlight result — discard safely.
            return
        if (
            pending.control_id != msg.controlId
            or pending.screen_rev != msg.screenRev
            or pending.goal_rev != msg.goalRev
            or pending.guidance_rev != msg.guidanceRev
        ):
            if not pending.future.done():
                pending.future.set_result(
                    HighlightOutcome(rendered=False, reason="revision_mismatch")
                )
            return
        if not pending.future.done():
            pending.future.set_result(
                HighlightOutcome(rendered=msg.rendered, reason=msg.reason)
            )

    async def _handle_interrupt(self, msg: InterruptMessage) -> None:
        # Always advance playback generation immediately on interrupt.
        t_int = time.monotonic()
        new_gen = max(self.playback_gen + 1, msg.playbackGen + 1)
        self.playback_gen = new_gen
        self._cancel_guide_inactivity_checkin()
        self._cancel_auto_planner_task()
        self._cancel_pending_actions(msg.reason)
        self._cancel_pending_highlights(msg.reason)
        cancelled_count = await self._cancel_adapter_narrations(msg.reason)
        self.latency_tracker.record(
            "interrupt_to_silence_ms", max(0.0, (time.monotonic() - t_int) * 1000.0)
        )
        if msg.reason != "barge_in":
            await self.emit_clear_highlight(
                msg.reason, self._current_screen_rev(), self.domain.guidance_rev
            )
        elif cancelled_count > 0:
            screen_ver = (
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else self._current_screen_rev()
            )
            await self.emit_clear_highlight(
                "narration_cancelled", screen_ver, self._v2_guidance_rev
            )
        await self.emit_state("listening" if not self.paused else "paused")
        if self._adapter is not None:
            await self._adapter.on_interrupt(msg.reason, new_gen)

    async def handle_human_intervention_command(
        self, text: str
    ) -> dict[str, object] | None:
        """Handle the 8 universal human-intervention commands deterministically."""
        if not self._settings.enable_human_intervention_commands:
            return None
        parsed = parse_human_intervention_command(text)
        if parsed is None:
            return None
        kind = parsed.kind
        if kind == HumanCommandKind.STOP:
            await self.cancel_v2_intent("user_stop")
            await self.emit_state("listening")
            return {"handled": True, "command": kind.value}
        if kind == HumanCommandKind.WAIT:
            self.paused = True
            self.task_state.working.paused_waiting = True
            self.bump_playback_gen()
            self._cancel_guide_inactivity_checkin()
            self._cancel_auto_planner_task()
            self._cancel_pending_actions("user_wait")
            self._cancel_pending_highlights("user_wait")
            await self._cancel_adapter_narrations("user_wait")
            await self._transition_phase(
                SessionPhase.PAUSED, "user_wait", emit_wire=True
            )
            await self.emit_state("paused")
            return {
                "handled": True,
                "command": kind.value,
                "retainedGoal": self.task_state.task.original_intent or None,
            }
        if kind == HumanCommandKind.CONTINUE:
            if self.privacy_active:
                await self.emit_typed_error("PRIVACY_BLOCKED")
                return {"handled": True, "command": kind.value, "blocked": True}
            self.paused = False
            self.task_state.working.paused_waiting = False
            await self._transition_phase(
                SessionPhase.CONNECTED, "user_continue", emit_wire=True
            )
            await self.emit_state("listening")
            if (
                self.latest_intent is not None
                and self.latest_v2_obs is not None
                and not self.latest_v2_obs.sensitiveDetected
            ):
                await self._run_v2_guidance_step(
                    self.latest_v2_obs, force_refresh=True
                )
            return {"handled": True, "command": kind.value}
        if kind == HumanCommandKind.TAKE_OVER:
            if self.execution_mode == "auto":
                await self.handoff_auto_to_guide("user_take_over")
            else:
                self._cancel_pending_highlights("user_take_over")
                await self._cancel_adapter_narrations("user_take_over")
                await self.emit_state("listening")
            return {
                "handled": True,
                "command": kind.value,
                "executionMode": self.execution_mode,
            }
        if kind == HumanCommandKind.WHAT_IS_LEFT:
            summary = self.task_state.summarize_remaining(self.domain.locale)
            await self.emit_transcript(role="assistant", text=summary, final=True)
            return {
                "handled": True,
                "command": kind.value,
                "summary": summary,
            }
        if kind == HumanCommandKind.CORRECTION:
            affected = self.task_state.apply_user_correction(parsed.raw_text)
            self.domain.goal_rev += 1
            self._auto_loop_signatures.clear()
            self._last_milestone_group = None
            self.deduplicator.reset_for_goal()
            self._last_spoken_v2_key = None
            if self.latest_intent is not None:
                updated_intent = (
                    f"{self.latest_intent.intentText} (Correction: {parsed.raw_text})"
                )[:400]
                self.latest_intent = self.latest_intent.model_copy(
                    update={
                        "intentText": updated_intent,
                        "goalRev": self.domain.goal_rev,
                    }
                )
            if (
                not self.paused
                and not self.privacy_active
                and self.latest_intent is not None
                and self.latest_v2_obs is not None
                and not self.latest_v2_obs.sensitiveDetected
            ):
                await self._run_v2_guidance_step(
                    self.latest_v2_obs, force_refresh=True
                )
            return {
                "handled": True,
                "command": kind.value,
                "affectedRequirements": affected,
            }
        if kind == HumanCommandKind.SHOW_ME:
            if self.execution_mode == "auto":
                await self.handoff_auto_to_guide("user_show_me_instead")
            await self.trigger_pending_v2_guide_step()
            return {
                "handled": True,
                "command": kind.value,
                "executionMode": "guide",
            }
        if kind == HumanCommandKind.DO_IT_FOR_ME:
            activated = await self.request_auto_mode_from_voice()
            return {
                "handled": True,
                "command": kind.value,
                "executionMode": self.execution_mode,
                "activated": activated,
            }
        return None

    async def _handle_text_input(self, msg: TextInputMessage) -> None:
        if self.privacy_active:
            if self._v2_active:
                await self.emit_typed_error("PRIVACY_BLOCKED")
            return
        cleaned = (
            msg.text.replace("\r", " ")
            .replace("\n", " ")
            .replace("\x00", "")
            .strip()[:400]
        )
        now_mono = time.monotonic()
        if (
            self._last_intent_dedupe is not None
            and self._last_intent_dedupe[0] == cleaned
            and (now_mono - self._last_intent_dedupe[1]) < _INTENT_DEDUPE_SECONDS
        ):
            return
        if self._v2_active or self.latest_v2_obs is not None:
            hi_res = await self.handle_human_intervention_command(cleaned)
            if hi_res is not None:
                return
        if self.latest_v2_obs is not None or (
            self._v2_active and self.domain.observed_screen is None
        ):
            await self.apply_v2_intent(msg.text)
            return
        if self._adapter is not None:
            await self._adapter.send_text(
                msg.text, msg.screenRev, msg.goalRev
            )
        elif self._adapter is None:
            await self.emit_error(
                "not_started",
                "Session has not started yet.",
                recoverable=True,
            )

    async def _handle_repeat(self, msg: RepeatMessage) -> None:
        if self.privacy_active:
            if self._v2_active:
                await self.emit_typed_error("PRIVACY_BLOCKED")
            return
        if self._v2_active and (
            (self.latest_v2_obs is not None and self.latest_intent is not None)
            or (
                self._last_v2_guidance is not None
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
            )
        ):
            await self.repeat_v2_guidance()
            return
        if self._adapter is not None:
            await self._adapter.on_repeat(
                msg.screenRev, msg.goalRev, msg.guidanceRev
            )

    async def _handle_pause(self, msg: PauseMessage) -> None:
        self.paused = True
        self._pending_latest_obs = None
        self._obs_event.clear()
        self.bump_playback_gen()
        self._cancel_guide_inactivity_checkin()
        self._cancel_auto_planner_task()
        self._cancel_pending_highlights(msg.reason)
        await self._cancel_adapter_narrations(msg.reason)
        await self._transition_phase(SessionPhase.PAUSED, msg.reason)
        await self.emit_clear_highlight(
            msg.reason, self._current_screen_rev(), self.domain.guidance_rev
        )
        await self.emit_state("paused")
        if self._adapter is not None:
            await self._adapter.on_pause(msg.reason)

    async def _handle_resume(self, msg: ResumeMessage) -> None:
        _ = msg
        # Privacy restriction can ONLY be exited via privacy_state(active=False, userConfirmedResume=True)
        # with a safe screen observation.
        if self.privacy_active:
            if self._v2_active:
                await self.emit_typed_error(
                    "PRIVACY_BLOCKED",
                    "Confirm resume after leaving the private screen.",
                )
            else:
                await self.emit_state("paused")
            return
        self.paused = False
        self.domain.last_observation_hash = None
        await self._transition_phase(SessionPhase.LISTENING, "user_resume")
        await self.emit_state("listening")
        if self._adapter is not None:
            await self._adapter.on_resume()

    async def _handle_stop(self, msg: StopMessage) -> None:
        self.stopped = True
        self._highest_accepted_screen_version = 0
        self._pending_latest_obs = None
        self._obs_event.clear()
        self._protocol_owner = "none"
        self.bump_playback_gen()
        self._cancel_guide_inactivity_checkin()
        self._bump_session_generation(msg.reason)
        self._cancel_pending_highlights(msg.reason)
        await self._cancel_adapter_narrations(msg.reason)
        self.turn_guard.reset()
        await self._transition_phase(SessionPhase.TERMINATED, msg.reason)
        await self.emit_clear_highlight(
            msg.reason, self._current_screen_rev(), self.domain.guidance_rev
        )
        await self.emit_state("disconnected")
        await self._emit(StoppedMessage(reason=msg.reason))
        if self._adapter is not None:
            await self._adapter.stop()

    # ------------------------------------------------------------------
    # Protocol v2 handlers (universal app-agnostic guidance & privacy)
    # ------------------------------------------------------------------

    async def _enter_privacy_mode(
        self, reason: str, *, mic_muted: bool = True
    ) -> None:
        _ = mic_muted
        await self._ensure_connected_phase(emit_wire=False)
        self.privacy_active = True
        self.privacy_reason = reason
        self.paused = True
        self.bump_playback_gen()
        self._cancel_guide_inactivity_checkin()
        self._bump_session_generation(reason)
        self._cancel_pending_highlights("privacy_blocked")
        await self._cancel_adapter_narrations("privacy_blocked")
        self._clear_inbound_and_audio_queues()
        self.metrics.record_privacy_pause()
        await self._transition_phase(
            SessionPhase.PRIVACY_RESTRICTED, reason, emit_wire=True
        )
        screen_rev = (
            self.latest_v2_obs.screenVersion
            if self.latest_v2_obs is not None
            else self._current_screen_rev()
        )
        await self.emit_clear_highlight(
            "privacy_blocked", screen_rev, self._v2_guidance_rev
        )
        lowered = reason.lower()
        code = (
            "PRIVACY_PIN_OTP"
            if any(
                k in lowered
                for k in ("pin", "otp", "password", "passcode", "cvv", "mpin")
            )
            else "PRIVACY_BLOCKED"
        )
        await self.emit_typed_error(code, reason_code="privacy_pause")
        if self._adapter is not None:
            await self._adapter.on_pause("user_pause")

    async def _handle_privacy_state(self, msg: PrivacyStateMessage) -> None:
        self._v2_active = True
        if msg.active:
            await self._enter_privacy_mode(msg.reason, mic_muted=msg.micMuted)
            return

        if not self.privacy_active:
            await self._ensure_connected_phase(emit_wire=True)
            return

        if not msg.userConfirmedResume:
            await self.emit_typed_error(
                "PRIVACY_BLOCKED",
                "Please confirm resume after leaving the private screen.",
            )
            return

        if self.latest_v2_obs is not None and self.latest_v2_obs.sensitiveDetected:
            await self.emit_typed_error(
                "PRIVACY_PIN_OTP",
                "The current screen is still marked private. Move away before resuming.",
            )
            return

        self.privacy_active = False
        self.privacy_reason = None
        self.paused = False
        await self._transition_phase(
            SessionPhase.CONNECTED, "privacy_resumed", emit_wire=True
        )

    async def _handle_voice_config(self, msg: VoiceConfigMessage) -> None:
        self._v2_active = True
        resolved = resolve_locale(msg.locale).code
        self.voice_id = msg.voiceId
        self.speech_rate = msg.speechRate
        if self._explicit_locale is None or resolved == self._explicit_locale:
            self.domain.set_locale(resolved)
        await self._ensure_connected_phase(emit_wire=True)
        if self._adapter is not None and hasattr(self._adapter, "on_voice_config_changed"):
            await self._adapter.on_voice_config_changed(self.voice_id, self.speech_rate)
        await self._emit(
            self.state_machine.to_wire_message(playback_gen=self.playback_gen)
        )

    async def _handle_task_intent(self, msg: TaskIntentMessage) -> None:
        self._v2_active = True
        self._protocol_owner = "v2_universal"
        await self._ensure_connected_phase(emit_wire=True)
        if self.privacy_active:
            await self.emit_typed_error("PRIVACY_BLOCKED")
            return

        candidate_loc = resolve_locale(msg.locale).code
        resolved = self._explicit_locale or candidate_loc
        self.domain.set_locale(resolved)
        if msg.goalRev > self.domain.goal_rev:
            self.domain.goal_rev = msg.goalRev
        elif (
            self.latest_intent is None
            or self.latest_intent.intentText != msg.intentText
            or self._v2_completed_once
        ):
            self.domain.goal_rev += 1
        self._v2_completed_once = False
        self._last_completed_goal_rev = -1
        self._last_guide_target_sig = None
        self._active_guide_highlight = None
        self._auto_action_count = 0
        self._reset_auto_planner_state()
        self._last_spoken_v2_key = None
        self._last_live_turn_key = None
        self._last_live_turn_sig = None
        self._last_live_turn_at = 0.0
        self._last_intent_dedupe = (msg.intentText.strip()[:400], time.monotonic())
        self.latest_intent = msg.model_copy(update={"locale": resolved})
        self._v2_step_count = 0
        self._routing_levels_used = []
        if self._settings.enable_task_state_manager:
            self.task_state.start_task(
                msg.intentText,
                goal_rev=self.domain.goal_rev,
                locale=resolved,
                execution_mode=self.execution_mode,
            )
        logger.info(
            "session=%s v2_intent goal_rev=%d len=%d mode=%s",
            self.session_id,
            self.domain.goal_rev,
            len(msg.intentText.strip()),
            self.execution_mode,
        )
        await self._transition_phase(
            SessionPhase.PROCESSING, "task_intent_received", emit_wire=True
        )

        runtime = self._ensure_generic_runtime()
        if runtime is not None and hasattr(runtime, "handle_intent"):
            try:
                sig = inspect.signature(runtime.handle_intent)
                kwargs: dict[str, object] = {}
                if "locale" in sig.parameters:
                    kwargs["locale"] = resolved
                if "goal_rev" in sig.parameters:
                    kwargs["goal_rev"] = self.domain.goal_rev
                runtime.handle_intent(msg.intentText, **kwargs)
            except Exception:
                logger.warning(
                    "session=%s generic_runtime_intent_error", self.session_id
                )

        if self.latest_v2_obs is not None and not self.latest_v2_obs.sensitiveDetected:
            await self._run_v2_guidance_step(
                self.latest_v2_obs,
                resumed_after_disconnect=msg.resumedAfterDisconnect,
            )
        else:
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "awaiting_observation", emit_wire=True
            )

    async def _handle_screen_observation(
        self, msg: ScreenObservationMessage
    ) -> None:
        self._v2_active = True
        self._protocol_owner = "v2_universal"
        await self._ensure_connected_phase(emit_wire=True)

        if self.stopped:
            return

        if msg.screenVersion < self._highest_accepted_screen_version or (
            self.latest_v2_obs is not None
            and msg.screenVersion < self.latest_v2_obs.screenVersion
        ):
            expected_ver = max(
                self._highest_accepted_screen_version,
                self.latest_v2_obs.screenVersion if self.latest_v2_obs is not None else 0,
            )
            self._diag_dedupe_decision = "rejected_stale"
            self._diag_acceptance_reason = "stale_screen_version"
            await self.emit_typed_error(
                "STALE_SCREEN",
                screen_version=msg.screenVersion,
                expected_screen_version=expected_ver,
            )
            return

        self._highest_accepted_screen_version = msg.screenVersion
        self._diag_processed_ver = msg.screenVersion
        self._obs_received_mono = time.monotonic()
        if msg.goalRev > self.domain.goal_rev:
            self.domain.goal_rev = msg.goalRev

        prev_obs = self.latest_v2_obs
        prev_semantic_sig = self._last_semantic_screen_sig
        new_semantic_sig = _semantic_screen_signature(msg)
        self._last_semantic_screen_sig = new_semantic_sig
        self.latest_v2_obs = msg
        self._recent_v2_obs[msg.screenVersion] = msg
        if len(self._recent_v2_obs) > 5:
            for old_ver in sorted(self._recent_v2_obs.keys())[:-5]:
                self._recent_v2_obs.pop(old_ver, None)
        if msg.sensitiveDetected:
            await self._enter_privacy_mode(
                "sensitive_screen_detected", mic_muted=True
            )
            return

        # Never auto-exit PRIVACY_RESTRICTED on a safe screen without user confirmation.
        if self.privacy_active or self.paused:
            return

        manual_user_nav = bool(
            self.execution_mode == "auto"
            and not self._pending_actions
            and prev_obs is not None
            and msg.screenVersion > prev_obs.screenVersion
            and prev_semantic_sig is not None
            and new_semantic_sig != prev_semantic_sig
            and prev_obs.screenVersion not in self._auto_dispatched_screen_vers
        )
        if self._settings.enable_task_state_manager:
            self.task_state.update_working_screen(
                msg, manual_user_action=manual_user_nav
            )
            self.task_state.reconcile_with_observation(msg)

        # Evidence-based ledger progression:
        # - Unacknowledged "dispatched" entries MUST NEVER become "verified".
        # - Only "acknowledged" entries passing step-specific postconditions verify.
        now_ts = time.time()
        for entry in self.action_ledger.values():
            if entry.screen_version >= msg.screenVersion:
                continue
            if entry.status == "dispatched":
                entry.status = "unknown"
                entry.reason = "superseded_unacknowledged"
                entry.updated_at = now_ts
            elif entry.status == "acknowledged":
                verdict = self._verify_action_postcondition(entry, msg)
                if verdict == "verified":
                    entry.status = "verified"
                    entry.updated_at = now_ts
                    self._diag_actions_verified += 1
                elif verdict == "unknown":
                    entry.status = "unknown"
                    entry.reason = "postcondition_not_met"
                    entry.updated_at = now_ts

        if prev_obs is not None and msg.screenVersion > prev_obs.screenVersion:
            if (
                self.latest_intent is not None
                and self.execution_mode == "guide"
                and not self._pending_actions
                and self._is_active_guide_highlight_still_valid(msg)
            ):
                # Cosmetic same-app DOM tick (e.g. Chrome loading unrelated elements):
                # keep the rendered amber highlight ring AND synchronized Guide speech alive.
                await self._sync_live_screen_context(msg)
                return
            self._active_guide_highlight = None
            self._cancel_guide_inactivity_checkin()
            if prev_semantic_sig is not None and new_semantic_sig != prev_semantic_sig:
                self.deduplicator.reset_for_screen(preserve_clarification=True)
                if not self._pending_actions and self.execution_mode == "guide":
                    self.deduplicator.record_user_action(
                        f"{msg.appPackage}:v{msg.screenVersion}"
                    )
            await self._cancel_adapter_narrations(
                "screen_change",
                preserve_categories=PRESERVED_ON_SCREEN_CHANGE_CATEGORIES,
                emit_clear=False,
            )
            self._cancel_pending_highlights("screen_change", cancel_actions=False)
            await self.emit_clear_highlight(
                "screen_change",
                msg.screenVersion,
                self._v2_guidance_rev,
            )

        logger.info(
            "session=%s v2_screen app=%s ver=%d elements=%d",
            self.session_id,
            msg.appPackage,
            msg.screenVersion,
            len(msg.elements),
        )

        # Defer guidance step while an Auto action is still in flight so we don't
        # race a half-transitioned frame against ActionResultMessage.
        if self._pending_actions:
            return

        self._cancel_deferred_v2_obs()
        self._cancel_auto_planner_task()

        if self.latest_intent is None:
            await self._sync_live_screen_context(msg)
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "awaiting_intent", emit_wire=True
            )
            return

        # Suppress duplicate guidance on repeated identical observations (same screenVersion
        # and identical semantic signature for the same goal). On incremented screenVersions,
        # allow highlight refresh to proceed while SemanticDeduplicator suppresses repeat speech.
        if (
            prev_obs is not None
            and msg.screenVersion == prev_obs.screenVersion
            and prev_semantic_sig == new_semantic_sig
            and self._last_v2_guidance is not None
            and self._last_v2_guidance.currentGoal == self.latest_intent.intentText
        ):
            self._diag_dedupe_decision = "suppressed_duplicate_obs"
            return

        # Download/install progress wait: reassure once calmly, suppress noisy % ticks,
        # and NEVER tap Cancel. Resume immediately once Open/Install/Done returns.
        if _is_download_progress_screen(msg):
            if self._notified_progress_app != msg.appPackage:
                self._notified_progress_app = msg.appPackage
                if (
                    self._adapter is not None
                    and self._adapter.mode == "gemini_live"
                    and hasattr(self._adapter, "on_v2_progress_wait")
                ):
                    p_req = self.build_narration_request(
                        text=f"Download in progress in {msg.appLabel or msg.appPackage}.",
                        category=NarrationCategory.PROGRESS_UPDATE,
                        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                        priority=NarrationPriority.LOW,
                        screen_revision=msg.screenVersion,
                    )
                    p_sig = inspect.signature(self._adapter.on_v2_progress_wait)
                    if "narration_req" in p_sig.parameters:
                        await self._adapter.on_v2_progress_wait(
                            app_label=msg.appLabel or msg.appPackage,
                            locale=self.domain.locale,
                            narration_req=p_req,
                        )
                    else:
                        await self._adapter.on_v2_progress_wait(
                            app_label=msg.appLabel or msg.appPackage,
                            locale=self.domain.locale,
                        )
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "download_in_progress", emit_wire=True
            )
            return
        self._notified_progress_app = None

        await self._transition_phase(
            SessionPhase.PROCESSING, "screen_observed", emit_wire=True
        )
        await self._run_v2_guidance_step(msg, emit_screen_context_if_local=True)

    def _build_fallback_v2_guidance(
        self, obs: ScreenObservationMessage, intent_text: str
    ) -> AgentGuidanceMessage:
        """Minimal structural L0 fallback when GenericAgentRuntime is unavailable."""
        from app.agent.grounding import (
            is_caution_element,
            should_block_start_navigation,
        )

        cleaned_intent = re.sub(
            r"\b(?:stop|pause|wait)\s+before\s+(?:pressing\s+|tapping\s+|clicking\s+|starting\s+)?start(?:\s+navigation)?\b|"
            r"\b(?:don'?t|do\s+not|never|without)\s+(?:press(?:ing)?\s+|tap(?:ping)?\s+|click(?:ing)?\s+)?start(?:\s+navigation)?\b",
            " ",
            intent_text,
            flags=re.IGNORECASE,
        )
        intent_tokens = {
            t for t in cleaned_intent.lower().split() if len(t) >= 2
        }
        best_el = None
        best_score = 0
        for el in obs.elements:
            if not el.visible or not el.enabled:
                continue
            if is_caution_element(el) or should_block_start_navigation(el, intent_text):
                continue
            label_blob = " ".join(
                p for p in (el.text, el.contentDescription, el.resourceId) if p
            ).lower()
            if not label_blob:
                continue
            score = sum(1 for tok in intent_tokens if tok in label_blob)
            if el.clickable:
                score += 1
            if el.role == "tab" and not el.selected:
                score += 1
            if score > best_score and score >= 2:
                best_score = score
                best_el = el

        self._v2_guidance_rev += 1
        pgen = self.playback_gen
        if best_el is not None:
            cue = (best_el.text or best_el.contentDescription or best_el.id)[:64]
            return AgentGuidanceMessage(
                currentGoal=intent_text[:400],
                screenInterpretation=(
                    f"Observed {len(obs.elements)} elements on "
                    f"{obs.screenTitle or obs.appLabel or obs.appPackage}"
                )[:400],
                recommendedAction=f"Tap {cue}"[:400],
                targetElementId=best_el.id,
                supportingEvidence=[f"{best_el.id} role={best_el.role}"],
                expectedNextState="Control state updates or next screen opens",
                verificationCriteria=f"Screen changes after tapping {best_el.id}",
                clarificationNeeded=False,
                clarificationQuestion=None,
                spokenInstruction=f"Tap {cue}."[:400],
                safetyClassification="safe",
                screenVersion=obs.screenVersion,
                guidanceRev=self._v2_guidance_rev,
                routingLevel=0,
                playbackGen=pgen,
                cueLabel=cue,
                highlightRendered=False,
            )

        return AgentGuidanceMessage(
            currentGoal=intent_text[:400],
            screenInterpretation=(
                f"Observed {len(obs.elements)} elements; no confident target match yet"
            )[:400],
            recommendedAction="Scroll down or clarify which control you want",
            targetElementId=None,
            supportingEvidence=[],
            expectedNextState="More controls become visible or user clarifies",
            verificationCriteria="Target control appears on screen",
            clarificationNeeded=True,
            clarificationQuestion="Which button or option would you like to tap?",
            spokenInstruction="I could not find a clear match yet. Scroll or tell me which option you want.",
            safetyClassification="safe",
            screenVersion=obs.screenVersion,
            guidanceRev=self._v2_guidance_rev,
            routingLevel=0,
            playbackGen=pgen,
            cueLabel=None,
            highlightRendered=False,
        )

    async def _run_v2_guidance_step(
        self,
        obs: ScreenObservationMessage,
        *,
        suppress_live_prompt: bool = False,
        force_refresh: bool = False,
        emit_screen_context_if_local: bool = False,
        resumed_after_disconnect: bool = False,
        is_explicit_repeat: bool = False,
        rephrase: bool = False,
    ) -> tuple[AgentGuidanceMessage | None, bool]:
        if self.privacy_active or self.latest_intent is None:
            return None, False

        active_intent_obj = self.latest_intent
        intent_text = active_intent_obj.intentText
        obs_version = obs.screenVersion
        session_gen = self._session_generation
        goal_rev = self.domain.goal_rev
        req_seq = self._next_planner_request_seq()
        self._active_turn_seq = req_seq
        t0 = time.perf_counter()
        if self._obs_received_mono > 0.0:
            self.latency_tracker.record(
                "obs_to_plan_ms",
                max(0.0, (time.monotonic() - self._obs_received_mono) * 1000.0),
            )
        # Unified Structured Guide Mode: bypass adaptive L0 routing and ungrounded
        # live turns completely so Guide Mode ALWAYS pairs a rendered visual cue with
        # synchronized spoken instruction on the exact current screen.
        if (
            self.execution_mode == "guide"
            and self.is_structured_guide_active()
            and not resumed_after_disconnect
        ):
            planned_guide = await self._run_structured_guide_step(
                obs,
                active_intent_obj,
                force_refresh=force_refresh,
                is_explicit_repeat=is_explicit_repeat,
                rephrase=rephrase,
            )
            if planned_guide is not None:
                return planned_guide

        prev_guidance_at_entry = self._last_v2_guidance
        runtime = self._ensure_generic_runtime()
        guidance_msg: AgentGuidanceMessage | None = None
        completed_msg: TaskCompletedMessage | None = None
        routing_level = 0
        cost_usd = 0.0
        latency_ms = 0.0
        l0_conf_low = False

        if runtime is not None and hasattr(runtime, "process_observation"):
            try:
                if inspect.iscoroutinefunction(runtime.process_observation):
                    proc_sig = inspect.signature(runtime.process_observation)
                    if "force_refresh" in proc_sig.parameters:
                        step_result = await runtime.process_observation(
                            obs, force_refresh=force_refresh
                        )
                    else:
                        step_result = await runtime.process_observation(obs)
                else:
                    proc_sig = inspect.signature(runtime.process_observation)
                    if "force_refresh" in proc_sig.parameters:
                        step_result = await asyncio.to_thread(
                            runtime.process_observation,
                            obs,
                            force_refresh=force_refresh,
                        )
                    else:
                        step_result = await asyncio.to_thread(
                            runtime.process_observation, obs
                        )
                    if inspect.isawaitable(step_result):
                        step_result = await step_result

                if (
                    self.latest_intent is not active_intent_obj
                    or not self._validate_and_accept_response(
                        session_gen=session_gen,
                        req_seq=req_seq,
                        obs_version=obs_version,
                        goal_rev=goal_rev,
                    )
                ):
                    return None, False

                routing_level = int(getattr(step_result, "routing_level", 0))
                routing_reason = str(
                    getattr(getattr(step_result, "routing", None), "reason", "") or ""
                )
                conf_match = re.search(r"conf=(\d+(?:\.\d+)?)", routing_reason)
                if conf_match:
                    try:
                        l0_conf_low = float(conf_match.group(1)) < 0.78
                    except ValueError:
                        l0_conf_low = False
                cost_usd = float(getattr(step_result, "estimated_cost_usd", 0.0))
                latency_ms = float(
                    getattr(
                        step_result,
                        "latency_ms",
                        (time.perf_counter() - t0) * 1000.0,
                    )
                )
                step_obj = getattr(step_result, "step", None) or getattr(
                    step_result, "guidance", None
                )
                if (
                    step_obj is not None
                    and getattr(step_obj, "recommended_action", None) == "pause_privacy"
                ):
                    await self._enter_privacy_mode(
                        "sensitive_screen_detected", mic_muted=True
                    )
                    return None, False

                self._v2_guidance_rev += 1
                pgen = self.playback_gen
                cue_label: str | None = None
                target_id = (
                    getattr(step_obj, "target_element_id", None)
                    if step_obj is not None
                    else None
                )
                if target_id:
                    for el in obs.elements:
                        if el.id == target_id:
                            raw_cue = el.text or el.contentDescription
                            cue_label = raw_cue[:64] if raw_cue else None
                            break

                if hasattr(runtime, "to_guidance_message"):
                    sig = inspect.signature(runtime.to_guidance_message)
                    kwargs: dict[str, object] = {}
                    for pname in sig.parameters:
                        if pname in ("step_result", "result"):
                            kwargs[pname] = step_result
                        elif pname == "step":
                            kwargs[pname] = step_obj
                        elif pname == "obs":
                            kwargs[pname] = obs
                        elif pname == "screen_version":
                            kwargs[pname] = obs.screenVersion
                        elif pname == "guidance_rev":
                            kwargs[pname] = self._v2_guidance_rev
                        elif pname == "playback_gen":
                            kwargs[pname] = pgen
                        elif pname == "routing_level":
                            kwargs[pname] = routing_level
                        elif pname == "cue_label" and cue_label is not None:
                            kwargs[pname] = cue_label
                    candidate = runtime.to_guidance_message(**kwargs)
                    if isinstance(candidate, AgentGuidanceMessage):
                        guidance_msg = candidate
                        self._v2_guidance_rev = max(
                            self._v2_guidance_rev, candidate.guidanceRev
                        )

                if hasattr(runtime, "to_completed_message"):
                    completed_candidate = runtime.to_completed_message(step_result)
                    if isinstance(completed_candidate, TaskCompletedMessage):
                        completed_msg = completed_candidate
                elif (
                    step_obj is not None
                    and getattr(step_obj, "recommended_action", None) == "complete"
                    and bool(getattr(step_result, "verified_complete", False))
                ):
                    evidence = list(
                        getattr(step_obj, "supporting_evidence", []) or []
                    )
                    completed_msg = TaskCompletedMessage(
                        summary=str(
                            getattr(
                                step_obj,
                                "spoken_instruction",
                                "Task completed.",
                            )
                        )[:400],
                        verifiedEvidence=[str(e)[:200] for e in evidence],
                        totalSteps=self._v2_step_count + 1,
                        routingLevelsUsed=self._routing_levels_used
                        + [routing_level],
                    )
            except Exception:
                logger.warning(
                    "session=%s generic_runtime_step_error", self.session_id
                )
                guidance_msg = None

        if (
            self.latest_intent is not active_intent_obj
            or self.privacy_active
            or self.stopped
        ):
            return None, False

        if guidance_msg is None:
            guidance_msg = self._build_fallback_v2_guidance(obs, intent_text)
            routing_level = guidance_msg.routingLevel
            latency_ms = (time.perf_counter() - t0) * 1000.0
            cost_usd = 0.0

        self._v2_step_count += 1
        self._routing_levels_used.append(routing_level)
        self.metrics.record_routing(routing_level, latency_ms, cost_usd)
        self._last_v2_guidance = guidance_msg

        if completed_msg is not None:
            await self.emit_clear_highlight(
                "task_completed", obs.screenVersion, guidance_msg.guidanceRev
            )
            await self._emit(guidance_msg)
            self.metrics.record_task_completed(cost_usd=0.0)
            await self._emit(completed_msg)
            if (
                emit_screen_context_if_local
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_screen_context")
            ):
                await self._adapter.on_v2_screen_context(obs)
            if (
                not suppress_live_prompt
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_guidance")
            ):
                comp_req = self.build_narration_request(
                    text=guidance_msg.spokenInstruction,
                    category=NarrationCategory.VERIFIED_COMPLETION,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.HIGH,
                    screen_revision=obs.screenVersion,
                )
                await self._call_adapter_v2_guidance(
                    guidance_msg,
                    completed=True,
                    narration_req=comp_req,
                )
            self._last_completed_goal_rev = self.domain.goal_rev
            self._last_guide_target_sig = None
            self._auto_initial_ack_sent_goal_rev = -1
            self._guide_inactivity_fired_screen_ver = -1
            self._cancel_guide_inactivity_checkin()
            self.deduplicator.reset_for_goal()
            self.latest_intent = None
            self._v2_completed_once = True
            self._auto_action_count = 0
            self._last_spoken_v2_key = None
            if runtime is not None and hasattr(runtime, "clear_active_task"):
                try:
                    runtime.clear_active_task()
                except Exception:
                    pass
            await self._transition_phase(
                SessionPhase.CONNECTED, "task_completed", emit_wire=True
            )
            return guidance_msg, True

        # When resuming after an unexpected disconnect, always hand off to gemini-4-live
        # so it calmly explains the interruption, confirms the saved goal, and inspects the
        # fresh screen without silently replaying an uncertain action.
        if (
            resumed_after_disconnect
            and not suppress_live_prompt
            and self._adapter is not None
            and self._adapter.mode == "gemini_live"
            and hasattr(self._adapter, "on_v2_live_turn")
        ):
            live_key = (obs.appPackage, obs.screenVersion, intent_text)
            live_sig = (obs.appPackage, intent_text, _semantic_screen_signature(obs))
            self._last_live_turn_key = live_key
            self._last_live_turn_sig = live_sig
            self._last_live_turn_at = time.monotonic()
            live_fn_sig = inspect.signature(self._adapter.on_v2_live_turn)
            live_kwargs: dict[str, object] = {
                "obs": obs,
                "intent_text": intent_text,
                "locale": self.domain.locale,
                "guidance_rev": guidance_msg.guidanceRev,
            }
            if "resumed_after_disconnect" in live_fn_sig.parameters:
                live_kwargs["resumed_after_disconnect"] = True
            await self._adapter.on_v2_live_turn(**live_kwargs)
            self._last_sent_live_context_ver = obs.screenVersion
            await self._transition_phase(
                SessionPhase.PROCESSING, "awaiting_live_model", emit_wire=True
            )
            return guidance_msg, False

        # Two-Brain Server-Driven Auto Mode: structured planner (`gemini-helium`)
        # drives multi-step UI execution with full history/subgoal state while
        # `gemini-4-live` narrates calmly in the user's selected language.
        if (
            self.execution_mode == "auto"
            and self.is_auto_planner_active()
            and not resumed_after_disconnect
        ):
            planned = await self._run_structured_auto_step(
                obs, active_intent_obj, force_refresh=force_refresh
            )
            if planned is not None:
                return planned

        # Fallback Single-brain multi-step Auto Mode (when structured planner is unavailable):
        # reserve L0 auto-taps strictly for simple single-toggle intents.
        if (
            self.execution_mode == "auto"
            and not suppress_live_prompt
            and self._adapter is not None
            and self._adapter.mode == "gemini_live"
            and hasattr(self._adapter, "on_v2_live_turn")
        ):
            from app.agent.router import (
                _detect_polarity,
                _is_simple_toggle_intent,
                _normalize_intent_text,
                _tokenize,
            )

            norm_intent = _normalize_intent_text(intent_text)
            toks = _tokenize(norm_intent, drop_stopwords=True)
            pol = _detect_polarity(norm_intent)
            if not _is_simple_toggle_intent(norm_intent, toks, pol):
                live_key = (obs.appPackage, obs.screenVersion, intent_text)
                live_sig = (obs.appPackage, intent_text, _semantic_screen_signature(obs))
                now_mono = time.monotonic()
                is_semantic_churn = (
                    not force_refresh
                    and not resumed_after_disconnect
                    and self._last_live_turn_sig == live_sig
                    and (now_mono - self._last_live_turn_at) < _LIVE_TURN_DEDUPE_SECONDS
                )
                if is_semantic_churn:
                    if self._last_live_turn_key != live_key and hasattr(
                        self._adapter, "on_v2_screen_context"
                    ):
                        await self._adapter.on_v2_screen_context(obs)
                elif force_refresh or resumed_after_disconnect or self._last_live_turn_key != live_key:
                    self._last_live_turn_key = live_key
                    self._last_live_turn_sig = live_sig
                    self._last_live_turn_at = now_mono
                    live_fn_sig = inspect.signature(self._adapter.on_v2_live_turn)
                    live_kwargs: dict[str, object] = {
                        "obs": obs,
                        "intent_text": intent_text,
                        "locale": self.domain.locale,
                        "guidance_rev": guidance_msg.guidanceRev,
                    }
                    if "resumed_after_disconnect" in live_fn_sig.parameters:
                        live_kwargs["resumed_after_disconnect"] = resumed_after_disconnect
                    await self._adapter.on_v2_live_turn(**live_kwargs)
                    self._last_sent_live_context_ver = obs.screenVersion
                await self._transition_phase(
                    SessionPhase.PROCESSING, "awaiting_live_model", emit_wire=True
                )
                return guidance_msg, False

        action_lower = (guidance_msg.recommendedAction or "").lower()
        wants_highlight = (
            guidance_msg.targetElementId is not None
            and guidance_msg.safetyClassification == "safe"
            and (
                "tap" in action_lower
                or "type_locally" in action_lower
                or "type" in action_lower
            )
        )
        if wants_highlight:
            assert guidance_msg.targetElementId is not None
            if (
                emit_screen_context_if_local
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_screen_context")
            ):
                await self._adapter.on_v2_screen_context(obs)
            if self.execution_mode == "auto":
                is_first_auto = (
                    self._auto_initial_ack_sent_goal_rev != self.domain.goal_rev
                )
                ack_cat = self.narration.classify_auto_step(
                    "tap", is_first_step_for_goal=is_first_auto
                )
                if (
                    ack_cat == NarrationCategory.INITIAL_ACK
                    and not suppress_live_prompt
                    and self._adapter is not None
                    and self._adapter.mode == "gemini_live"
                    and hasattr(self._adapter, "on_v2_guidance")
                ):
                    self._auto_initial_ack_sent_goal_rev = self.domain.goal_rev
                    ack_req = self.build_narration_request(
                        text=f"Starting {guidance_msg.cueLabel or 'that'} now.",
                        category=NarrationCategory.INITIAL_ACK,
                        expiry_policy=ExpiryPolicy.ON_ACTION_COMPLETE,
                        priority=NarrationPriority.LOW,
                        screen_revision=obs.screenVersion,
                        expected_task_state="auto",
                    )
                    ack_guidance = guidance_msg.model_copy(
                        update={"spokenInstruction": ack_req.text}
                    )
                    await self._call_adapter_v2_guidance(
                        ack_guidance,
                        completed=False,
                        auto_executed=False,
                        narration_req=ack_req,
                    )
                action_outcome = await self.request_v2_action(
                    action="tap",
                    target_element_id=guidance_msg.targetElementId,
                    screen_version=obs.screenVersion,
                    guidance_rev=guidance_msg.guidanceRev,
                    cue_label=(guidance_msg.cueLabel or "Tapping")[:64],
                    source_obs=obs,
                )
                guidance_msg = guidance_msg.model_copy(
                    update={
                        "highlightRendered": action_outcome.executed,
                        "spokenInstruction": (
                            f"Tapping {guidance_msg.cueLabel or 'that option'} for you."
                            if action_outcome.executed
                            else f"Could not tap {guidance_msg.cueLabel or 'that option'}."
                        )[:400],
                    }
                )
                self._last_v2_guidance = guidance_msg
                await self._emit(guidance_msg)
                # Never narrate routine Auto actions after execution; only notify on failure.
                if (
                    not action_outcome.executed
                    and not suppress_live_prompt
                    and self._adapter is not None
                    and self._adapter.mode == "gemini_live"
                    and hasattr(self._adapter, "on_v2_guidance")
                ):
                    err_req = self.build_narration_request(
                        text=guidance_msg.spokenInstruction,
                        category=NarrationCategory.ERROR_RECOVERY,
                        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                        priority=NarrationPriority.HIGH,
                        screen_revision=obs.screenVersion,
                    )
                    await self._call_adapter_v2_guidance(
                        guidance_msg,
                        completed=False,
                        auto_executed=False,
                        narration_req=err_req,
                    )
                await self._transition_phase(
                    SessionPhase.SPEAKING if not action_outcome.executed else SessionPhase.PROCESSING,
                    "guidance_emitted",
                    emit_wire=True,
                )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
                )
                return guidance_msg, False
            guide_target_sig = (obs.appPackage, guidance_msg.targetElementId, intent_text)
            repeated_guide_target = (
                self._last_guide_target_sig == guide_target_sig
            )
            if (
                not suppress_live_prompt
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_live_turn")
                and (l0_conf_low or repeated_guide_target)
            ):
                await self.emit_clear_highlight(
                    "verify_completion_or_replan",
                    obs.screenVersion,
                    guidance_msg.guidanceRev,
                )
                self._last_v2_guidance = guidance_msg
                await self._emit(guidance_msg)
                live_key = (obs.appPackage, obs.screenVersion, intent_text)
                live_sig = (obs.appPackage, intent_text, _semantic_screen_signature(obs))
                now_mono = time.monotonic()
                is_semantic_churn = (
                    not force_refresh
                    and not resumed_after_disconnect
                    and self._last_live_turn_sig == live_sig
                    and (now_mono - self._last_live_turn_at) < _LIVE_TURN_DEDUPE_SECONDS
                )
                if is_semantic_churn:
                    if self._last_live_turn_key != live_key and hasattr(
                        self._adapter, "on_v2_screen_context"
                    ):
                        await self._adapter.on_v2_screen_context(obs)
                else:
                    self._last_live_turn_key = live_key
                    self._last_live_turn_sig = live_sig
                    self._last_live_turn_at = now_mono
                    live_fn_sig = inspect.signature(self._adapter.on_v2_live_turn)
                    live_kwargs = {
                        "obs": obs,
                        "intent_text": intent_text,
                        "locale": self.domain.locale,
                        "guidance_rev": guidance_msg.guidanceRev,
                    }
                    if "resumed_after_disconnect" in live_fn_sig.parameters:
                        live_kwargs["resumed_after_disconnect"] = resumed_after_disconnect
                    await self._adapter.on_v2_live_turn(**live_kwargs)
                    self._last_sent_live_context_ver = obs.screenVersion
                await self._transition_phase(
                    SessionPhase.PROCESSING, "awaiting_live_completion_check", emit_wire=True
                )
                return guidance_msg, False

            self._last_guide_target_sig = guide_target_sig
            outcome = await self.request_v2_highlight(
                element_id=guidance_msg.targetElementId,
                screen_version=obs.screenVersion,
                guidance_rev=guidance_msg.guidanceRev,
                cue_label=(guidance_msg.cueLabel or "Tap here")[:64],
                source_obs=obs,
            )
            if outcome.rendered and self._adapter is not None and hasattr(self._adapter, "_last_rendered_highlight"):
                self._adapter._last_rendered_highlight = (  # type: ignore[attr-defined]
                    obs.screenVersion,
                    self.domain.goal_rev,
                    guidance_msg.targetElementId,
                )
            guidance_msg = guidance_msg.model_copy(
                update={"highlightRendered": outcome.rendered}
            )
            self._last_v2_guidance = guidance_msg
        elif guidance_msg.targetElementId is None:
            await self.emit_clear_highlight(
                "no_target", obs.screenVersion, guidance_msg.guidanceRev
            )

        guide_cat = (
            NarrationCategory.CLARIFICATION
            if guidance_msg.clarificationNeeded
            else (
                NarrationCategory.SAFETY_WARNING
                if guidance_msg.safetyClassification == "caution"
                else NarrationCategory.GUIDE_STEP
            )
        )
        target_identity = (
            f"{obs.appPackage}:{guidance_msg.targetElementId}"
            if guidance_msg.targetElementId
            else None
        )
        now_mono = time.monotonic()
        sem_allow = self.deduplicator.should_emit(
            guidance_msg.spokenInstruction,
            target_identity=target_identity,
            category=guide_cat,
            is_explicit_repeat=(is_explicit_repeat or force_refresh),
            now_mono=now_mono,
        )
        highlight_state_changed = (
            prev_guidance_at_entry is None
            or prev_guidance_at_entry.highlightRendered != guidance_msg.highlightRendered
            or prev_guidance_at_entry.targetElementId != guidance_msg.targetElementId
        )
        is_duplicate_guidance_emit = (
            not force_refresh
            and not is_explicit_repeat
            and not sem_allow
            and not highlight_state_changed
        )
        if not is_duplicate_guidance_emit:
            await self._emit(guidance_msg)

        if (
            guidance_msg.targetElementId is None
            and not suppress_live_prompt
            and self._adapter is not None
            and self._adapter.mode == "gemini_live"
            and hasattr(self._adapter, "on_v2_live_turn")
        ):
            live_key = (obs.appPackage, obs.screenVersion, intent_text)
            live_sig = (obs.appPackage, intent_text, _semantic_screen_signature(obs))
            now_mono = time.monotonic()
            is_semantic_churn = (
                not force_refresh
                and not resumed_after_disconnect
                and self._last_live_turn_sig == live_sig
                and (now_mono - self._last_live_turn_at) < _LIVE_TURN_DEDUPE_SECONDS
            )
            if is_semantic_churn:
                if self._last_live_turn_key != live_key and hasattr(
                    self._adapter, "on_v2_screen_context"
                ):
                    await self._adapter.on_v2_screen_context(obs)
            elif force_refresh or resumed_after_disconnect or self._last_live_turn_key != live_key:
                self._last_live_turn_key = live_key
                self._last_live_turn_sig = live_sig
                self._last_live_turn_at = now_mono
                live_fn_sig = inspect.signature(self._adapter.on_v2_live_turn)
                live_kwargs = {
                    "obs": obs,
                    "intent_text": intent_text,
                    "locale": self.domain.locale,
                    "guidance_rev": guidance_msg.guidanceRev,
                }
                if "resumed_after_disconnect" in live_fn_sig.parameters:
                    live_kwargs["resumed_after_disconnect"] = resumed_after_disconnect
                await self._adapter.on_v2_live_turn(**live_kwargs)
                self._last_sent_live_context_ver = obs.screenVersion
            if not is_duplicate_guidance_emit:
                self.deduplicator.record_emitted(
                    guidance_msg.spokenInstruction,
                    target_identity=target_identity,
                    category=guide_cat,
                    pending_clarification=(
                        guidance_msg.clarificationQuestion
                        if guidance_msg.clarificationNeeded
                        else None
                    ),
                    turn_id=str(req_seq),
                    now_mono=now_mono,
                )
            await self._transition_phase(
                SessionPhase.PROCESSING, "awaiting_live_model", emit_wire=True
            )
            return guidance_msg, False

        spoken_key = (
            obs.appPackage,
            guidance_msg.targetElementId,
            guidance_msg.recommendedAction,
            guidance_msg.spokenInstruction,
        )
        now_mono = time.monotonic()
        is_duplicate_speech = (
            not force_refresh
            and not is_explicit_repeat
            and self._last_spoken_v2_key == spoken_key
            and (now_mono - self._last_spoken_v2_at) < 8.0
        )
        turn_key = (goal_rev, obs.screenVersion, req_seq)
        owner_ok = True
        if not is_explicit_repeat and not force_refresh:
            owner_ok = self.turn_guard.claim_turn(turn_key, "deterministic")
        if not is_duplicate_speech and sem_allow and owner_ok:
            self._last_spoken_v2_key = spoken_key
            self._last_spoken_v2_at = now_mono
            self.deduplicator.record_emitted(
                guidance_msg.spokenInstruction,
                target_identity=target_identity,
                category=guide_cat,
                pending_clarification=(
                    guidance_msg.clarificationQuestion
                    if guidance_msg.clarificationNeeded
                    else None
                ),
                turn_id=str(req_seq),
                now_mono=now_mono,
            )
            if suppress_live_prompt or not wants_highlight:
                await self._sync_live_screen_context(obs)
            if (
                not suppress_live_prompt
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_guidance")
            ):
                guide_req = self.build_narration_request(
                    text=guidance_msg.spokenInstruction,
                    category=guide_cat,
                    expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                    priority=(
                        NarrationPriority.HIGH
                        if (is_explicit_repeat or guide_cat == NarrationCategory.SAFETY_WARNING)
                        else NarrationPriority.NORMAL
                    ),
                    screen_revision=obs.screenVersion,
                    is_explicit_repeat=is_explicit_repeat,
                )
                await self._call_adapter_v2_guidance(
                    guidance_msg,
                    completed=False,
                    narration_req=guide_req,
                    rephrase=rephrase,
                )
        else:
            await self._sync_live_screen_context(obs)

        if self.execution_mode == "guide" and self.latest_intent is not None:
            self._schedule_guide_inactivity_checkin(obs, guidance_msg)

        await self._transition_phase(
            SessionPhase.SPEAKING, "guidance_emitted", emit_wire=True
        )
        await self._transition_phase(
            SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
        )
        return guidance_msg, False

    async def _narrate_auto_step(
        self,
        guidance_msg: AgentGuidanceMessage,
        *,
        completed: bool = False,
        auto_executed: bool = False,
        force: bool = False,
        category: NarrationCategory | None = None,
        expiry_policy: ExpiryPolicy | None = None,
        priority: NarrationPriority = NarrationPriority.NORMAL,
        action_id: str | None = None,
        narration_req: NarrationRequest | None = None,
    ) -> None:
        if (
            self._adapter is None
            or self._adapter.mode != "gemini_live"
            or not hasattr(self._adapter, "on_v2_guidance")
        ):
            return
        resolved_cat = category or (
            NarrationCategory.VERIFIED_COMPLETION
            if completed
            else NarrationCategory.PROGRESS_UPDATE
        )
        resolved_policy = expiry_policy or (
            ExpiryPolicy.ON_GOAL_CHANGE
            if completed
            else (
                ExpiryPolicy.ON_ACTION_COMPLETE
                if action_id is not None
                else ExpiryPolicy.ON_SCREEN_CHANGE
            )
        )
        req = narration_req or self.build_narration_request(
            text=guidance_msg.spokenInstruction,
            category=resolved_cat,
            expiry_policy=resolved_policy,
            priority=NarrationPriority.HIGH if completed else priority,
            action_id=action_id,
            screen_revision=guidance_msg.screenVersion,
            expected_task_state="auto",
        )
        relevant, _reason = self.narration.is_still_relevant(
            req, self.get_narration_live_state()
        )
        if not relevant:
            self.narration.record_cancelled(1)
            return
        now = time.monotonic()
        if not force and not completed and (now - self._last_auto_narration_at) < 1.2:
            return
        self._last_auto_narration_at = now
        await self._call_adapter_v2_guidance(
            guidance_msg,
            completed=completed,
            auto_executed=auto_executed,
            narration_req=req,
        )

    async def _run_structured_auto_step(
        self,
        obs: ScreenObservationMessage,
        active_intent_obj: TaskIntentMessage,
        *,
        force_refresh: bool = False,
        loop_retried: bool = False,
        loop_warning: str | None = None,
    ) -> tuple[AgentGuidanceMessage | None, bool] | None:
        _ = force_refresh
        planner = self._ensure_auto_planner()
        if planner is None:
            return None
        intent_text = active_intent_obj.intentText
        await self._transition_phase(
            SessionPhase.PROCESSING, "planning_auto_step", emit_wire=True
        )
        await self.emit_state("thinking")
        await self._sync_live_screen_context(obs)

        t0 = time.perf_counter()
        session_gen = self._session_generation
        goal_rev = self.domain.goal_rev
        req_seq = self._next_planner_request_seq()

        async def _call_planner() -> AutoPlanStep:
            async_fn = getattr(planner, "aplan_next_step", None)
            fn = async_fn if inspect.iscoroutinefunction(async_fn) else planner.plan_next_step
            kwargs = {
                "obs": obs,
                "goal": intent_text,
                "locale": self.domain.locale,
                "action_history": list(self._auto_action_history),
                "subgoals_done": list(self._auto_subgoals_done),
                "remaining_subgoals": list(self._auto_remaining_subgoals),
                "loop_warning": loop_warning,
            }
            if (
                self._settings.enable_task_state_manager
                and "task_state_context" in inspect.signature(fn).parameters
            ):
                kwargs["task_state_context"] = self.task_state.to_planner_context()
            if inspect.iscoroutinefunction(fn):
                return await fn(**kwargs)
            return await asyncio.to_thread(fn, **kwargs)

        self._cancel_auto_planner_task()
        plan_task: asyncio.Task[AutoPlanStep] = asyncio.create_task(
            _call_planner(), name=f"auto-plan-{self.session_id}"
        )
        self._auto_planner_task = plan_task
        try:
            plan = await asyncio.wait_for(plan_task, timeout=10.0)
        except asyncio.CancelledError:
            return None, False
        except Exception as exc:
            logger.warning(
                "session=%s auto_plan_error type=%s",
                self.session_id,
                type(exc).__name__,
            )
            return None
        finally:
            if self._auto_planner_task is plan_task:
                self._auto_planner_task = None

        # Abort cleanly if cancelled, handed off, paused, stale, or out of order mid-call.
        if (
            self.paused
            or self.execution_mode != "auto"
            or self.latest_intent is not active_intent_obj
            or not self._validate_and_accept_response(
                session_gen=session_gen,
                req_seq=req_seq,
                obs_version=obs.screenVersion,
                goal_rev=goal_rev,
            )
        ):
            return None, False

        latency_ms = (time.perf_counter() - t0) * 1000.0
        self._diag_last_planner_latency_ms = latency_ms
        self.latency_tracker.record("planner_inference_ms", latency_ms)
        self.turn_guard.claim_turn(
            (goal_rev, obs.screenVersion, req_seq), "auto_planner"
        )
        logger.info(
            "session=%s auto_plan ver=%d action=%s target=%s done=%d rem=%d ms=%.0f",
            self.session_id,
            obs.screenVersion,
            plan.action,
            plan.target_element_id or plan.app_name,
            len(plan.subgoals_done),
            len(plan.remaining_subgoals),
            latency_ms,
        )
        self._auto_subgoals_done = list(plan.subgoals_done[:10])
        self._auto_remaining_subgoals = list(plan.remaining_subgoals[:10])
        self._v2_step_count += 1
        self._v2_guidance_rev += 1
        self._routing_levels_used.append(1)
        self.metrics.record_routing(1, latency_ms, 0.00015)

        narration = (plan.spoken_narration or "").strip()

        def _make_guidance(
            *,
            rec_action: str,
            spoken: str,
            target_id: str | None = None,
            safety: Literal["safe", "caution", "privacy_blocked"] = "safe",
            clarify: bool = False,
            highlight_rendered: bool = False,
        ) -> AgentGuidanceMessage:
            return AgentGuidanceMessage(
                currentGoal=intent_text[:400],
                screenInterpretation=(
                    f"{obs.appLabel or obs.appPackage}: "
                    f"{', '.join(plan.remaining_subgoals[:2]) or 'checking screen'}"
                )[:400],
                recommendedAction=rec_action[:400],
                targetElementId=target_id,
                supportingEvidence=[e[:200] for e in plan.evidence[:12]],
                expectedNextState=(
                    plan.remaining_subgoals[0][:200]
                    if plan.remaining_subgoals
                    else "Screen updates"
                ),
                verificationCriteria="Updated screen state confirms step",
                clarificationNeeded=clarify,
                clarificationQuestion=(spoken[:400] if clarify else None),
                spokenInstruction=spoken[:400],
                safetyClassification=safety,
                screenVersion=obs.screenVersion,
                guidanceRev=self._v2_guidance_rev,
                routingLevel=1,
                playbackGen=self.playback_gen,
                cueLabel=plan.cue_label[:64] if plan.cue_label else None,
                highlightRendered=highlight_rendered,
            )

        # Completion requires concrete evidence + independent TaskStateManager gate.
        if plan.action == "complete":
            if _is_loading_or_splash_screen(obs):
                wait_msg = _make_guidance(
                    rec_action="wait",
                    spoken="",
                )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER,
                    "waiting_app_load",
                    emit_wire=True,
                )
                return wait_msg, False
            if self._settings.enable_task_state_manager:
                can_done, missing_reqs = self.task_state.can_complete(
                    obs_evidence=plan.evidence
                )
                if not can_done:
                    if not loop_retried:
                        return await self._run_structured_auto_step(
                            obs,
                            active_intent_obj,
                            loop_retried=True,
                            loop_warning=(
                                "Cannot complete yet; unmet mandatory requirements: "
                                + ", ".join(missing_reqs[:4])
                            ),
                        )
                    msg = _make_guidance(
                        rec_action="Clarify completion",
                        spoken=(
                            "I still need to finish: "
                            + ", ".join(missing_reqs[:2])
                            + ". Could you confirm what you see on screen?"
                        ),
                        clarify=True,
                    )
                    self._last_v2_guidance = msg
                    await self._emit(msg)
                    await self._narrate_auto_step(
                        msg,
                        force=True,
                        category=NarrationCategory.CLARIFICATION,
                        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                        priority=NarrationPriority.HIGH,
                    )
                    await self._transition_phase(
                        SessionPhase.WAITING_FOR_USER,
                        "awaiting_user_action",
                        emit_wire=True,
                    )
                    return msg, False
            if not plan.evidence:
                msg = _make_guidance(
                    rec_action="Clarify completion",
                    spoken="I am double-checking the screen before saying it is done. Could you confirm what you see?",
                    clarify=True,
                )
                self._last_v2_guidance = msg
                await self._emit(msg)
                await self._narrate_auto_step(
                    msg,
                    force=True,
                    category=NarrationCategory.CLARIFICATION,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.HIGH,
                )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
                )
                return msg, False
            summary = narration or "All requested details are ready on screen."
            offer_txt = (plan.offer_prompt or "").strip()
            spoken_completion = (
                summary
                if not offer_txt or offer_txt.lower() in summary.lower()
                else f"{summary} {offer_txt}".strip()
            )
            msg = _make_guidance(rec_action="complete", spoken=spoken_completion)
            self._last_v2_guidance = msg
            await self._emit(msg)
            await self.complete_v2_task(
                summary,
                plan.evidence,
                suggested_next_step=plan.suggested_next_step,
                offer_prompt=plan.offer_prompt,
            )
            await self._narrate_auto_step(
                msg,
                completed=True,
                force=True,
                category=NarrationCategory.VERIFIED_COMPLETION,
                expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                priority=NarrationPriority.HIGH,
            )
            await self._transition_phase(
                SessionPhase.CONNECTED, "task_completed", emit_wire=True
            )
            return msg, True

        if plan.action in ("clarify", "wait"):
            spoken = narration or (
                "Waiting a moment for the screen to update."
                if plan.action == "wait"
                else "Could you confirm what you would like me to do next?"
            )
            msg = _make_guidance(
                rec_action=plan.action,
                spoken=spoken,
                clarify=(plan.action == "clarify"),
            )
            self._last_v2_guidance = msg
            await self._emit(msg)
            wait_cat = (
                NarrationCategory.CLARIFICATION
                if plan.action == "clarify"
                else NarrationCategory.PROGRESS_UPDATE
            )
            await self._narrate_auto_step(
                msg,
                force=(plan.action == "clarify"),
                category=wait_cat,
                expiry_policy=(
                    ExpiryPolicy.ON_GOAL_CHANGE
                    if plan.action == "clarify"
                    else ExpiryPolicy.ON_SCREEN_CHANGE
                ),
                priority=(
                    NarrationPriority.HIGH
                    if plan.action == "clarify"
                    else NarrationPriority.LOW
                ),
            )
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
            )
            return msg, False

        # Safety & grounding gate before dispatching any action.
        target_label: str | None = None
        if plan.action in ("tap", "long_press", "type_text", "adjust_slider"):
            el = next(
                (item for item in obs.elements if item.id == plan.target_element_id),
                None,
            )
            if el is None or not el.visible or not el.enabled or el.sensitiveRedacted:
                if not loop_retried:
                    return await self._run_structured_auto_step(
                        obs,
                        active_intent_obj,
                        loop_retried=True,
                        loop_warning=(
                            f"Element '{plan.target_element_id}' is missing, hidden, or disabled. "
                            "Pick an exact visible, enabled element ID from els."
                        ),
                    )
                msg = _make_guidance(
                    rec_action="clarify",
                    spoken="I could not find that control safely on screen. Which button should I tap?",
                    clarify=True,
                )
                self._last_v2_guidance = msg
                await self._emit(msg)
                await self._narrate_auto_step(
                    msg,
                    force=True,
                    category=NarrationCategory.CLARIFICATION,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.HIGH,
                )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
                )
                return msg, False

            target_label = (el.text or el.contentDescription or el.id)[:64]
            try:
                from app.agent.grounding import (
                    is_caution_element,
                    should_block_start_navigation,
                )

                is_blocked = is_caution_element(el) or should_block_start_navigation(
                    el, intent_text
                )
            except Exception as exc:
                await self._fail_closed_policy_error(exc)
                return None, False

            if is_blocked:
                caution_spoken = narration or (
                    f"I paused before tapping {target_label} so you can review and tap it yourself."
                )
                msg = _make_guidance(
                    rec_action="caution_confirm",
                    spoken=caution_spoken,
                    target_id=el.id,
                    safety="caution",
                    clarify=True,
                )
                self._last_v2_guidance = msg
                await self._emit(msg)
                await self._narrate_auto_step(
                    msg,
                    force=True,
                    category=NarrationCategory.SAFETY_WARNING,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.CRITICAL,
                )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER, "caution_confirmation_required", emit_wire=True
                )
                return msg, False

        # Anti-loop guard on identical unchanged screens.
        sig_key = (
            _semantic_screen_signature(obs),
            plan.action,
            plan.target_element_id,
            (plan.text or "").strip().lower(),
            (plan.app_name or "").strip().lower(),
        )
        if sig_key in self._auto_loop_signatures:
            if not loop_retried:
                return await self._run_structured_auto_step(
                    obs,
                    active_intent_obj,
                    loop_retried=True,
                    loop_warning=(
                        "That exact action already ran on this unchanged screen; "
                        "choose a different visible element, scroll, navigate back, or return complete/clarify."
                    ),
                )
            msg = _make_guidance(
                rec_action="clarify",
                spoken=(
                    "I got stuck here. You can take over, switch to Guide Me, "
                    "or tap Get Help to reach someone you trust."
                ),
                clarify=True,
            )
            self._last_v2_guidance = msg
            await self._emit(msg)
            await self._narrate_auto_step(
                msg,
                force=True,
                category=NarrationCategory.HUMAN_INTERVENTION,
                expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                priority=NarrationPriority.CRITICAL,
            )
            await self.handoff_auto_to_guide("auto_loop_stopped")
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "auto_loop_stopped", emit_wire=True
            )
            return msg, False
        if len(self._auto_loop_signatures) >= 256:
            # Keep memory bounded during long-running 30+ min workflows.
            keep = list(self._auto_loop_signatures)[-128:]
            self._auto_loop_signatures = set(keep)
        self._auto_loop_signatures.add(sig_key)

        # Classify narration and prepare milestone speech concurrently with action execution:
        # - Milestone narration (when enabled) groups rapid gestures and speaks key transitions.
        # - Otherwise routine intermediate Auto actions stay silent; first step emits INITIAL_ACK.
        step_action_id = f"auto_v{obs.screenVersion}_{self._v2_step_count}"
        milestone_text: str | None = None
        if self._settings.enable_step_narration and self._settings.enable_milestone_narration:
            milestone_text, next_group = self.narration.build_milestone_narration(
                plan.action,
                app_name=plan.app_name,
                text=plan.text,
                target_label=target_label,
                cue_label=plan.cue_label,
                prev_milestone_group=self._last_milestone_group,
                locale=self.domain.locale,
            )
            self._last_milestone_group = next_group
        if (
            not milestone_text
            and self._settings.enable_step_narration
            and narration
            and plan.action in ("open_app", "tap", "type_text", "adjust_slider")
        ):
            milestone_text = narration
        now_nar_mono = time.monotonic()
        is_first_step_for_goal = (
            self._auto_initial_ack_sent_goal_rev != self.domain.goal_rev
        )
        if (
            milestone_text
            and not is_first_step_for_goal
            and (now_nar_mono - self._last_auto_narration_at) < 1.8
        ):
            milestone_text = None

        progress_req: NarrationRequest | None = None
        narration_dispatched_ms: float | None = None
        narration_task: asyncio.Task[None] | None = None
        if milestone_text:
            self._auto_initial_ack_sent_goal_rev = self.domain.goal_rev
            m_guidance = _make_guidance(
                rec_action=plan.action,
                spoken=milestone_text,
                target_id=plan.target_element_id,
                highlight_rendered=False,
            )
            progress_req = self.build_narration_request(
                text=milestone_text,
                category=NarrationCategory.MILESTONE_UPDATE,
                expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
                priority=NarrationPriority.NORMAL,
                action_id=step_action_id,
                screen_revision=obs.screenVersion,
                expected_task_state="auto",
                ttl_seconds=6.0,
            )
            narration_dispatched_ms = time.monotonic() * 1000.0
            narration_task = asyncio.create_task(
                self._narrate_auto_step(
                    m_guidance,
                    auto_executed=False,
                    force=True,
                    category=NarrationCategory.MILESTONE_UPDATE,
                    expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
                    priority=NarrationPriority.NORMAL,
                    action_id=step_action_id,
                    narration_req=progress_req,
                ),
                name=f"auto-narrate-{step_action_id}",
            )
        else:
            step_category = self.narration.classify_auto_step(
                plan.action,
                is_first_step_for_goal=is_first_step_for_goal,
            )
            if step_category == NarrationCategory.INITIAL_ACK:
                self._auto_initial_ack_sent_goal_rev = self.domain.goal_rev
                ack_text = "Sure, I'll take care of that."
                ack_guidance = _make_guidance(
                    rec_action=plan.action,
                    spoken=ack_text,
                    target_id=plan.target_element_id,
                    highlight_rendered=False,
                )
                progress_req = self.build_narration_request(
                    text=ack_text,
                    category=NarrationCategory.INITIAL_ACK,
                    expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
                    priority=NarrationPriority.LOW,
                    action_id=step_action_id,
                    screen_revision=obs.screenVersion,
                    expected_task_state="auto",
                    ttl_seconds=6.0,
                )
                narration_dispatched_ms = time.monotonic() * 1000.0
                narration_task = asyncio.create_task(
                    self._narrate_auto_step(
                        ack_guidance,
                        auto_executed=False,
                        force=True,
                        category=NarrationCategory.INITIAL_ACK,
                        expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
                        priority=NarrationPriority.LOW,
                        action_id=step_action_id,
                        narration_req=progress_req,
                    ),
                    name=f"auto-ack-{step_action_id}",
                )

        action_t0_ms = time.monotonic() * 1000.0
        outcome = await self.request_v2_action(
            action=plan.action,
            target_element_id=plan.target_element_id,
            text=plan.text,
            app_name=plan.app_name,
            submit=plan.submit,
            slider_percent=plan.slider_percent,
            screen_version=obs.screenVersion,
            guidance_rev=self._v2_guidance_rev,
            cue_label=(plan.cue_label or "Working…")[:64],
            source_obs=obs,
        )
        action_done_ms = time.monotonic() * 1000.0
        self._diag_last_action_exec_ms = max(0.0, action_done_ms - action_t0_ms)
        if narration_dispatched_ms is not None:
            self._diag_last_narration_to_action_skew_ms = (
                action_done_ms - narration_dispatched_ms
            )
        if narration_task is not None and not narration_task.done():
            await narration_task

        if self._settings.enable_task_state_manager:
            self.task_state.record_execution(
                action_id=step_action_id,
                action=plan.action,
                target_id=plan.target_element_id,
                screen_version=obs.screenVersion,
                executed=outcome.executed,
                reason=outcome.reason,
                app_name=plan.app_name,
                text=plan.text,
            )
        self._auto_action_history.append(
            ActionHistoryItem(
                screen_version=obs.screenVersion,
                app_label=obs.appLabel or obs.appPackage,
                action=plan.action,
                target_id=plan.target_element_id,
                target_label=target_label,
                text=plan.text,
                app_name=plan.app_name,
                executed=outcome.executed,
                reason=outcome.reason,
            )
        )
        if len(self._auto_action_history) > 20:
            self._auto_action_history = self._auto_action_history[-20:]

        # NEVER fall back to raw plan.cue_label when outcome.executed is True!
        # If an action finished before milestone progress speech began, cancel stale
        # progress narration and emit concise ACTION_RESULT only when meaningful.
        result_narration_req: NarrationRequest | None = None
        if outcome.executed:
            self.record_completed_action(step_action_id)
            spoken = ""
            if (
                progress_req is not None
                and progress_req.category == NarrationCategory.MILESTONE_UPDATE
                and progress_req.narration_id not in self._diag_emitted_audio_narration_ids
            ):
                await self._cancel_adapter_narrations(
                    "action_completed_before_speech",
                    preserve_categories=PRESERVED_ON_SCREEN_CHANGE_CATEGORIES,
                )
                if self._settings.enable_step_narration:
                    result_text = build_action_result_narration(
                        plan.action,
                        executed=True,
                        app_name=plan.app_name,
                        target_label=target_label,
                        locale=self.domain.locale,
                    )
                    if result_text:
                        spoken = result_text
                        result_narration_req = self.build_narration_request(
                            text=result_text,
                            category=NarrationCategory.ACTION_RESULT,
                            expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
                            priority=NarrationPriority.NORMAL,
                            action_id=step_action_id,
                            screen_revision=obs.screenVersion,
                            expected_task_state="auto",
                            ttl_seconds=6.0,
                        )
        else:
            err_text = build_action_result_narration(
                plan.action,
                executed=False,
                app_name=plan.app_name,
                target_label=target_label or plan.cue_label,
                locale=self.domain.locale,
            )
            spoken = err_text or f"Could not complete {plan.cue_label}."

        msg = _make_guidance(
            rec_action=plan.action,
            spoken=spoken,
            target_id=plan.target_element_id,
            highlight_rendered=outcome.executed,
        )
        self._last_v2_guidance = msg
        await self._emit(msg)
        if outcome.executed and result_narration_req is not None:
            await self._narrate_auto_step(
                msg,
                auto_executed=True,
                force=True,
                category=NarrationCategory.ACTION_RESULT,
                expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
                priority=NarrationPriority.NORMAL,
                action_id=step_action_id,
                narration_req=result_narration_req,
            )
        elif not outcome.executed:
            await self._narrate_auto_step(
                msg,
                auto_executed=False,
                force=True,
                category=NarrationCategory.ERROR_RECOVERY,
                expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                priority=NarrationPriority.HIGH,
            )

        # Immediate bounded replan on recoverable execution failures.
        if (
            not outcome.executed
            and outcome.reason
            in (
                "app_not_found",
                "type_failed",
                "tap_failed",
                "stale_screen_version",
                "element_not_found",
                "ambiguous_target",
            )
            and self.execution_mode == "auto"
            and self.latest_intent is active_intent_obj
            and not self.paused
            and not self.stopped
            and not self.privacy_active
        ):
            if outcome.reason in ("element_not_found", "stale_screen_version"):
                await self._wait_for_fresh_observation(
                    obs.screenVersion, timeout_s=0.22
                )
            last_ver, retries = self._auto_failed_replans_on_ver
            curr_ver = (
                self.latest_v2_obs.screenVersion
                if self.latest_v2_obs is not None
                else obs.screenVersion
            )
            retries = retries + 1 if last_ver == curr_ver else 1
            self._auto_failed_replans_on_ver = (curr_ver, retries)
            if retries <= 2 and self.latest_v2_obs is not None:
                self._diag_recovery_attempts += 1
                replanned = await self._run_structured_auto_step(
                    self.latest_v2_obs,
                    active_intent_obj,
                    loop_retried=True,
                )
                if replanned is not None:
                    return replanned
            elif retries > 2:
                help_msg = _make_guidance(
                    rec_action="clarify",
                    spoken=(
                        "I got stuck here. You can take over, switch to Guide Me, "
                        "or tap Get Help to reach someone you trust."
                    ),
                    clarify=True,
                )
                self._last_v2_guidance = help_msg
                await self._emit(help_msg)
                await self._narrate_auto_step(
                    help_msg,
                    force=True,
                    category=NarrationCategory.HUMAN_INTERVENTION,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.CRITICAL,
                )
                await self.handoff_auto_to_guide("auto_repeated_failure")
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER, "human_intervention_offered", emit_wire=True
                )
                return help_msg, False

        await self._transition_phase(
            SessionPhase.PROCESSING if outcome.executed else SessionPhase.WAITING_FOR_USER,
            "awaiting_post_action_screen" if outcome.executed else "action_failed",
            emit_wire=True,
        )
        return msg, False

    async def _run_structured_guide_step(
        self,
        obs: ScreenObservationMessage,
        active_intent_obj: TaskIntentMessage,
        *,
        force_refresh: bool = False,
        is_explicit_repeat: bool = False,
        rephrase: bool = False,
        loop_retried: bool = False,
        loop_warning: str | None = None,
    ) -> tuple[AgentGuidanceMessage | None, bool] | None:
        planner = self._ensure_guide_planner()
        if planner is None:
            return None
        intent_text = active_intent_obj.intentText
        await self._transition_phase(
            SessionPhase.PROCESSING, "planning_guide_step", emit_wire=True
        )
        await self.emit_state("thinking")
        await self._sync_live_screen_context(obs)

        t0 = time.perf_counter()
        session_gen = self._session_generation
        goal_rev = self.domain.goal_rev
        req_seq = self._next_planner_request_seq()

        async def _call_planner() -> AutoPlanStep:
            aplan_guide = getattr(planner, "aplan_guide_step", None)
            plan_guide = getattr(planner, "plan_guide_step", None)
            aplan_next = getattr(planner, "aplan_next_step", None)
            if inspect.iscoroutinefunction(aplan_guide):
                fn = aplan_guide
            elif plan_guide is not None:
                fn = plan_guide
            elif inspect.iscoroutinefunction(aplan_next):
                fn = aplan_next
            else:
                fn = planner.plan_next_step
            kwargs = {
                "obs": obs,
                "goal": intent_text,
                "locale": self.domain.locale,
                "action_history": list(self._auto_action_history),
                "subgoals_done": list(self._auto_subgoals_done),
                "remaining_subgoals": list(self._auto_remaining_subgoals),
                "loop_warning": loop_warning,
            }
            if (
                self._settings.enable_task_state_manager
                and "task_state_context" in inspect.signature(fn).parameters
            ):
                kwargs["task_state_context"] = self.task_state.to_planner_context()
            if inspect.iscoroutinefunction(fn):
                return await fn(**kwargs)
            return await asyncio.to_thread(fn, **kwargs)

        self._cancel_auto_planner_task()
        plan_task: asyncio.Task[AutoPlanStep] = asyncio.create_task(
            _call_planner(), name=f"guide-plan-{self.session_id}"
        )
        self._auto_planner_task = plan_task
        try:
            plan = await asyncio.wait_for(plan_task, timeout=10.0)
        except asyncio.CancelledError:
            return None, False
        except Exception as exc:
            logger.warning(
                "session=%s guide_plan_error type=%s",
                self.session_id,
                type(exc).__name__,
            )
            return None
        finally:
            if self._auto_planner_task is plan_task:
                self._auto_planner_task = None

        if (
            self.paused
            or self.execution_mode != "guide"
            or self.latest_intent is not active_intent_obj
            or not self._validate_and_accept_response(
                session_gen=session_gen,
                req_seq=req_seq,
                obs_version=obs.screenVersion,
                goal_rev=goal_rev,
            )
        ):
            return None, False

        latency_ms = (time.perf_counter() - t0) * 1000.0
        self._diag_last_planner_latency_ms = latency_ms
        logger.info(
            "session=%s guide_plan ver=%d action=%s target=%s ms=%.0f",
            self.session_id,
            obs.screenVersion,
            plan.action,
            plan.target_element_id or plan.app_name,
            latency_ms,
        )
        self._auto_subgoals_done = list(plan.subgoals_done[:10])
        self._auto_remaining_subgoals = list(plan.remaining_subgoals[:10])
        self._v2_step_count += 1
        self._v2_guidance_rev += 1
        self._routing_levels_used.append(1)
        self.metrics.record_routing(1, latency_ms, 0.00015)

        def _make_guide_msg(
            *,
            rec_action: str,
            spoken: str,
            target_id: str | None = None,
            cue: str | None = None,
            safety: Literal["safe", "caution", "privacy_blocked"] = "safe",
            clarify: bool = False,
            highlight_rendered: bool = False,
        ) -> AgentGuidanceMessage:
            return AgentGuidanceMessage(
                currentGoal=intent_text[:400],
                screenInterpretation=(
                    f"{obs.appLabel or obs.appPackage}: "
                    f"{', '.join(plan.remaining_subgoals[:2]) or 'guiding step'}"
                )[:400],
                recommendedAction=rec_action[:400],
                targetElementId=target_id,
                supportingEvidence=[e[:200] for e in plan.evidence[:12]],
                expectedNextState=(
                    plan.remaining_subgoals[0][:200]
                    if plan.remaining_subgoals
                    else "User taps highlighted control"
                ),
                verificationCriteria="Updated screen state confirms step",
                clarificationNeeded=clarify,
                clarificationQuestion=(spoken[:400] if clarify else None),
                spokenInstruction=(spoken or cue or "Tap the highlighted control.")[:400],
                safetyClassification=safety,
                screenVersion=obs.screenVersion,
                guidanceRev=self._v2_guidance_rev,
                routingLevel=1,
                playbackGen=self.playback_gen,
                cueLabel=(cue[:64] if cue else None),
                highlightRendered=highlight_rendered,
            )

        # Completion requires concrete evidence + independent TaskStateManager gate.
        if plan.action == "complete":
            if _is_loading_or_splash_screen(obs):
                wait_msg = _make_guide_msg(
                    rec_action="wait",
                    spoken="Opening the app.",
                )
                self._active_guide_highlight = None
                await self.emit_clear_highlight(
                    "no_target", obs.screenVersion, wait_msg.guidanceRev
                )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER,
                    "waiting_app_load",
                    emit_wire=True,
                )
                return wait_msg, False
            if self._settings.enable_task_state_manager:
                can_done, missing_reqs = self.task_state.can_complete(
                    obs_evidence=plan.evidence
                )
                if not can_done:
                    if not loop_retried:
                        return await self._run_structured_guide_step(
                            obs,
                            active_intent_obj,
                            force_refresh=force_refresh,
                            is_explicit_repeat=is_explicit_repeat,
                            rephrase=rephrase,
                            loop_retried=True,
                            loop_warning=(
                                "Cannot complete yet; unmet mandatory requirements: "
                                + ", ".join(missing_reqs[:4])
                            ),
                        )
                    clarify_spoken = (
                        "I still need to finish: "
                        + ", ".join(missing_reqs[:2])
                        + ". Could you confirm what you see on screen?"
                    )
                    msg = _make_guide_msg(
                        rec_action="clarify", spoken=clarify_spoken, clarify=True
                    )
                    self._active_guide_highlight = None
                    self._last_v2_guidance = msg
                    await self.emit_clear_highlight(
                        "no_target", obs.screenVersion, msg.guidanceRev
                    )
                    await self._emit(msg)
                    await self._transition_phase(
                        SessionPhase.WAITING_FOR_USER,
                        "awaiting_user_action",
                        emit_wire=True,
                    )
                    return msg, False
            if plan.evidence:
                summary = (plan.spoken_narration or "All requested details are ready on screen.").strip()
                offer_txt = (plan.offer_prompt or "").strip()
                spoken_completion = (
                    summary
                    if not offer_txt or offer_txt.lower() in summary.lower()
                    else f"{summary} {offer_txt}".strip()
                )
                msg = _make_guide_msg(rec_action="complete", spoken=spoken_completion, cue=None)
                self._active_guide_highlight = None
                self._last_v2_guidance = msg
                await self.emit_clear_highlight(
                    "task_completed", obs.screenVersion, msg.guidanceRev
                )
                await self._emit(msg)
                await self.complete_v2_task(
                    summary,
                    plan.evidence,
                    suggested_next_step=plan.suggested_next_step,
                    offer_prompt=plan.offer_prompt,
                )
                if (
                    self._adapter is not None
                    and self._adapter.mode == "gemini_live"
                    and hasattr(self._adapter, "on_v2_guidance")
                ):
                    comp_req = self.build_narration_request(
                        text=spoken_completion,
                        category=NarrationCategory.VERIFIED_COMPLETION,
                        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                        priority=NarrationPriority.HIGH,
                        screen_revision=obs.screenVersion,
                        expected_task_state="completed",
                    )
                    await self._call_adapter_v2_guidance(
                        msg,
                        completed=True,
                        auto_executed=False,
                        narration_req=comp_req,
                    )
                return msg, True
            clarify_spoken = (
                plan.spoken_narration
                or "I am double-checking the screen before saying it is done. Could you confirm what you see?"
            )
            msg = _make_guide_msg(
                rec_action="clarify", spoken=clarify_spoken, clarify=True
            )
            self._active_guide_highlight = None
            self._last_v2_guidance = msg
            await self.emit_clear_highlight("no_target", obs.screenVersion, msg.guidanceRev)
            await self._emit(msg)
            if (
                self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_guidance")
            ):
                c_req = self.build_narration_request(
                    text=clarify_spoken,
                    category=NarrationCategory.CLARIFICATION,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.HIGH,
                    screen_revision=obs.screenVersion,
                    is_explicit_repeat=(is_explicit_repeat or force_refresh),
                )
                await self._call_adapter_v2_guidance(
                    msg,
                    completed=False,
                    auto_executed=False,
                    narration_req=c_req,
                    rephrase=rephrase,
                )
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
            )
            return msg, False

        # Element-targeted step: VISUAL FIRST, then synchronized AUDIO.
        target_el = (
            next(
                (item for item in obs.elements if item.id == plan.target_element_id),
                None,
            )
            if plan.target_element_id
            else None
        )
        if target_el is not None:
            if not target_el.visible or not target_el.enabled or target_el.sensitiveRedacted:
                if not loop_retried:
                    return await self._run_structured_guide_step(
                        obs,
                        active_intent_obj,
                        force_refresh=force_refresh,
                        is_explicit_repeat=is_explicit_repeat,
                        rephrase=rephrase,
                        loop_retried=True,
                        loop_warning=(
                            f"Element '{plan.target_element_id}' is missing, hidden, or disabled. "
                            "Pick an exact visible, enabled element ID from els."
                        ),
                    )
                target_el = None

        if (
            target_el is None
            and plan.action == "open_app"
            and plan.app_name
            and "launcher" in (obs.appPackage or "").lower()
        ):
            want_app = plan.app_name.strip().lower()
            for candidate in obs.elements:
                if not candidate.visible or not candidate.enabled or candidate.sensitiveRedacted:
                    continue
                cand_label = (
                    (candidate.text or candidate.contentDescription or "")
                    .strip()
                    .lower()
                )
                if cand_label and (
                    cand_label == want_app
                    or want_app in cand_label.split()
                ):
                    target_el = candidate
                    break

        if target_el is not None:
            target_label = (target_el.text or target_el.contentDescription or target_el.id)[:64]
            try:
                from app.agent.grounding import (
                    is_caution_element,
                    should_block_start_navigation,
                )

                is_caution = is_caution_element(target_el) or should_block_start_navigation(
                    target_el, intent_text
                )
            except Exception as exc:
                await self._fail_closed_policy_error(exc)
                return None, False

            if is_caution:
                caution_spoken = (
                    plan.spoken_narration
                    or f"Please review {target_label} carefully and tap it yourself if you want to continue."
                )
                msg = _make_guide_msg(
                    rec_action="caution_confirm",
                    spoken=caution_spoken,
                    target_id=target_el.id,
                    cue=plan.cue_label or target_label,
                    safety="caution",
                    clarify=True,
                    highlight_rendered=False,
                )
                self._active_guide_highlight = None
                self._last_v2_guidance = msg
                await self.emit_clear_highlight(
                    "caution_confirmation_required", obs.screenVersion, msg.guidanceRev
                )
                await self._emit(msg)
                if (
                    self._adapter is not None
                    and self._adapter.mode == "gemini_live"
                    and hasattr(self._adapter, "on_v2_guidance")
                ):
                    warn_req = self.build_narration_request(
                        text=caution_spoken,
                        category=NarrationCategory.SAFETY_WARNING,
                        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                        priority=NarrationPriority.CRITICAL,
                        screen_revision=obs.screenVersion,
                        is_explicit_repeat=(is_explicit_repeat or force_refresh),
                    )
                    await self._call_adapter_v2_guidance(
                        msg,
                        completed=False,
                        auto_executed=False,
                        narration_req=warn_req,
                        rephrase=rephrase,
                    )
                await self._transition_phase(
                    SessionPhase.WAITING_FOR_USER,
                    "caution_confirmation_required",
                    emit_wire=True,
                )
                return msg, False

            cue_text = (plan.cue_label or f"Tap {target_label}")[:64]
            outcome = await self.request_v2_highlight(
                element_id=target_el.id,
                screen_version=obs.screenVersion,
                guidance_rev=self._v2_guidance_rev,
                cue_label=cue_text,
                source_obs=obs,
            )
            if (
                not outcome.rendered
                and outcome.reason == "stale_screen_version"
                and self.latest_v2_obs is not None
                and self.latest_v2_obs.screenVersion > obs.screenVersion
                and not loop_retried
                and not self.paused
                and not self.stopped
                and not self.privacy_active
                and self.latest_intent is active_intent_obj
            ):
                # Screen changed before visual cue rendered: NEVER speak obsolete audio — replan once.
                return await self._run_structured_guide_step(
                    self.latest_v2_obs,
                    active_intent_obj,
                    force_refresh=force_refresh,
                    is_explicit_repeat=is_explicit_repeat,
                    rephrase=rephrase,
                    loop_retried=True,
                )

            if outcome.rendered:
                self._active_guide_highlight = self._make_active_guide_highlight_sig(
                    obs.appPackage, target_el
                )
                if self._adapter is not None and hasattr(
                    self._adapter, "_last_rendered_highlight"
                ):
                    self._adapter._last_rendered_highlight = (  # type: ignore[attr-defined]
                        obs.screenVersion,
                        self.domain.goal_rev,
                        target_el.id,
                    )
            else:
                self._active_guide_highlight = None

            spoken = (plan.spoken_narration or f"Tap {target_label}.").strip()
            guide_step_sig = (
                self.domain.goal_rev,
                obs.appPackage,
                plan.action,
                target_el.id,
                normalize_instruction_text(spoken),
            )
            is_dup_guide_step = (
                not is_explicit_repeat
                and not force_refresh
                and not rephrase
                and self._last_spoken_v2_key == guide_step_sig
            )
            msg = _make_guide_msg(
                rec_action=plan.action,
                spoken=spoken,
                target_id=target_el.id,
                cue=cue_text,
                highlight_rendered=outcome.rendered,
            )
            self._last_v2_guidance = msg
            self._last_guide_target_sig = (obs.appPackage, target_el.id, intent_text)
            await self._emit(msg)
            if (
                not is_dup_guide_step
                and self._adapter is not None
                and self._adapter.mode == "gemini_live"
                and hasattr(self._adapter, "on_v2_guidance")
            ):
                self._last_spoken_v2_key = guide_step_sig
                guide_req = self.build_narration_request(
                    text=spoken,
                    category=NarrationCategory.GUIDE_STEP,
                    expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                    priority=NarrationPriority.NORMAL,
                    screen_revision=obs.screenVersion,
                    is_explicit_repeat=(is_explicit_repeat or force_refresh),
                    ttl_seconds=8.0,
                )
                await self._call_adapter_v2_guidance(
                    msg,
                    completed=False,
                    auto_executed=False,
                    narration_req=guide_req,
                    rephrase=rephrase,
                )
            self._schedule_guide_inactivity_checkin(obs, msg)
            await self._transition_phase(
                SessionPhase.SPEAKING, "guidance_emitted", emit_wire=True
            )
            await self._transition_phase(
                SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
            )
            return msg, False

        # Non-element step (scroll, open_app, navigate_back, wait, clarify).
        is_launcher_open_app = (
            plan.action == "open_app"
            and bool(plan.app_name)
            and "launcher" in (obs.appPackage or "").lower()
        )
        launcher_fallback = (
            f"Swipe up from the bottom to open your apps list and tap {plan.app_name}."
            if is_launcher_open_app
            else f"Please open {plan.app_name}."
        )
        fallback_spoken = (
            (
                launcher_fallback
                if is_launcher_open_app
                and (
                    not (plan.spoken_narration or "").strip()
                    or (plan.spoken_narration or "").strip().lower()
                    in (
                        f"please open {plan.app_name.lower()}.",
                        f"open {plan.app_name.lower()}.",
                        f"tap {plan.app_name.lower()}.",
                    )
                )
                else plan.spoken_narration
            )
            or (
                launcher_fallback
                if plan.action == "open_app" and plan.app_name
                else (
                    "Please scroll down a little to see more options."
                    if plan.action == "scroll_down"
                    else (
                        "Please scroll up a little to see earlier options."
                        if plan.action == "scroll_up"
                        else (
                            "Please tap Back to return to the previous screen."
                            if plan.action == "navigate_back"
                            else "Could you tell me which option you would like to tap?"
                        )
                    )
                )
            )
        )
        guide_step_sig = (
            self.domain.goal_rev,
            obs.appPackage,
            plan.action,
            (plan.app_name or ""),
            normalize_instruction_text(fallback_spoken),
        )
        is_dup_guide_step = (
            not is_explicit_repeat
            and not force_refresh
            and not rephrase
            and self._last_spoken_v2_key == guide_step_sig
        )
        msg = _make_guide_msg(
            rec_action=plan.action,
            spoken=fallback_spoken,
            target_id=None,
            cue=None,
            clarify=(plan.action == "clarify"),
            highlight_rendered=False,
        )
        self._active_guide_highlight = None
        self._last_v2_guidance = msg
        await self.emit_clear_highlight("no_target", obs.screenVersion, msg.guidanceRev)
        await self._emit(msg)
        if (
            not is_dup_guide_step
            and self._adapter is not None
            and self._adapter.mode == "gemini_live"
            and hasattr(self._adapter, "on_v2_guidance")
        ):
            self._last_spoken_v2_key = guide_step_sig
            cat = (
                NarrationCategory.CLARIFICATION
                if plan.action == "clarify"
                else NarrationCategory.GUIDE_STEP
            )
            n_req = self.build_narration_request(
                text=fallback_spoken,
                category=cat,
                expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
                priority=NarrationPriority.HIGH if cat == NarrationCategory.CLARIFICATION else NarrationPriority.NORMAL,
                screen_revision=obs.screenVersion,
                is_explicit_repeat=(is_explicit_repeat or force_refresh),
                ttl_seconds=12.0 if cat == NarrationCategory.CLARIFICATION else 8.0,
            )
            await self._call_adapter_v2_guidance(
                msg,
                completed=False,
                auto_executed=False,
                narration_req=n_req,
                rephrase=rephrase,
            )
        self._schedule_guide_inactivity_checkin(obs, msg)
        await self._transition_phase(
            SessionPhase.WAITING_FOR_USER, "awaiting_user_action", emit_wire=True
        )
        return msg, False

    async def trigger_pending_v2_live_step(self) -> None:
        if (
            not self.privacy_active
            and not self.paused
            and not self.stopped
            and self.execution_mode == "auto"
            and self.latest_intent is not None
            and self.latest_v2_obs is not None
            and not self.latest_v2_obs.sensitiveDetected
        ):
            await self._run_v2_guidance_step(
                self.latest_v2_obs,
                suppress_live_prompt=False,
                force_refresh=True,
            )

    async def trigger_pending_v2_guide_step(self) -> None:
        if (
            not self.privacy_active
            and not self.paused
            and not self.stopped
            and self.latest_intent is not None
            and self.latest_v2_obs is not None
            and not self.latest_v2_obs.sensitiveDetected
        ):
            await self._run_v2_guidance_step(
                self.latest_v2_obs,
                suppress_live_prompt=False,
                force_refresh=True,
            )

    async def reconnect_adapter(self) -> None:
        """Reconnect live adapter carrying only confirmed goal + fresh observation."""
        if self._adapter is None or self.stopped:
            return
        self._diag_recovery_attempts += 1
        self._bump_session_generation("reconnect")
        self.paused = False
        snapshot = self.domain.reset_for_reconnect()
        if self._settings.enable_task_state_manager and isinstance(snapshot, dict):
            snapshot["taskStateCheckpoint"] = self.task_state.export_safe_checkpoint()
        await self._adapter.reconnect(snapshot)

    async def close(self) -> None:
        self.stopped = True
        self._transport_closed = True
        self._highest_accepted_screen_version = 0
        self._pending_latest_obs = None
        self._obs_event.clear()
        self._cancel_guide_inactivity_checkin()
        self._cancel_deferred_v2_obs()
        self._cancel_auto_planner_task()
        self._cancel_pending_highlights("session_closed")
        await self._cancel_adapter_narrations("session_closed")
        if not self.state_machine.is_terminal:
            prev = self.state_machine.current_phase
            if self.state_machine.transition(
                SessionPhase.TERMINATED, "session_closed", strict=False
            ):
                self.metrics.record_transition(
                    prev.value, SessionPhase.TERMINATED.value
                )
        if self._duplicate_guard is not None and self.user_id:
            await self._duplicate_guard.release(self.user_id, self.session_id)
        if self._adapter is not None:
            await self._adapter.stop()
        for task in (self._worker_task, self._audio_task):
            if task is not None and not task.done():
                task.cancel()
                try:
                    await task
                except (asyncio.CancelledError, Exception):
                    pass
