"""Comprehensive tests for Phases 0-7 of the Saathi reliability roadmap."""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.agent.auto_planner import AutoPlanStep
from app.agent.target_resolver import SharedTargetResolver
from app.agent.task_state import TaskStateManager, scrub_sensitive_text
from app.config import Settings
from app.narration import (
    ExpiryPolicy,
    HumanCommandKind,
    NarrationCategory,
    NarrationCoordinator,
    NarrationLiveState,
    NarrationPriority,
    NarrationRequest,
    parse_human_intervention_command,
)
from app.protocol import (
    ActionResultMessage,
    ExecutionModeMessage,
    HighlightResultMessage,
    ScreenObservationMessage,
    UiElement,
)
from app.session import SessionController


def _el(
    el_id: str,
    text: str | None = None,
    *,
    role: str = "button",
    visible: bool = True,
    enabled: bool = True,
    clickable: bool = True,
    selected: bool | None = None,
    sensitive_redacted: bool = False,
    content_desc: str | None = None,
) -> UiElement:
    return UiElement(
        id=el_id,
        text=text,
        contentDescription=content_desc,
        role=role,  # type: ignore[arg-type]
        visible=visible,
        enabled=enabled,
        clickable=clickable,
        selected=selected,
        sensitiveRedacted=sensitive_redacted,
        boundsNorm=[0.1, 0.2, 0.5, 0.3],
    )


def _obs(
    ver: int,
    *,
    pkg: str = "com.google.android.apps.maps",
    label: str = "Google Maps",
    title: str = "Directions",
    elements: list[UiElement] | None = None,
    sensitive: bool = False,
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=pkg,
        appLabel=label,
        screenTitle=title,
        screenVersion=ver,
        timestampMs=1000 + ver * 100,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=elements or [],
        sensitiveDetected=sensitive,
    )


class _StubAdapter:
    mode = "gemini_live"

    def __init__(self) -> None:
        self.guidance_calls: list[dict[str, Any]] = []
        self.cancelled: list[str] = []
        self.reconnect_snapshots: list[dict[str, Any]] = []
        self.contexts: list[int] = []
        self.mode_changes: list[str] = []

    async def start(self, hooks: Any) -> None:
        _ = hooks

    async def stop(self) -> None:
        pass

    async def send_audio(self, pcm: bytes) -> None:
        _ = pcm

    async def send_text(self, text: str, s: int, g: int) -> None:
        _ = (text, s, g)

    async def on_goal_updated(self, goal: str, rev: int) -> None:
        _ = (goal, rev)

    async def on_controls_updated(self, obs: Any) -> None:
        _ = obs

    async def on_language_changed(self, locale: str, source: str) -> None:
        _ = (locale, source)

    async def on_interrupt(self, reason: str, gen: int) -> None:
        self.cancelled.append(reason)

    async def on_pause(self, reason: str) -> None:
        _ = reason

    async def on_resume(self) -> None:
        pass

    async def on_repeat(self, s: int, g: int, gr: int) -> None:
        _ = (s, g, gr)

    async def on_voice_config(self, cfg: Any) -> None:
        _ = cfg

    async def on_execution_mode_changed(self, mode: str, **kwargs: Any) -> None:
        _ = kwargs
        self.mode_changes.append(mode)

    async def on_v2_screen_context(self, obs: ScreenObservationMessage) -> None:
        self.contexts.append(obs.screenVersion)

    async def on_v2_guidance(
        self, guidance: Any, locale: str = "en-IN", **kwargs: Any
    ) -> None:
        self.guidance_calls.append({"guidance": guidance, "locale": locale, **kwargs})

    async def cancel_pending_narrations(self, reason: str, **kwargs: Any) -> int:
        _ = kwargs
        self.cancelled.append(reason)
        return 1

    async def reconnect(self, snapshot: dict[str, Any]) -> None:
        self.reconnect_snapshots.append(snapshot)


class _ScriptedPlanner:
    def __init__(self, steps: list[AutoPlanStep]) -> None:
        self._steps = list(steps)
        self.calls: list[dict[str, Any]] = []

    def _next(self, **kwargs: Any) -> AutoPlanStep:
        self.calls.append(kwargs)
        if self._steps:
            return self._steps.pop(0)
        return AutoPlanStep(
            action="wait",
            cue_label="Waiting",
            spoken_narration="Waiting for screen update.",
        )

    def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
        return self._next(**kwargs)

    def plan_guide_step(self, **kwargs: Any) -> AutoPlanStep:
        return self._next(**kwargs)


