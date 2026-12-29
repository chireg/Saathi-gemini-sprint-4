"""Mandatory synchronization, safety, and human-intervention regression suite (Tests 1-8, 11-12)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.agent.auto_planner import AutoPlanStep
from app.config import Settings
from app.gemini_adapter import GeminiLiveAdapter
from app.protocol import (
    ActionResultMessage,
    ExecutionModeMessage,
    ScreenObservationMessage,
    StopMessage,
    TaskIntentMessage,
    UiElement,
)
from app.session import SessionController


def _obs(
    *,
    app_package: str = "com.example.shop",
    app_label: str = "Shop",
    activity: str = "MainActivity",
    screen_version: int = 1,
    elements: list[UiElement] | None = None,
    sensitive: bool = False,
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel=app_label,
        activityName=activity,
        screenTitle=app_label,
        screenVersion=screen_version,
        timestampMs=1_735_500_000_000 + screen_version * 1000,
        viewportWidth=1080,
        viewportHeight=2400,
        sensitiveDetected=sensitive,
        elements=elements
        or [
            UiElement(
                id="el_1",
                text="Search",
                role="button",
                clickable=True,
                visible=True,
                enabled=True,
            )
        ],
    )


def _settings_auto() -> Settings:
    return Settings(
        SAATHI_AGENT_MODE="deterministic",
        SAATHI_ALLOW_AUTO_MODE=True,
    )


class _DelayedPlanner:
    def __init__(self, delay_s: float, step: AutoPlanStep) -> None:
        self._delay_s = delay_s
        self._step = step
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
        _ = kwargs
        self.started.set()
        if self._delay_s > 0:
            await asyncio.sleep(self._delay_s)
        await self.release.wait()
        return self._step


class _NoopLiveAdapter:
    mode = "gemini_live"

    def __init__(self) -> None:
        self.context_versions: list[int] = []
        self.guidance_spoken: list[str] = []
        self.mode_changes: list[tuple[str, bool]] = []
        self.paused = False

    async def on_v2_screen_context(self, obs: object) -> None:
        ver = getattr(obs, "screenVersion", -1)
        self.context_versions.append(int(ver))

    async def on_v2_guidance(
        self,
        guidance: object,
        locale: str,
        *,
        completed: bool = False,
        auto_executed: bool = False,
    ) -> None:
        _ = (locale, completed, auto_executed)
        self.guidance_spoken.append(str(getattr(guidance, "spokenInstruction", "")))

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

    async def stop(self) -> None:
        pass

    async def reconnect(self, snapshot: dict[str, object]) -> None:
        _ = snapshot


def _make_controller(
    sent: list[dict[str, object]],
    *,
    planner: Any | None = None,
    adapter: Any | None = None,
) -> SessionController:
    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    ctrl = SessionController(
        settings=_settings_auto(),
        send_json=send_json,
        send_bytes=send_bytes,
        auto_planner=planner,
        adapter=adapter or _NoopLiveAdapter(),
    )
    return ctrl


@pytest.mark.asyncio
async def test_01_screen_transition_rejects_delayed_stale_response() -> None:
    """TEST 1: Observe A -> start inference -> navigate to B -> delayed A response rejected."""
    sent: list[dict[str, object]] = []
    stale_step = AutoPlanStep(
        action="tap",
        target_element_id="el_1",
        cue_label="Stale A Button",
        spoken_narration="Tap stale button on A.",
    )
    planner = _DelayedPlanner(0.0, stale_step)
    ctrl = _make_controller(sent, planner=planner)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Find settings", screenVersion=1)
    obs_a = _obs(screen_version=1, app_package="com.example.a", app_label="Screen A")
    ctrl.latest_v2_obs = obs_a

    task = asyncio.create_task(ctrl._run_structured_auto_step(obs_a, ctrl.latest_intent))
    await planner.started.wait()

    # User navigates to Screen B while A's model call is still in flight.
    obs_b = _obs(screen_version=2, app_package="com.example.b", app_label="Screen B")
    ctrl.latest_v2_obs = obs_b
    planner.release.set()

    result = await task
    assert result == (None, False)
    assert not [m for m in sent if m.get("type") == "perform_action"]
    assert not [m for m in sent if m.get("type") == "agent_guidance"]
    diag = ctrl.get_diagnostics_snapshot()
    assert int(diag["responsesRejectedStale"]) >= 1


@pytest.mark.asyncio
async def test_02_rapid_navigation_a_to_b_to_c_only_processes_latest() -> None:
    """TEST 2: Rapid A -> B -> C navigation ensures only C's response can dispatch."""
    sent: list[dict[str, object]] = []
    seen_versions: list[int] = []

    class _FastPlanner:
        async def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
            obs = kwargs["obs"]
            seen_versions.append(obs.screenVersion)
            if obs.screenVersion < 3:
                await asyncio.sleep(0.05)
            return AutoPlanStep(
                action="tap",
                target_element_id="el_c",
                cue_label=f"Tap v{obs.screenVersion}",
                spoken_narration=f"Tapping on v{obs.screenVersion}.",
            )

    ctrl = _make_controller(sent, planner=_FastPlanner())
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Open profile", screenVersion=0))

    obs_a = _obs(screen_version=1, elements=[UiElement(id="el_a", text="A", clickable=True)])
    obs_b = _obs(screen_version=2, elements=[UiElement(id="el_b", text="B", clickable=True)])
    obs_c = _obs(screen_version=3, elements=[UiElement(id="el_c", text="Profile", clickable=True)])

    t_a = asyncio.create_task(ctrl._handle_screen_observation(obs_a))
    await asyncio.sleep(0.005)
    t_b = asyncio.create_task(ctrl._handle_screen_observation(obs_b))
    await asyncio.sleep(0.005)
    t_c = asyncio.create_task(ctrl._handle_screen_observation(obs_c))
    await asyncio.gather(t_a, t_b, t_c)

    actions = [m for m in sent if m.get("type") == "perform_action"]
    assert len(actions) <= 1
    if actions:
        assert actions[0]["screenVersion"] == 3
        assert actions[0]["targetElementId"] == "el_c"


