"""Integration & protocol tests for SessionController, adapters, FastAPI WS, and privacy allowlist."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from app.config import Settings
from app.gemini_adapter import (
    FixtureLiveAdapter,
    GeminiLiveAdapter,
    build_gemini_tool_declarations,
)
from app.main import create_app
from app.protocol import (
    CANONICAL_DAYS,
    WEEKDAYS,
    parse_client_dict,
)
from app.session import SessionController


FIXTURES_PATH = Path(__file__).resolve().parents[2] / "fixtures" / "wire_snapshots.json"


def _load_snapshots() -> dict[str, dict[str, object]]:
    return json.loads(FIXTURES_PATH.read_text(encoding="utf-8"))


class FakeTransport:
    """In-memory WS transport that optionally auto-acks highlights."""

    def __init__(self, *, auto_ack: bool = True, rendered: bool = True) -> None:
        self.sent: list[dict[str, object]] = []
        self.sent_bytes: list[bytes] = []
        self.auto_ack = auto_ack
        self.rendered = rendered
        self.controller: SessionController | None = None

    async def send_json(self, payload: dict[str, object]) -> None:
        self.sent.append(payload)
        if self.auto_ack and payload.get("type") == "highlight" and self.controller is not None:
            ack = {
                "type": "highlight_result",
                "requestId": payload["requestId"],
                "controlId": payload["controlId"],
                "screenRev": payload["screenRev"],
                "goalRev": payload["goalRev"],
                "guidanceRev": payload["guidanceRev"],
                "rendered": self.rendered,
                "reason": None if self.rendered else "element_hidden",
            }
            asyncio.create_task(self.controller.handle_raw_text(json.dumps(ack)))

    async def send_bytes(self, data: bytes) -> None:
        self.sent_bytes.append(data)

    def of_type(self, mtype: str) -> list[dict[str, object]]:
        return [m for m in self.sent if m.get("type") == mtype]


async def _wait_for(predicate, timeout: float = 1.5) -> None:
    deadline = asyncio.get_running_loop().time() + timeout
    while asyncio.get_running_loop().time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Timed out waiting for condition")


def _make_settings(**overrides) -> Settings:
    defaults = {
        "SAATHI_AGENT_MODE": "deterministic",
        "ALLOW_FIXTURE_MODE": False,
        "GEMINI_API_KEY": None,
        "highlight_timeout_seconds": 0.25,
    }
    defaults.update(overrides)
    return Settings(**defaults)


@pytest.mark.asyncio
async def test_full_recovery_flow_and_stale_daily_hint_rejection() -> None:
    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "te-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(CANONICAL_DAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)
    assert tx.of_type("session_ready")[0]["mode"] == "deterministic"
    assert tx.of_type("session_ready")[0]["audioInHz"] == 16000
    assert tx.of_type("session_ready")[0]["audioOutHz"] == 24000

    # 1. Wrong turn: Timer screen -> highlights alarm tab
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)
    assert tx.of_type("highlight")[-1]["controlId"] == "r2_tab_alarm"

    # 2. Duplicate observation suppressed
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await asyncio.sleep(0.05)
    assert len(tx.of_type("hint")) == 1

    # 3. Mid-speech change daily -> weekdays preserving 06:30 AM
    old_goal_rev = ctrl.domain.goal_rev
    old_guidance_rev = ctrl.domain.guidance_rev
    await ctrl.handle_raw_text(
        json.dumps({"type": "text_input", "text": "weekdays", "screenRev": 2, "goalRev": old_goal_rev})
    )
    await _wait_for(lambda: ctrl.domain.goal_rev > old_goal_rev)
    assert ctrl.domain.confirmed_goal is not None
    assert (ctrl.domain.confirmed_goal.hour24, ctrl.domain.confirmed_goal.minute) == (6, 30)
    assert ctrl.domain.confirmed_goal.days == list(WEEKDAYS)

    # 4. Late stale daily hint with old goalRev MUST be rejected (never re-stamped!)
    before_hints = len(tx.of_type("hint"))
    res = await ctrl.emit_hint(
        guidance_rev=old_guidance_rev,
        screen_rev=2,
        goal_rev=old_goal_rev,
        locale="te-IN",
        text="Stale daily hint",
        speak=True,
        status="active",
    )
    assert res is None
    assert len(tx.of_type("hint")) == before_hints

    # 5. Verified saved weekdays 06:30 -> completed
    await ctrl.handle_raw_text(json.dumps(snaps["verified_saved_weekdays_0630"]))
    await _wait_for(lambda: any(h["status"] == "completed" for h in tx.of_type("hint")))
    await ctrl.close()


@pytest.mark.asyncio
async def test_language_switch_during_hint_and_playback_gen_bump() -> None:
    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "te-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)
    pgen_before = ctrl.playback_gen

    await ctrl.handle_raw_text(
        json.dumps({"type": "language", "locale": "hi-IN", "source": "manual"})
    )
    await _wait_for(lambda: any(h["locale"] == "hi-IN" for h in tx.of_type("hint")))
    assert ctrl.playback_gen > pgen_before
    assert any(c["reason"] == "language_change" for c in tx.of_type("clear_highlight"))
    await ctrl.close()


@pytest.mark.asyncio
async def test_highlight_not_rendered_and_timeout_withdraw_ring() -> None:
    snaps = _load_snapshots()

    # Client reports rendered=false
    tx1 = FakeTransport(auto_ack=True, rendered=False)
    ctrl1 = SessionController(
        settings=_make_settings(), send_json=tx1.send_json, send_bytes=tx1.send_bytes
    )
    tx1.controller = ctrl1
    await ctrl1.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await ctrl1.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx1.of_type("hint")) == 1)
    assert tx1.of_type("hint")[-1]["status"] == "clarify"
    assert any(c["reason"] == "element_hidden" for c in tx1.of_type("clear_highlight"))
    await ctrl1.close()

    # Client never responds -> timeout withdraws highlight
    tx2 = FakeTransport(auto_ack=False)
    ctrl2 = SessionController(
        settings=_make_settings(highlight_timeout_seconds=0.08),
        send_json=tx2.send_json,
        send_bytes=tx2.send_bytes,
    )
    tx2.controller = ctrl2
    await ctrl2.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await ctrl2.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx2.of_type("hint")) == 1, timeout=1.0)
    assert tx2.of_type("hint")[-1]["status"] == "clarify"
    assert any(c["reason"] == "highlight_timeout" for c in tx2.of_type("clear_highlight"))
    await ctrl2.close()


@pytest.mark.asyncio
async def test_pause_permission_revoked_left_clock_reconnect_and_mic_denied() -> None:
    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(), send_json=tx.send_json, send_bytes=tx.send_bytes
    )
    tx.controller = ctrl

    # Mic denied fallback still works cleanly via text_input
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": False,
                "goal": None,
                "mode": "deterministic",
            }
        )
    )
    await _wait_for(lambda: any(e["code"] == "mic_unavailable" for e in tx.of_type("error")))

    await ctrl.handle_raw_text(
        json.dumps({"type": "text_input", "text": "6:30 AM weekdays", "screenRev": 0, "goalRev": 0})
    )
    await _wait_for(lambda: ctrl.domain.confirmed_goal is not None)

    # Pause for permission revoked
    await ctrl.handle_raw_text(json.dumps({"type": "pause", "reason": "permission_revoked"}))
    await _wait_for(lambda: ctrl.paused is True)
    assert any(s["status"] == "paused" for s in tx.of_type("state"))

    # Pause for left_clock
    await ctrl.handle_raw_text(json.dumps({"type": "pause", "reason": "left_clock"}))
    await _wait_for(lambda: any(c["reason"] == "left_clock" for c in tx.of_type("clear_highlight")))

    # Controls arriving while paused must NOT emit highlights
    h_count = len(tx.of_type("highlight"))
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await asyncio.sleep(0.05)
    assert len(tx.of_type("highlight")) == h_count

    # Reconnect carries confirmed goal only and resumes cleanly
    try:
        await ctrl.reconnect_adapter()
        await _wait_for(lambda: len(tx.of_type("highlight")) > h_count)
        assert tx.of_type("highlight")[-1]["controlId"] == "r2_tab_alarm"
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_two_simultaneous_sessions_are_completely_isolated() -> None:
    snaps = _load_snapshots()
    tx_a = FakeTransport(auto_ack=True)
    tx_b = FakeTransport(auto_ack=True)
    ctrl_a = SessionController(
        settings=_make_settings(), send_json=tx_a.send_json, send_bytes=tx_a.send_bytes
    )
    ctrl_b = SessionController(
        settings=_make_settings(), send_json=tx_b.send_json, send_bytes=tx_b.send_bytes
    )
    tx_a.controller = ctrl_a
    tx_b.controller = ctrl_b

    await asyncio.gather(
        ctrl_a.handle_raw_text(
            json.dumps(
                {
                    "type": "start",
                    "clientKind": "web_sim",
                    "locale": "te-IN",
                    "micAvailable": True,
                    "goal": {"hour24": 6, "minute": 30, "days": list(CANONICAL_DAYS), "enabled": True},
                    "mode": "deterministic",
                }
            )
        ),
        ctrl_b.handle_raw_text(
            json.dumps(
                {
                    "type": "start",
                    "clientKind": "android_clock",
                    "locale": "hi-IN",
                    "micAvailable": True,
                    "goal": {"hour24": 7, "minute": 0, "days": list(WEEKDAYS), "enabled": True},
                    "mode": "deterministic",
                }
            )
        ),
    )
    await asyncio.gather(
        ctrl_a.handle_raw_text(json.dumps(snaps["timer"])),
        ctrl_b.handle_raw_text(json.dumps(snaps["timer"])),
    )
    await _wait_for(
        lambda: len(tx_a.of_type("hint")) == 1 and len(tx_b.of_type("hint")) == 1
    )

    assert ctrl_a.session_id != ctrl_b.session_id
    assert tx_a.of_type("hint")[0]["locale"] == "te-IN"
    assert tx_b.of_type("hint")[0]["locale"] == "hi-IN"
    assert ctrl_a.domain.confirmed_goal != ctrl_b.domain.confirmed_goal
    await asyncio.gather(ctrl_a.close(), ctrl_b.close())


@pytest.mark.asyncio
async def test_stale_tool_highlight_and_interrupt_cancel() -> None:
    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(), send_json=tx.send_json, send_bytes=tx.send_bytes
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)

    # Stale highlight request with wrong screenRev must fail cleanly
    out = await ctrl.request_highlight(
        control_id="r2_tab_alarm",
        screen_rev=1,
        goal_rev=ctrl.domain.goal_rev,
        guidance_rev=ctrl.domain.guidance_rev,
        cue_label="Tap here",
    )
    assert out.rendered is False
    assert out.reason == "stale_screen_rev"

    # barge_in interrupt bumps playbackGen WITHOUT clearing the active highlight ring
    gen_before = ctrl.playback_gen
    await ctrl.handle_raw_text(
        json.dumps({"type": "interrupt", "reason": "barge_in", "playbackGen": gen_before})
    )
    await _wait_for(lambda: ctrl.playback_gen > gen_before)
    assert not any(c["reason"] == "barge_in" for c in tx.of_type("clear_highlight"))

    # user_action interrupt DOES clear the active highlight ring
    gen_before_ua = ctrl.playback_gen
    await ctrl.handle_raw_text(
        json.dumps({"type": "interrupt", "reason": "user_action", "playbackGen": gen_before_ua})
    )
    await _wait_for(lambda: ctrl.playback_gen > gen_before_ua)
    assert any(c["reason"] == "user_action" for c in tx.of_type("clear_highlight"))
    await ctrl.close()


def test_privacy_allowlist_rejects_forbidden_fields_and_labels() -> None:
    bad_payloads = [
        # Coordinates
        {"type": "controls", "screen": "timer", "screenRev": 1, "goalRev": 1, "guidanceRev": 1, "appId": "saathi.web.sim_clock", "controls": [{"id": "c1", "role": "tab", "kind": "tab_alarm", "x": 10, "y": 20}], "persistedAlarms": []},
        # Personal alarm label
        {"type": "controls", "screen": "alarm_list", "screenRev": 1, "goalRev": 1, "guidanceRev": 1, "appId": "saathi.web.sim_clock", "controls": [{"id": "c1", "role": "alarm_row", "kind": "alarm_row", "label": "Call Mom"}], "persistedAlarms": []},
        # Password field
        {"type": "controls", "screen": "unknown", "screenRev": 1, "goalRev": 1, "guidanceRev": 1, "appId": "saathi.web.sim_clock", "controls": [{"id": "c1", "role": "button", "kind": "other", "label": "Enter password"}], "persistedAlarms": []},
        # Raw accessibility tree
        {"type": "controls", "screen": "timer", "screenRev": 1, "goalRev": 1, "guidanceRev": 1, "appId": "com.google.android.deskclock", "rawTree": "<node/>", "controls": [], "persistedAlarms": []},
        # Extra key on start
        {"type": "start", "clientKind": "web_sim", "locale": "te-IN", "micAvailable": True, "goal": None, "mode": "auto", "screenshot": "base64..."},
        # Notification text
        {"type": "controls", "screen": "timer", "screenRev": 1, "goalRev": 1, "guidanceRev": 1, "appId": "com.google.android.deskclock", "controls": [], "persistedAlarms": [], "notifications": ["OTP 1234"]},
    ]
    for payload in bad_payloads:
        with pytest.raises(ValidationError):
            parse_client_dict(payload)


def test_fixture_adapter_gated_and_gemini_tool_declarations() -> None:
    with pytest.raises(RuntimeError):
        FixtureLiveAdapter(allow_fixture_mode=False)

    fx = FixtureLiveAdapter(allow_fixture_mode=True)
    assert fx.mode == "fixture"
    assert fx.fixture_mode is True

    cfg = _make_settings(SAATHI_AGENT_MODE="fixture", ALLOW_FIXTURE_MODE=False)
    assert cfg.resolve_mode("auto") == "deterministic"

    decls = build_gemini_tool_declarations()
    names = [d["name"] for d in decls]
    assert names == ["read_controls", "propose_goal", "set_reply_language", "highlight"]
    assert all(d["behavior"] == "NON_BLOCKING" for d in decls)

    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    live_cfg = adapter.build_live_config("te-IN")
    assert live_cfg.response_modalities == ["AUDIO"]  # type: ignore[attr-defined]
    assert live_cfg.context_window_compression is not None  # type: ignore[attr-defined]
    assert live_cfg.session_resumption is not None  # type: ignore[attr-defined]


def test_fastapi_healthz_and_ws_endpoint_and_origin_guard() -> None:
    settings = _make_settings(
        ALLOWED_ORIGINS="http://localhost:8080,http://localhost:5173"
    )
    app = create_app(settings)
    client = TestClient(app)

    r = client.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["mode"] == "deterministic"
    assert body["geminiKeyConfigured"] is False
    assert "api_key" not in json.dumps(body).lower()
    assert "your_gemini" not in json.dumps(body).lower()

    # Valid WS round trip
    with client.websocket_connect("/ws", headers={"origin": "http://localhost:5173"}) as ws:
        ws.send_json(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "te-IN",
                "micAvailable": True,
                "goal": None,
                "mode": "deterministic",
            }
        )
        ready = ws.receive_json()
        assert ready["type"] == "session_ready"
        assert ready["mode"] == "deterministic"
        assert ready["locale"] == "te-IN"

        # Send disallowed frame -> recoverable error, session stays open
        ws.send_json({"type": "start", "clientKind": "web_sim", "locale": "te-IN", "password": "secret"})
        # Consume state message if emitted before error
        seen = []
        for _ in range(3):
            msg = ws.receive_json()
            seen.append(msg)
            if msg["type"] == "error":
                break
        assert any(m["type"] == "error" and m["code"] == "invalid_message" for m in seen)

        ws.send_json({"type": "stop", "reason": "user_stop"})
        stopped_seen = False
        for _ in range(5):
            msg = ws.receive_json()
            if msg["type"] == "stopped":
                stopped_seen = True
                break
        assert stopped_seen

    # Disallowed origin is rejected
    with pytest.raises(Exception):
        with client.websocket_connect("/ws", headers={"origin": "https://evil.example"}):
            pass

    # Client sends stop and immediately closes WS concurrently -> clean shutdown, no error
    with client.websocket_connect("/ws", headers={"origin": "http://localhost:5173"}) as ws:
        ws.send_json(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": None,
                "mode": "deterministic",
            }
        )
        assert ws.receive_json()["type"] == "session_ready"
        ws.send_json({"type": "stop", "reason": "user_stop"})
        # Immediately exit context manager (closes WS while server processes stop)


@pytest.mark.asyncio
async def test_disconnect_during_stop_leaves_no_unretrieved_task_exception() -> None:
    from starlette.websockets import WebSocketDisconnect

    class ClosingTransport:
        def __init__(self) -> None:
            self.fail_sends = False

        async def send_json(self, payload: dict[str, object]) -> None:
            if self.fail_sends:
                raise WebSocketDisconnect(code=1000)

        async def send_bytes(self, data: bytes) -> None:
            if self.fail_sends:
                raise RuntimeError('Cannot call "send" once a close message has been sent.')

    tx = ClosingTransport()
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": None,
                "mode": "deterministic",
            }
        )
    )
    await _wait_for(lambda: ctrl.started is True)

    tx.fail_sends = True
    await ctrl.handle_raw_text(json.dumps({"type": "stop", "reason": "user_stop"}))
    await _wait_for(lambda: ctrl.stopped is True)
    if ctrl._worker_task is not None:
        await asyncio.wait_for(ctrl._worker_task, timeout=1.0)
        assert ctrl._worker_task.exception() is None
    await ctrl.close()


@pytest.mark.asyncio
async def test_daily_live_session_cap_triggers_deterministic_fallback() -> None:
    from app.session import DailyLiveQuotaTracker

    snaps = _load_snapshots()
    tracker = DailyLiveQuotaTracker()
    assert tracker.try_consume(1) is True  # Exhaust daily limit of 1

    class StubLiveAdapter(GeminiLiveAdapter):
        async def start(self, hooks, initial_state) -> None:
            raise AssertionError("GeminiLiveAdapter.start must not run once daily cap is exceeded")

    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(MAX_LIVE_SESSIONS_PER_DAY=1),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=StubLiveAdapter(api_key="dummy-key", model_id="gemini-4-live"),
        live_quota_tracker=tracker,
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "gemini_live",
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

    errors = tx.of_type("error")
    assert any(e["code"] == "live_quota_fallback" and e["recoverable"] is True for e in errors)
    ready = tx.of_type("session_ready")[0]
    assert ready["mode"] == "deterministic"
    assert ready["modelId"] == "deterministic-local"

    # Verify fallback deterministic session continues working seamlessly
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)
    assert tx.of_type("highlight")[-1]["controlId"] == "r2_tab_alarm"
    await ctrl.close()


@pytest.mark.asyncio
async def test_gemini_live_start_quota_429_triggers_deterministic_fallback() -> None:
    from app.session import DailyLiveQuotaTracker

    snaps = _load_snapshots()
    tracker = DailyLiveQuotaTracker()

    class FailingLiveAdapter(GeminiLiveAdapter):
        async def start(self, hooks, initial_state) -> None:
            raise RuntimeError("429 RESOURCE_EXHAUSTED: Free tier quota exceeded")

    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(MAX_LIVE_SESSIONS_PER_DAY=50),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=FailingLiveAdapter(api_key="dummy-secret-key", model_id="gemini-4-live"),
        live_quota_tracker=tracker,
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "hi-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "gemini_live",
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

    errors = tx.of_type("error")
    assert any(e["code"] == "live_quota_fallback" and e["recoverable"] is True for e in errors)
    # Never leak API key in emitted messages
    assert "dummy-secret-key" not in json.dumps(tx.sent)
    ready = tx.of_type("session_ready")[0]
    assert ready["mode"] == "deterministic"
    assert ready["locale"] == "hi-IN"

    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)
    assert tx.of_type("hint")[-1]["locale"] == "hi-IN"
    await ctrl.close()


@pytest.mark.asyncio
async def test_api_locales_endpoint_and_spoken_switch_preserves_goal_context() -> None:
    app = create_app(_make_settings())
    client = TestClient(app)

    r_health = client.get("/healthz")
    assert r_health.status_code == 200
    assert r_health.json()["localesCount"] == 15

    r_loc = client.get("/api/locales")
    assert r_loc.status_code == 200
    locs = r_loc.json()["locales"]
    assert len(locs) == 15
    by_code = {loc["code"]: loc for loc in locs}
    assert by_code["ur-IN"]["direction"] == "rtl"
    assert by_code["sd-PK"]["direction"] == "rtl"
    assert all(
        loc["onboardingScript"]
        and loc["permissionAccessibilityText"]
        and loc["permissionMicText"]
        for loc in locs
    )

    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(), send_json=tx.send_json, send_bytes=tx.send_bytes
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "te-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)
    pgen_before = ctrl.playback_gen

    # Spoken mid-conversation switch to Tamil, then Urdu (RTL)
    await ctrl.handle_raw_text(
        json.dumps({"type": "text_input", "text": "switch to Tamil", "screenRev": 2, "goalRev": 1})
    )
    await _wait_for(lambda: any(h["locale"] == "ta-IN" for h in tx.of_type("hint")))
    assert ctrl.playback_gen > pgen_before
    assert ctrl.domain.confirmed_goal is not None
    assert (ctrl.domain.confirmed_goal.hour24, ctrl.domain.confirmed_goal.minute) == (6, 30)
    assert ctrl.domain.confirmed_goal.days == list(WEEKDAYS)

    await ctrl.handle_raw_text(
        json.dumps({"type": "text_input", "text": "اردو میں بولیں", "screenRev": 2, "goalRev": 1})
    )
    await _wait_for(lambda: any(h["locale"] == "ur-IN" for h in tx.of_type("hint")))
    assert ctrl.domain.confirmed_goal.days == list(WEEKDAYS)
    await ctrl.close()


@pytest.mark.asyncio
async def test_explicit_user_pause_resume_and_redundant_controls_dedup() -> None:
    from app.gemini_adapter import DeterministicGuideAdapter

    class CountingDeterministicAdapter(DeterministicGuideAdapter):
        def __init__(self) -> None:
            super().__init__()
            self.controls_calls = 0
            self.audio_calls = 0

        async def on_controls(self, obs, *, is_duplicate: bool) -> None:
            self.controls_calls += 1
            await super().on_controls(obs, is_duplicate=is_duplicate)

        async def send_audio(self, pcm_16k: bytes) -> None:
            self.audio_calls += 1
            await super().send_audio(pcm_16k)

    snaps = _load_snapshots()
    adapter = CountingDeterministicAdapter()
    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,
    )
    tx.controller = ctrl

    await ctrl.handle_raw_text(
        json.dumps(
            {
                "type": "start",
                "clientKind": "web_sim",
                "locale": "en-IN",
                "micAvailable": True,
                "goal": {"hour24": 6, "minute": 30, "days": list(WEEKDAYS), "enabled": True},
                "mode": "deterministic",
            }
        )
    )
    await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

    # First observation triggers adapter.on_controls once
    await ctrl.handle_raw_text(json.dumps(snaps["timer"]))
    await _wait_for(lambda: len(tx.of_type("hint")) == 1)
    assert adapter.controls_calls == 1

    # Semantically identical controls (even with bumped screenRev/guidanceRev) are suppressed
    dup_snap = dict(snaps["timer"])
    dup_snap["screenRev"] = 3
    dup_snap["guidanceRev"] = 9
    await ctrl.handle_raw_text(json.dumps(dup_snap))
    await asyncio.sleep(0.05)
    assert adapter.controls_calls == 1
    assert len(tx.of_type("hint")) == 1

    # Explicit user_pause suspends audio & observations
    await ctrl.handle_raw_text(json.dumps({"type": "pause", "reason": "user_pause"}))
    await _wait_for(lambda: ctrl.paused is True)
    assert any(s["status"] == "paused" for s in tx.of_type("state"))
    assert any(c["reason"] == "user_pause" for c in tx.of_type("clear_highlight"))

    await ctrl.handle_raw_bytes(b"\x00\x01" * 160)
    await ctrl.handle_raw_text(json.dumps(snaps["alarm_edit_pm"]))
    await asyncio.sleep(0.05)
    assert adapter.audio_calls == 0
    assert adapter.controls_calls == 1

    # Explicit user_resume restores listening and refreshes guidance cleanly
    hints_before_resume = len(tx.of_type("hint"))
    await ctrl.handle_raw_text(json.dumps({"type": "resume", "reason": "user_resume"}))
    await _wait_for(lambda: len(tx.of_type("hint")) > hints_before_resume)
    assert ctrl.paused is False
    assert tx.of_type("state")[-1]["status"] == "listening"
    assert tx.of_type("highlight")[-1]["controlId"] == "r3_am"
    await ctrl.close()


def test_multi_clock_app_id_allowlist_and_arbitrary_app_rejection() -> None:
    allowed = (
        "saathi.web.sim_clock",
        "com.google.android.deskclock",
        "com.oneplus.deskclock",
        "com.coloros.alarmclock",
        "com.android.deskclock",
    )
    for app_id in allowed:
        msg = parse_client_dict(
            {
                "type": "controls",
                "screen": "alarm_list",
                "screenRev": 1,
                "goalRev": 0,
                "guidanceRev": 0,
                "appId": app_id,
                "controls": [],
                "persistedAlarms": [],
            }
        )
        assert msg.appId == app_id  # type: ignore[union-attr]

    for disallowed in ("com.whatsapp", "com.android.chrome", "com.example.bank"):
        with pytest.raises(ValidationError):
            parse_client_dict(
                {
                    "type": "controls",
                    "screen": "alarm_list",
                    "screenRev": 1,
                    "goalRev": 0,
                    "guidanceRev": 0,
                    "appId": disallowed,
                    "controls": [],
                    "persistedAlarms": [],
                }
            )


@pytest.mark.asyncio
async def test_gemini_live_speaking_state_and_clean_1000_close() -> None:
    from types import SimpleNamespace
    from google.genai.errors import APIError

    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    adapter._hooks = ctrl

    class FakeLiveSession:
        def __init__(self) -> None:
            self.calls = 0

        async def receive(self):
            self.calls += 1
            if self.calls == 1:
                # Two audio chunks in one model turn -> emit speaking only once, then listening
                part1 = SimpleNamespace(inline_data=SimpleNamespace(data=b"\x01\x02" * 16))
                part2 = SimpleNamespace(inline_data=SimpleNamespace(data=b"\x03\x04" * 16))
                yield SimpleNamespace(
                    session_resumption_update=None,
                    tool_call_cancellation=None,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        input_transcription=None,
                        output_transcription=None,
                        model_turn=SimpleNamespace(parts=[part1, part2]),
                        turn_complete=False,
                    ),
                )
                yield SimpleNamespace(
                    session_resumption_update=None,
                    tool_call_cancellation=None,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        input_transcription=None,
                        output_transcription=None,
                        model_turn=None,
                        turn_complete=True,
                    ),
                )
            else:
                raise APIError(1000, {"error": {"message": "Normal closure"}})

    await adapter._receive_loop(FakeLiveSession())
    states = [m["status"] for m in tx.of_type("state")]
    assert states == ["speaking", "listening"]
    assert len(tx.sent_bytes) == 2
    await ctrl.close()


@pytest.mark.asyncio
async def test_gemini_live_on_controls_grounds_highlights_and_queues_verified_guidance() -> None:
    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,
    )
    tx.controller = ctrl
    adapter._hooks = ctrl

    # Set confirmed goal + record observation directly
    from app.protocol import ControlsMessage, GoalSpec

    ctrl.domain.set_locale("en-IN")
    ctrl.domain.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)), new_goal_rev=1)
    obs = parse_client_dict(snaps["timer"])
    assert isinstance(obs, ControlsMessage)
    ctrl.domain.record_observation(obs)

    await adapter.on_controls(obs, is_duplicate=False)

    # Must emit highlight (rendered-first), visual caption hint(speak=False), and [VERIFIED_GUIDANCE]
    highlights = tx.of_type("highlight")
    assert len(highlights) == 1
    assert highlights[0]["controlId"] == "r2_tab_alarm"
    assert highlights[0]["guidanceRev"] == 1

    hints = tx.of_type("hint")
    assert len(hints) == 1
    assert hints[0]["speak"] is False
    assert hints[0]["status"] == "active"

    queued, turn_complete = adapter._text_queue.get_nowait()
    assert turn_complete is True
    assert queued.startswith("[VERIFIED_GUIDANCE] ")
    assert '"highlightRendered":true' in queued
    assert '"id":"r2_tab_alarm"' in queued
    await ctrl.close()


@pytest.mark.asyncio
async def test_gemini_live_dispatch_propose_goal_and_read_controls_no_observation() -> None:
    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,
    )
    tx.controller = ctrl
    adapter._hooks = ctrl
    ctrl.domain.set_locale("en-IN")

    # (c) read_controls with no observed screen returns explicit do-not-guess instruction
    no_obs_res = await adapter._dispatch_tool("read_controls", {})
    assert no_obs_res["available"] is False
    assert no_obs_res["reason"] == "no_observation"
    assert "Clock" in str(no_obs_res["instruction"])
    assert "Accessibility" in str(no_obs_res["instruction"])

    # (b) propose_goal with observed screen triggers immediate highlight handshake
    from app.protocol import ControlsMessage

    obs = parse_client_dict(snaps["alarm_edit_pm"])
    assert isinstance(obs, ControlsMessage)
    ctrl.domain.record_observation(obs)

    res = await adapter._dispatch_tool(
        "propose_goal",
        {"hour24": 6, "minute": 30, "days": list(WEEKDAYS)},
    )
    assert res["accepted"] is True
    assert res["highlightRendered"] is True
    assert res["highlightedControlId"] == "r3_am"
    assert res["verifiedStatus"] == "active"
    assert "AM" in str(res["verifiedStepInstruction"])
    assert len(tx.of_type("highlight")) == 1
    assert tx.of_type("hint")[-1]["speak"] is False

    # read_controls with observed screen includes computedNextStep
    with_obs_res = await adapter._dispatch_tool("read_controls", {})
    assert with_obs_res["available"] is True
    next_step = with_obs_res["computedNextStep"]
    assert isinstance(next_step, dict)
    assert next_step["highlight_control_id"] == "r3_am"
    assert "r3_am" in next_step["legalTargetIds"]
    await ctrl.close()


@pytest.mark.asyncio
async def test_gemini_live_fragmented_transcripts_accumulate_into_full_sentence() -> None:
    from types import SimpleNamespace
    from google.genai.errors import APIError

    tx = FakeTransport(auto_ack=True)
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    adapter._hooks = ctrl

    def _msg(*, in_text=None, out_text=None, turn_complete=False):
        return SimpleNamespace(
            session_resumption_update=None,
            tool_call_cancellation=None,
            tool_call=None,
            server_content=SimpleNamespace(
                interrupted=False,
                input_transcription=SimpleNamespace(text=in_text) if in_text else None,
                output_transcription=SimpleNamespace(text=out_text) if out_text else None,
                model_turn=None,
                turn_complete=turn_complete,
            ),
        )

    class FragmentedSession:
        def __init__(self) -> None:
            self.calls = 0

        async def receive(self):
            self.calls += 1
            if self.calls == 1:
                yield _msg(in_text="Set")
                yield _msg(in_text="alarm 6:30")
                yield _msg(out_text="What")
                yield _msg(out_text=" days")
                yield _msg(out_text="is it")
                yield _msg(out_text=" for?")
                yield _msg(turn_complete=True)
            else:
                raise APIError(1000, {"error": {"message": "Normal closure"}})

    await adapter._receive_loop(FragmentedSession())

    transcripts = tx.of_type("transcript")
    user_final = [t for t in transcripts if t["role"] == "user" and t["final"] is True]
    asst_partials = [t for t in transcripts if t["role"] == "assistant" and t["final"] is False]
    asst_final = [t for t in transcripts if t["role"] == "assistant" and t["final"] is True]

    assert len(user_final) == 1
    assert user_final[0]["text"] == "Set alarm 6:30"
    assert len(asst_partials) == 4
    assert len(asst_final) == 1
    assert asst_final[0]["text"] == "What days is it for?"
    await ctrl.close()


@pytest.mark.asyncio
async def test_gemini_live_screen_context_no_goal_and_input_transcription_goal_fallback() -> None:
    from types import SimpleNamespace
    from google.genai.errors import APIError
    from app.protocol import ControlsMessage

    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,
    )
    tx.controller = ctrl
    adapter._hooks = ctrl
    ctrl.domain.set_locale("en-IN")

    # 1. on_controls with confirmed_goal=None queues [SCREEN_CONTEXT] with turn_complete=False
    obs = parse_client_dict(snaps["alarm_edit_pm"])
    assert isinstance(obs, ControlsMessage)
    ctrl.domain.record_observation(obs)
    await adapter.on_controls(obs, is_duplicate=False)

    ctx_text, ctx_turn_complete = adapter._text_queue.get_nowait()
    assert ctx_turn_complete is False
    assert ctx_text.startswith("[SCREEN_CONTEXT] ")
    assert '"screen":"alarm_edit"' in ctx_text
    assert len(tx.of_type("highlight")) == 0

    # 2. User input_transcription fallback triggers apply_goal_proposal + immediate highlight
    class VoiceFallbackSession:
        def __init__(self) -> None:
            self.calls = 0

        async def receive(self):
            self.calls += 1
            if self.calls == 1:
                yield SimpleNamespace(
                    session_resumption_update=None,
                    tool_call_cancellation=None,
                    tool_call=None,
                    server_content=SimpleNamespace(
                        interrupted=False,
                        input_transcription=SimpleNamespace(text="6:30 AM weekdays"),
                        output_transcription=None,
                        model_turn=None,
                        turn_complete=True,
                    ),
                )
            else:
                raise APIError(1000, {"error": {"message": "Normal closure"}})

    await adapter._receive_loop(VoiceFallbackSession())

    assert ctrl.domain.confirmed_goal is not None
    assert (ctrl.domain.confirmed_goal.hour24, ctrl.domain.confirmed_goal.minute) == (6, 30)
    assert ctrl.domain.confirmed_goal.days == list(WEEKDAYS)
    highlights = tx.of_type("highlight")
    assert len(highlights) == 1
    assert highlights[0]["controlId"] == "r3_am"
    vg_text, vg_turn_complete = adapter._text_queue.get_nowait()
    assert vg_turn_complete is True
    assert vg_text.startswith("[VERIFIED_GUIDANCE] ")
    await ctrl.close()


@pytest.mark.asyncio
async def test_oneplus_off_target_highlight_rejection_progression_cue_and_when_idle() -> None:
    from types import SimpleNamespace
    from app.protocol import ControlsMessage, GoalSpec

    tx = FakeTransport(auto_ack=True)
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,
    )
    tx.controller = ctrl
    adapter._hooks = ctrl
    ctrl.domain.set_locale("en-IN")
    ctrl.domain.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)), new_goal_rev=1)

    # T2: Weekdays unchecked -> _ground_and_highlight renders r1_rep_3 ("Weekdays")
    obs_t2 = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_edit",
            "screenRev": 1,
            "goalRev": 1,
            "guidanceRev": 0,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "r1_hour_1", "role": "time_hour", "kind": "hour_field", "label": "Time picker", "hour24": None, "minute": None},
                {"id": "r1_rep_3", "role": "checkbox", "kind": "repeat_open", "label": "Weekdays", "checked": False},
                {"id": "r1_save_4", "role": "save", "kind": "save", "label": "Done"},
            ],
            "persistedAlarms": [],
        }
    )
    assert isinstance(obs_t2, ControlsMessage)
    ctrl.domain.record_observation(obs_t2)
    await adapter.on_controls(obs_t2, is_duplicate=False)
    assert tx.of_type("highlight")[-1]["controlId"] == "r1_rep_3"
    assert tx.of_type("hint")[-1]["text"] == "Tap Weekdays."

    # Off-target Gemini highlight(r1_hour_1) MUST be rejected, never moving ring off Weekdays!
    bad = await adapter._dispatch_tool(
        "highlight",
        {"controlId": "r1_hour_1", "screenRev": 1, "goalRev": 1, "guidanceRev": ctrl.domain.guidance_rev},
    )
    assert bad["rendered"] is False
    assert bad["reason"] == "not_recommended_target"
    assert bad["expectedControlId"] == "r1_rep_3"
    assert len(tx.of_type("highlight")) == 1

    # Same target highlight returns alreadyHighlighted without re-flashing
    same = await adapter._dispatch_tool(
        "highlight",
        {"controlId": "r1_rep_3", "screenRev": 1, "goalRev": 1, "guidanceRev": ctrl.domain.guidance_rev},
    )
    assert same == {"rendered": True, "alreadyHighlighted": True}
    assert len(tx.of_type("highlight")) == 1

    # T3: Weekdays checked -> highlights r2_hour_1 (Time picker)
    obs_t3 = parse_client_dict(
        {
            "type": "controls",
            "screen": "alarm_edit",
            "screenRev": 2,
            "goalRev": 1,
            "guidanceRev": 1,
            "appId": "com.oneplus.deskclock",
            "controls": [
                {"id": "r2_hour_1", "role": "time_hour", "kind": "hour_field", "label": "Time picker", "hour24": None, "minute": None},
                {"id": "r2_rep_3", "role": "checkbox", "kind": "repeat_open", "label": "Weekdays", "checked": True},
                {"id": "r2_save_4", "role": "save", "kind": "save", "label": "Done"},
            ],
            "persistedAlarms": [],
        }
    )
    assert isinstance(obs_t3, ControlsMessage)
    ctrl.domain.record_observation(obs_t3)
    await adapter.on_controls(obs_t3, is_duplicate=False)
    assert tx.of_type("highlight")[-1]["controlId"] == "r2_hour_1"

    # T4: User asks "What is the next step?" -> advances straight to Done (r2_save_4)!
    await adapter.send_text("What is the next step?", screen_rev=2, goal_rev=1)
    assert tx.of_type("highlight")[-1]["controlId"] == "r2_save_4"
    assert tx.of_type("hint")[-1]["text"] == "Tap Done to save your alarm."

    # Verify FunctionResponse uses scheduling="WHEN_IDLE"
    captured = []

    class FakeToolLiveSession:
        async def send_tool_response(self, *, function_responses):
            captured.extend(function_responses)

    await adapter._handle_tool_calls(
        FakeToolLiveSession(),
        SimpleNamespace(
            function_calls=[
                SimpleNamespace(id="fc_1", name="read_controls", args={})
            ]
        ),
    )
    assert len(captured) == 1
    assert captured[0].scheduling == "WHEN_IDLE"
    await ctrl.close()


@pytest.mark.asyncio
async def test_sticky_completed_for_goal_rev_prevents_post_completion_loop() -> None:
    from app.protocol import ControlsMessage, GoalSpec

    snaps = _load_snapshots()
    tx = FakeTransport(auto_ack=True)
    adapter = GeminiLiveAdapter(api_key="dummy-not-used", model_id="gemini-4-live")
    ctrl = SessionController(
        settings=_make_settings(),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,
    )
    tx.controller = ctrl
    adapter._hooks = ctrl
    ctrl.domain.set_locale("en-IN")
    ctrl.domain.update_goal(GoalSpec(hour24=6, minute=30, days=list(WEEKDAYS)), new_goal_rev=1)

    obs_done = parse_client_dict(snaps["verified_saved_weekdays_0630"])
    assert isinstance(obs_done, ControlsMessage)
    ctrl.domain.record_observation(obs_done)
    await adapter.on_controls(obs_done, is_duplicate=False)

    assert ctrl.domain.completed_for_goal_rev == 1
    assert len(tx.of_type("hint")) == 1
    assert tx.of_type("hint")[0]["status"] == "completed"
    first_msg, first_tc = adapter._text_queue.get_nowait()
    assert first_tc is True
    assert first_msg.startswith("[VERIFIED_GUIDANCE] ")

    # Subsequent screen update for same goal_rev must NOT re-run _ground_and_highlight
    obs_after = obs_done.model_copy(update={"screenRev": 12})
    ctrl.domain.record_observation(obs_after)
    await adapter.on_controls(obs_after, is_duplicate=False)
    assert len(tx.of_type("hint")) == 1
    ctx_msg, ctx_tc = adapter._text_queue.get_nowait()
    assert ctx_tc is False
    assert ctx_msg.startswith("[SCREEN_CONTEXT] ")

    # Setting a NEW goal resets completed_for_goal_rev and resumes guidance
    ctrl.domain.update_goal(GoalSpec(hour24=7, minute=0, days=list(WEEKDAYS)))
    assert ctrl.domain.completed_for_goal_rev is None
    obs_new = obs_after.model_copy(update={"screenRev": 13})
    ctrl.domain.record_observation(obs_new)
    await adapter.on_controls(obs_new, is_duplicate=False)
    assert len(tx.of_type("hint")) == 2
    await ctrl.close()
