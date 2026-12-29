"""Tests for auth tokens, UserQuotaGuard, MetricsRegistry, HTTP endpoints, graceful shutdown, and privacy enforcement."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
import time

from fastapi import WebSocketDisconnect
from fastapi.testclient import TestClient
import pytest

from app.auth import (
    AuthError,
    UserQuotaGuard,
    issue_token,
    refresh_token,
    verify_token,
)
from app.config import Settings
from app.main import create_app
from app.metrics import MetricsRegistry, compute_percentile
from app.session import SessionController


class _FakeTx:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []
        self.bytes: list[bytes] = []

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(payload)

    async def send_bytes(self, payload: bytes) -> None:
        self.bytes.append(payload)

    def of_type(self, mtype: str) -> list[dict[str, object]]:
        return [m for m in self.sent if m.get("type") == mtype]


async def _wait_for(predicate, timeout: float = 1.5) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Timed out waiting for condition")


def test_config_redacted_summary_never_exposes_secrets() -> None:
    secret_val = "super-secret-hmac-value-xyz"
    gem_key = "AIzaSyFAKEKEY999999999"
    cfg = Settings(
        AUTH_SECRET=secret_val,
        GEMINI_API_KEY=gem_key,
        AUTH_REQUIRED=True,
    )
    summary = cfg.redacted_summary()
    serialized = json.dumps(summary)
    assert secret_val not in serialized
    assert gem_key not in serialized
    assert summary["authRequired"] is True
    assert summary["defaultVoiceId"] == "Fola"
    assert summary["primaryAgentModel"] == "gemini-helium"
    assert summary["evaluatorModel"] == "gemini-4-carbon"
    assert summary["optionalTiebreakerModel"] == "gemini-4-neon"
    assert summary["geminiKeyConfigured"] is True

    # Empty AUTH_SECRET generates non-empty ephemeral fallback
    ephemeral = Settings(AUTH_SECRET="")
    assert len(ephemeral.raw_auth_secret()) >= 32


def test_hmac_token_issue_verify_expiry_tamper_and_refresh() -> None:
    secret = "unit-test-secret-key"
    t0 = 1_750_000_000
    token, claims = issue_token("user_42", secret, ttl_seconds=600, now=t0)
    assert claims.sub == "user_42"
    assert claims.exp == t0 + 600

    verified = verify_token(token, secret, now=t0 + 100)
    assert verified.sub == "user_42"
    assert verified.jti == claims.jti

    # Tampered signature fails
    bad_sig = token[:-2] + ("AA" if token[-2:] != "AA" else "BB")
    with pytest.raises(AuthError) as exc_info:
        verify_token(bad_sig, secret, now=t0 + 100)
    assert exc_info.value.code == "AUTH_INVALID"

    # Wrong secret fails
    with pytest.raises(AuthError):
        verify_token(token, "wrong-secret", now=t0 + 100)

    # Expired token fails
    with pytest.raises(AuthError) as exp_err:
        verify_token(token, secret, now=t0 + 600)
    assert exp_err.value.code == "AUTH_EXPIRED"

    # Refresh within grace succeeds with fresh jti and extended exp
    refreshed, new_claims = refresh_token(
        token, secret, ttl_seconds=1800, grace_seconds=300, now=t0 + 650
    )
    assert refreshed != token
    assert new_claims.sub == "user_42"
    assert new_claims.jti != claims.jti
    assert new_claims.exp == t0 + 650 + 1800

    # Refresh beyond grace fails
    with pytest.raises(AuthError) as expired_ref:
        refresh_token(token, secret, ttl_seconds=1800, grace_seconds=300, now=t0 + 1000)
    assert expired_ref.value.code == "AUTH_EXPIRED"


@pytest.mark.asyncio
async def test_user_quota_guard_concurrency_and_rate_limit() -> None:
    guard = UserQuotaGuard(max_sessions_per_user=1, rate_limit_per_min=3, window_seconds=60.0)
    now = time.monotonic()

    ok, err = await guard.try_acquire("alice", "s1", now=now)
    assert ok is True and err is None

    # Duplicate active session rejected
    ok2, err2 = await guard.try_acquire("alice", "s2", now=now + 1)
    assert ok2 is False and err2 == "DUPLICATE_SESSION"

    # Release and re-acquire within rate limit
    await guard.release("alice", "s1")
    assert await guard.active_for_user("alice") == 0

    assert (await guard.try_acquire("alice", "s2", now=now + 2))[0] is True
    await guard.release("alice", "s2")
    assert (await guard.try_acquire("alice", "s3", now=now + 3))[0] is True
    await guard.release("alice", "s3")

    # 4th attempt in 60s window hits rate limit
    ok4, err4 = await guard.try_acquire("alice", "s4", now=now + 4)
    assert ok4 is False and err4 == "RATE_LIMITED"

    # After sliding window expires, allowed again
    ok5, err5 = await guard.try_acquire("alice", "s5", now=now + 65)
    assert ok5 is True and err5 is None
    await guard.release("alice", "s5")
    assert await guard.evict_expired_buckets(now=now + 130) >= 1


def test_metrics_registry_percentiles_and_zero_pii_snapshot() -> None:
    assert compute_percentile([], 50) == 0.0
    assert compute_percentile([10.0], 95) == 10.0
    assert compute_percentile([1.0, 2.0, 3.0, 4.0, 5.0], 50) == 3.0
    assert compute_percentile([10.0, 20.0, 30.0, 40.0], 95) == pytest.approx(38.5)

    reg = MetricsRegistry()
    reg.session_started()
    reg.record_transition("IDLE", "INITIALIZING")
    reg.record_routing(0, 0.8, 0.0)
    reg.record_routing(1, 12.4, 0.0002)
    reg.record_task_completed(cost_usd=0.0)
    reg.record_error("TARGET_NOT_FOUND")
    reg.record_privacy_pause()
    reg.record_duplicate_rejection()
    reg.record_rate_limit_rejection()
    reg.record_message()
    reg.session_ended()

    snap = reg.snapshot()
    assert snap["activeSessions"] == 0
    assert snap["totalSessions"] == 1
    assert snap["messagesProcessed"] == 1
    assert snap["stateTransitions"] == {"IDLE->INITIALIZING": 1}
    assert snap["routingLevels"] == {"L0": 1, "L1": 1, "L2": 0, "L3": 0}
    assert snap["stepLatencyMs"]["count"] == 2
    assert snap["estimatedCostUsd"]["completedTasks"] == 1
    assert snap["errorCounts"] == {"TARGET_NOT_FOUND": 1}
    assert snap["privacyPauses"] == 1
    assert snap["duplicateRejections"] == 1
    assert snap["rateLimitRejections"] == 1


def test_http_readyz_voices_metrics_and_auth_enforcement() -> None:
    issuer_key = "issuer-secret-key-for-tests-123456"
    cfg = Settings(
        _env_file=None,
        AUTH_REQUIRED=True,
        AUTH_SECRET="http-auth-test-secret",
        SAATHI_TOKEN_ISSUER_KEY=issuer_key,
        MAX_CONCURRENT_SESSIONS=2,
        MAX_SESSIONS_PER_USER=1,
        SAATHI_AGENT_MODE="deterministic",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        # /readyz returns 200 when ready
        r_ready = client.get("/readyz")
        assert r_ready.status_code == 200
        assert r_ready.json()["ready"] is True

        # /readyz returns 503 when shutting down
        app.state.is_shutting_down = True
        r_drain = client.get("/readyz")
        assert r_drain.status_code == 503
        assert r_drain.json()["status"] == "draining"
        app.state.is_shutting_down = False

        # /readyz returns 503 at hard capacity
        app.state.guard.active_sessions = 2
        r_cap = client.get("/readyz")
        assert r_cap.status_code == 503
        assert r_cap.json()["status"] == "at_capacity"
        app.state.guard.active_sessions = 0

        # /api/voices returns Fola default without any API key
        r_voices = client.get("/api/voices")
        assert r_voices.status_code == 200
        voices_body = r_voices.json()
        assert voices_body["defaultVoiceId"] == "Fola"
        assert any(v["id"] == "Fola" and v["isDefault"] is True for v in voices_body["voices"])

        # /api/metrics is auth-gated when AUTH_REQUIRED=true
        assert client.get("/api/metrics").status_code == 401

        # Issue token requires valid X-Saathi-Issuer-Key
        r_unauth = client.post("/api/auth/token", json={"userId": "senior_01"})
        assert r_unauth.status_code == 401
        assert r_unauth.json() == {
            "error": "AUTH_INVALID",
            "message": "Issuer authentication required.",
        }

        r_wrong = client.post(
            "/api/auth/token",
            json={"userId": "senior_01"},
            headers={"X-Saathi-Issuer-Key": "wrong-issuer-key-000000000000"},
        )
        assert r_wrong.status_code == 401
        assert r_wrong.json()["error"] == "AUTH_INVALID"

        # Valid issuer key issues a token strictly scoped to "session"
        r_tok = client.post(
            "/api/auth/token",
            json={"userId": "senior_01"},
            headers={"X-Saathi-Issuer-Key": issuer_key},
        )
        assert r_tok.status_code == 200
        tok_body = r_tok.json()
        tok = tok_body["token"]
        assert tok_body["scope"] == "session"
        assert "http-auth-test-secret" not in r_tok.text
        assert issuer_key not in r_tok.text

        # Arbitrary elevated scopes are rejected when AUTH_REQUIRED=true
        r_admin = client.post(
            "/api/auth/token",
            json={"userId": "senior_01", "scope": "admin"},
            headers={"X-Saathi-Issuer-Key": issuer_key},
        )
        assert r_admin.status_code == 403
        assert r_admin.json()["error"] == "AUTH_INVALID"

        # Authorized /api/metrics succeeds (header and query param)
        r_m = client.get("/api/metrics", headers={"Authorization": f"Bearer {tok}"})
        assert r_m.status_code == 200
        assert "routingLevels" in r_m.json()
        assert client.get(f"/api/metrics?token={tok}").status_code == 200

        # Refresh token works
        r_ref = client.post("/api/auth/refresh", headers={"Authorization": f"Bearer {tok}"})
        assert r_ref.status_code == 200
        new_tok = r_ref.json()["token"]
        assert new_tok != tok

        # WS /ws rejects unauthenticated connection and ?userId= spoofing when AUTH_REQUIRED=true
        with pytest.raises(WebSocketDisconnect) as unauth_ws:
            with client.websocket_connect("/ws"):
                pass
        assert unauth_ws.value.code == 1008

        with pytest.raises(WebSocketDisconnect) as spoof_ws:
            with client.websocket_connect("/ws?userId=spoofed_admin"):
                pass
        assert spoof_ws.value.code == 1008

        # WS /ws accepts authenticated connection and rejects duplicate session for same user
        with client.websocket_connect(f"/ws?token={new_tok}") as ws1:
            ws1.send_json(
                {
                    "type": "voice_config",
                    "locale": "en-IN",
                    "voiceId": "Fola",
                    "speechRate": 1.0,
                }
            )
            seen_phases: list[str] = []
            for _ in range(5):
                msg = ws1.receive_json()
                assert msg["type"] == "session_state"
                seen_phases.append(msg["phase"])
                if msg["phase"] == "CONNECTED":
                    break
            assert seen_phases == ["INITIALIZING", "CONNECTING", "CONNECTED"]

            # Second simultaneous WS with same user token is rejected
            with pytest.raises(WebSocketDisconnect) as dup_ws:
                with client.websocket_connect(f"/ws?token={new_tok}"):
                    pass
            assert dup_ws.value.code == 1008

            ws1.send_json({"type": "stop", "reason": "user_stop"})


def test_ws_auth_transports_header_subprotocol_expiry_and_refresh() -> None:
    secret = "ws-auth-transport-test-secret-0123456789"
    issuer_key = "ws-issuer-key-for-tests-0123456789"
    cfg = Settings(
        _env_file=None,
        SAATHI_ENV="staging",
        AUTH_REQUIRED=True,
        AUTH_SECRET=secret,
        SAATHI_TOKEN_ISSUER_KEY=issuer_key,
        ALLOWED_ORIGINS="https://staging.saathi.example",
        MAX_CONCURRENT_SESSIONS=4,
        MAX_SESSIONS_PER_USER=1,
        SAATHI_AGENT_MODE="deterministic",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        r_tok = client.post(
            "/api/auth/token",
            json={"userId": "user_hdr"},
            headers={"X-Saathi-Issuer-Key": issuer_key},
        )
        assert r_tok.status_code == 200
        tok = r_tok.json()["token"]

        # (a) Authorization: Bearer <token> header
        with client.websocket_connect(
            "/ws?userId=spoofed_other",
            headers={"Authorization": f"Bearer {tok}"},
        ) as ws_hdr:
            ws_hdr.send_json(
                {
                    "type": "voice_config",
                    "locale": "en-IN",
                    "voiceId": "Fola",
                    "speechRate": 1.0,
                }
            )
            assert ws_hdr.receive_json()["type"] == "session_state"
            # Duplicate session for user_hdr proves ?userId=spoofed_other was ignored
            with pytest.raises(WebSocketDisconnect) as dup_ws:
                with client.websocket_connect(
                    "/ws?userId=different_user",
                    headers={"Authorization": f"Bearer {tok}"},
                ):
                    pass
            assert dup_ws.value.code == 1008
            ws_hdr.send_json({"type": "stop", "reason": "user_stop"})

        # (b) Sec-WebSocket-Protocol: saathi.bearer.<token>
        subproto = f"saathi.bearer.{tok}"
        with client.websocket_connect("/ws", subprotocols=[subproto]) as ws_sub:
            assert ws_sub.accepted_subprotocol == subproto
            ws_sub.send_json(
                {
                    "type": "voice_config",
                    "locale": "en-IN",
                    "voiceId": "Fola",
                    "speechRate": 1.0,
                }
            )
            assert ws_sub.receive_json()["type"] == "session_state"
            ws_sub.send_json({"type": "stop", "reason": "user_stop"})

        # Invalid token rejected (1008) on header and subprotocol
        with pytest.raises(WebSocketDisconnect) as bad_hdr:
            with client.websocket_connect(
                "/ws", headers={"Authorization": "Bearer not.a-valid-token"}
            ):
                pass
        assert bad_hdr.value.code == 1008

        with pytest.raises(WebSocketDisconnect) as bad_sub:
            with client.websocket_connect(
                "/ws", subprotocols=["saathi.bearer.not.a-valid-token"]
            ):
                pass
        assert bad_sub.value.code == 1008

        # Expired token rejected (1008) on header and subprotocol
        expired_tok, _ = issue_token("user_exp", secret, ttl_seconds=60, now=1_000_000)
        with pytest.raises(WebSocketDisconnect) as exp_hdr:
            with client.websocket_connect(
                "/ws", headers={"Authorization": f"Bearer {expired_tok}"}
            ):
                pass
        assert exp_hdr.value.code == 1008

        with pytest.raises(WebSocketDisconnect) as exp_sub:
            with client.websocket_connect(
                "/ws", subprotocols=[f"saathi.bearer.{expired_tok}"]
            ):
                pass
        assert exp_sub.value.code == 1008

        # Refresh token works and new token connects cleanly via subprotocol
        r_ref = client.post(
            "/api/auth/refresh",
            headers={"Authorization": f"Bearer {tok}"},
        )
        assert r_ref.status_code == 200
        refreshed = r_ref.json()["token"]
        assert refreshed != tok
        assert r_ref.json()["scope"] == "session"

        ref_subproto = f"saathi.bearer.{refreshed}"
        with client.websocket_connect("/ws", subprotocols=[ref_subproto]) as ws_ref:
            assert ws_ref.accepted_subprotocol == ref_subproto
            ws_ref.send_json({"type": "stop", "reason": "user_stop"})


def test_token_issuer_key_required_for_non_local_even_without_auth_required() -> None:
    issuer_key = "staging-issuer-key-0123456789"
    cfg = Settings(
        _env_file=None,
        SAATHI_ENV="staging",
        AUTH_REQUIRED=False,
        SAATHI_TOKEN_ISSUER_KEY=issuer_key,
        ALLOWED_ORIGINS="https://staging.saathi.example",
    )
    app = create_app(cfg)
    with TestClient(app) as client:
        assert client.post("/api/auth/token", json={"userId": "u1"}).status_code == 401
        r_ok = client.post(
            "/api/auth/token",
            json={"userId": "u1"},
            headers={"X-Saathi-Issuer-Key": issuer_key},
        )
        assert r_ok.status_code == 200


@pytest.mark.parametrize("env", ["staging", "production"])
def test_validate_deployment_config_requires_token_issuer_key(env: str) -> None:
    strong_secret = "s" * 32
    valid_issuer = "k" * 24

    # Missing SAATHI_TOKEN_ISSUER_KEY fails fast
    with pytest.raises(ValueError, match="SAATHI_TOKEN_ISSUER_KEY"):
        Settings(
            _env_file=None,
            SAATHI_ENV=env,
            AUTH_REQUIRED=True,
            AUTH_SECRET=strong_secret,
            ALLOWED_ORIGINS="https://saathi.example.com",
        ).validate_deployment_config()

    # Blank SAATHI_TOKEN_ISSUER_KEY fails fast
    with pytest.raises(ValueError, match="SAATHI_TOKEN_ISSUER_KEY"):
        Settings(
            _env_file=None,
            SAATHI_ENV=env,
            AUTH_REQUIRED=True,
            AUTH_SECRET=strong_secret,
            SAATHI_TOKEN_ISSUER_KEY="   ",
            ALLOWED_ORIGINS="https://saathi.example.com",
        ).validate_deployment_config()

    # Short SAATHI_TOKEN_ISSUER_KEY (< 24 chars) fails fast
    with pytest.raises(ValueError, match="SAATHI_TOKEN_ISSUER_KEY"):
        Settings(
            _env_file=None,
            SAATHI_ENV=env,
            AUTH_REQUIRED=True,
            AUTH_SECRET=strong_secret,
            SAATHI_TOKEN_ISSUER_KEY="short-key-123",
            ALLOWED_ORIGINS="https://saathi.example.com",
        ).validate_deployment_config()

    # Valid SAATHI_TOKEN_ISSUER_KEY passes and raw helper strips whitespace
    valid_cfg = Settings(
        _env_file=None,
        SAATHI_ENV=env,
        AUTH_REQUIRED=True,
        AUTH_SECRET=strong_secret,
        SAATHI_TOKEN_ISSUER_KEY=f"  {valid_issuer}  ",
        ALLOWED_ORIGINS="https://saathi.example.com",
    )
    valid_cfg.validate_deployment_config()
    assert valid_cfg.raw_token_issuer_key() == valid_issuer
    assert valid_issuer not in json.dumps(valid_cfg.redacted_summary())


def test_release_gate_defaults_disable_auto_mode() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    dockerfile = (repo_root / "Dockerfile").read_text(encoding="utf-8")
    env_example = (repo_root / ".env.example").read_text(encoding="utf-8")

    assert "ALLOW_AUTO_MODE=false" in dockerfile
    assert "ALLOW_AUTO_MODE=true" not in dockerfile
    assert "local defaults only" in dockerfile.lower()

    assert "ALLOW_AUTO_MODE=false" in env_example
    assert "ALLOW_AUTO_MODE=true" not in env_example
    assert "SAATHI_TOKEN_ISSUER_KEY=replace_with_issuer_secret_for_staging_and_prod" in env_example
    assert "local defaults only" in env_example.lower()


@pytest.mark.asyncio
async def test_session_v2_privacy_gate_and_stale_screen_handling() -> None:
    tx = _FakeTx()
    metrics = MetricsRegistry()
    ctrl = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        metrics=metrics,
    )

    # 1. Voice config updates default voice & activates v2 session_state
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "voice_config",
                "locale": "hi-IN",
                "voiceId": "Fola",
                "speechRate": 0.9,
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("session_state")) >= 1)
    assert ctrl.voice_id == "Fola"
    assert ctrl.speech_rate == 0.9

    # 2. Intent + safe screen observation produces agent_guidance
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "task_intent",
                "intentText": "Turn on Wi-Fi",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            }
        )
    )
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "screen_observation",
                "appPackage": "com.android.settings",
                "appLabel": "Settings",
                "screenTitle": "Network",
                "screenVersion": 2,
                "timestampMs": 1000,
                "viewportWidth": 1080,
                "viewportHeight": 2400,
                "orientation": "portrait",
                "elements": [
                    {
                        "id": "el_wifi",
                        "text": "Wi-Fi",
                        "role": "switch",
                        "clickable": True,
                        "checkable": True,
                        "checked": False,
                        "enabled": True,
                        "visible": True,
                    }
                ],
                "sensitiveDetected": False,
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("highlight")) >= 1)
    hl = tx.of_type("highlight")[-1]
    assert hl["controlId"] == "el_wifi"
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "highlight_result",
                "requestId": hl["requestId"],
                "controlId": hl["controlId"],
                "screenRev": hl["screenRev"],
                "goalRev": hl["goalRev"],
                "guidanceRev": hl["guidanceRev"],
                "rendered": True,
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("agent_guidance")) >= 1)
    assert tx.of_type("agent_guidance")[0]["targetElementId"] == "el_wifi"
    assert tx.of_type("agent_guidance")[0]["highlightRendered"] is True

    # 3. Stale screenVersion emits STALE_SCREEN typed_error
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "screen_observation",
                "appPackage": "com.android.settings",
                "screenVersion": 1,
                "timestampMs": 1001,
                "viewportWidth": 1080,
                "viewportHeight": 2400,
                "elements": [],
                "sensitiveDetected": False,
            }
        )
    )
    await _wait_for(
        lambda: any(e["diagnosticCode"] == "STALE_SCREEN" for e in tx.of_type("typed_error"))
    )

    # 4. Sensitive screen enters PRIVACY_RESTRICTED and suppresses guidance
    guidance_before = len(tx.of_type("agent_guidance"))
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "screen_observation",
                "appPackage": "com.bank.demo",
                "screenVersion": 3,
                "timestampMs": 1002,
                "viewportWidth": 1080,
                "viewportHeight": 2400,
                "elements": [],
                "sensitiveDetected": True,
            }
        )
    )
    await _wait_for(lambda: ctrl.privacy_active is True)
    assert ctrl.state_machine.current_phase.value == "PRIVACY_RESTRICTED"
    assert any(
        e["diagnosticCode"] in ("PRIVACY_BLOCKED", "PRIVACY_PIN_OTP")
        for e in tx.of_type("typed_error")
    )

    # Safe screen alone MUST NOT auto-exit privacy mode
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "screen_observation",
                "appPackage": "com.android.settings",
                "screenVersion": 4,
                "timestampMs": 1003,
                "viewportWidth": 1080,
                "viewportHeight": 2400,
                "elements": [
                    {
                        "id": "el_wifi",
                        "text": "Wi-Fi",
                        "role": "switch",
                        "clickable": True,
                        "enabled": True,
                        "visible": True,
                    }
                ],
                "sensitiveDetected": False,
            }
        )
    )
    await asyncio.sleep(0.05)
    assert ctrl.privacy_active is True
    assert len(tx.of_type("agent_guidance")) == guidance_before

    # privacy_state(active=False, userConfirmedResume=False) MUST NOT exit
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "privacy_state",
                "active": False,
                "reason": "left_private_screen",
                "micMuted": False,
                "userConfirmedResume": False,
            }
        )
    )
    await asyncio.sleep(0.05)
    assert ctrl.privacy_active is True

    # privacy_state(active=False, userConfirmedResume=True) on safe screen exits cleanly
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "privacy_state",
                "active": False,
                "reason": "left_private_screen",
                "micMuted": False,
                "userConfirmedResume": True,
            }
        )
    )
    await _wait_for(lambda: ctrl.privacy_active is False)
    assert ctrl.state_machine.current_phase.value == "CONNECTED"

    snap = metrics.snapshot()
    assert snap["privacyPauses"] == 1
    assert snap["errorCounts"]["STALE_SCREEN"] == 1
    await ctrl.close()