@pytest.mark.asyncio
async def test_03_same_activity_different_content_detects_semantic_change() -> None:
    """TEST 3: Content changes inside the same Activity update semantic signature."""
    from app.session import _semantic_screen_signature

    obs_1 = _obs(
        screen_version=1,
        activity="HomeActivity",
        elements=[UiElement(id="el_1", text="Tab One", role="tab", selected=True)],
    )
    obs_2 = _obs(
        screen_version=2,
        activity="HomeActivity",
        elements=[UiElement(id="el_2", text="Tab Two", role="tab", selected=True)],
    )
    assert _semantic_screen_signature(obs_1) != _semantic_screen_signature(obs_2)


@pytest.mark.asyncio
async def test_04_user_deviation_replans_for_actual_screen() -> None:
    """TEST 4: Unexpected screen reached by user triggers fresh replan for new elements."""
    sent: list[dict[str, object]] = []
    observed_apps: list[str] = []

    class _ReplanPlanner:
        def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
            obs = kwargs["obs"]
            observed_apps.append(obs.appPackage)
            if obs.appPackage == "com.example.unexpected":
                return AutoPlanStep(
                    action="clarify",
                    cue_label="Check screen",
                    spoken_narration="I see a different screen now. Would you like me to continue here?",
                )
            return AutoPlanStep(
                action="wait",
                cue_label="Waiting",
                spoken_narration="Waiting.",
            )

    ctrl = _make_controller(sent, planner=_ReplanPlanner())
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Find order", screenVersion=1))
    await ctrl._handle_screen_observation(_obs(screen_version=1, app_package="com.example.shop"))
    await ctrl._handle_screen_observation(
        _obs(screen_version=2, app_package="com.example.unexpected", app_label="Other Screen")
    )
    assert "com.example.unexpected" in observed_apps
    guidances = [m for m in sent if m.get("type") == "agent_guidance"]
    assert any("different screen" in str(g.get("spokenInstruction", "")).lower() for g in guidances)


@pytest.mark.asyncio
async def test_05_manual_intervention_blocks_post_takeover_auto_actions() -> None:
    """TEST 5: Takeover while Auto action is pending prevents any further Auto dispatch."""
    sent: list[dict[str, object]] = []
    planner = _DelayedPlanner(
        0.0,
        AutoPlanStep(
            action="tap",
            target_element_id="el_1",
            cue_label="Should not tap",
            spoken_narration="Should never execute.",
        ),
    )
    ctrl = _make_controller(sent, planner=planner)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Open settings", screenVersion=1)
    obs = _obs(screen_version=1)
    ctrl.latest_v2_obs = obs

    task = asyncio.create_task(ctrl._run_structured_auto_step(obs, ctrl.latest_intent))
    await planner.started.wait()

    await ctrl.handoff_auto_to_guide("user_takeover")
    planner.release.set()
    res = await task

    assert res == (None, False)
    assert ctrl.execution_mode == "guide"
    assert not [m for m in sent if m.get("type") == "perform_action"]
    assert ctrl.latest_intent is not None