def _make_controller(
    *,
    planner: _ScriptedPlanner | None = None,
    adapter: _StubAdapter | None = None,
    **setting_overrides: Any,
) -> tuple[SessionController, list[Any]]:
    sent: list[Any] = []

    async def _send(msg: Any) -> None:
        sent.append(msg)

    async def _send_bytes(_data: bytes) -> None:
        pass

    base: dict[str, Any] = {
        "SAATHI_AGENT_MODE": "deterministic",
        "ALLOW_AUTO_MODE": True,
        "GEMINI_API_KEY": "",
    }
    base.update(setting_overrides)
    settings = Settings(**base)
    ctrl = SessionController(
        settings=settings,
        send_json=_send,
        send_bytes=_send_bytes,
        auto_planner=planner,
    )
    ctrl._adapter = adapter or _StubAdapter()  # type: ignore[assignment]
    return ctrl, sent


# ---------------------------------------------------------------------------
# Phase 0: Feature flags & redacted summary
# ---------------------------------------------------------------------------
def test_phase0_feature_flags_default_true_and_rollbackable() -> None:
    s_default = Settings(SAATHI_AGENT_MODE="deterministic")
    summary = s_default.redacted_summary()
    assert summary["enableTaskStateManager"] is True
    assert summary["enableMilestoneNarration"] is True
    assert summary["enableSharedTargetResolver"] is True
    assert summary["enableHumanInterventionCommands"] is True

    s_off = Settings(
        SAATHI_AGENT_MODE="deterministic",
        SAATHI_ENABLE_TASK_STATE_MANAGER=False,
        SAATHI_ENABLE_MILESTONE_NARRATION=False,
        SAATHI_ENABLE_SHARED_TARGET_RESOLVER=False,
        SAATHI_ENABLE_HUMAN_INTERVENTION_COMMANDS=False,
    )
    off_summary = s_off.redacted_summary()
    assert off_summary["enableTaskStateManager"] is False
    assert off_summary["enableMilestoneNarration"] is False
    assert off_summary["enableSharedTargetResolver"] is False
    assert off_summary["enableHumanInterventionCommands"] is False


