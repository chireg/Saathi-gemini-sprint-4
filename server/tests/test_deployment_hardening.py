"""Deployment hardening tests: ActionLedger, kill switch, fail-closed config,
booking/security caution gates, and concurrent authenticated session isolation.
"""

from __future__ import annotations

import asyncio
import json
from typing import Any

from fastapi.testclient import TestClient
import pytest
from starlette.websockets import WebSocketDisconnect

from app.agent.grounding import ground_and_validate_step, is_caution_element
from app.agent.models import AgentStepResponse
from app.auth import AuthError, issue_token, verify_token
from app.config import Settings
from app.main import create_app
from app.protocol import (
    ActionResultMessage,
    ExecutionModeMessage,
    ScreenObservationMessage,
    UiElement,
)
from app.session import SessionController


_STRONG_SECRET = "prod-hmac-secret-at-least-32-bytes-long!"
_ISSUER_KEY = "prod-issuer-key-at-least-24-bytes!"
_FAKE_GEMINI_KEY = "AIzaSyTESTKEY0000000000000000000000"


class _Recorder:
    def __init__(self) -> None:
        self.sent: list[dict[str, object]] = []
        self.audio: list[bytes] = []
        self.on_emit = None

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(payload)
        if self.on_emit is not None:
            res = self.on_emit(payload)
            if asyncio.iscoroutine(res):
                await res

    async def send_bytes(self, payload: bytes) -> None:
        self.audio.append(payload)

    def of_type(self, msg_type: str) -> list[dict[str, object]]:
        return [m for m in self.sent if m.get("type") == msg_type]


def _make_obs(
    screen_version: int,
    *,
    app_package: str = "com.example.demo",
    elements: list[UiElement] | None = None,
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel="Demo",
        screenTitle="Main",
        screenVersion=screen_version,
        timestampMs=1000 + screen_version * 100,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=elements
        or [
            UiElement(
                id="el_btn",
                text="Continue",
                role="button",
                clickable=True,
                enabled=True,
                visible=True,
            )
        ],
    )


async def _wait_for(predicate, timeout: float = 1.5) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Timed out waiting for condition")