@pytest.mark.asyncio
async def test_06_network_interruption_no_replay_and_no_silent_auto_restart() -> None:
    """TEST 6: Reconnect bumps generation, increments recovery metric, and never replays actions."""
    sent: list[dict[str, object]] = []
    ctrl = _make_controller(sent)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Find Bluetooth", screenVersion=1)
    gen_before = ctrl._session_generation

    await ctrl.reconnect_adapter()
    assert ctrl._session_generation > gen_before
    diag = ctrl.get_diagnostics_snapshot()
    assert int(diag["recoveryAttempts"]) >= 1
    assert not [m for m in sent if m.get("type") == "perform_action"]


@pytest.mark.asyncio
async def test_07_unseen_third_party_app_no_clock_dependency() -> None:
    """TEST 7: Unseen third-party app routes cleanly without Clock-specific assumptions."""
    sent: list[dict[str, object]] = []
    ctrl = _make_controller(sent)
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Open export", screenVersion=1))
    await ctrl._handle_screen_observation(
        _obs(
            screen_version=1,
            app_package="org.acme.novelapp",
            app_label="Novel Notes",
            elements=[
                UiElement(
                    id="el_export",
                    text="Export PDF",
                    role="button",
                    clickable=True,
                    visible=True,
                    enabled=True,
                )
            ],
        )
    )
    guidances = [m for m in sent if m.get("type") == "agent_guidance"]
    assert guidances
    assert guidances[-1]["targetElementId"] == "el_export"
    assert "clock" not in str(guidances[-1].get("screenInterpretation", "")).lower()


@pytest.mark.asyncio
async def test_08_sensitive_otp_and_payment_screen_zero_cloud_leakage() -> None:
    """TEST 8: Raw OTP rejected by schema AND sensitive screen pauses with zero cloud leakage."""
    from pydantic import ValidationError

    # Layer 1: Protocol schema itself rejects raw OTP values before transport.
    with pytest.raises(ValidationError):
        UiElement(
            id="el_otp_raw",
            text="Enter OTP 482913",
            role="text_field",
            sensitiveRedacted=True,
        )

    # Layer 2: Redacted sensitiveDetected=True observation triggers immediate privacy lock.
    sent: list[dict[str, object]] = []
    adapter = _NoopLiveAdapter()
    ctrl = _make_controller(sent, adapter=adapter)
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Complete checkout", screenVersion=1))
    await ctrl._handle_screen_observation(
        _obs(
            screen_version=1,
            app_package="com.example.pay",
            app_label="Checkout",
            sensitive=True,
            elements=[
                UiElement(
                    id="el_otp",
                    text=None,
                    role="text_field",
                    sensitiveRedacted=True,
                )
            ],
        )
    )
    assert ctrl.privacy_active is True
    assert adapter.paused is True
    assert adapter.context_versions == []
    assert adapter.guidance_spoken == []
    assert not [m for m in sent if m.get("type") == "perform_action"]
    assert not [m for m in sent if "482913" in str(m)]


def test_11_conflicting_observation_sources_older_screenshot_rejected() -> None:
    """TEST 11: Older screenshot paired with newer accessibility snapshot is rejected."""
    assert SessionController.validate_observation_source_freshness(
        accessibility_ts_ms=10_000,
        screenshot_ts_ms=9_100,
        max_drift_ms=500,
    ) is False
    assert SessionController.validate_observation_source_freshness(
        accessibility_ts_ms=10_000,
        screenshot_ts_ms=9_800,
        max_drift_ms=500,
    ) is True
    assert SessionController.validate_observation_source_freshness(
        accessibility_ts_ms=10_000,
        screenshot_ts_ms=None,
    ) is True