# ---------------------------------------------------------------------------
# Phase 1: Manual user action detection during Auto Mode
# ---------------------------------------------------------------------------
def test_phase1_detects_manual_user_navigation_during_auto() -> None:
    async def _run() -> None:
        ctrl, _ = _make_controller()
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        await ctrl._handle_screen_observation(
            _obs(1, elements=[_el("btn_a", "Search")])
        )
        assert ctrl.task_state.working.manual_user_actions_count == 0
        # User manually navigates without any dispatched Auto action on screen v1.
        await ctrl._handle_screen_observation(
            _obs(2, title="Results", elements=[_el("btn_b", "Charminar")])
        )
        assert ctrl.task_state.working.manual_user_actions_count == 1
        assert any(r.manual_by_user for r in ctrl.task_state.execution.records)

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Phase 2: SharedTargetResolver Guide/Auto parity + long_press
# ---------------------------------------------------------------------------
def test_phase2_shared_target_resolver_parity_and_long_press() -> None:
    safe_el = _el("btn_item", "Alarm 7 AM")
    pay_el = _el("btn_pay", "Pay Now")
    dup1 = _el("dup_1", "Next")
    dup2 = _el("dup_2", "Next")
    obs = _obs(5, pkg="com.example.app", elements=[safe_el, pay_el, dup1, dup2])

    ok_res = SharedTargetResolver.resolve(obs, "btn_item", screen_version=5)
    assert ok_res.ok and ok_res.target is not None
    assert ok_res.target.element_id == "btn_item"

    stale = SharedTargetResolver.resolve(obs, "btn_item", screen_version=4)
    assert not stale.ok and stale.reason == "stale_screen_version"

    caution = SharedTargetResolver.resolve(obs, "btn_pay", screen_version=5)
    assert not caution.ok and caution.reason == "caution_confirmation_required"

    ambig = SharedTargetResolver.resolve(obs, "dup_1", screen_version=5)
    assert not ambig.ok and ambig.reason == "ambiguous_target"

    async def _run() -> None:
        ctrl, sent = _make_controller()
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        await ctrl._handle_screen_observation(obs)

        # Auto rejects caution element identically via SharedTargetResolver.
        caution_out = await ctrl.request_v2_action(
            action="tap", target_element_id="btn_pay", screen_version=5
        )
        assert not caution_out.executed
        assert caution_out.reason == "caution_confirmation_required"

        # Guide rejects exact same caution element identically.
        hi_caution = await ctrl.request_v2_highlight(
            element_id="btn_pay", screen_version=5, guidance_rev=1, cue_label="Pay"
        )
        assert not hi_caution.rendered
        assert hi_caution.reason == "caution_confirmation_required"

        # Auto accepts and dispatches long_press on safe element.
        async def _ack_action() -> None:
            for _ in range(50):
                for m in list(sent):
                    mt = m.get("type") if isinstance(m, dict) else getattr(m, "type", None)
                    if mt == "perform_action":
                        rid = m["requestId"] if isinstance(m, dict) else m.requestId
                        await ctrl._handle_action_result(
                            ActionResultMessage(
                                requestId=rid,
                                action="long_press",
                                targetElementId=m["targetElementId"] if isinstance(m, dict) else m.targetElementId,
                                screenVersion=m["screenVersion"] if isinstance(m, dict) else m.screenVersion,
                                goalRev=m["goalRev"] if isinstance(m, dict) else m.goalRev,
                                guidanceRev=m["guidanceRev"] if isinstance(m, dict) else m.guidanceRev,
                                executed=True,
                                reason="ok",
                            )
                        )
                        return
                await asyncio.sleep(0.01)

        ack_task = asyncio.create_task(_ack_action())
        lp_out = await ctrl.request_v2_action(
            action="long_press",
            target_element_id="btn_item",
            screen_version=5,
            cue_label="Hold Alarm",
        )
        await ack_task
        assert lp_out.executed

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Phase 3: 5-layer TaskStateManager + completion gate + selective correction
# ---------------------------------------------------------------------------
def test_phase3_task_state_manager_maps_flow_and_zero_pii_checkpoint() -> None:
    mgr = TaskStateManager()
    goal = (
        "Open Google Maps, find Charminar, set Chowmahalla Palace as the starting "
        "location, select walking directions and show me the route without starting navigation"
    )
    reqs = mgr.start_task(goal, goal_rev=1, locale="en-IN", execution_mode="auto")
    kinds = [r.kind for r in reqs]
    assert "open_app" in kinds
    assert "destination" in kinds
    assert "origin" in kinds
    assert "mode" in kinds
    assert "display" in kinds
    assert "constraint" in kinds

    # Premature completion MUST be blocked before objectives are verified.
    can_done, missing = mgr.can_complete(obs_evidence=["Google Maps home screen"])
    assert not can_done
    assert len(missing) >= 4

    # Reconcile Maps open only -> still cannot complete.
    mgr.reconcile_with_observation(_obs(1, elements=[_el("search", "Search here")]))
    can_done, missing = mgr.can_complete(obs_evidence=["Maps open"])
    assert not can_done

    # Reconcile full verified walking route screen (Charminar + Chowmahalla + walking).
    full_obs = _obs(
        4,
        elements=[
            _el("orig", "Chowmahalla Palace", role="other"),
            _el("dest", "Charminar", role="other"),
            _el("mode", "Walking 18 min", role="tab", selected=True),
            _el("route", "Route summary 1.4 km", role="other"),
        ],
    )
    mgr.reconcile_with_observation(full_obs)
    can_done, missing = mgr.can_complete(obs_evidence=["Walking route shown"])
    assert can_done, f"Expected complete, missing={missing}"

    # Selective user correction invalidates only origin + display (keeps open_app & destination).
    affected = mgr.apply_user_correction(
        "Actually change the starting location to Secunderabad Station"
    )
    assert affected
    status_by_kind = {r.kind: r.status for r in mgr.task.requirements if not r.is_constraint}
    assert status_by_kind["open_app"] == "verified"
    assert status_by_kind["destination"] == "verified"
    assert status_by_kind["origin"] == "invalidated"
    assert status_by_kind["display"] == "invalidated"

    # Zero-PII checkpoint scrubbing.
    mgr.conversation.user_corrections.append(
        "Contact test@example.com or +91 9876543210 with OTP 123456 key AIzaFakeKey12345"
    )
    cp = mgr.export_safe_checkpoint()
    serialized = str(cp)
    assert "test@example.com" not in serialized
    assert "9876543210" not in serialized
    assert "123456" not in serialized
    assert "AIzaFakeKey12345" not in serialized

    restored = TaskStateManager()
    assert restored.restore_from_checkpoint(cp)
    assert restored.task.original_intent == mgr.task.original_intent
    assert len(restored.task.requirements) == len(mgr.task.requirements)