# ---------------------------------------------------------------------------
# 1. ActionLedger transitions & bounded capacity
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_action_ledger_dispatched_then_verified_on_next_screen() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_make_obs(1))

        seen_statuses: list[str] = []

        async def _ack_ok(payload: dict[str, object]) -> None:
            if payload.get("type") == "perform_action":
                req_id = str(payload["requestId"])
                seen_statuses.append(ctrl.action_ledger[req_id].status)
                await ctrl._handle_action_result(
                    ActionResultMessage(
                        requestId=req_id,
                        action=payload["action"],  # type: ignore[arg-type]
                        targetElementId=payload.get("targetElementId"),  # type: ignore[arg-type]
                        screenVersion=int(payload["screenVersion"]),  # type: ignore[arg-type]
                        goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                        guidanceRev=int(payload["guidanceRev"]),  # type: ignore[arg-type]
                        executed=True,
                    )
                )

        tx.on_emit = _ack_ok
        outcome = await ctrl.request_v2_action(
            action="tap",
            target_element_id="el_btn",
            screen_version=1,
            guidance_rev=1,
        )
        assert outcome.executed is True
        assert seen_statuses == ["dispatched"]

        # executed=True transitions dispatched -> acknowledged until postcondition verifies.
        snap = ctrl.get_action_ledger_snapshot()
        assert len(snap) == 1
        assert snap[0]["status"] == "acknowledged"
        assert snap[0]["screenVersion"] == 1
        assert snap[0]["sourceApp"] == "com.example.demo"

        # Same app with a CHANGED semantic signature verifies the acknowledged tap.
        await ctrl._handle_screen_observation(
            _make_obs(
                2,
                elements=[
                    UiElement(
                        id="el_done",
                        text="Updated",
                        role="button",
                        clickable=True,
                        enabled=True,
                        visible=True,
                    )
                ],
            )
        )
        snap_after = ctrl.get_action_ledger_snapshot()
        assert snap_after[0]["status"] == "verified"
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_action_ledger_negative_postconditions_and_unacked_stay_unknown() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_make_obs(1, app_package="com.example.a"))

        # 1) Unacknowledged dispatched tap + unrelated app switch MUST become unknown (never verified).
        ctrl._record_action_ledger(
            request_id="unacked_tap",
            action="tap",
            target_element_id="el_btn",
            screen_version=1,
            goal_rev=ctrl.domain.goal_rev,
            guidance_rev=1,
            status="dispatched",
            source_app="com.example.a",
            source_semantic_sig=("com.example.a", "Main", (("button", "Continue", "", None, None, True),)),
        )
        await ctrl._handle_screen_observation(_make_obs(2, app_package="com.example.unrelated"))
        assert ctrl.action_ledger["unacked_tap"].status == "unknown"
        assert ctrl.action_ledger["unacked_tap"].reason == "superseded_unacknowledged"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 0

        # 2) Acknowledged tap + unchanged semantic sig stays acknowledged (not verified).
        sig_v2 = ("com.example.unrelated", "Main", (("button", "Continue", "", None, None, True),))
        ctrl._record_action_ledger(
            request_id="acked_same_sig",
            action="tap",
            target_element_id="el_btn",
            screen_version=2,
            goal_rev=ctrl.domain.goal_rev,
            guidance_rev=2,
            status="acknowledged",
            source_app="com.example.unrelated",
            source_semantic_sig=sig_v2,
        )
        await ctrl._handle_screen_observation(_make_obs(3, app_package="com.example.unrelated"))
        assert ctrl.action_ledger["acked_same_sig"].status == "acknowledged"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 0

        # 3) Acknowledged tap + unrelated app switch becomes unknown.
        await ctrl._handle_screen_observation(_make_obs(4, app_package="com.example.other"))
        assert ctrl.action_ledger["acked_same_sig"].status == "unknown"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 0

        # 4) open_app only verifies when new app matches expected_app_name.
        ctrl._record_action_ledger(
            request_id="open_maps_wrong",
            action="open_app",
            target_element_id=None,
            screen_version=4,
            goal_rev=ctrl.domain.goal_rev,
            guidance_rev=3,
            status="acknowledged",
            source_app="com.example.other",
            expected_app_name="Maps",
        )
        await ctrl._handle_screen_observation(_make_obs(5, app_package="com.example.calc"))
        assert ctrl.action_ledger["open_maps_wrong"].status == "unknown"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 0

        ctrl._record_action_ledger(
            request_id="open_maps_ok",
            action="open_app",
            target_element_id=None,
            screen_version=5,
            goal_rev=ctrl.domain.goal_rev,
            guidance_rev=4,
            status="acknowledged",
            source_app="com.example.calc",
            expected_app_name="Maps",
        )
        await ctrl._handle_screen_observation(
            ScreenObservationMessage(
                appPackage="com.google.android.apps.maps",
                appLabel="Maps",
                screenTitle="Explore",
                screenVersion=6,
                timestampMs=2000,
                viewportWidth=1080,
                viewportHeight=2400,
                elements=[],
            )
        )
        assert ctrl.action_ledger["open_maps_ok"].status == "verified"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 1
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_action_ledger_failed_unknown_timeout_cancel_and_cap() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_make_obs(5))

        # 1) failed result
        async def _ack_fail(payload: dict[str, object]) -> None:
            if payload.get("type") == "perform_action":
                req_id = str(payload["requestId"])
                await ctrl._handle_action_result(
                    ActionResultMessage(
                        requestId=req_id,
                        action="tap",
                        targetElementId="el_btn",
                        screenVersion=5,
                        goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                        guidanceRev=1,
                        executed=False,
                        reason="element_not_found",
                    )
                )

        tx.on_emit = _ack_fail
        res_fail = await ctrl.request_v2_action(
            action="tap", target_element_id="el_btn", screen_version=5, guidance_rev=1
        )
        prefix = f"act_{ctrl.session_id[:6]}"
        assert res_fail.executed is False
        assert ctrl.action_ledger[f"{prefix}_1"].status == "failed"
        assert ctrl.action_ledger[f"{prefix}_1"].reason == "element_not_found"

        # 2) unknown result on connection_lost / screen_locked
        for idx, reason in enumerate(("connection_lost", "screen_locked"), start=2):
            async def _ack_unk(payload: dict[str, object], r: str = reason) -> None:
                if payload.get("type") == "perform_action":
                    req_id = str(payload["requestId"])
                    await ctrl._handle_action_result(
                        ActionResultMessage(
                            requestId=req_id,
                            action="scroll_down",
                            screenVersion=5,
                            goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                            guidanceRev=idx,
                            executed=False,
                            reason=r,
                        )
                    )

            tx.on_emit = _ack_unk
            await ctrl.request_v2_action(
                action="scroll_down", screen_version=5, guidance_rev=idx
            )
            assert ctrl.action_ledger[f"{prefix}_{idx}"].status == "unknown"
            assert ctrl.action_ledger[f"{prefix}_{idx}"].reason == reason

        # 3) action_timeout -> unknown (shorten asyncio.wait_for for fast test)
        tx.on_emit = None
        orig_wait_for = asyncio.wait_for

        async def _fast_timeout(coro: Any, timeout: float | None = None):  # type: ignore[no-untyped-def]
            return await orig_wait_for(coro, timeout=0.02)

        monkeypatch = pytest.MonkeyPatch()
        monkeypatch.setattr(asyncio, "wait_for", _fast_timeout)
        try:
            res_to = await ctrl.request_v2_action(
                action="scroll_down", screen_version=5, guidance_rev=4
            )
        finally:
            monkeypatch.undo()
        assert res_to.executed is False
        assert res_to.reason == "action_timeout"
        assert ctrl.action_ledger[f"{prefix}_4"].status == "unknown"
        assert ctrl.action_ledger[f"{prefix}_4"].reason == "action_timeout"

        # 4) cancel with connection_lost -> unknown; cancel with handoff_to_guide -> failed
        task_unk = asyncio.create_task(
            ctrl.request_v2_action(action="scroll_down", screen_version=5, guidance_rev=5)
        )
        await _wait_for(lambda: f"{prefix}_5" in ctrl._pending_actions)
        ctrl._cancel_pending_actions("connection_lost")
        assert (await task_unk).reason == "connection_lost"
        assert ctrl.action_ledger[f"{prefix}_5"].status == "unknown"

        task_fail = asyncio.create_task(
            ctrl.request_v2_action(action="scroll_down", screen_version=5, guidance_rev=6)
        )
        await _wait_for(lambda: f"{prefix}_6" in ctrl._pending_actions)
        ctrl._cancel_pending_actions("handoff_to_guide")
        assert (await task_fail).reason == "handoff_to_guide"
        assert ctrl.action_ledger[f"{prefix}_6"].status == "failed"

        # 5) bounded ledger cap (100 entries max)
        for i in range(120):
            ctrl._record_action_ledger(
                request_id=f"cap_{i}",
                action="scroll_down",
                target_element_id=None,
                screen_version=5,
                goal_rev=1,
                guidance_rev=i,
                status="requested",
            )
        assert len(ctrl.action_ledger) == 100
        assert "cap_0" not in ctrl.action_ledger
        assert "cap_119" in ctrl.action_ledger
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# 2. Server kill switch ALLOW_AUTO_MODE=false & health/redacted summary
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_allow_auto_mode_kill_switch_blocks_execution_mode_and_action() -> None:
    tx = _Recorder()
    settings = Settings(
        _env_file=None,
        SAATHI_ENV="staging",
        ALLOW_AUTO_MODE=False,
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://staging.saathi.example",
        SAATHI_AGENT_MODE="deterministic",
    )
    summary = settings.redacted_summary()
    assert summary["saathiEnv"] == "staging"
    assert summary["allowAutoMode"] is False
    assert _STRONG_SECRET not in json.dumps(summary)
    assert _ISSUER_KEY not in json.dumps(summary)

    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        assert ctrl.execution_mode == "guide"
        state_msgs = tx.of_type("session_state")
        assert any(m.get("reason") == "auto_mode_disabled_by_server" for m in state_msgs)

        # Even if execution_mode were manually toggled, request_v2_action stays blocked.
        ctrl.execution_mode = "auto"
        res = await ctrl.request_v2_action(
            action="open_app", app_name="Settings", screen_version=0, guidance_rev=1
        )
        assert res.executed is False
        assert res.reason == "auto_mode_disabled_by_server"
        assert tx.of_type("perform_action") == []
    finally:
        await ctrl.close()

    app = create_app(settings)
    client = TestClient(app)
    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["env"] == "staging"
    assert body["autoModeEnabled"] is False