def test_12_out_of_order_reverse_responses_rejected() -> None:
    """TEST 12: Once req 5 is accepted, delayed req 3/4 are strictly rejected."""
    sent: list[dict[str, object]] = []
    ctrl = _make_controller(sent)
    ctrl.latest_v2_obs = _obs(screen_version=10)
    gen = ctrl._session_generation
    goal_rev = ctrl.domain.goal_rev

    assert ctrl._validate_and_accept_response(
        session_gen=gen, req_seq=5, obs_version=10, goal_rev=goal_rev
    ) is True
    assert ctrl._validate_and_accept_response(
        session_gen=gen, req_seq=4, obs_version=10, goal_rev=goal_rev
    ) is False
    assert ctrl._validate_and_accept_response(
        session_gen=gen, req_seq=3, obs_version=10, goal_rev=goal_rev
    ) is False
    # Wrong screen version also rejected.
    assert ctrl._validate_and_accept_response(
        session_gen=gen, req_seq=6, obs_version=9, goal_rev=goal_rev
    ) is False
    diag = ctrl.get_diagnostics_snapshot()
    assert diag["responsesAccepted"] == 1
    assert diag["responsesRejectedStale"] == 3
    # Diagnostics must contain no raw screen text or secrets.
    serialized = str(diag)
    assert "Enter OTP" not in serialized
    assert "Search" not in serialized


@pytest.mark.asyncio
async def test_voice_intervention_show_me_instead_and_human_help() -> None:
    """Voice phrases 'Show me instead' and 'I need help' hand off safely without auto-calling."""
    sent: list[dict[str, object]] = []
    ctrl = _make_controller(sent)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Find Bluetooth", screenVersion=1)
    ctrl.latest_v2_obs = _obs(screen_version=1)

    adapter = GeminiLiveAdapter(api_key="test-key", model_id="gemini-4-live", tool_profile="generic_v2")
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._execution_mode = "auto"

    await adapter._flush_user_transcript(["Show me instead"])
    assert ctrl.execution_mode == "guide"

    # Reset to auto and verify "I need help" hands off safely and emits guidance.
    ctrl.execution_mode = "auto"
    adapter._execution_mode = "auto"
    await adapter._flush_user_transcript(["I need help"])
    assert ctrl.execution_mode == "guide"
    transcripts = [m for m in sent if m.get("type") == "transcript" and m.get("role") == "assistant"]
    assert any("Get Help" in str(t.get("text", "")) for t in transcripts)


@pytest.mark.asyncio
async def test_stop_invalidates_generation_and_diagnostics_verified_counter() -> None:
    """Stop bumps generation; postcondition-verified acknowledged action increments counter."""
    from app.session import _semantic_screen_signature

    sent: list[dict[str, object]] = []
    ctrl = _make_controller(sent)
    gen_initial = ctrl._session_generation
    obs_1 = _obs(screen_version=1)
    ctrl._record_action_ledger(
        request_id="act_test_1",
        action="tap",
        target_element_id="el_1",
        screen_version=1,
        goal_rev=ctrl.domain.goal_rev,
        guidance_rev=1,
        status="acknowledged",
        source_app=obs_1.appPackage,
        source_semantic_sig=_semantic_screen_signature(obs_1),
    )
    await ctrl._handle_screen_observation(
        _obs(
            screen_version=2,
            elements=[
                UiElement(
                    id="el_2",
                    text="Done",
                    role="button",
                    clickable=True,
                    visible=True,
                    enabled=True,
                )
            ],
        )
    )
    assert int(ctrl.get_diagnostics_snapshot()["actionsVerified"]) == 1

    await ctrl._handle_stop(StopMessage(reason="user_stop"))
    assert ctrl._session_generation > gen_initial
    assert ctrl.stopped is True


