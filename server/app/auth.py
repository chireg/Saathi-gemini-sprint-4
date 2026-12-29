"""Stateless HMAC-SHA256 session tokens and per-user quota/rate limiting.

Security invariants:
- Signing secret is never logged, returned, or embedded in error messages.
- Signature comparison uses constant-time ``hmac.compare_digest``.
- Tokens are short-lived and carry only minimal identifiers (sub, jti, iat, exp, scope).
"""

from __future__ import annotations

import asyncio
import base64
from collections import defaultdict, deque
from dataclasses import dataclass
import hashlib
import hmac
import json
import re
import secrets
import time
from typing import Deque


_SAFE_USER_ID_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,64}$")
_SAFE_SCOPE_RE = re.compile(r"^[A-Za-z0-9_: -]{1,64}$")


class AuthError(Exception):
    """Structured authentication/authorization failure."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 401,
    ) -> None:
        self.code = code
        self.message = message
        self.status_code = status_code
        super().__init__(message)


@dataclass(frozen=True)
class TokenClaims:
    """Verified short-lived session token claims."""

    sub: str
    jti: str
    iat: int
    exp: int
    scope: str = "session"

    def to_payload(self) -> dict[str, object]:
        return {
            "sub": self.sub,
            "jti": self.jti,
            "iat": self.iat,
            "exp": self.exp,
            "scope": self.scope,
        }


def validate_user_id(user_id: str) -> str:
    cleaned = user_id.strip()
    if not _SAFE_USER_ID_RE.fullmatch(cleaned):
        raise AuthError(
            "AUTH_INVALID",
            "User identifier contains disallowed characters or invalid length.",
            status_code=400,
        )
    return cleaned


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(encoded: str) -> bytes:
    if not encoded or not isinstance(encoded, str):
        raise AuthError("AUTH_INVALID", "Malformed token encoding.")
    padding = "=" * (-len(encoded) % 4)
    try:
        return base64.urlsafe_b64decode((encoded + padding).encode("ascii"))
    except Exception as exc:
        raise AuthError("AUTH_INVALID", "Malformed token encoding.") from exc


def _sign(payload_b64: str, secret: str) -> str:
    if not secret:
        raise AuthError("AUTH_INVALID", "Signing secret is not configured.")
    digest = hmac.new(
        secret.encode("utf-8"),
        payload_b64.encode("ascii"),
        hashlib.sha256,
    ).digest()
    return _b64url_encode(digest)


def issue_token(
    user_id: str,
    secret: str,
    *,
    ttl_seconds: int = 1800,
    scope: str = "session",
    now: int | None = None,
    jti: str | None = None,
) -> tuple[str, TokenClaims]:
    """Issue a compact HMAC-SHA256 signed session token."""
    sub = validate_user_id(user_id)
    if not secret:
        raise AuthError("AUTH_INVALID", "Signing secret is not configured.")
    if ttl_seconds < 1 or ttl_seconds > 86400:
        raise AuthError(
            "AUTH_INVALID",
            "Token TTL must be between 1 and 86400 seconds.",
            status_code=400,
        )
    clean_scope = scope.strip() or "session"
    if not _SAFE_SCOPE_RE.fullmatch(clean_scope):
        raise AuthError(
            "AUTH_INVALID",
            "Token scope contains disallowed characters.",
            status_code=400,
        )

    issued_at = int(time.time()) if now is None else int(now)
    claims = TokenClaims(
        sub=sub,
        jti=jti or secrets.token_hex(12),
        iat=issued_at,
        exp=issued_at + int(ttl_seconds),
        scope=clean_scope,
    )
    payload_bytes = json.dumps(
        claims.to_payload(),
        separators=(",", ":"),
        sort_keys=True,
    ).encode("utf-8")
    payload_b64 = _b64url_encode(payload_bytes)
    sig_b64 = _sign(payload_b64, secret)
    return f"{payload_b64}.{sig_b64}", claims


def verify_token(
    token: str,
    secret: str,
    *,
    now: int | None = None,
    allow_expired_grace_seconds: int = 0,
) -> TokenClaims:
    """Verify signature, schema, and expiry of an HMAC-SHA256 session token."""
    if not token or not isinstance(token, str):
        raise AuthError("AUTH_INVALID", "Missing session token.")
    parts = token.strip().split(".")
    if len(parts) != 2:
        raise AuthError("AUTH_INVALID", "Invalid token format.")
    payload_b64, sig_b64 = parts
    expected_sig = _sign(payload_b64, secret)
    if not hmac.compare_digest(sig_b64, expected_sig):
        raise AuthError("AUTH_INVALID", "Invalid token signature.")

    try:
        raw_payload = _b64url_decode(payload_b64)
        data = json.loads(raw_payload.decode("utf-8"))
    except AuthError:
        raise
    except Exception as exc:
        raise AuthError("AUTH_INVALID", "Invalid token payload.") from exc

    if not isinstance(data, dict):
        raise AuthError("AUTH_INVALID", "Invalid token payload.")

    sub = data.get("sub")
    jti = data.get("jti")
    iat = data.get("iat")
    exp = data.get("exp")
    scope = data.get("scope", "session")

    if (
        not isinstance(sub, str)
        or not isinstance(jti, str)
        or not isinstance(iat, int)
        or isinstance(iat, bool)
        or not isinstance(exp, int)
        or isinstance(exp, bool)
        or not isinstance(scope, str)
    ):
        raise AuthError("AUTH_INVALID", "Token claims missing or wrong type.")

    validate_user_id(sub)
    if not jti or len(jti) > 64:
        raise AuthError("AUTH_INVALID", "Invalid token identifier.")
    if exp < iat:
        raise AuthError("AUTH_INVALID", "Token expiry precedes issuance.")

    current = int(time.time()) if now is None else int(now)
    grace = max(0, int(allow_expired_grace_seconds))
    if current >= exp + grace:
        raise AuthError("AUTH_EXPIRED", "Session token has expired.")

    return TokenClaims(sub=sub, jti=jti, iat=iat, exp=exp, scope=scope)


def refresh_token(
    token: str,
    secret: str,
    *,
    ttl_seconds: int = 1800,
    grace_seconds: int = 300,
    now: int | None = None,
) -> tuple[str, TokenClaims]:
    """Verify an existing token (with optional short expiry grace) and issue a new one."""
    claims = verify_token(
        token,
        secret,
        now=now,
        allow_expired_grace_seconds=grace_seconds,
    )
    return issue_token(
        claims.sub,
        secret,
        ttl_seconds=ttl_seconds,
        scope=claims.scope,
        now=now,
    )


def extract_bearer_token(auth_header: str | None) -> str | None:
    """Extract token from an ``Authorization: Bearer <token>`` header."""
    if not auth_header:
        return None
    parts = auth_header.strip().split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


class UserQuotaGuard:
    """Async-safe per-user session concurrency and sliding-window rate limiter."""

    def __init__(
        self,
        *,
        max_sessions_per_user: int = 1,
        rate_limit_per_min: int = 60,
        window_seconds: float = 60.0,
    ) -> None:
        self._max_sessions_per_user = max(1, int(max_sessions_per_user))
        self._rate_limit_per_min = max(1, int(rate_limit_per_min))
        self._window_seconds = max(1.0, float(window_seconds))
        self._active_by_user: dict[str, set[str]] = defaultdict(set)
        self._hits_by_user: dict[str, Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    def _prune_locked(self, user_id: str, now: float) -> Deque[float]:
        bucket = self._hits_by_user[user_id]
        cutoff = now - self._window_seconds
        while bucket and bucket[0] < cutoff:
            bucket.popleft()
        return bucket

    async def try_acquire(
        self,
        user_id: str,
        session_id: str,
        *,
        now: float | None = None,
    ) -> tuple[bool, str | None]:
        """Atomically enforce per-user rate limit and max concurrent sessions."""
        ts = time.monotonic() if now is None else float(now)
        async with self._lock:
            bucket = self._prune_locked(user_id, ts)
            if len(bucket) >= self._rate_limit_per_min:
                return False, "RATE_LIMITED"
            active = self._active_by_user[user_id]
            if (
                session_id not in active
                and len(active) >= self._max_sessions_per_user
            ):
                return False, "DUPLICATE_SESSION"
            bucket.append(ts)
            active.add(session_id)
            return True, None

    async def check_rate_limit(
        self,
        user_id: str,
        *,
        now: float | None = None,
    ) -> bool:
        """Record a request hit and return True if within the sliding window quota."""
        ts = time.monotonic() if now is None else float(now)
        async with self._lock:
            bucket = self._prune_locked(user_id, ts)
            if len(bucket) >= self._rate_limit_per_min:
                return False
            bucket.append(ts)
            return True

    async def release(self, user_id: str, session_id: str) -> None:
        async with self._lock:
            active = self._active_by_user.get(user_id)
            if active is None:
                return
            active.discard(session_id)
            if not active:
                self._active_by_user.pop(user_id, None)

    async def active_for_user(self, user_id: str) -> int:
        async with self._lock:
            return len(self._active_by_user.get(user_id, ()))

    async def total_active(self) -> int:
        async with self._lock:
            return sum(len(s) for s in self._active_by_user.values())

    async def evict_expired_buckets(self, *, now: float | None = None) -> int:
        """Remove empty rate-limit buckets to keep memory bounded."""
        ts = time.monotonic() if now is None else float(now)
        cutoff = ts - self._window_seconds
        evicted = 0
        async with self._lock:
            for user_id in list(self._hits_by_user.keys()):
                bucket = self._hits_by_user[user_id]
                while bucket and bucket[0] < cutoff:
                    bucket.popleft()
                if not bucket and user_id not in self._active_by_user:
                    del self._hits_by_user[user_id]
                    evicted += 1
        return evicted
