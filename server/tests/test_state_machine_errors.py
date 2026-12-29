"""Unit tests for the 14-state SessionStateMachine, DuplicateSessionGuard, and typed Error taxonomy."""

from __future__ import annotations

import logging
import re

import pytest

from app.errors import (
    ERROR_CATALOG,
    ErrorCategory,
    log_safe_error,
    make_error,
    to_wire_message,
)
from app.protocol import (
    SessionStateMessage,
    TypedErrorMessage,
    validate_server_message,
)
from app.state_machine import (
    ALLOWED_TRANSITIONS,
    ALL_SESSION_PHASES,
    DuplicateSessionGuard,
    InvalidTransitionError,
    NON_INTERACTIVE_PHASES,
    SessionPhase,
    SessionStateMachine,
)


def test_all_14_session_phases_defined_and_mapped() -> None:
    assert len(ALL_SESSION_PHASES) == 14
    expected = {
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
    }
    assert {p.value for p in ALL_SESSION_PHASES} == expected
    assert set(ALLOWED_TRANSITIONS.keys()) == set(ALL_SESSION_PHASES)
    assert ALLOWED_TRANSITIONS[SessionPhase.TERMINATED] == frozenset()
    assert SessionPhase.PRIVACY_RESTRICTED in NON_INTERACTIVE_PHASES
    assert SessionPhase.PAUSED in NON_INTERACTIVE_PHASES
    assert SessionPhase.TERMINATED in NON_INTERACTIVE_PHASES


def test_valid_transitions_increment_monotonic_seq_and_serialize() -> None:
    sm = SessionStateMachine(SessionPhase.IDLE, session_id="sess_test_1")
    assert sm.current_phase == SessionPhase.IDLE
    assert sm.transition_seq == 0

    assert sm.transition(SessionPhase.INITIALIZING, "boot") is True
    assert sm.previous_phase == SessionPhase.IDLE
    assert sm.current_phase == SessionPhase.INITIALIZING
    assert sm.transition_seq == 1

    # Idempotent self-transition returns False and does not advance transition_seq
    assert sm.transition(SessionPhase.INITIALIZING, "dup") is False
    assert sm.transition_seq == 1

    assert sm.transition(SessionPhase.CONNECTING, "ws_open") is True
    assert sm.transition(SessionPhase.CONNECTED, "ready") is True
    assert sm.transition(SessionPhase.PROCESSING, "intent") is True
    assert sm.transition(SessionPhase.SPEAKING, "guidance") is True
    assert sm.transition(SessionPhase.WAITING_FOR_USER, "await_tap") is True
    assert sm.transition(SessionPhase.PRIVACY_RESTRICTED, "pin_otp_detected") is True
    assert sm.transition(SessionPhase.CONNECTED, "privacy_resumed") is True
    assert sm.transition(SessionPhase.TERMINATED, "user_stop") is True
    assert sm.is_terminal is True
    assert sm.transition_seq == 9

    wire = sm.to_wire_message(playback_gen=4)
    assert isinstance(wire, SessionStateMessage)
    dumped = validate_server_message(wire)
    assert dumped["phase"] == "TERMINATED"
    assert dumped["transitionSeq"] == 9
    assert dumped["playbackGen"] == 4


def test_illegal_transitions_raise_in_strict_mode_and_noop_otherwise() -> None:
    sm = SessionStateMachine(SessionPhase.IDLE, session_id="sess_illegal")
    assert sm.can_transition(SessionPhase.SPEAKING) is False
    assert sm.can_transition(SessionPhase.INITIALIZING) is True

    with pytest.raises(InvalidTransitionError):
        sm.transition(SessionPhase.SPEAKING, "skip_setup")

    assert sm.transition(SessionPhase.SPEAKING, "skip_setup", strict=False) is False
    assert sm.current_phase == SessionPhase.IDLE
    assert sm.transition_seq == 0

    # Cannot leave TERMINATED
    assert sm.transition(SessionPhase.TERMINATED, "abort") is True
    with pytest.raises(InvalidTransitionError):
        sm.transition(SessionPhase.CONNECTED, "revive")

    # Cannot jump directly from PRIVACY_RESTRICTED to SPEAKING or PROCESSING
    sm2 = SessionStateMachine(SessionPhase.PRIVACY_RESTRICTED)
    for forbidden in (SessionPhase.PROCESSING, SessionPhase.SPEAKING):
        assert sm2.can_transition(forbidden) is False
        with pytest.raises(InvalidTransitionError):
            sm2.transition(forbidden, "bypass_privacy")