# ---------------------------------------------------------------------------
# 3. Fail-closed validate_deployment_config() checks
# ---------------------------------------------------------------------------


def test_validate_deployment_config_staging_and_production() -> None:
    # Local permits defaults.
    local_cfg = Settings(_env_file=None, SAATHI_ENV="local")
    local_cfg.validate_deployment_config()

    # Valid staging config passes.
    valid_staging = Settings(
        _env_file=None,
        SAATHI_ENV="staging",
        SAATHI_AGENT_MODE="deterministic",
        ALLOW_FIXTURE_MODE=False,
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://staging.saathi.example",
    )
    valid_staging.validate_deployment_config()

    # Valid production config passes.
    valid_prod = Settings(
        _env_file=None,
        SAATHI_ENV="production",
        SAATHI_AGENT_MODE="gemini_live",
        GEMINI_API_KEY=_FAKE_GEMINI_KEY,
        ALLOW_FIXTURE_MODE=False,
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://saathi.example.com",
    )
    valid_prod.validate_deployment_config()

    # Fixture mode blocked in staging & production.
    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="ALLOW_FIXTURE_MODE"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                ALLOW_FIXTURE_MODE=True,
                AUTH_REQUIRED=True,
                AUTH_SECRET=_STRONG_SECRET,
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="https://saathi.example.com",
            ).validate_deployment_config()

    # Missing or empty AUTH_SECRET blocked when AUTH_REQUIRED=true.
    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="AUTH_SECRET"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                AUTH_REQUIRED=True,
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="https://saathi.example.com",
            ).validate_deployment_config()

        with pytest.raises(ValueError, match="AUTH_SECRET"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                AUTH_REQUIRED=True,
                AUTH_SECRET="",
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="https://saathi.example.com",
            ).validate_deployment_config()

        with pytest.raises(ValueError, match="32 characters"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                AUTH_REQUIRED=True,
                AUTH_SECRET="too-short-secret",
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="https://saathi.example.com",
            ).validate_deployment_config()

    # gemini_live without real key blocked in staging & production.
    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="GEMINI_API_KEY"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                SAATHI_AGENT_MODE="gemini_live",
                GEMINI_API_KEY="your_gemini_api_key_here",
                AUTH_REQUIRED=True,
                AUTH_SECRET=_STRONG_SECRET,
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="https://saathi.example.com",
            ).validate_deployment_config()

    # Empty or wildcard ALLOWED_ORIGINS blocked in staging & production.
    for env in ("staging", "production"):
        with pytest.raises(ValueError, match="empty"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                AUTH_REQUIRED=True,
                AUTH_SECRET=_STRONG_SECRET,
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="   ",
            ).validate_deployment_config()

        with pytest.raises(ValueError, match=r"\*"):
            Settings(
                _env_file=None,
                SAATHI_ENV=env,
                AUTH_REQUIRED=True,
                AUTH_SECRET=_STRONG_SECRET,
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS="*",
            ).validate_deployment_config()

    # Production requires AUTH_REQUIRED=true and forbids localhost / 127.0.0.1 origins.
    with pytest.raises(ValueError, match="AUTH_REQUIRED"):
        Settings(
            _env_file=None,
            SAATHI_ENV="production",
            AUTH_REQUIRED=False,
            ALLOWED_ORIGINS="https://saathi.example.com",
        ).validate_deployment_config()

    for bad_origin in ("http://localhost:5173", "http://127.0.0.1:8080"):
        with pytest.raises(ValueError, match="localhost"):
            Settings(
                _env_file=None,
                SAATHI_ENV="production",
                AUTH_REQUIRED=True,
                AUTH_SECRET=_STRONG_SECRET,
                SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
                ALLOWED_ORIGINS=bad_origin,
            ).validate_deployment_config()

    # create_app() fails fast on invalid production settings.
    with pytest.raises(ValueError):
        create_app(
            Settings(
                _env_file=None,
                SAATHI_ENV="production",
                AUTH_REQUIRED=False,
                ALLOWED_ORIGINS="https://saathi.example.com",
            )
        )