def test_phase3_session_blocks_premature_completion_and_exports_checkpoint() -> None:
    async def _run() -> None:
        planner = _ScriptedPlanner(
            [
                AutoPlanStep(
                    action="complete",
                    spoken_narration="All done!",
                    evidence=["Google Maps home"],
                ),
                AutoPlanStep(
                    action="clarify",
                    spoken_narration="Checking remaining steps.",
                    evidence=[],
                ),
            ]
        )
        adapter = _StubAdapter()
        ctrl, sent = _make_controller(planner=planner, adapter=adapter)
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        await ctrl._handle_screen_observation(_obs(1, elements=[_el("s", "Search")]))
        await ctrl.apply_v2_intent(
            "Open Google Maps, find Charminar, set Chowmahalla Palace as starting location, select walking directions without starting navigation"
        )
        # Task MUST NOT have emitted TaskCompletedMessage prematurely.
        assert not any(getattr(m, "type", None) == "task_completed" for m in sent)
        assert ctrl.latest_intent is not None
        # Reconnect snapshot must carry safe taskStateCheckpoint.
        await ctrl.reconnect_adapter()
        assert adapter.reconnect_snapshots
        assert "taskStateCheckpoint" in adapter.reconnect_snapshots[-1]

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Phase 4: Milestone narration & gesture grouping
# ---------------------------------------------------------------------------
def test_phase4_milestone_narration_and_gesture_grouping() -> None:
    coord = NarrationCoordinator()
    t1, g1 = coord.build_milestone_narration("open_app", app_name="Google Maps")
    assert t1 == "Opening Google Maps."
    # Duplicate same milestone suppressed.
    t2, g2 = coord.build_milestone_narration(
        "open_app", app_name="Google Maps", prev_milestone_group=g1
    )
    assert t2 is None and g2 == g1

    t3, _ = coord.build_milestone_narration(
        "type_text", text="Charminar", target_label="Search"
    )
    assert t3 == "Looking for Charminar."

    t4, _ = coord.build_milestone_narration(
        "type_text", text="Chowmahalla Palace", target_label="Starting location"
    )
    assert t4 == "Setting starting point to Chowmahalla Palace."

    t5, _ = coord.build_milestone_narration("tap", target_label="Walking")
    assert t5 == "Selecting walking directions."

    # Low-level gestures grouped/silent.
    for low_act in ("scroll_down", "scroll_up", "swipe_left", "adjust_slider", "long_press"):
        txt, _ = coord.build_milestone_narration(low_act, target_label="List")
        assert txt is None

    # ON_ACTION_COMPLETE expires milestone when screen revision advances.
    req = NarrationRequest(
        session_id="s1",
        session_generation=1,
        task_id="t1",
        goal_revision=1,
        screen_revision=1,
        action_id="a1",
        narration_id=coord.next_narration_id(),
        playback_generation=1,
        creation_timestamp=time.monotonic(),
        expiry_policy=ExpiryPolicy.ON_ACTION_COMPLETE,
        priority=NarrationPriority.NORMAL,
        category=NarrationCategory.MILESTONE_UPDATE,
        expected_task_state="auto",
        text="Opening Google Maps.",
        locale="en-IN",
    )
    ok, _ = coord.is_still_relevant(
        req,
        NarrationLiveState(
            session_generation=1,
            goal_revision=1,
            screen_revision=1,
            execution_mode="auto",
            paused=False,
            stopped=False,
            privacy_active=False,
            completed_goal_rev=-1,
        ),
    )
    assert ok
    stale_ok, reason = coord.is_still_relevant(
        req,
        NarrationLiveState(
            session_generation=1,
            goal_revision=1,
            screen_revision=2,
            execution_mode="auto",
            paused=False,
            stopped=False,
            privacy_active=False,
            completed_goal_rev=-1,
        ),
    )
    assert not stale_ok and reason in (
        "screen_changed",
        "action_completed",
        "screen_advanced_after_action",
    )