@pytest.mark.asyncio
async def test_duplicate_session_guard_prevents_concurrent_same_key() -> None:
    guard = DuplicateSessionGuard()
    assert await guard.try_acquire("user_1", "s1") is True
    assert await guard.try_acquire("user_1", "s1") is True  # idempotent owner
    assert await guard.try_acquire("user_1", "s2") is False
    assert await guard.try_acquire("user_2", "s2") is True
    assert guard.active_count == 2

    # Wrong session cannot release user_1
    await guard.release("user_1", "s2")
    assert await guard.is_active("user_1") is True

    await guard.release("user_1", "s1")
    assert await guard.is_active("user_1") is False
    assert await guard.try_acquire("user_1", "s3") is True


def test_all_20_error_catalog_codes_serialize_cleanly() -> None:
    expected_codes = {
        "CONN_DROPPED",
        "CONN_TIMEOUT",
        "OFFLINE",
        "TARGET_NOT_FOUND",
        "SCREEN_SHARE_STOPPED",
        "PRIVACY_BLOCKED",
        "PRIVACY_PIN_OTP",
        "AUTH_EXPIRED",
        "AUTH_INVALID",
        "QUOTA_EXCEEDED",
        "MODEL_UNAVAILABLE",
        "STALE_SCREEN",
        "MIC_DENIED",
        "A11Y_REVOKED",
        "RATE_LIMITED",
        "MAX_SESSIONS",
        "DUPLICATE_SESSION",
        "INVALID_PAYLOAD",
        "SAFETY_REFUSED",
        "POLICY_CHECK_FAILED",
        "INTERNAL_ERROR",
    }
    assert set(ERROR_CATALOG.keys()) == expected_codes

    for code in sorted(expected_codes):
        err = make_error(code, screen_version=3, retry_after_ms=1234)
        assert err.diagnostic_code == code
        assert isinstance(err.category, ErrorCategory)
        wire = to_wire_message(err)
        assert isinstance(wire, TypedErrorMessage)
        dumped = validate_server_message(wire)
        assert dumped["diagnosticCode"] == code
        assert dumped["retryAfterMs"] == 1234

    # Unknown diagnostic code safely falls back to INTERNAL_ERROR
    fallback = make_error("DOES_NOT_EXIST")
    assert fallback.diagnostic_code == "INTERNAL_ERROR"
    assert fallback.category == ErrorCategory.FATAL


def test_log_safe_error_strips_pii_and_redacts_secrets(caplog: pytest.LogCaptureFixture) -> None:
    logger = logging.getLogger("saathi.test.errors")
    secret_key = "AIzaSyFAKEKEY1234567890"
    email = "senior.user@example.com"
    err = make_error(
        "INVALID_PAYLOAD",
        override_message=f"Rejected {secret_key} and {email}",
        # Disallowed keys MUST be dropped
        raw_text="my secret password is 1234",
        user_email=email,
        audio_bytes="PCM",
        # Allowlisted keys preserved safely (with secret redaction)
        field=f"contact={email}",
        screen_version=5,
    )
    assert secret_key not in err.user_message
    assert email not in err.user_message
    assert "raw_text" not in err.safe_context
    assert "user_email" not in err.safe_context
    assert err.safe_context["screen_version"] == 5

    with caplog.at_level(logging.WARNING, logger="saathi.test.errors"):
        log_safe_error(logger, "sess_pii", err)

    combined = "\n".join(rec.getMessage() for rec in caplog.records)
    assert "error_code=INVALID_PAYLOAD" in combined
    assert "screen_version=5" in combined
    assert secret_key not in combined
    assert email not in combined
    assert "1234" not in combined
    assert re.search(r"\[REDACTED\]", combined) is not None