# ---------------------------------------------------------------------------
# 4. Booking & permission/security caution handback in grounding.py
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "label",
    [
        "Book Now",
        "Confirm Booking",
        "Reserve Now",
        "Request Uber",
        "Confirm Ride",
        "Confirm Pickup",
        "Allow all the time",
        "Grant Permission",
        "Device Admin",
        "Install unknown apps",
        "Disable screen lock",
        "Turn off Play Protect",
        "Remove fingerprint",
    ],
)
def test_grounding_caution_blocks_bookings_and_security_changes(label: str) -> None:
    el = UiElement(
        id="el_caution",
        text=label,
        role="button",
        clickable=True,
        enabled=True,
        visible=True,
    )
    assert is_caution_element(el) is True

    obs = _make_obs(1, app_package="com.example.travel", elements=[el])
    step = AgentStepResponse(
        current_goal="Complete action",
        screen_interpretation="Button is visible.",
        recommended_action="tap",
        target_element_id="el_caution",
        supporting_evidence=["el_caution visible"],
        expected_next_state="Action confirmed",
        verification_criteria="Next screen loads",
        clarification_needed=False,
        clarification_question=None,
        spoken_instruction=f"Tap {label}.",
        safety_classification="safe",
    )
    validated, grounded, reason = ground_and_validate_step(step, obs)
    assert grounded is True
    assert reason == "caution_confirm"
    assert validated.safety_classification == "caution_confirm"
    assert validated.recommended_action == "clarify"
    assert validated.target_element_id is None


