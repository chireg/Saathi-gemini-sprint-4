"""Authoritative 14-state SessionStateMachine for Saathi Protocol v2.

Enforces legal lifecycle transitions with a strictly monotonic ``transition_seq``,
provides duplicate-session protection, and serializes directly to the Protocol v2
``SessionStateMessage`` wire contract.
"""

from __future__ import annotations

import asyncio
import time
from datetime import datetime, timezone
from enum import Enum
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.protocol import SessionStateMessage


class SessionPhase(str, Enum):
    """Canonical 14-state session lifecycle."""

    IDLE = "IDLE"
    INITIALIZING = "INITIALIZING"
    CONNECTING = "CONNECTING"
    CONNECTED = "CONNECTED"
    LISTENING = "LISTENING"
    PROCESSING = "PROCESSING"
    SPEAKING = "SPEAKING"
    WAITING_FOR_USER = "WAITING_FOR_USER"
    RECONNECTING = "RECONNECTING"
    OFFLINE = "OFFLINE"
    PAUSED = "PAUSED"
    PRIVACY_RESTRICTED = "PRIVACY_RESTRICTED"
    FAILED = "FAILED"
    TERMINATED = "TERMINATED"


SessionPhaseLiteral = Literal[
    "IDLE",
    "INITIALIZING",
    "CONNECTING",
    "CONNECTED",
    "LISTENING",
    "PROCESSING",
    "SPEAKING",
    "WAITING_FOR_USER",
    "RECONNECTING",
    "OFFLINE",
    "PAUSED",
    "PRIVACY_RESTRICTED",
    "FAILED",
    "TERMINATED",
]

ALL_SESSION_PHASES: tuple[SessionPhase, ...] = tuple(SessionPhase)