# ---------------------------------------------------------------------------
# Phase 6: All 8 human intervention commands
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    ("utterance", "expected"),
    [
        ("Stop", HumanCommandKind.STOP),
        ("Wait", HumanCommandKind.WAIT),
        ("Continue", HumanCommandKind.CONTINUE),
        ("I'll do this", HumanCommandKind.TAKE_OVER),
        ("What is left?", HumanCommandKind.WHAT_IS_LEFT),
        ("Actually, change it to Secunderabad", HumanCommandKind.CORRECTION),
        ("Show me instead", HumanCommandKind.SHOW_ME),
        ("Do it for me", HumanCommandKind.DO_IT_FOR_ME),
    ],
)
def test_phase6_parse_all_8_human_commands(
    utterance: str, expected: HumanCommandKind
) -> None:
    parsed = parse_human_intervention_command(utterance)
    assert parsed is not None
    assert parsed.kind == expected


def test_phase6_session_executes_human_commands_and_respects_flag() -> None:
    async def _run() -> None:
        ctrl, _ = _make_controller()
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        await ctrl._handle_screen_observation(_obs(1, elements=[_el("s", "Search")]))
        await ctrl.apply_v2_intent(
            "Open Google Maps, find Charminar, set Chowmahalla Palace as starting location, select walking directions"
        )

        # Wait keeps task state alive.
        w = await ctrl.handle_human_intervention_command("Wait")
        assert w is not None and w["command"] == "wait"
        assert ctrl.paused is True
        assert ctrl.task_state.task.requirements

        # What is left summarizes remaining objectives.
        rem = await ctrl.handle_human_intervention_command("What is left?")
        assert rem is not None and rem["command"] == "what_is_left"
        assert "left" in str(rem["summary"]).lower()

        # Continue clears wait pause.
        c = await ctrl.handle_human_intervention_command("Continue")
        assert c is not None and c["command"] == "continue"
        assert ctrl.paused is False

        # Correction selectively updates task state.
        corr = await ctrl.handle_human_intervention_command(
            "Actually, change the starting location to Abids"
        )
        assert corr is not None and corr["command"] == "correction"
        assert corr["affectedRequirements"]

        # Show me hands off Auto -> Guide.
        sm = await ctrl.handle_human_intervention_command("Show me instead")
        assert sm is not None and sm["command"] == "show_me"
        assert ctrl.execution_mode == "guide"

        # Do it for me activates Auto (when allowed).
        difm = await ctrl.handle_human_intervention_command("Do it for me")
        assert difm is not None and difm["command"] == "do_it_for_me"
        assert ctrl.execution_mode == "auto"

        # I'll do this transfers control to user.
        to = await ctrl.handle_human_intervention_command("I'll do this")
        assert to is not None and to["command"] == "take_over"
        assert ctrl.execution_mode == "guide"

        # Stop clears goal cleanly.
        st = await ctrl.handle_human_intervention_command("Stop")
        assert st is not None and st["command"] == "stop"
        assert ctrl.latest_intent is None

        # Rollback flag disables command handler cleanly.
        off_ctrl, _ = _make_controller(SAATHI_ENABLE_HUMAN_INTERVENTION_COMMANDS=False)
        assert await off_ctrl.handle_human_intervention_command("Stop") is None

    asyncio.run(_run())


# ---------------------------------------------------------------------------
# Phase 7: 9-app Guide & Auto + 5/10/20/30+ action workflows
# ---------------------------------------------------------------------------
_NINE_APP_SCENARIOS = [
    ("com.google.android.deskclock", "Clock", "Open Clock and set an alarm for 7:00 AM weekdays", "Add alarm"),
    ("com.google.android.apps.maps", "Google Maps", "Open Google Maps and find walking directions to Charminar", "Directions"),
    ("com.android.settings", "Settings", "Open Settings and turn on Bluetooth", "Bluetooth"),
    ("com.google.android.youtube", "YouTube", "Open YouTube and search classical music", "Search"),
    ("com.android.vending", "Play Store", "Open Play Store and find Uber", "Search"),
    ("com.android.chrome", "Chrome", "Open Chrome and open wikipedia.org", "Search or type web address"),
    ("com.google.android.calculator", "Calculator", "Open Calculator and compute 25 times 4", "2"),
    ("com.ubercab", "Uber", "Open Uber and prepare a ride to Airport without booking", "Where to?"),
    ("com.google.android.apps.messaging", "Messages", "Open Messages and prepare a draft without sending", "Start chat"),
]