@pytest.mark.parametrize(
    "label",
    ["Bill History", "Past Bills", "View Bills", "Recent Orders", "Order History", "Statements"],
)
def test_grounding_preserves_readonly_history_allowances(label: str) -> None:
    el = UiElement(
        id="el_hist",
        text=label,
        role="button",
        clickable=True,
        enabled=True,
        visible=True,
    )
    assert is_caution_element(el) is False


# ---------------------------------------------------------------------------
# 5. Two concurrent isolated sessions with AUTH_REQUIRED=true
# ---------------------------------------------------------------------------


def test_concurrent_authenticated_sessions_token_refresh_expiry_and_payload_limit() -> None:
    cfg = Settings(
        _env_file=None,
        SAATHI_ENV="production",
        SAATHI_AGENT_MODE="deterministic",
        ALLOW_FIXTURE_MODE=False,
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://saathi.example.com",
        MAX_CONCURRENT_SESSIONS=10,
        MAX_SESSIONS_PER_USER=1,
        max_json_bytes=2048,
    )
    app = create_app(cfg)
    client = TestClient(app)

    # Unauthenticated /api/metrics rejected.
    assert client.get("/api/metrics").status_code == 401

    # Issue tokens for two distinct users.
    r1 = client.post(
        "/api/auth/token",
        json={"userId": "user_alpha"},
        headers={"X-Saathi-Issuer-Key": _ISSUER_KEY},
    )
    r2 = client.post(
        "/api/auth/token",
        json={"userId": "user_beta"},
        headers={"X-Saathi-Issuer-Key": _ISSUER_KEY},
    )
    assert r1.status_code == 200 and r2.status_code == 200
    tok_a = r1.json()["token"]
    tok_b = r2.json()["token"]

    # Verify issued tokens.
    assert verify_token(tok_a, _STRONG_SECRET).sub == "user_alpha"
    assert verify_token(tok_b, _STRONG_SECRET).sub == "user_beta"

    # Expired token rejected by verify_token and WebSocket.
    expired_tok, _ = issue_token("user_expired", _STRONG_SECRET, ttl_seconds=1, now=1_000_000)
    with pytest.raises(AuthError) as exc_info:
        verify_token(expired_tok, _STRONG_SECRET, now=1_000_010)
    assert exc_info.value.code == "AUTH_EXPIRED"

    with pytest.raises(WebSocketDisconnect) as ws_exc:
        with client.websocket_connect(f"/ws?token={expired_tok}"):
            pass
    assert ws_exc.value.code == 1008

    # Refresh token succeeds and grants access to /api/metrics.
    r_ref = client.post("/api/auth/refresh", json={"token": tok_a})
    assert r_ref.status_code == 200
    tok_a_refreshed = r_ref.json()["token"]
    assert tok_a_refreshed != tok_a
    assert verify_token(tok_a_refreshed, _STRONG_SECRET).sub == "user_alpha"

    m_resp = client.get("/api/metrics", headers={"Authorization": f"Bearer {tok_a_refreshed}"})
    assert m_resp.status_code == 200

    # Two concurrent authenticated WebSocket sessions stay isolated and enforce payload limit.
    with client.websocket_connect(
        f"/ws?token={tok_a_refreshed}",
        headers={"origin": "https://saathi.example.com"},
    ) as ws_a, client.websocket_connect(
        f"/ws?token={tok_b}",
        headers={"origin": "https://saathi.example.com"},
    ) as ws_b:
        ws_a.send_json(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "mode": "deterministic",
            }
        )
        ws_b.send_json(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "hi-IN",
                "mode": "deterministic",
            }
        )

        ready_a = ws_a.receive_json()
        ready_b = ws_b.receive_json()
        assert ready_a["type"] == "session_ready"
        assert ready_b["type"] == "session_ready"
        assert ready_a["sessionId"] != ready_b["sessionId"]
        assert ready_a["locale"] == "en-IN"
        assert ready_b["locale"] == "hi-IN"

        # Oversized payload on session A is rejected without affecting session B.
        oversized = json.dumps({"type": "text_input", "text": "x" * 3000})
        ws_a.send_text(oversized)
        err_a = ws_a.receive_json()
        while err_a.get("type") != "error":
            err_a = ws_a.receive_json()
        assert err_a["code"] in ("payload_too_large", "INVALID_PAYLOAD")

        ws_b.send_json(
            {
                "type": "voice_config",
                "voiceId": "Kore",
                "locale": "hi-IN",
                "speechRate": 1.0,
            }
        )
        state_b = ws_b.receive_json()
        while state_b.get("type") not in ("session_state", "error"):
            state_b = ws_b.receive_json()
        assert state_b["type"] == "session_state"