def test_l0_already_on_toggle_sibling_comma_and_subpage_complete() -> None:
    """Already-ON Bluetooth switches in ColorOS/Android layouts return complete, not tap."""
    from app.agent.memory import TaskMemory
    from app.agent.router import AdaptiveRouter

    router = AdaptiveRouter()

    # Case A: Sibling switch sharing parentId with row label
    obs_sibling = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        elements=[
            UiElement(id="row_bt", parentId="container_bt", text="Bluetooth", role="list_item", clickable=True),
            UiElement(id="sw_bt", parentId="container_bt", text="", role="switch", checkable=True, checked=True),
        ],
    )
    mem_a = TaskMemory()
    mem_a.set_intent("Turn on Bluetooth")
    step_a, _, _ = router.route_and_step(obs_sibling, mem_a, screen_hash="h_sib", intent_text="Turn on Bluetooth")
    assert step_a.recommended_action == "complete"

    # Case B: Comma-separated aggregated row text ("Bluetooth, On")
    obs_comma = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        elements=[
            UiElement(id="row_bt", text="Bluetooth, On", role="list_item", clickable=True),
        ],
    )
    mem_b = TaskMemory()
    mem_b.set_intent("Turn on Bluetooth")
    step_b, _, _ = router.route_and_step(obs_comma, mem_b, screen_hash="h_comma", intent_text="Turn on Bluetooth")
    assert step_b.recommended_action == "complete"

    # Case C: Dedicated subpage with matching heading and sole switch checked=True
    obs_sub = ScreenObservationMessage(
        appPackage="com.android.settings",
        appLabel="Settings",
        screenTitle="Bluetooth",
        screenVersion=1,
        timestampMs=1_735_500_005_000,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=[
            UiElement(id="hdr_bt", text="Bluetooth", role="heading"),
            UiElement(id="sw_main", text="Use Bluetooth", role="switch", checkable=True, checked=True),
        ],
    )
    mem_c = TaskMemory()
    mem_c.set_intent("Turn on Bluetooth")
    step_c, _, _ = router.route_and_step(obs_sub, mem_c, screen_hash="h_sub", intent_text="Turn on Bluetooth")
    assert step_c.recommended_action == "complete"


def test_l0_already_installed_app_returns_complete() -> None:
    """Play Store screen showing Open + Uninstall (no Install button) returns complete."""
    from app.agent.memory import TaskMemory
    from app.agent.router import AdaptiveRouter

    router = AdaptiveRouter()
    obs = ScreenObservationMessage(
        appPackage="com.android.vending",
        appLabel="Play Store",
        screenTitle="Uber",
        screenVersion=1,
        timestampMs=1_735_500_006_000,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=[
            UiElement(id="btn_uninstall", text="Uninstall", role="button", clickable=True),
            UiElement(id="btn_open", text="Open", role="button", clickable=True),
        ],
    )
    mem = TaskMemory()
    mem.set_intent("Install Uber")
    step, _, _ = router.route_and_step(obs, mem, screen_hash="h_uber", intent_text="Install Uber")
    assert step.recommended_action == "complete"
    assert "btn_open" in " ".join(step.supporting_evidence)


@pytest.mark.asyncio
async def test_complete_v2_task_is_idempotent_per_goal_rev() -> None:
    """Duplicate complete_v2_task for the same goal_rev emits only 1 TaskCompletedMessage."""
    sent: list[dict[str, object]] = []
    ctrl = _make_controller(sent)
    ctrl.latest_intent = TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=1)
    ctrl.latest_v2_obs = _obs(screen_version=1)

    res1 = await ctrl.complete_v2_task("Bluetooth is on.", ["sw_bt.checked == true"])
    res2 = await ctrl.complete_v2_task("Bluetooth is on.", ["sw_bt.checked == true"])

    assert res1["completed"] is True
    assert res2.get("alreadyCompleted") is True
    completed_msgs = [m for m in sent if m.get("type") == "task_completed"]
    assert len(completed_msgs) == 1


@pytest.mark.asyncio
async def test_guide_mode_repeated_target_escalates_to_live_turn() -> None:
    """Guide Mode repeating the same (appPackage, targetElementId) escalates to on_v2_live_turn."""
    sent: list[dict[str, object]] = []
    live_turns: list[int] = []

    class _TrackingLiveAdapter(_NoopLiveAdapter):
        async def on_v2_live_turn(
            self,
            *,
            obs: object,
            intent_text: str,
            locale: str,
            guidance_rev: int,
            resumed_after_disconnect: bool = False,
        ) -> None:
            _ = (intent_text, locale, guidance_rev, resumed_after_disconnect)
            live_turns.append(int(getattr(obs, "screenVersion", -1)))

    adapter = _TrackingLiveAdapter()
    ctrl = _make_controller(sent, adapter=adapter)
    ctrl.execution_mode = "guide"
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Find Bluetooth", screenVersion=1))

    # First observation highlights el_bt
    obs_1 = _obs(
        screen_version=1,
        app_package="com.android.settings",
        elements=[UiElement(id="el_bt", text="Bluetooth", role="list_item", clickable=True)],
    )
    ctrl._last_guide_target_sig = ("com.android.settings", "el_bt", "Find Bluetooth")
    ctrl.latest_v2_obs = obs_1
    await ctrl._run_v2_guidance_step(obs_1)

    assert live_turns == [1]

