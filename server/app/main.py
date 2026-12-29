"""FastAPI entrypoint for Saathi: health/readiness, auth, voices, metrics, WS /ws, and SPA serving."""

from __future__ import annotations

import asyncio
from collections import defaultdict, deque
from contextlib import asynccontextmanager
import hmac
import inspect
import ipaddress
import json
import logging
from pathlib import Path
import time
from typing import Deque
from urllib import error as urllib_error, parse as urllib_parse, request as urllib_request

from fastapi import FastAPI, Header, Query, WebSocket, WebSocketDisconnect, status
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

from app.auth import (
    AuthError,
    UserQuotaGuard,
    extract_bearer_token,
    issue_token,
    refresh_token,
    validate_user_id,
    verify_token,
)
from app.config import Settings, get_settings
from app.languages import list_locales
from app.metrics import MetricsRegistry
from app.session import DailyLiveQuotaTracker, SessionController


logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("saathi.main")


class TokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    userId: str = Field(min_length=1, max_length=64)
    scope: str = Field(default="session", min_length=1, max_length=64)


class RefreshRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    token: str | None = Field(default=None, max_length=1024)


class BootstrapTokenRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    idToken: str = Field(min_length=1, max_length=8192)


_GOOGLE_TOKENINFO_URL = "https://oauth2.googleapis.com/tokeninfo"