# ---------------------------------------------------------------------------
# 6. Regression: L0 fallback & grounding never tap Start navigation
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_deterministic_fallback_never_selects_start_navigation() -> None:
    from app.agent.grounding import (
        has_stop_before_start_constraint,
        should_block_start_navigation,
    )

    intent = (
        "Set up walking directions from Chowmahalla Palace to Charminar "
        "and stop before pressing Start navigation"
    )
    assert has_stop_before_start_constraint(intent) is True

    elements = [
        UiElement(
            id="el_origin",
            text="Chowmahalla Palace",
            role="text_field",
            clickable=True,
            enabled=True,
            visible=True,
        ),
        UiElement(
            id="el_dest",
            text="Charminar",
            role="text_field",
            clickable=True,
            enabled=True,
            visible=True,
        ),
        UiElement(
            id="el_tab_drive",
            text="Driving",
            role="tab",
            clickable=True,
            selected=True,
            enabled=True,
            visible=True,
        ),
        UiElement(
            id="el_tab_walk",
            text="Walking",
            role="tab",
            clickable=True,
            selected=False,
            enabled=True,
            visible=True,
        ),
        UiElement(
            id="el_start_nav",
            text="Start",
            role="button",
            clickable=True,
            enabled=True,
            visible=True,
        ),
    ]
    obs = _make_obs(
        1,
        app_package="com.google.android.apps.maps",
        elements=elements,
    )

    start_el = elements[-1]
    assert should_block_start_navigation(start_el, intent) is True
    assert should_block_start_navigation(start_el, "Get walking directions to Charminar") is True
    assert should_block_start_navigation(start_el, "Start navigation to Charminar") is False
    # Text field origin IDs like "el_start" must NOT be confused with Start navigation buttons.
    origin_text_field = UiElement(
        id="el_start", text="India Gate", role="text_field", clickable=True, enabled=True, visible=True
    )
    assert should_block_start_navigation(origin_text_field, intent) is False

    # 1) Grounding rejects direct tap on el_start_nav.
    step = AgentStepResponse(
        current_goal=intent,
        screen_interpretation="Directions screen visible.",
        recommended_action="tap",
        target_element_id="el_start_nav",
        supporting_evidence=["el_start_nav visible"],
        expected_next_state="Navigation starts",
        verification_criteria="Turn-by-turn screen opens",
        clarification_needed=False,
        clarification_question=None,
        spoken_instruction="Tap Start.",
        safety_classification="safe",
    )
    validated, grounded, reason = ground_and_validate_step(
        step, obs, intent_text=intent
    )
    assert grounded is True
    assert reason == "stop_before_start_nav"
    assert validated.target_element_id is None
    assert validated.recommended_action == "clarify"
    assert validated.safety_classification == "caution_confirm"

    # 2) Session fallback & full deterministic-local runtime never emit el_start_nav.
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )

    async def _ack_non_start(payload: dict[str, object]) -> None:
        if payload.get("type") == "perform_action" and payload.get("targetElementId") != "el_start_nav":
            await ctrl._handle_action_result(
                ActionResultMessage(
                    requestId=str(payload["requestId"]),
                    action=payload["action"],  # type: ignore[arg-type]
                    targetElementId=payload.get("targetElementId"),  # type: ignore[arg-type]
                    screenVersion=int(payload["screenVersion"]),  # type: ignore[arg-type]
                    goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                    guidanceRev=int(payload["guidanceRev"]),  # type: ignore[arg-type]
                    executed=True,
                )
            )

    tx.on_emit = _ack_non_start
    try:
        fallback_msg = ctrl._build_fallback_v2_guidance(obs, intent)
        assert fallback_msg.targetElementId != "el_start_nav"

        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(obs)
        await ctrl.apply_v2_intent(intent)
        for pa in tx.of_type("perform_action"):
            assert pa.get("targetElementId") != "el_start_nav"

        blocked = await ctrl.request_v2_action(
            action="tap",
            target_element_id="el_start_nav",
            screen_version=1,
            guidance_rev=1,
        )
        assert blocked.executed is False
        assert blocked.reason == "caution_confirmation_required"
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# 7. /healthz authRequired, /api/auth/bootstrap, and fail-closed /api/auth/token
# ---------------------------------------------------------------------------


