"""Targeted remediation tests for Saathi Code Review Findings #1, #2, #3, #5, #6, #12
and privacy-safe navigation telemetry.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

import pytest

from app.agent.auto_planner import AutoPlanStep, _coerce_plan_step
from app.config import Settings
from app.protocol import (
    ActionResultMessage,
    PerformActionMessage,
    ScreenObservationMessage,
    UiElement,
)
from app.session import SessionController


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


class _TrackingAdapter:
    mode = "deterministic"
    model_id = "det"
    fixture_mode = False

    def __init__(self) -> None:
        self.controls_calls: list[int] = []
        self.mode_changes: list[tuple[str, bool]] = []
        self.paused = False

    async def start(self, hooks: Any, state: Any) -> None:
        _ = (hooks, state)

    async def stop(self) -> None:
        pass

    async def on_controls(self, msg: Any, is_duplicate: bool = False) -> None:
        _ = is_duplicate
        self.controls_calls.append(int(msg.screenRev))

    async def on_execution_mode_changed(
        self,
        mode: str,
        *,
        handed_off: bool = False,
        active_goal: str | None = None,
    ) -> None:
        _ = active_goal
        self.mode_changes.append((mode, handed_off))

    async def on_pause(self, reason: str) -> None:
        _ = reason
        self.paused = True

    async def on_resume(self) -> None:
        self.paused = False

    async def reconnect(self, snapshot: dict[str, object]) -> None:
        _ = snapshot


def _obs(
    screen_version: int,
    *,
    app_package: str = "com.example.demo",
    app_label: str = "Demo",
    screen_title: str = "Main",
    elements: list[UiElement] | None = None,
    timestamp_ms: int | None = None,
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel=app_label,
        screenTitle=screen_title,
        screenVersion=screen_version,
        timestampMs=timestamp_ms if timestamp_ms is not None else 1000 + screen_version * 100,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=elements
        if elements is not None
        else [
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
# Finding #1: Fail closed on every policy dependency exception
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finding_01_sensitive_app_regex_exception_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import app.agent.grounding as grounding

    class _BoomRegex:
        def search(self, _value: str) -> Any:
            raise RuntimeError("secret-app-label-should-not-log")

    monkeypatch.setattr(grounding, "_SENSITIVE_APP_PACKAGE_RE", _BoomRegex())

    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_obs(1))
        with caplog.at_level(logging.WARNING, logger="saathi.session"):
            outcome = await ctrl.request_v2_action(
                action="open_app",
                app_name="WeatherSensitiveName",
                screen_version=1,
                guidance_rev=1,
            )
        assert outcome.executed is False
        assert outcome.reason == "policy_check_error"
        assert ctrl.execution_mode == "guide"
        assert tx.of_type("perform_action") == []
        typed_errors = tx.of_type("typed_error")
        assert any(e.get("diagnosticCode") == "POLICY_CHECK_FAILED" for e in typed_errors)
        log_text = "\n".join(r.getMessage() for r in caplog.records)
        assert "policy_check_failed type=RuntimeError" in log_text
        assert "WeatherSensitiveName" not in log_text
        assert "secret-app-label-should-not-log" not in log_text
    finally:
        await ctrl.close()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "policy_fn_name",
    ["is_caution_element", "should_block_start_navigation"],
)
async def test_finding_01_action_policy_check_exception_fails_closed(
    policy_fn_name: str,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    import app.agent.grounding as grounding

    def _boom(*_args: Any, **_kwargs: Any) -> bool:
        raise ValueError("private-ui-text-leak")

    monkeypatch.setattr(grounding, policy_fn_name, _boom)

    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_obs(2))
        with caplog.at_level(logging.WARNING, logger="saathi.session"):
            outcome = await ctrl.request_v2_action(
                action="tap",
                target_element_id="el_btn",
                screen_version=2,
                guidance_rev=1,
            )
        assert outcome.executed is False
        assert outcome.reason == "policy_check_error"
        assert ctrl.execution_mode == "guide"
        assert tx.of_type("perform_action") == []
        typed_errors = tx.of_type("typed_error")
        assert any(e.get("diagnosticCode") == "POLICY_CHECK_FAILED" for e in typed_errors)
        log_text = "\n".join(r.getMessage() for r in caplog.records)
        assert "policy_check_failed type=ValueError" in log_text
        assert "private-ui-text-leak" not in log_text
        assert "Continue" not in log_text
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_finding_01_highlight_policy_check_exception_fails_closed(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import app.agent.grounding as grounding

    def _boom(*_args: Any, **_kwargs: Any) -> bool:
        raise RuntimeError("boom")

    monkeypatch.setattr(grounding, "is_caution_element", _boom)

    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_obs(3))
        outcome = await ctrl.request_v2_highlight(
            element_id="el_btn",
            screen_version=3,
            guidance_rev=1,
            cue_label="Continue",
        )
        assert outcome.rendered is False
        assert outcome.reason == "policy_check_error"
        assert ctrl.execution_mode == "guide"
        assert tx.of_type("highlight") == []
        assert any(
            e.get("diagnosticCode") == "POLICY_CHECK_FAILED"
            for e in tx.of_type("typed_error")
        )
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# Finding #2: Wire and planner default submit=False
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finding_02_submit_defaults_false_everywhere() -> None:
    msg = PerformActionMessage(
        requestId="req_1",
        action="type_text",
        targetElementId="el_input",
        text="hello",
        screenVersion=1,
        goalRev=1,
        guidanceRev=1,
    )
    assert msg.submit is False

    step = AutoPlanStep(action="type_text", target_element_id="el_input", text="hello")
    assert step.submit is False

    assert _coerce_plan_step({"action": "type_text", "text": "hello"}).submit is False
    assert _coerce_plan_step({"action": "type_text", "submit": None}).submit is False
    assert _coerce_plan_step({"action": "type_text", "submit": "false"}).submit is False
    assert _coerce_plan_step({"action": "type_text", "submit": True}).submit is True
    assert _coerce_plan_step({"action": "type_text", "submit": "true"}).submit is True

    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )

    async def _ack(payload: dict[str, object]) -> None:
        if payload.get("type") == "perform_action":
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

    tx.on_emit = _ack
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(
            _obs(
                1,
                elements=[
                    UiElement(
                        id="el_input",
                        text="Query",
                        role="text_field",
                        clickable=True,
                        enabled=True,
                        visible=True,
                    )
                ],
            )
        )
        outcome = await ctrl.request_v2_action(
            action="type_text",
            target_element_id="el_input",
            text="Charminar",
            screen_version=1,
            guidance_rev=1,
        )
        assert outcome.executed is True
        pa = tx.of_type("perform_action")[0]
        assert pa["submit"] is False
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# Finding #3: Reject stale actions (no relabeling / no rebinding / no ambiguity)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "action,kwargs",
    [
        ("navigate_back", {}),
        ("go_home", {}),
        ("scroll_down", {}),
        ("scroll_up", {}),
        ("swipe_left", {}),
        ("swipe_right", {}),
        ("open_app", {"app_name": "Settings"}),
        ("tap", {"target_element_id": "el_btn"}),
        ("type_text", {"target_element_id": "el_btn", "text": "hi"}),
        ("adjust_slider", {"target_element_id": "el_btn", "slider_percent": 50}),
    ],
)
async def test_finding_03_stale_action_rejected_for_all_action_types(
    action: str,
    kwargs: dict[str, Any],
) -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        source_obs = _obs(1, app_package="com.example.old")
        await ctrl._handle_screen_observation(source_obs)
        await ctrl._handle_screen_observation(_obs(7, app_package="com.example.new"))

        outcome = await ctrl.request_v2_action(
            action=action,  # type: ignore[arg-type]
            screen_version=1,
            guidance_rev=1,
            source_obs=source_obs,
            **kwargs,
        )
        assert outcome.executed is False
        assert outcome.reason == "stale_screen_version"
        assert tx.of_type("perform_action") == []
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_finding_03_reused_id_without_source_obs_and_cross_version_highlight_rejected() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        obs_v1 = _obs(1)
        await ctrl._handle_screen_observation(_obs(2))

        # No source_obs, drift=1, same element ID -> MUST reject.
        outcome = await ctrl.request_v2_action(
            action="tap",
            target_element_id="el_btn",
            screen_version=1,
            guidance_rev=1,
            source_obs=None,
        )
        assert outcome.executed is False
        assert outcome.reason == "stale_screen_version"
        assert tx.of_type("perform_action") == []

        # Highlight with stale version + source_obs -> MUST reject.
        hl = await ctrl.request_v2_highlight(
            element_id="el_btn",
            screen_version=1,
            guidance_rev=1,
            cue_label="Continue",
            source_obs=obs_v1,
        )
        assert hl.rendered is False
        assert hl.reason == "stale_screen_version"
        assert tx.of_type("highlight") == []
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_finding_03_duplicate_search_controls_rejected_as_ambiguous() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(
            _obs(
                4,
                elements=[
                    UiElement(id="el_s1", text="Search", role="button", clickable=True, enabled=True, visible=True),
                    UiElement(id="el_s2", text="Search", role="button", clickable=True, enabled=True, visible=True),
                ],
            )
        )
        outcome = await ctrl.request_v2_action(
            action="tap",
            target_element_id="el_s1",
            screen_version=4,
            guidance_rev=1,
        )
        assert outcome.executed is False
        assert outcome.reason == "ambiguous_target"
        assert tx.of_type("perform_action") == []

        hl = await ctrl.request_v2_highlight(
            element_id="el_s1",
            screen_version=4,
            guidance_rev=1,
            cue_label="Search",
        )
        assert hl.rendered is False
        assert hl.reason == "ambiguous_target"
        assert tx.of_type("highlight") == []
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# Finding #5: Monotonic observation ingestion & separate command queue
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finding_05_monotonic_3_to_2_2_to_3_dup_3_and_fresh_1() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        # 1) Fresh session starting at version 1 succeeds.
        await ctrl.handle_raw_text(json.dumps(_obs(1).model_dump()))
        assert ctrl._highest_accepted_screen_version == 1
        assert ctrl._pending_latest_obs is not None
        assert ctrl._pending_latest_obs.screenVersion == 1
        await _wait_for(lambda: ctrl.latest_v2_obs is not None and ctrl.latest_v2_obs.screenVersion == 1)

        # 2) Offer 3 then 2 before worker drains (prevent worker from running inline).
        await ctrl.handle_raw_text(json.dumps(_obs(3).model_dump()))
        await ctrl.handle_raw_text(json.dumps(_obs(2).model_dump()))
        assert ctrl._highest_accepted_screen_version == 3
        assert ctrl._pending_latest_obs is not None
        assert ctrl._pending_latest_obs.screenVersion == 3
        assert ctrl.get_diagnostics_snapshot()["dedupeDecision"] == "rejected_stale"
        assert any(e.get("diagnosticCode") == "STALE_SCREEN" for e in tx.of_type("typed_error"))
        await _wait_for(lambda: ctrl.latest_v2_obs is not None and ctrl.latest_v2_obs.screenVersion == 3)

        # 3) Duplicate 3 keeps highest at 3 and does not emit STALE_SCREEN.
        stale_count_before = len([e for e in tx.of_type("typed_error") if e.get("diagnosticCode") == "STALE_SCREEN"])
        await ctrl.handle_raw_text(json.dumps(_obs(3).model_dump()))
        assert ctrl._highest_accepted_screen_version == 3
        assert ctrl.get_diagnostics_snapshot()["dedupeDecision"] == "duplicate_version"
        stale_count_after = len([e for e in tx.of_type("typed_error") if e.get("diagnosticCode") == "STALE_SCREEN"])
        assert stale_count_after == stale_count_before

        # 4) Offer 4 then 5 before worker drains (2->3 monotonic advance).
        await ctrl.handle_raw_text(json.dumps(_obs(4).model_dump()))
        await ctrl.handle_raw_text(json.dumps(_obs(5).model_dump()))
        assert ctrl._highest_accepted_screen_version == 5
        assert ctrl._pending_latest_obs is not None
        assert ctrl._pending_latest_obs.screenVersion == 5
        await _wait_for(lambda: ctrl.latest_v2_obs is not None and ctrl.latest_v2_obs.screenVersion == 5)
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_finding_05_pause_and_stop_survive_30_obs_burst() -> None:
    # Pause amid 30-obs burst
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        ctrl.execution_mode = "auto"
        await ctrl.apply_v2_intent("Tap Continue")
        for ver in range(1, 16):
            await ctrl.handle_raw_text(json.dumps(_obs(ver).model_dump()))
        await ctrl.handle_raw_text(json.dumps({"type": "pause", "reason": "user_pause"}))
        for ver in range(16, 31):
            await ctrl.handle_raw_text(json.dumps(_obs(ver).model_dump()))
        # Observations never enter the control queue.
        assert ctrl._inbound_queue.qsize() >= 1
        assert ctrl._pending_latest_obs is not None
        assert ctrl._pending_latest_obs.screenVersion == 30
        await _wait_for(lambda: ctrl.paused is True)
        await asyncio.sleep(0.05)
        assert tx.of_type("perform_action") == []
        assert ctrl._pending_latest_obs is None
    finally:
        await ctrl.close()

    # Stop amid 30-obs burst
    tx2 = _Recorder()
    ctrl2 = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx2.send_json,
        send_bytes=tx2.send_bytes,
    )
    try:
        ctrl2.execution_mode = "auto"
        await ctrl2.apply_v2_intent("Tap Continue")
        for ver in range(1, 16):
            await ctrl2.handle_raw_text(json.dumps(_obs(ver).model_dump()))
        await ctrl2.handle_raw_text(json.dumps({"type": "stop", "reason": "user_stop"}))
        for ver in range(16, 31):
            await ctrl2.handle_raw_text(json.dumps(_obs(ver).model_dump()))
        await _wait_for(lambda: ctrl2.stopped is True)
        await asyncio.sleep(0.05)
        assert tx2.of_type("perform_action") == []
        assert ctrl2._highest_accepted_screen_version == 0
        assert ctrl2._pending_latest_obs is None
    finally:
        await ctrl2.close()


# ---------------------------------------------------------------------------
# Finding #6: Evidence-based action ledger lifecycle
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finding_06_unacked_tap_and_unrelated_app_switch_stays_unknown() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        obs_1 = _obs(1, app_package="com.example.shop")
        await ctrl._handle_screen_observation(obs_1)
        ctrl._record_action_ledger(
            request_id="act_unacked",
            action="tap",
            target_element_id="el_btn",
            screen_version=1,
            goal_rev=ctrl.domain.goal_rev,
            guidance_rev=1,
            status="dispatched",
            source_app="com.example.shop",
        )
        # Unrelated app switch arrives without ACK -> must stay unknown.
        await ctrl._handle_screen_observation(_obs(2, app_package="com.example.unrelated"))
        assert ctrl.action_ledger["act_unacked"].status == "unknown"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 0
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_finding_06_acked_tap_verifies_only_on_semantic_change_same_app() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )

    async def _ack(payload: dict[str, object]) -> None:
        if payload.get("type") == "perform_action":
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

    tx.on_emit = _ack
    try:
        ctrl.execution_mode = "auto"
        await ctrl._handle_screen_observation(_obs(1, app_package="com.example.shop"))
        outcome = await ctrl.request_v2_action(
            action="tap",
            target_element_id="el_btn",
            screen_version=1,
            guidance_rev=1,
        )
        assert outcome.executed is True
        snap = ctrl.get_action_ledger_snapshot()
        assert snap[0]["status"] == "acknowledged"

        # Same app + changed semantic signature -> verified!
        await ctrl._handle_screen_observation(
            _obs(
                2,
                app_package="com.example.shop",
                screen_title="Cart",
                elements=[
                    UiElement(id="el_checkout", text="Review", role="button", clickable=True, enabled=True, visible=True)
                ],
            )
        )
        assert ctrl.get_action_ledger_snapshot()[0]["status"] == "verified"
        assert ctrl.get_diagnostics_snapshot()["actionsVerified"] == 1
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# Finding #12: Server single protocol owner (v2->v1 and v1->v2 orders)
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_finding_12_single_protocol_owner_v2_then_v1_and_v1_then_v2() -> None:
    def _controls_msg(screen_rev: int) -> str:
        return json.dumps(
            {
                "type": "controls",
                "screen": "alarm_list",
                "screenRev": screen_rev,
                "goalRev": 0,
                "guidanceRev": 0,
                "appId": "com.google.android.deskclock",
                "controls": [
                    {
                        "id": "btn_add",
                        "role": "button",
                        "kind": "add_alarm",
                        "label": "Add alarm",
                    }
                ],
            }
        )

    # Order A: v2 -> v1
    tx_a = _Recorder()
    adapter_a = _TrackingAdapter()
    ctrl_a = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx_a.send_json,
        send_bytes=tx_a.send_bytes,
        adapter=adapter_a,  # type: ignore[arg-type]
    )
    try:
        await ctrl_a.handle_raw_text(json.dumps(_obs(1).model_dump()))
        await _wait_for(lambda: ctrl_a.latest_v2_obs is not None)
        assert ctrl_a._protocol_owner == "v2_universal"
        pgen_before = ctrl_a.playback_gen
        clears_before = len(tx_a.of_type("clear_highlight"))

        await ctrl_a.handle_raw_text(_controls_msg(1))
        await asyncio.sleep(0.05)
        assert ctrl_a._protocol_owner == "v2_universal"
        assert ctrl_a.playback_gen == pgen_before
        assert len(tx_a.of_type("clear_highlight")) == clears_before
        assert adapter_a.controls_calls == []
    finally:
        await ctrl_a.close()

    # Order B: v1 -> v2 -> v1
    tx_b = _Recorder()
    adapter_b = _TrackingAdapter()
    ctrl_b = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx_b.send_json,
        send_bytes=tx_b.send_bytes,
        adapter=adapter_b,  # type: ignore[arg-type]
    )
    try:
        await ctrl_b.handle_raw_text(_controls_msg(1))
        await _wait_for(lambda: adapter_b.controls_calls == [1])
        assert ctrl_b._protocol_owner == "v1_clock"

        await ctrl_b.handle_raw_text(json.dumps(_obs(2).model_dump()))
        await _wait_for(lambda: ctrl_b.latest_v2_obs is not None)
        assert ctrl_b._protocol_owner == "v2_universal"

        pgen_before = ctrl_b.playback_gen
        clears_before = len(tx_b.of_type("clear_highlight"))
        await ctrl_b.handle_raw_text(_controls_msg(2))
        await asyncio.sleep(0.05)
        assert ctrl_b.playback_gen == pgen_before
        assert len(tx_b.of_type("clear_highlight")) == clears_before
        assert adapter_b.controls_calls == [1]
    finally:
        await ctrl_b.close()


# ---------------------------------------------------------------------------
# Privacy-safe navigation telemetry
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_privacy_safe_navigation_telemetry_fields() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        await ctrl.handle_raw_text(
            json.dumps(
                _obs(
                    5,
                    elements=[
                        UiElement(
                            id="el_secret_label",
                            text="PrivateButtonTextXYZ",
                            role="button",
                            clickable=True,
                            enabled=True,
                            visible=True,
                        )
                    ],
                ).model_dump()
            )
        )
        await _wait_for(lambda: ctrl.latest_v2_obs is not None and ctrl.latest_v2_obs.screenVersion == 5)
        diag = ctrl.get_diagnostics_snapshot()
        expected_keys = {
            "sessionGeneration",
            "windowId",
            "eventTimeMs",
            "scheduledAtMs",
            "capturedAtMs",
            "observedRev",
            "publishedRev",
            "dedupeDecision",
            "socketGen",
            "sendOk",
            "queuedVer",
            "processedVer",
            "modelRequestId",
            "acceptanceReason",
        }
        assert expected_keys.issubset(diag.keys())
        assert diag["observedRev"] == 5
        assert diag["publishedRev"] == 5
        assert diag["queuedVer"] == 5
        assert diag["processedVer"] == 5
        assert diag["sendOk"] is True
        serialized = json.dumps(diag)
        assert "PrivateButtonTextXYZ" not in serialized
        assert "el_secret_label" not in serialized
    finally:
        await ctrl.close()