def _is_truthy_email_verified(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return False


def _default_verify_google_id_token(
    id_token: str,
    expected_audience: str,
) -> dict[str, object] | None:
    """Verify a Google OIDC ID token against tokeninfo without logging the token."""
    cleaned = id_token.strip()
    audience = expected_audience.strip()
    if not cleaned or not audience:
        return None
    query = urllib_parse.urlencode({"id_token": cleaned})
    url = f"{_GOOGLE_TOKENINFO_URL}?{query}"
    req = urllib_request.Request(url, method="GET")
    try:
        with urllib_request.urlopen(req, timeout=5.0) as resp:
            if getattr(resp, "status", 200) != 200:
                return None
            raw = resp.read()
    except (urllib_error.HTTPError, urllib_error.URLError, TimeoutError, OSError):
        return None

    try:
        payload = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return None

    if not isinstance(payload, dict):
        return None

    aud = payload.get("aud")
    sub = payload.get("sub")
    if not isinstance(aud, str) or not isinstance(sub, str) or not sub.strip():
        return None
    if not hmac.compare_digest(aud.strip().encode("utf-8"), audience.encode("utf-8")):
        return None

    if "email_verified" in payload and not _is_truthy_email_verified(
        payload.get("email_verified")
    ):
        return None

    exp = payload.get("exp")
    if exp is not None:
        try:
            exp_int = int(exp)
        except (TypeError, ValueError):
            return None
        if exp_int <= int(time.time()):
            return None

    return payload


_WS_BEARER_SUBPROTOCOL_PREFIX = "saathi.bearer."


def _extract_ws_subprotocol_bearer(ws: WebSocket) -> tuple[str | None, str | None]:
    """Extract bearer token and matched subprotocol entry without logging credentials."""
    for header_val in ws.headers.getlist("sec-websocket-protocol"):
        for raw_entry in header_val.split(","):
            entry = raw_entry.strip()
            if entry.startswith(_WS_BEARER_SUBPROTOCOL_PREFIX):
                token = entry[len(_WS_BEARER_SUBPROTOCOL_PREFIX) :].strip()
                if token:
                    return token, entry
    return None, None


def _build_voice_catalog(default_voice_id: str) -> list[dict[str, object]]:
    """Static preset voice catalog (zero paid API calls required)."""
    voices: list[dict[str, object]] = [
        {
            "id": "Fola",
            "name": "Fola",
            "style": "Warm, calm, clear pacing",
            "recommendedLocales": ["en-IN", "hi-IN", "te-IN", "ta-IN", "kn-IN", "ml-IN"],
            "isDefault": default_voice_id == "Fola",
        },
        {
            "id": "Aoede",
            "name": "Aoede",
            "style": "Gentle conversational guidance",
            "recommendedLocales": ["en-IN", "hi-IN", "bn-IN", "mr-IN"],
            "isDefault": default_voice_id == "Aoede",
        },
        {
            "id": "Kore",
            "name": "Kore",
            "style": "Crisp, steady step-by-step",
            "recommendedLocales": ["en-IN", "ta-IN", "te-IN", "gu-IN"],
            "isDefault": default_voice_id == "Kore",
        },
        {
            "id": "Puck",
            "name": "Puck",
            "style": "Friendly, encouraging tone",
            "recommendedLocales": ["en-IN", "pa-IN", "hi-IN"],
            "isDefault": default_voice_id == "Puck",
        },
        {
            "id": "Charon",
            "name": "Charon",
            "style": "Deep, unhurried, reassuring",
            "recommendedLocales": ["en-IN", "ur-IN", "hi-IN", "kn-IN"],
            "isDefault": default_voice_id == "Charon",
        },
    ]
    if not any(v["id"] == default_voice_id for v in voices):
        voices.insert(
            0,
            {
                "id": default_voice_id,
                "name": default_voice_id,
                "style": "Configured default voice",
                "recommendedLocales": ["en-IN", "hi-IN", "te-IN"],
                "isDefault": True,
            },
        )
    return voices


class ConnectionGuard:
    """Tracks concurrent WebSocket sessions and per-IP connection rate limits."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.active_sessions: int = 0
        self._hits_by_ip: dict[str, Deque[float]] = defaultdict(deque)
        self._lock = asyncio.Lock()

    async def try_acquire(self, client_ip: str) -> tuple[bool, str | None]:
        async with self._lock:
            now = time.monotonic()
            bucket = self._hits_by_ip[client_ip]
            cutoff = now - 60.0
            while bucket and bucket[0] < cutoff:
                bucket.popleft()
            if len(bucket) >= self._settings.max_conn_per_ip_per_min:
                return False, "rate_limited"
            if self.active_sessions >= self._settings.max_concurrent_sessions:
                return False, "max_sessions_reached"
            bucket.append(now)
            self.active_sessions += 1
            return True, None

    async def release(self) -> None:
        async with self._lock:
            if self.active_sessions > 0:
                self.active_sessions -= 1


def _extract_client_ip(ws: WebSocket, trust_proxy_headers: bool) -> str:
    """Resolve client IP, honoring X-Forwarded-For only behind a trusted proxy."""
    fallback = ws.client.host if ws.client else "unknown"
    if not trust_proxy_headers:
        return fallback
    forwarded = ws.headers.get("x-forwarded-for")
    if not forwarded:
        return fallback
    for raw_part in forwarded.split(","):
        cleaned = "".join(
            ch for ch in raw_part.strip() if ord(ch) >= 32 and ord(ch) != 127
        )
        if not cleaned:
            continue
        if len(cleaned) > 64:
            return fallback
        try:
            return str(ipaddress.ip_address(cleaned))
        except ValueError:
            return fallback
    return fallback


async def _close_genai_client(client: object | None) -> None:
    """Best-effort close of a shared google-genai Client (async and sync)."""
    if client is None:
        return
    aio = getattr(client, "aio", None)
    if aio is not None:
        aclose = getattr(aio, "aclose", None)
        if callable(aclose):
            try:
                res = aclose()
                if inspect.isawaitable(res):
                    await res
            except Exception as exc:
                logger.warning(
                    "shared_genai_client_aclose_failed err=%s",
                    type(exc).__name__,
                )
    close = getattr(client, "close", None)
    if callable(close):
        try:
            res = close()
            if inspect.isawaitable(res):
                await res
        except Exception as exc:
            logger.warning(
                "shared_genai_client_close_failed err=%s",
                type(exc).__name__,
            )


def _is_origin_allowed(origin: str | None, host: str | None, allowed: set[str]) -> bool:
    # Non-browser clients (e.g., Android native OkHttp or test clients) omit Origin.
    if not origin:
        return True
    normalized = origin.rstrip("/")
    if normalized in allowed:
        return True
    # Allow same-origin requests when deployed on Cloud Run / reverse proxy.
    if host:
        if normalized == f"https://{host}" or normalized == f"http://{host}":
            return True
    return False


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or get_settings()
    cfg.validate_deployment_config()
    guard = ConnectionGuard(cfg)
    user_quota = UserQuotaGuard(
        max_sessions_per_user=cfg.max_sessions_per_user,
        rate_limit_per_min=cfg.per_user_rate_limit_per_min,
    )
    metrics = MetricsRegistry()
    live_quota = DailyLiveQuotaTracker()
    concurrency_sem = asyncio.Semaphore(cfg.max_concurrent_sessions)
    active_registry: dict[str, tuple[SessionController, WebSocket]] = {}
    registry_lock = asyncio.Lock()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.is_shutting_down = False
        genai_client = None
        if cfg.has_real_gemini_key():
            try:
                from google import genai

                genai_client = genai.Client(
                    api_key=cfg.raw_gemini_api_key(),
                    http_options={"api_version": "v1beta"},
                )
            except Exception as exc:
                logger.warning(
                    "shared_genai_client_init_failed err=%s",
                    type(exc).__name__,
                )
                genai_client = None
        app.state.genai_client = genai_client
        yield
        app.state.is_shutting_down = True
        async with registry_lock:
            items = list(active_registry.values())
        if items:
            async def _drain_one(ctrl: SessionController, ws: WebSocket) -> None:
                try:
                    await ws.close(
                        code=status.WS_1001_GOING_AWAY,
                        reason="server_shutdown",
                    )
                except Exception:
                    pass
                try:
                    await ctrl.close()
                except Exception:
                    pass

            try:
                await asyncio.wait_for(
                    asyncio.gather(
                        *(_drain_one(ctrl, ws) for ctrl, ws in items),
                        return_exceptions=True,
                    ),
                    timeout=cfg.graceful_shutdown_timeout_seconds,
                )
            except asyncio.TimeoutError:
                logger.warning(
                    "graceful_shutdown_timeout active=%d", len(items)
                )
        await _close_genai_client(getattr(app.state, "genai_client", None))
        app.state.genai_client = None

    app = FastAPI(title="Saathi Server", version="0.2.0", lifespan=lifespan)
    app.state.settings = cfg
    app.state.guard = guard
    app.state.user_quota = user_quota
    app.state.metrics = metrics
    app.state.live_quota = live_quota
    app.state.is_shutting_down = False
    app.state.concurrency_sem = concurrency_sem
    app.state.active_registry = active_registry
    app.state.genai_client = None
    app.state.verify_id_token = _default_verify_google_id_token

    def _require_http_auth(
        authorization: str | None,
        token_query: str | None,
    ) -> JSONResponse | None:
        if not cfg.auth_required:
            return None
        token = extract_bearer_token(authorization) or (
            token_query.strip() if token_query else None
        )
        if not token:
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Missing session token."},
                status_code=401,
            )
        try:
            verify_token(token, cfg.raw_auth_secret())
            return None
        except AuthError as exc:
            metrics.record_error(exc.code)
            return JSONResponse(
                {"error": exc.code, "message": exc.message},
                status_code=exc.status_code,
            )

    @app.get("/api/health")
    @app.get("/healthz")
    async def healthz() -> JSONResponse:
        return JSONResponse(
            {
                "status": "ok",
                "env": cfg.saathi_env,
                "mode": cfg.resolve_mode("auto"),
                "autoModeEnabled": cfg.allow_auto_mode,
                "authRequired": cfg.auth_required,
                "geminiKeyConfigured": cfg.has_real_gemini_key(),
                "fixtureMode": cfg.saathi_agent_mode == "fixture" and cfg.allow_fixture_mode,
                "activeSessions": guard.active_sessions,
                "localesCount": len(list_locales()),
            }
        )

    @app.get("/readyz")
    async def readyz() -> JSONResponse:
        if getattr(app.state, "is_shutting_down", False):
            return JSONResponse(
                {
                    "status": "draining",
                    "ready": False,
                    "activeSessions": guard.active_sessions,
                    "maxConcurrentSessions": cfg.max_concurrent_sessions,
                },
                status_code=503,
            )
        if guard.active_sessions >= cfg.max_concurrent_sessions:
            return JSONResponse(
                {
                    "status": "at_capacity",
                    "ready": False,
                    "activeSessions": guard.active_sessions,
                    "maxConcurrentSessions": cfg.max_concurrent_sessions,
                },
                status_code=503,
            )
        return JSONResponse(
            {
                "status": "ready",
                "ready": True,
                "activeSessions": guard.active_sessions,
                "maxConcurrentSessions": cfg.max_concurrent_sessions,
            },
            status_code=200,
        )

    @app.get("/api/locales")
    async def api_locales() -> JSONResponse:
        return JSONResponse({"locales": list_locales()})

    @app.get("/api/voices")
    async def api_voices() -> JSONResponse:
        return JSONResponse(
            {
                "defaultVoiceId": cfg.default_voice_id,
                "voices": _build_voice_catalog(cfg.default_voice_id),
            }
        )

    @app.get("/api/metrics")
    async def api_metrics(
        authorization: str | None = Header(default=None),
        token: str | None = Query(default=None),
    ) -> JSONResponse:
        auth_err = _require_http_auth(authorization, token)
        if auth_err is not None:
            return auth_err
        snap = metrics.snapshot()
        snap["maxConcurrentSessions"] = cfg.max_concurrent_sessions
        snap["shuttingDown"] = bool(getattr(app.state, "is_shutting_down", False))
        return JSONResponse(snap)

    @app.post("/api/auth/token")
    async def api_auth_token(
        req: TokenRequest,
        x_saathi_issuer_key: str | None = Header(
            default=None, alias="X-Saathi-Issuer-Key"
        ),
    ) -> JSONResponse:
        if cfg.auth_required or cfg.saathi_env != "local":
            expected_key = cfg.raw_token_issuer_key()
            provided_key = (
                x_saathi_issuer_key.strip() if x_saathi_issuer_key else ""
            )
            if (
                not expected_key
                or not provided_key
                or not hmac.compare_digest(
                    provided_key.encode("utf-8"),
                    expected_key.encode("utf-8"),
                )
            ):
                metrics.record_error("AUTH_INVALID")
                return JSONResponse(
                    {
                        "error": "AUTH_INVALID",
                        "message": "Issuer authentication required.",
                    },
                    status_code=401,
                )
        if cfg.auth_required and req.scope != "session":
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {
                    "error": "AUTH_INVALID",
                    "message": "Token scope must be 'session'.",
                },
                status_code=403,
            )
        effective_scope = "session" if cfg.auth_required else req.scope
        try:
            token_str, claims = issue_token(
                req.userId,
                cfg.raw_auth_secret(),
                ttl_seconds=cfg.auth_token_ttl_seconds,
                scope=effective_scope,
            )
        except AuthError as exc:
            metrics.record_error(exc.code)
            return JSONResponse(
                {"error": exc.code, "message": exc.message},
                status_code=exc.status_code,
            )
        return JSONResponse(
            {
                "token": token_str,
                "tokenType": "Bearer",
                "userId": claims.sub,
                "expiresAt": claims.exp,
                "ttlSeconds": cfg.auth_token_ttl_seconds,
                "scope": claims.scope,
            }
        )

    @app.post("/api/auth/bootstrap")
    async def api_auth_bootstrap(req: BootstrapTokenRequest) -> JSONResponse:
        expected_audience = (cfg.auth_oidc_audience or "").strip()
        if not expected_audience:
            return JSONResponse(
                {
                    "error": "AUTH_BOOTSTRAP_UNCONFIGURED",
                    "message": "External identity provider not configured.",
                },
                status_code=501,
            )

        verifier = getattr(app.state, "verify_id_token", None) or _default_verify_google_id_token
        try:
            if verifier is _default_verify_google_id_token:
                verified = await asyncio.to_thread(
                    verifier, req.idToken, expected_audience
                )
            else:
                result = verifier(req.idToken, expected_audience)
                if inspect.isawaitable(result):
                    verified = await result
                else:
                    verified = result
        except AuthError as exc:
            metrics.record_error(exc.code)
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                status_code=401,
            )
        except Exception as exc:
            logger.warning("auth_bootstrap_verifier_failed err=%s", type(exc).__name__)
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                status_code=401,
            )

        if not isinstance(verified, dict):
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                status_code=401,
            )

        aud = verified.get("aud")
        if aud is not None:
            if not isinstance(aud, str) or not hmac.compare_digest(
                aud.strip().encode("utf-8"),
                expected_audience.encode("utf-8"),
            ):
                metrics.record_error("AUTH_INVALID")
                return JSONResponse(
                    {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                    status_code=401,
                )

        if "email_verified" in verified and not _is_truthy_email_verified(
            verified.get("email_verified")
        ):
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                status_code=401,
            )

        raw_sub = verified.get("sub")
        if not isinstance(raw_sub, str) or not raw_sub.strip():
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                status_code=401,
            )

        try:
            token_str, claims = issue_token(
                raw_sub.strip(),
                cfg.raw_auth_secret(),
                ttl_seconds=cfg.auth_token_ttl_seconds,
                scope="session",
            )
        except AuthError as exc:
            metrics.record_error(exc.code)
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Invalid or unverified identity token."},
                status_code=401,
            )

        return JSONResponse(
            {
                "token": token_str,
                "tokenType": "Bearer",
                "userId": claims.sub,
                "expiresAt": claims.exp,
                "ttlSeconds": cfg.auth_token_ttl_seconds,
                "scope": claims.scope,
            }
        )

    @app.post("/api/auth/refresh")
    async def api_auth_refresh(
        body: RefreshRequest | None = None,
        authorization: str | None = Header(default=None),
    ) -> JSONResponse:
        existing = extract_bearer_token(authorization) or (
            body.token if body and body.token else None
        )
        if not existing:
            metrics.record_error("AUTH_INVALID")
            return JSONResponse(
                {"error": "AUTH_INVALID", "message": "Missing token to refresh."},
                status_code=401,
            )
        try:
            token_str, claims = refresh_token(
                existing,
                cfg.raw_auth_secret(),
                ttl_seconds=cfg.auth_token_ttl_seconds,
            )
        except AuthError as exc:
            metrics.record_error(exc.code)
            return JSONResponse(
                {"error": exc.code, "message": exc.message},
                status_code=exc.status_code,
            )
        return JSONResponse(
            {
                "token": token_str,
                "tokenType": "Bearer",
                "userId": claims.sub,
                "expiresAt": claims.exp,
                "ttlSeconds": cfg.auth_token_ttl_seconds,
                "scope": claims.scope,
            }
        )

    @app.websocket("/ws")
    async def websocket_endpoint(ws: WebSocket) -> None:
        if getattr(app.state, "is_shutting_down", False):
            await ws.close(
                code=status.WS_1001_GOING_AWAY, reason="server_shutdown"
            )
            return

        origin = ws.headers.get("origin")
        host = ws.headers.get("host")
        if not _is_origin_allowed(origin, host, cfg.get_allowed_origins()):
            await ws.close(
                code=status.WS_1008_POLICY_VIOLATION, reason="Origin denied"
            )
            return

        # Auth check: prefer Authorization header, then Sec-WebSocket-Protocol
        # (saathi.bearer.<token>), with ?token= only as explicit fallback.
        verified_user_id: str | None = None
        header_token = extract_bearer_token(ws.headers.get("authorization"))
        subproto_token, matched_subprotocol = _extract_ws_subprotocol_bearer(ws)
        query_token = ws.query_params.get("token")
        accepted_subprotocol: str | None = None
        if header_token:
            token = header_token
        elif subproto_token:
            token = subproto_token
            accepted_subprotocol = matched_subprotocol
        else:
            token = query_token

        if cfg.auth_required:
            if not token:
                metrics.record_error("AUTH_INVALID")
                await ws.close(
                    code=status.WS_1008_POLICY_VIOLATION,
                    reason="AUTH_INVALID",
                )
                return
            try:
                claims = verify_token(token, cfg.raw_auth_secret())
                verified_user_id = claims.sub
            except AuthError as exc:
                metrics.record_error(exc.code)
                await ws.close(
                    code=status.WS_1008_POLICY_VIOLATION, reason=exc.code
                )
                return
        elif token:
            try:
                verified_user_id = verify_token(
                    token, cfg.raw_auth_secret()
                ).sub
            except AuthError:
                verified_user_id = None

        if not cfg.auth_required and verified_user_id is None:
            raw_uid = ws.query_params.get("userId")
            if raw_uid:
                try:
                    verified_user_id = validate_user_id(raw_uid)
                except AuthError:
                    await ws.close(
                        code=status.WS_1008_POLICY_VIOLATION,
                        reason="AUTH_INVALID",
                    )
                    return

        client_ip = _extract_client_ip(
            ws, bool(getattr(cfg, "trust_proxy_headers", True))
        )
        ok, err_reason = await guard.try_acquire(client_ip)
        if not ok:
            if err_reason == "rate_limited":
                metrics.record_rate_limit_rejection()
                metrics.record_error("RATE_LIMITED")
            else:
                metrics.record_error("MAX_SESSIONS")
            await ws.close(
                code=status.WS_1013_TRY_AGAIN_LATER,
                reason=err_reason or "busy",
            )
            return

        sem_acquired = False
        user_acquired = False
        controller: SessionController | None = None
        user_key = verified_user_id

        try:
            await concurrency_sem.acquire()
            sem_acquired = True

            async def send_json(payload: dict[str, object]) -> None:
                try:
                    await ws.send_json(payload)
                except (WebSocketDisconnect, RuntimeError):
                    return

            async def send_bytes(payload: bytes) -> None:
                try:
                    await ws.send_bytes(payload)
                except (WebSocketDisconnect, RuntimeError):
                    return

            controller = SessionController(
                settings=cfg,
                send_json=send_json,
                send_bytes=send_bytes,
                live_quota_tracker=live_quota,
                metrics=metrics,
                user_id=user_key,
                genai_client=getattr(app.state, "genai_client", None),
            )

            # Enforce per-user concurrency / rate limit when a user identity is known
            if user_key is not None:
                uq_ok, uq_reason = await user_quota.try_acquire(
                    user_key, controller.session_id
                )
                if not uq_ok:
                    if uq_reason == "DUPLICATE_SESSION":
                        metrics.record_duplicate_rejection()
                        metrics.record_error("DUPLICATE_SESSION")
                        await ws.close(
                            code=status.WS_1008_POLICY_VIOLATION,
                            reason="DUPLICATE_SESSION",
                        )
                    else:
                        metrics.record_rate_limit_rejection()
                        metrics.record_error("RATE_LIMITED")
                        await ws.close(
                            code=status.WS_1013_TRY_AGAIN_LATER,
                            reason="RATE_LIMITED",
                        )
                    return
                user_acquired = True

            if accepted_subprotocol is not None:
                await ws.accept(subprotocol=accepted_subprotocol)
            else:
                await ws.accept()
            async with registry_lock:
                active_registry[controller.session_id] = (controller, ws)
            metrics.session_started()
            started_at = time.monotonic()
            logger.info("session=%s connected", controller.session_id)

            # Transport-level keepalive uses RFC 6455 WS ping/pong configured in
            # uvicorn (--ws-ping-interval 30 --ws-ping-timeout 20) and OkHttp so
            # strict ServerMessage decoders (Android/web) never see an untyped
            # JSON heartbeat frame and cfg.idle_timeout_seconds still measures
            # real client activity on ws.receive().
            while not controller.stopped and not getattr(
                app.state, "is_shutting_down", False
            ):
                elapsed = time.monotonic() - started_at
                if elapsed >= cfg.max_session_seconds:
                    await controller.emit_error(
                        "max_session_exceeded",
                        "Maximum session duration reached.",
                        recoverable=True,
                    )
                    break

                try:
                    message = await asyncio.wait_for(
                        ws.receive(),
                        timeout=cfg.idle_timeout_seconds,
                    )
                except asyncio.TimeoutError:
                    await controller.emit_error(
                        "idle_timeout",
                        "Session timed out due to inactivity.",
                        recoverable=True,
                    )
                    break

                mtype = message.get("type")
                if mtype == "websocket.disconnect":
                    break
                if "text" in message and message["text"] is not None:
                    await controller.handle_raw_text(str(message["text"]))
                elif "bytes" in message and message["bytes"] is not None:
                    await controller.handle_raw_bytes(bytes(message["bytes"]))
        except WebSocketDisconnect:
            pass
        finally:
            if controller is not None:
                async with registry_lock:
                    removed = active_registry.pop(controller.session_id, None)
                if removed is not None:
                    metrics.session_ended()
                await controller.close()
                if user_acquired and user_key is not None:
                    await user_quota.release(user_key, controller.session_id)
                logger.info("session=%s disconnected", controller.session_id)
            if sem_acquired:
                concurrency_sem.release()
            await guard.release()

    # Serve built web assets from web/dist when present (SPA fallback).
    web_dist = Path(__file__).resolve().parents[2] / "web" / "dist"
    if web_dist.is_dir():
        assets_dir = web_dist / "assets"
        if assets_dir.is_dir():
            app.mount("/assets", StaticFiles(directory=str(assets_dir)), name="assets")

        @app.get("/downloads/saathi-android.apk")
        async def download_android_apk():
            apk_file = web_dist / "downloads" / "saathi-android.apk"
            if apk_file.is_file():
                return FileResponse(
                    str(apk_file),
                    media_type="application/vnd.android.package-archive",
                    filename="Saathi-Android-v0.1.5.apk",
                )
            return JSONResponse({"error": "apk_not_found"}, status_code=404)

        @app.get("/{full_path:path}")
        async def serve_spa(full_path: str):
            candidate = (web_dist / full_path).resolve()
            if (
                full_path
                and candidate.is_file()
                and web_dist.resolve() in candidate.parents
            ):
                return FileResponse(str(candidate))
            index_file = web_dist / "index.html"
            if index_file.is_file():
                return FileResponse(str(index_file))
            return JSONResponse({"error": "not_found"}, status_code=404)

    return app


app = create_app()