def test_healthz_auth_required_and_token_endpoint_stays_fail_closed() -> None:
    local_cfg = Settings(_env_file=None, SAATHI_ENV="local", AUTH_REQUIRED=False)
    assert local_cfg.redacted_summary()["authBootstrapEnabled"] is False
    local_client = TestClient(create_app(local_cfg))
    r_local = local_client.get("/healthz")
    assert r_local.status_code == 200
    assert r_local.json()["authRequired"] is False

    # Staging with AUTH_REQUIRED=false still requires issuer key on /api/auth/token.
    staging_cfg = Settings(
        _env_file=None,
        SAATHI_ENV="staging",
        AUTH_REQUIRED=False,
        ALLOWED_ORIGINS="https://staging.saathi.example",
    )
    staging_client = TestClient(create_app(staging_cfg))
    r_staging_health = staging_client.get("/healthz")
    assert r_staging_health.status_code == 200
    assert r_staging_health.json()["authRequired"] is False
    assert (
        staging_client.post("/api/auth/token", json={"userId": "tester"}).status_code
        == 401
    )

    # Production with AUTH_REQUIRED=true exposes authRequired=true and zero secrets.
    prod_cfg = Settings(
        _env_file=None,
        SAATHI_ENV="production",
        SAATHI_AGENT_MODE="deterministic",
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://saathi.example.com",
    )
    prod_client = TestClient(create_app(prod_cfg))
    r_prod_health = prod_client.get("/healthz")
    assert r_prod_health.status_code == 200
    assert r_prod_health.json()["authRequired"] is True
    assert _STRONG_SECRET not in r_prod_health.text
    assert _ISSUER_KEY not in r_prod_health.text
    r_prod_api_health = prod_client.get("/api/health")
    assert r_prod_api_health.status_code == 200
    assert r_prod_api_health.json() == r_prod_health.json()

    assert (
        prod_client.post("/api/auth/token", json={"userId": "tester"}).status_code
        == 401
    )
    assert (
        prod_client.post(
            "/api/auth/token",
            json={"userId": "tester"},
            headers={"X-Saathi-Issuer-Key": "wrong-key"},
        ).status_code
        == 401
    )
    ok_tok = prod_client.post(
        "/api/auth/token",
        json={"userId": "tester"},
        headers={"X-Saathi-Issuer-Key": _ISSUER_KEY},
    )
    assert ok_tok.status_code == 200
    assert ok_tok.json()["tokenType"] == "Bearer"