@pytest.mark.parametrize(("pkg", "label", "goal", "btn_text"), _NINE_APP_SCENARIOS)
def test_phase7_nine_app_matrix_guide_and_auto(
    pkg: str, label: str, goal: str, btn_text: str
) -> None:
    async def _run() -> None:
        for mode in ("guide", "auto"):
            planner = _ScriptedPlanner(
                [
                    AutoPlanStep(
                        action="tap",
                        target_element_id="primary_btn",
                        cue_label=f"Tap {btn_text}",
                        spoken_narration=f"Tap {btn_text}.",
                        evidence=[f"{label} open"],
                    )
                ]
            )
            ctrl, sent = _make_controller(planner=planner)
            await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode=mode))  # type: ignore[arg-type]
            obs = _obs(1, pkg=pkg, label=label, elements=[_el("primary_btn", btn_text)])
            await ctrl._handle_screen_observation(obs)

            async def _ack() -> None:
                for _ in range(40):
                    for m in list(sent):
                        mt = m.get("type") if isinstance(m, dict) else getattr(m, "type", None)
                        if mode == "guide" and mt == "highlight":
                            await ctrl._handle_highlight_result(
                                HighlightResultMessage(
                                    requestId=m["requestId"] if isinstance(m, dict) else m.requestId,
                                    controlId=m["controlId"] if isinstance(m, dict) else m.controlId,
                                    screenRev=m["screenRev"] if isinstance(m, dict) else m.screenRev,
                                    goalRev=m["goalRev"] if isinstance(m, dict) else m.goalRev,
                                    guidanceRev=m["guidanceRev"] if isinstance(m, dict) else m.guidanceRev,
                                    rendered=True,
                                    reason="ok",
                                )
                            )
                            return
                        if mode == "auto" and mt == "perform_action":
                            await ctrl._handle_action_result(
                                ActionResultMessage(
                                    requestId=m["requestId"] if isinstance(m, dict) else m.requestId,
                                    action=m["action"] if isinstance(m, dict) else m.action,
                                    targetElementId=m["targetElementId"] if isinstance(m, dict) else m.targetElementId,
                                    screenVersion=m["screenVersion"] if isinstance(m, dict) else m.screenVersion,
                                    goalRev=m["goalRev"] if isinstance(m, dict) else m.goalRev,
                                    guidanceRev=m["guidanceRev"] if isinstance(m, dict) else m.guidanceRev,
                                    executed=True,
                                    reason="ok",
                                )
                            )
                            return
                    await asyncio.sleep(0.005)

            ack_task = asyncio.create_task(_ack())
            await ctrl.apply_v2_intent(goal)
            await ack_task
            assert ctrl.task_state.task.requirements
            msg_types = [
                m.get("type") if isinstance(m, dict) else getattr(m, "type", None)
                for m in sent
            ]
            if mode == "guide":
                assert "perform_action" not in msg_types
            else:
                assert "perform_action" in msg_types

    asyncio.run(_run())


@pytest.mark.parametrize("action_count", [5, 10, 20, 32])
def test_phase7_long_horizon_workflows_preserve_state_and_bounds(
    action_count: int,
) -> None:
    mgr = TaskStateManager()
    mgr.start_task(
        "Open Google Maps, find Charminar, set Chowmahalla Palace as starting location, select walking directions without starting navigation",
        goal_rev=1,
        execution_mode="auto",
    )
    for i in range(1, action_count + 1):
        obs = _obs(
            i,
            elements=[
                _el(f"el_{i}", f"Step {i}"),
                _el("orig", "Chowmahalla Palace" if i >= action_count // 2 else "Current"),
            ],
        )
        mgr.update_working_screen(obs, manual_user_action=(i % 9 == 0))
        mgr.record_execution(
            action_id=f"act_{i}",
            action="scroll_down" if i % 3 == 0 else "tap",
            target_id=f"el_{i}",
            screen_version=i,
            executed=(i % 7 != 0),
            reason="ok" if i % 7 != 0 else "tap_failed",
        )
        if i == action_count // 2:
            # Mid-workflow correction + simulated Gemini session reset via checkpoint.
            mgr.apply_user_correction("Actually change the starting location to Charminar Gate")
            cp = mgr.export_safe_checkpoint()
            restored = TaskStateManager()
            assert restored.restore_from_checkpoint(cp)
            mgr = restored

    assert mgr.task.requirements
    assert len(mgr.execution.records) <= 100
    assert len(mgr.recovery.failed_approaches) <= 64
    assert len(mgr.recovery.checkpoints) <= 16
    assert "Charminar Gate" in mgr.to_planner_context()
