"""Centralized typed error taxonomy and PII-safe structured logging helper.

Every error emitted over Protocol v2 (`TypedErrorMessage`) or logged server-side
originates from ``ERROR_CATALOG`` so clients can render localized, actionable
recovery states without exposing raw exceptions, transcripts, audio, or PII.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from app.protocol import TypedErrorMessage


class ErrorCategory(str, Enum):
    """Canonical error categories for Saathi recovery and UX routing."""

    RECOVERABLE = "recoverable"
    RETRYABLE = "retryable"
    USER_ACTION_REQUIRED = "user_action_required"
    PERMISSION = "permission"
    AUTHENTICATION = "authentication"
    CONNECTIVITY = "connectivity"
    MODEL = "model"
    SAFETY = "safety"
    FATAL = "fatal"


ErrorCategoryLiteral = Literal[
    "recoverable",
    "retryable",
    "user_action_required",
    "permission",
    "authentication",
    "connectivity",
    "model",
    "safety",
    "fatal",
]

# Context keys explicitly permitted in structured logs (never raw text/audio/PII).
_ALLOWED_CONTEXT_KEYS: frozenset[str] = frozenset(
    {
        "attempt",
        "max_attempts",
        "screen_version",
        "expected_screen_version",
        "guidance_rev",
        "goal_rev",
        "routing_level",
        "retry_after_ms",
        "status_code",
        "limit",
        "active_count",
        "phase",
        "target_role",
        "element_count",
        "field",
        "reason_code",
        "locale",
        "mode",
        "client_kind",
    }
)

_SECRET_PATTERN = re.compile(
    r"(AIza[0-9A-Za-z_\-]{8,}|sk-[0-9A-Za-z_\-]{8,}|Bearer\s+\S+|[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,})",
    re.IGNORECASE,
)


def _sanitize_context(raw: dict[str, object]) -> dict[str, object]:
    """Keep only allowlisted scalar metadata so zero PII/secrets enter logs."""
    safe: dict[str, object] = {}
    for key, value in raw.items():
        if key not in _ALLOWED_CONTEXT_KEYS:
            continue
        if isinstance(value, (bool, int, float)) or value is None:
            safe[key] = value
        elif isinstance(value, str):
            cleaned = value.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
            if _SECRET_PATTERN.search(cleaned):
                safe[key] = "[REDACTED]"
            else:
                safe[key] = cleaned[:64]
    return safe


def _sanitize_user_text(text: str, max_len: int = 320) -> str:
    cleaned = text.replace("\r", " ").replace("\n", " ").replace("\x00", "").strip()
    if _SECRET_PATTERN.search(cleaned):
        cleaned = _SECRET_PATTERN.sub("[REDACTED]", cleaned)
    return cleaned[:max_len]


@dataclass(frozen=True)
class SaathiError:
    """Immutable typed error descriptor."""

    diagnostic_code: str
    category: ErrorCategory
    user_message: str
    recovery_action: str
    retryable: bool
    retry_after_ms: int | None
    target_ui_state: str
    safe_context: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class _ErrorSpec:
    category: ErrorCategory
    user_message: str
    recovery_action: str
    retryable: bool
    retry_after_ms: int | None
    target_ui_state: str


ERROR_CATALOG: dict[str, _ErrorSpec] = {
    "CONN_DROPPED": _ErrorSpec(
        category=ErrorCategory.CONNECTIVITY,
        user_message="The live connection was interrupted.",
        recovery_action="Saathi is reconnecting automatically. Stay on this screen.",
        retryable=True,
        retry_after_ms=1000,
        target_ui_state="RECONNECTING",
    ),
    "CONN_TIMEOUT": _ErrorSpec(
        category=ErrorCategory.CONNECTIVITY,
        user_message="The connection took too long to respond.",
        recovery_action="Check your internet signal and tap Retry.",
        retryable=True,
        retry_after_ms=2000,
        target_ui_state="RECONNECTING",
    ),
    "OFFLINE": _ErrorSpec(
        category=ErrorCategory.CONNECTIVITY,
        user_message="You appear to be offline.",
        recovery_action="Reconnect to Wi-Fi or mobile data to resume live guidance.",
        retryable=True,
        retry_after_ms=5000,
        target_ui_state="OFFLINE",
    ),
    "TARGET_NOT_FOUND": _ErrorSpec(
        category=ErrorCategory.RECOVERABLE,
        user_message="Saathi could not find that control on the current screen.",
        recovery_action="Hold steady or tap Repeat so Saathi can check the updated screen.",
        retryable=True,
        retry_after_ms=500,
        target_ui_state="WAITING_FOR_USER",
    ),
    "SCREEN_SHARE_STOPPED": _ErrorSpec(
        category=ErrorCategory.USER_ACTION_REQUIRED,
        user_message="Screen guidance stopped because screen access paused.",
        recovery_action="Return to the app or re-enable Saathi screen guidance to continue.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="PAUSED",
    ),
    "PRIVACY_BLOCKED": _ErrorSpec(
        category=ErrorCategory.SAFETY,
        user_message="Guidance is paused on this private screen.",
        recovery_action="Complete this private step yourself, then tap Resume when ready.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="PRIVACY_RESTRICTED",
    ),
    "PRIVACY_PIN_OTP": _ErrorSpec(
        category=ErrorCategory.SAFETY,
        user_message="Guidance paused to protect your PIN, password, or OTP.",
        recovery_action="Enter it privately. Saathi never reads or stores credentials.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="PRIVACY_RESTRICTED",
    ),
    "AUTH_EXPIRED": _ErrorSpec(
        category=ErrorCategory.AUTHENTICATION,
        user_message="Your session authorization has expired.",
        recovery_action="Start a new Saathi session to continue.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="FAILED",
    ),
    "AUTH_INVALID": _ErrorSpec(
        category=ErrorCategory.AUTHENTICATION,
        user_message="The server could not verify session credentials.",
        recovery_action="Check service configuration or restart the app.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="FAILED",
    ),
    "QUOTA_EXCEEDED": _ErrorSpec(
        category=ErrorCategory.MODEL,
        user_message="Live AI quota is temporarily reached.",
        recovery_action="Saathi is falling back to local guided mode when available.",
        retryable=True,
        retry_after_ms=30000,
        target_ui_state="CONNECTED",
    ),
    "MODEL_UNAVAILABLE": _ErrorSpec(
        category=ErrorCategory.MODEL,
        user_message="The live AI assistant is temporarily unavailable.",
        recovery_action="Wait a moment and retry, or continue in guided fallback mode.",
        retryable=True,
        retry_after_ms=5000,
        target_ui_state="RECONNECTING",
    ),
    "STALE_SCREEN": _ErrorSpec(
        category=ErrorCategory.RETRYABLE,
        user_message="The screen changed before the last hint could be shown.",
        recovery_action="Saathi is refreshing guidance for your current screen.",
        retryable=True,
        retry_after_ms=250,
        target_ui_state="PROCESSING",
    ),
    "MIC_DENIED": _ErrorSpec(
        category=ErrorCategory.PERMISSION,
        user_message="Microphone access is turned off.",
        recovery_action="Enable microphone permission in Settings or type your question instead.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="WAITING_FOR_USER",
    ),
    "A11Y_REVOKED": _ErrorSpec(
        category=ErrorCategory.PERMISSION,
        user_message="Accessibility guidance permission is turned off.",
        recovery_action="Turn on Saathi Accessibility Service in Android Settings to highlight controls.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="PAUSED",
    ),
    "RATE_LIMITED": _ErrorSpec(
        category=ErrorCategory.RETRYABLE,
        user_message="Too many requests were sent in a short time.",
        recovery_action="Pause for a few seconds, then try again.",
        retryable=True,
        retry_after_ms=10000,
        target_ui_state="PAUSED",
    ),
    "MAX_SESSIONS": _ErrorSpec(
        category=ErrorCategory.RETRYABLE,
        user_message="Saathi is currently at capacity.",
        recovery_action="Please wait a moment and reconnect.",
        retryable=True,
        retry_after_ms=15000,
        target_ui_state="FAILED",
    ),
    "DUPLICATE_SESSION": _ErrorSpec(
        category=ErrorCategory.USER_ACTION_REQUIRED,
        user_message="Another Saathi session is already active for this device.",
        recovery_action="Close the other session or tap Resume Here.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="PAUSED",
    ),
    "INVALID_PAYLOAD": _ErrorSpec(
        category=ErrorCategory.RECOVERABLE,
        user_message="Saathi received an unrecognized or unsafe message format.",
        recovery_action="Refresh the screen or update the app if this keeps happening.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="CONNECTED",
    ),
    "SAFETY_REFUSED": _ErrorSpec(
        category=ErrorCategory.SAFETY,
        user_message="Saathi cannot assist with this action for safety reasons.",
        recovery_action="Ask for help with a safe, supported step instead.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="WAITING_FOR_USER",
    ),
    "POLICY_CHECK_FAILED": _ErrorSpec(
        category=ErrorCategory.SAFETY,
        user_message="Saathi paused automation because a safety check could not complete.",
        recovery_action="Take over manually or continue in Guide Me mode.",
        retryable=False,
        retry_after_ms=None,
        target_ui_state="WAITING_FOR_USER",
    ),
    "INTERNAL_ERROR": _ErrorSpec(
        category=ErrorCategory.FATAL,
        user_message="Something unexpected went wrong on the server.",
        recovery_action="Restart your session. If the issue persists, try again shortly.",
        retryable=True,
        retry_after_ms=3000,
        target_ui_state="FAILED",
    ),
}


def make_error(
    code: str,
    override_message: str | None = None,
    **safe_context: object,
) -> SaathiError:
    """Construct a typed ``SaathiError`` from ``ERROR_CATALOG``.

    Unknown codes safely fall back to ``INTERNAL_ERROR`` while preserving only
    allowlisted non-PII ``safe_context`` metadata.
    """
    normalized_code = code if code in ERROR_CATALOG else "INTERNAL_ERROR"
    spec = ERROR_CATALOG[normalized_code]
    user_msg = (
        _sanitize_user_text(override_message)
        if override_message
        else spec.user_message
    )
    sanitized_ctx = _sanitize_context(safe_context)
    retry_after = spec.retry_after_ms
    if isinstance(sanitized_ctx.get("retry_after_ms"), int):
        candidate = int(sanitized_ctx["retry_after_ms"])  # type: ignore[arg-type]
        if candidate >= 0:
            retry_after = candidate

    return SaathiError(
        diagnostic_code=normalized_code,
        category=spec.category,
        user_message=user_msg,
        recovery_action=spec.recovery_action,
        retryable=spec.retryable,
        retry_after_ms=retry_after,
        target_ui_state=spec.target_ui_state,
        safe_context=sanitized_ctx,
    )


def to_wire_message(err: SaathiError) -> "TypedErrorMessage":
    """Serialize a ``SaathiError`` into a strict Protocol v2 ``TypedErrorMessage``."""
    from app.protocol import TypedErrorMessage

    return TypedErrorMessage(
        diagnosticCode=err.diagnostic_code,
        category=err.category.value,  # type: ignore[arg-type]
        userMessage=_sanitize_user_text(err.user_message),
        recoveryAction=_sanitize_user_text(err.recovery_action),
        retryable=err.retryable,
        retryAfterMs=err.retry_after_ms,
        targetUiState=err.target_ui_state,
    )


def log_safe_error(
    logger: logging.Logger,
    session_id: str,
    err: SaathiError,
) -> None:
    """Emit a structured log line containing zero raw text, audio, or PII."""
    safe_ctx = _sanitize_context(err.safe_context)
    ctx_parts = " ".join(f"{k}={v}" for k, v in sorted(safe_ctx.items()))
    suffix = f" {ctx_parts}" if ctx_parts else ""
    level = (
        logging.ERROR
        if err.category in (ErrorCategory.FATAL, ErrorCategory.AUTHENTICATION)
        else logging.WARNING
    )
    logger.log(
        level,
        "session=%s error_code=%s category=%s retryable=%s target_ui=%s%s",
        session_id,
        err.diagnostic_code,
        err.category.value,
        err.retryable,
        err.target_ui_state,
        suffix,
    )