ALLOWED_TRANSITIONS: dict[SessionPhase, frozenset[SessionPhase]] = {
    SessionPhase.IDLE: frozenset(
        {
            SessionPhase.INITIALIZING,
            SessionPhase.CONNECTING,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.INITIALIZING: frozenset(
        {
            SessionPhase.CONNECTING,
            SessionPhase.CONNECTED,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.CONNECTING: frozenset(
        {
            SessionPhase.CONNECTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.CONNECTED: frozenset(
        {
            SessionPhase.LISTENING,
            SessionPhase.PROCESSING,
            SessionPhase.SPEAKING,
            SessionPhase.WAITING_FOR_USER,
            SessionPhase.PAUSED,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.LISTENING: frozenset(
        {
            SessionPhase.PROCESSING,
            SessionPhase.SPEAKING,
            SessionPhase.WAITING_FOR_USER,
            SessionPhase.PAUSED,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.PROCESSING: frozenset(
        {
            SessionPhase.SPEAKING,
            SessionPhase.LISTENING,
            SessionPhase.WAITING_FOR_USER,
            SessionPhase.PAUSED,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.SPEAKING: frozenset(
        {
            SessionPhase.LISTENING,
            SessionPhase.WAITING_FOR_USER,
            SessionPhase.PROCESSING,
            SessionPhase.PAUSED,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.WAITING_FOR_USER: frozenset(
        {
            SessionPhase.LISTENING,
            SessionPhase.PROCESSING,
            SessionPhase.SPEAKING,
            SessionPhase.PAUSED,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.RECONNECTING: frozenset(
        {
            SessionPhase.CONNECTING,
            SessionPhase.CONNECTED,
            SessionPhase.OFFLINE,
            SessionPhase.PAUSED,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.OFFLINE: frozenset(
        {
            SessionPhase.RECONNECTING,
            SessionPhase.CONNECTING,
            SessionPhase.PAUSED,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.PAUSED: frozenset(
        {
            SessionPhase.CONNECTED,
            SessionPhase.LISTENING,
            SessionPhase.WAITING_FOR_USER,
            SessionPhase.PRIVACY_RESTRICTED,
            SessionPhase.RECONNECTING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.PRIVACY_RESTRICTED: frozenset(
        {
            SessionPhase.PAUSED,
            SessionPhase.WAITING_FOR_USER,
            SessionPhase.CONNECTED,
            SessionPhase.LISTENING,
            SessionPhase.OFFLINE,
            SessionPhase.FAILED,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.FAILED: frozenset(
        {
            SessionPhase.INITIALIZING,
            SessionPhase.RECONNECTING,
            SessionPhase.CONNECTING,
            SessionPhase.TERMINATED,
        }
    ),
    SessionPhase.TERMINATED: frozenset(),
}

# Phases in which user guidance / audio output is actively paused or blocked.
NON_INTERACTIVE_PHASES: frozenset[SessionPhase] = frozenset(
    {
        SessionPhase.IDLE,
        SessionPhase.PAUSED,
        SessionPhase.PRIVACY_RESTRICTED,
        SessionPhase.OFFLINE,
        SessionPhase.FAILED,
        SessionPhase.TERMINATED,
    }
)


class InvalidTransitionError(ValueError):
    """Raised when attempting an illegal SessionPhase transition."""

    def __init__(
        self,
        from_phase: SessionPhase,
        to_phase: SessionPhase,
        reason: str = "",
    ) -> None:
        self.from_phase = from_phase
        self.to_phase = to_phase
        self.reason = reason
        detail = f" (reason={reason})" if reason else ""
        super().__init__(
            f"Illegal session phase transition: {from_phase.value} -> {to_phase.value}{detail}"
        )


def _sanitize_reason(reason: str) -> str:
    cleaned = reason.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
    return cleaned[:128]


def _coerce_phase(phase: SessionPhase | str) -> SessionPhase:
    if isinstance(phase, SessionPhase):
        return phase
    return SessionPhase(phase)


class SessionStateMachine:
    """Authoritative per-session lifecycle state machine."""

    def __init__(
        self,
        initial_phase: SessionPhase = SessionPhase.IDLE,
        *,
        session_id: str | None = None,
    ) -> None:
        self._session_id = session_id
        self._current_phase: SessionPhase = _coerce_phase(initial_phase)
        self._previous_phase: SessionPhase | None = None
        self._transition_seq: int = 0
        self._last_reason: str = ""
        self._last_transition_at: float = time.monotonic()
        self._last_transition_iso: str = datetime.now(timezone.utc).isoformat()

    @property
    def session_id(self) -> str | None:
        return self._session_id

    @property
    def current_phase(self) -> SessionPhase:
        return self._current_phase

    @property
    def previous_phase(self) -> SessionPhase | None:
        return self._previous_phase

    @property
    def transition_seq(self) -> int:
        return self._transition_seq

    @property
    def last_reason(self) -> str:
        return self._last_reason

    @property
    def last_transition_at(self) -> float:
        return self._last_transition_at

    @property
    def last_transition_iso(self) -> str:
        return self._last_transition_iso

    @property
    def is_terminal(self) -> bool:
        return self._current_phase == SessionPhase.TERMINATED

    def can_transition(self, to_phase: SessionPhase | str) -> bool:
        """Return True if ``to_phase`` is allowed from the current phase."""
        target = _coerce_phase(to_phase)
        if target == self._current_phase:
            return False
        return target in ALLOWED_TRANSITIONS[self._current_phase]

    def transition(
        self,
        to_phase: SessionPhase | str,
        reason: str = "",
        *,
        strict: bool = True,
    ) -> bool:
        """Attempt to transition to ``to_phase``.

        Returns ``True`` if the phase changed, ``False`` if it was an idempotent
        self-transition or (when ``strict=False``) disallowed. Raises
        ``InvalidTransitionError`` on disallowed transitions when ``strict=True``.
        """
        target = _coerce_phase(to_phase)
        safe_reason = _sanitize_reason(reason)

        if target == self._current_phase:
            return False

        allowed = ALLOWED_TRANSITIONS[self._current_phase]
        if target not in allowed:
            if strict:
                raise InvalidTransitionError(
                    self._current_phase, target, safe_reason
                )
            return False

        self._previous_phase = self._current_phase
        self._current_phase = target
        self._transition_seq += 1
        self._last_reason = safe_reason
        self._last_transition_at = time.monotonic()
        self._last_transition_iso = datetime.now(timezone.utc).isoformat()
        return True

    def is_duplicate_session_active(
        self,
        active_session_ids: set[str] | frozenset[str],
        candidate_session_id: str | None = None,
    ) -> bool:
        """Guard helper checking whether a session ID is already active."""
        sid = candidate_session_id if candidate_session_id is not None else self._session_id
        if not sid:
            return False
        return sid in active_session_ids

    def to_wire_message(self, playback_gen: int = 0) -> "SessionStateMessage":
        """Build a strict Protocol v2 ``SessionStateMessage`` snapshot."""
        from app.protocol import SessionStateMessage

        return SessionStateMessage(
            phase=self._current_phase.value,  # type: ignore[arg-type]
            reason=self._last_reason or None,
            transitionSeq=self._transition_seq,
            playbackGen=max(0, int(playback_gen)),
        )

    def snapshot(self) -> dict[str, object]:
        """Return a PII-free diagnostic snapshot of the machine state."""
        return {
            "sessionId": self._session_id,
            "currentPhase": self._current_phase.value,
            "previousPhase": self._previous_phase.value if self._previous_phase else None,
            "transitionSeq": self._transition_seq,
            "lastReason": self._last_reason,
            "lastTransitionIso": self._last_transition_iso,
        }


class DuplicateSessionGuard:
    """Async-safe registry preventing duplicate active sessions per client/key."""

    def __init__(self) -> None:
        self._active: dict[str, str] = {}
        self._lock = asyncio.Lock()

    async def try_acquire(self, client_key: str, session_id: str) -> bool:
        """Register ``(client_key, session_id)`` if ``client_key`` is not already active."""
        async with self._lock:
            existing = self._active.get(client_key)
            if existing is not None and existing != session_id:
                return False
            self._active[client_key] = session_id
            return True

    async def release(self, client_key: str, session_id: str) -> None:
        """Release ``client_key`` only if owned by ``session_id``."""
        async with self._lock:
            if self._active.get(client_key) == session_id:
                del self._active[client_key]

    async def is_active(self, client_key: str) -> bool:
        async with self._lock:
            return client_key in self._active

    @property
    def active_count(self) -> int:
        return len(self._active)