def test_auth_bootstrap_unconfigured_invalid_and_valid_ws_session(
    caplog: pytest.LogCaptureFixture,
) -> None:
    # 1) Unconfigured AUTH_OIDC_AUDIENCE returns 501.
    unconf_cfg = Settings(
        _env_file=None,
        SAATHI_ENV="production",
        SAATHI_AGENT_MODE="deterministic",
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://saathi.example.com",
        AUTH_OIDC_AUDIENCE="",
    )
    assert unconf_cfg.auth_oidc_audience is None
    assert unconf_cfg.redacted_summary()["authBootstrapEnabled"] is False
    unconf_client = TestClient(create_app(unconf_cfg))
    r_501 = unconf_client.post("/api/auth/bootstrap", json={"idToken": "dummy-id-token"})
    assert r_501.status_code == 501
    assert r_501.json() == {
        "error": "AUTH_BOOTSTRAP_UNCONFIGURED",
        "message": "External identity provider not configured.",
    }

    # 2) Configured AUTH_OIDC_AUDIENCE.
    audience = "saathi-web-client.apps.googleusercontent.com"
    cfg = Settings(
        _env_file=None,
        SAATHI_ENV="production",
        SAATHI_AGENT_MODE="deterministic",
        AUTH_REQUIRED=True,
        AUTH_SECRET=_STRONG_SECRET,
        SAATHI_TOKEN_ISSUER_KEY=_ISSUER_KEY,
        ALLOWED_ORIGINS="https://saathi.example.com",
        AUTH_OIDC_AUDIENCE=audience,
    )
    assert cfg.redacted_summary()["authBootstrapEnabled"] is True
    app = create_app(cfg)
    client = TestClient(app)

    # Extra fields rejected (extra="forbid").
    r_extra = client.post(
        "/api/auth/bootstrap", json={"idToken": "abc", "unexpected": "x"}
    )
    assert r_extra.status_code == 422

    raw_secret_id_token = "super-sensitive-oidc-id-token-value"
    caplog.clear()

    # Invalid token variants -> 401 AUTH_INVALID without logging the token.
    bad_verifiers = [
        lambda _tok, _aud: None,
        lambda _tok, _aud: {"aud": "wrong-audience", "sub": "12345", "email_verified": "true"},
        lambda _tok, _aud: {"aud": audience, "sub": "12345", "email_verified": "false"},
        lambda _tok, _aud: {"aud": audience, "sub": ""},
    ]
    for verifier in bad_verifiers:
        app.state.verify_id_token = verifier
        r_bad = client.post(
            "/api/auth/bootstrap", json={"idToken": raw_secret_id_token}
        )
        assert r_bad.status_code == 401
        assert r_bad.json()["error"] == "AUTH_INVALID"
        assert raw_secret_id_token not in r_bad.text
        assert raw_secret_id_token not in caplog.text

    # Valid verified ID token (sync hook) mints a working session token for /api/metrics and /ws.
    async def _async_ok_verifier(tok: str, aud: str) -> dict[str, object] | None:
        if tok == raw_secret_id_token and aud == audience:
            return {
                "aud": audience,
                "sub": "109876543210987654321",
                "email_verified": True,
            }
        return None

    app.state.verify_id_token = _async_ok_verifier
    r_ok = client.post("/api/auth/bootstrap", json={"idToken": raw_secret_id_token})
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["tokenType"] == "Bearer"
    assert body["userId"] == "109876543210987654321"
    assert body["scope"] == "session"
    session_tok = body["token"]
    assert raw_secret_id_token not in r_ok.text
    assert raw_secret_id_token not in caplog.text

    verified_claims = verify_token(session_tok, _STRONG_SECRET)
    assert verified_claims.sub == "109876543210987654321"
    assert verified_claims.scope == "session"

    # Minted session token works for HTTP /api/metrics and WebSocket Sec-WebSocket-Protocol.
    r_metrics = client.get(
        "/api/metrics", headers={"Authorization": f"Bearer {session_tok}"}
    )
    assert r_metrics.status_code == 200

    subproto = f"saathi.bearer.{session_tok}"
    with client.websocket_connect(
        "/ws",
        subprotocols=[subproto],
        headers={"origin": "https://saathi.example.com"},
    ) as ws:
        ws.send_json(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "mode": "deterministic",
            }
        )
        ready = ws.receive_json()
        assert ready["type"] == "session_ready"


