"""Regression tests for Two-Brain structured AutoStepPlanner orchestration."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.agent.auto_planner import ActionHistoryItem, AutoPlanStep
from app.config import Settings
from app.gemini_adapter import GeminiLiveAdapter
from app.protocol import (
    ActionResultMessage,
    ExecutionModeMessage,
    ScreenObservationMessage,
    TaskIntentMessage,
    UiElement,
)
from app.session import SessionController


def _make_obs(
    *,
    app_package: str,
    app_label: str,
    screen_title: str,
    screen_version: int,
    elements: list[UiElement],
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel=app_label,
        screenTitle=screen_title,
        screenVersion=screen_version,
        timestampMs=1_735_400_000_000 + screen_version * 1000,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=elements,
    )


class _ScriptedPlanner:
    def __init__(self, steps: list[AutoPlanStep]) -> None:
        self._steps = list(steps)
        self.calls: list[dict[str, Any]] = []

    def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
        self.calls.append(kwargs)
        assert self._steps, "Unexpected extra planner call"
        return self._steps.pop(0)


@pytest.mark.asyncio
async def test_structured_auto_planner_drives_6_step_maps_flow_to_verified_completion() -> None:
    sent: list[dict[str, object]] = []
    ctrl_ref: list[SessionController] = []

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)
        if payload.get("type") == "perform_action" and ctrl_ref:
            asyncio.create_task(
                ctrl_ref[0]._handle_action_result(
                    ActionResultMessage(
                        requestId=str(payload["requestId"]),
                        action=str(payload["action"]),  # type: ignore[arg-type]
                        targetElementId=payload.get("targetElementId"),  # type: ignore[arg-type]
                        screenVersion=int(payload["screenVersion"]),  # type: ignore[arg-type]
                        goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                        guidanceRev=int(payload["guidanceRev"]),  # type: ignore[arg-type]
                        executed=True,
                    )
                )
            )

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    planner = _ScriptedPlanner(
        [
            AutoPlanStep(
                subgoals_done=[],
                remaining_subgoals=["Open Maps", "Set start to Chowmahalla Palace", "Switch to Walking"],
                action="open_app",
                app_name="Maps",
                cue_label="Opening Maps",
                spoken_narration="Opening Maps for you.",
            ),
            AutoPlanStep(
                subgoals_done=["Open Maps"],
                remaining_subgoals=["Set start to Chowmahalla Palace", "Switch to Walking"],
                action="tap",
                target_element_id="el_38",
                cue_label="Start location",
                spoken_narration="Tapping Start location.",
            ),
            AutoPlanStep(
                subgoals_done=["Open Maps"],
                remaining_subgoals=["Type Chowmahalla Palace", "Switch to Walking"],
                action="type_text",
                target_element_id="el_search",
                text="Chowmahalla Palace",
                submit=False,
                cue_label="Type start",
                spoken_narration="Typing Chowmahalla Palace.",
            ),
            AutoPlanStep(
                subgoals_done=["Open Maps"],
                remaining_subgoals=["Select Chowmahalla Palace", "Switch to Walking"],
                action="tap",
                target_element_id="el_sug_1",
                cue_label="Chowmahalla Palace",
                spoken_narration="Selecting Chowmahalla Palace.",
            ),
            AutoPlanStep(
                subgoals_done=["Open Maps", "Set start to Chowmahalla Palace"],
                remaining_subgoals=["Switch to Walking"],
                action="tap",
                target_element_id="el_27",
                cue_label="Walking mode",
                spoken_narration="Switching to walking directions.",
            ),
            AutoPlanStep(
                subgoals_done=[
                    "Open Maps",
                    "Set start to Chowmahalla Palace",
                    "Set destination to Charminar",
                    "Switch to Walking",
                ],
                remaining_subgoals=[],
                action="complete",
                spoken_narration="Walking directions from Chowmahalla Palace to Charminar are ready.",
                evidence=["el_38 Start: Chowmahalla Palace", "el_40 Dest: Charminar", "el_27 Walking [sel]"],
            ),
        ]
    )

    ctrl = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=send_json,
        send_bytes=send_bytes,
        auto_planner=planner,
    )
    ctrl_ref.append(ctrl)
    ctrl.execution_mode = "auto"

    goal = "Show walking directions from Chowmahalla Palace to Charminar and stop before starting navigation"
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.android.launcher",
            app_label="Launcher",
            screen_title="Home",
            screen_version=1,
            elements=[UiElement(id="el_maps", text="Maps", role="button", clickable=True)],
        )
    )
    await ctrl._handle_task_intent(
        TaskIntentMessage(intentText=goal, locale="en-IN", screenVersion=1, goalRev=1)
    )
    # Screen 2: Maps Directions (Your location -> Charminar, Driving selected)
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.google.android.apps.maps",
            app_label="Maps",
            screen_title="Directions",
            screen_version=2,
            elements=[
                UiElement(id="el_38", text="Your location", contentDescription="Start location, Your location", role="button", clickable=True),
                UiElement(id="el_40", text="Charminar", contentDescription="Destination, Charminar", role="button", clickable=True),
                UiElement(id="el_16", contentDescription="Driving mode: 26 minutes", role="other", selected=True),
                UiElement(id="el_27", contentDescription="Walking mode: 1 hour 23 minutes", role="button", clickable=True),
                UiElement(id="el_44", text="Start", role="button", clickable=True),
            ],
        )
    )
    # Screen 3: Choose start location input
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.google.android.apps.maps",
            app_label="Maps",
            screen_title="Choose start location",
            screen_version=3,
            elements=[UiElement(id="el_search", text="Choose start location", role="text_field", clickable=True)],
        )
    )
    # Screen 4: Autocomplete dropdown
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.google.android.apps.maps",
            app_label="Maps",
            screen_title="Choose start location",
            screen_version=4,
            elements=[
                UiElement(id="el_sug_1", text="Chowmahalla Palace", role="list_item", clickable=True),
                UiElement(id="el_sug_2", text="Chowmahalla Road", role="list_item", clickable=True),
            ],
        )
    )
    # Screen 5: Directions updated with Chowmahalla Palace, still Driving selected
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.google.android.apps.maps",
            app_label="Maps",
            screen_title="Directions",
            screen_version=5,
            elements=[
                UiElement(id="el_38", contentDescription="Start location, Chowmahalla Palace", role="button", clickable=True),
                UiElement(id="el_40", contentDescription="Destination, Charminar", role="button", clickable=True),
                UiElement(id="el_16", contentDescription="Driving mode: 8 minutes", role="other", selected=True),
                UiElement(id="el_27", contentDescription="Walking mode: 12 minutes", role="button", clickable=True),
                UiElement(id="el_44", text="Start", role="button", clickable=True),
            ],
        )
    )
    # Screen 6: Walking mode selected — ready for completion
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.google.android.apps.maps",
            app_label="Maps",
            screen_title="Directions",
            screen_version=6,
            elements=[
                UiElement(id="el_38", contentDescription="Start location, Chowmahalla Palace", role="button", clickable=True),
                UiElement(id="el_40", contentDescription="Destination, Charminar", role="button", clickable=True),
                UiElement(id="el_27", contentDescription="Walking mode: 12 minutes", role="button", clickable=True, selected=True),
                UiElement(id="el_44", text="Start", role="button", clickable=True),
            ],
        )
    )

    actions = [m for m in sent if m.get("type") == "perform_action"]
    assert [(a["action"], a.get("targetElementId") or a.get("appName")) for a in actions] == [
        ("open_app", "Maps"),
        ("tap", "el_38"),
        ("type_text", "el_search"),
        ("tap", "el_sug_1"),
        ("tap", "el_27"),
    ]
    assert all(a.get("targetElementId") != "el_44" for a in actions)
    assert any(m.get("type") == "task_completed" for m in sent)
    assert len(planner.calls) == 6
    assert len(planner.calls[-1]["action_history"]) == 5
    await ctrl.close()


@pytest.mark.asyncio
async def test_structured_auto_planner_anti_loop_and_caution_block() -> None:
    sent: list[dict[str, object]] = []
    ctrl_ref: list[SessionController] = []

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)
        if payload.get("type") == "perform_action" and ctrl_ref:
            asyncio.create_task(
                ctrl_ref[0]._handle_action_result(
                    ActionResultMessage(
                        requestId=str(payload["requestId"]),
                        action=str(payload["action"]),  # type: ignore[arg-type]
                        targetElementId=payload.get("targetElementId"),  # type: ignore[arg-type]
                        screenVersion=int(payload["screenVersion"]),  # type: ignore[arg-type]
                        goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                        guidanceRev=int(payload["guidanceRev"]),  # type: ignore[arg-type]
                        executed=True,
                    )
                )
            )

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    # 1) Start-navigation tap MUST be blocked locally.
    caution_planner = _ScriptedPlanner(
        [
            AutoPlanStep(action="tap", target_element_id="el_start_nav", cue_label="Start"),
        ]
    )
    ctrl = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=send_json,
        send_bytes=send_bytes,
        auto_planner=caution_planner,
    )
    ctrl_ref.append(ctrl)
    ctrl.execution_mode = "auto"

    obs = _make_obs(
        app_package="com.google.android.apps.maps",
        app_label="Maps",
        screen_title="Directions",
        screen_version=1,
        elements=[
            UiElement(id="el_walk", text="Walking", role="button", clickable=True),
            UiElement(id="el_start_nav", text="Start", role="button", clickable=True),
        ],
    )
    await ctrl._handle_screen_observation(obs)
    await ctrl._handle_task_intent(
        TaskIntentMessage(
            intentText="Show walking directions and stop before starting navigation",
            locale="en-IN",
            screenVersion=1,
            goalRev=1,
        )
    )
    assert not any(m.get("type") == "perform_action" for m in sent)
    guidance = [m for m in sent if m.get("type") == "agent_guidance"]
    assert guidance and guidance[-1]["safetyClassification"] == "caution"
    await ctrl.close()

    # 2) Loop guard: repeating same action on unchanged screen retries ONCE with warning then clarifies.
    sent.clear()
    ctrl_ref.clear()
    loop_planner = _ScriptedPlanner(
        [
            AutoPlanStep(action="tap", target_element_id="el_walk", cue_label="Walking"),
            AutoPlanStep(action="tap", target_element_id="el_walk", cue_label="Walking"),
            AutoPlanStep(action="tap", target_element_id="el_walk", cue_label="Walking"),
        ]
    )
    ctrl2 = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=send_json,
        send_bytes=send_bytes,
        auto_planner=loop_planner,
    )
    ctrl_ref.append(ctrl2)
    ctrl2.execution_mode = "auto"
    await ctrl2._handle_screen_observation(obs)
    await ctrl2._handle_task_intent(
        TaskIntentMessage(intentText="Switch to walking", locale="en-IN", screenVersion=1, goalRev=1)
    )
    # Same semantic screen arrives at ver=2 -> planner tries el_walk again, hits loop guard with warning,
    # still returns el_walk, and stops safely with clarify (no 2nd perform_action!).
    await ctrl2._handle_screen_observation(obs.model_copy(update={"screenVersion": 2}))
    actions = [m for m in sent if m.get("type") == "perform_action"]
    assert len(actions) == 1
    assert any(c.get("loop_warning") for c in loop_planner.calls)
    last_guidance = [m for m in sent if m.get("type") == "agent_guidance"][-1]
    assert last_guidance["clarificationNeeded"] is True
    await ctrl2.close()


@pytest.mark.asyncio
async def test_structured_auto_planner_cancels_immediately_on_handoff_to_guide() -> None:
    sent: list[dict[str, object]] = []
    started = asyncio.Event()

    class SlowPlanner:
        async def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
            _ = kwargs
            started.set()
            await asyncio.sleep(5.0)
            return AutoPlanStep(action="tap", target_element_id="el_walk", cue_label="Walking")

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    ctrl = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=send_json,
        send_bytes=send_bytes,
        auto_planner=SlowPlanner(),
    )
    ctrl.execution_mode = "auto"
    await ctrl._handle_screen_observation(
        _make_obs(
            app_package="com.google.android.apps.maps",
            app_label="Maps",
            screen_title="Directions",
            screen_version=1,
            elements=[UiElement(id="el_walk", text="Walking", role="button", clickable=True)],
        )
    )
    intent_task = asyncio.create_task(
        ctrl._handle_task_intent(
            TaskIntentMessage(intentText="Switch to walking", locale="en-IN", screenVersion=1, goalRev=1)
        )
    )
    await asyncio.wait_for(started.wait(), timeout=2.0)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await asyncio.wait_for(intent_task, timeout=2.0)
    assert ctrl.execution_mode == "guide"
    assert not any(m.get("type") == "perform_action" for m in sent)
    await ctrl.close()


@pytest.mark.asyncio
async def test_gemini_live_perform_action_suppressed_when_auto_planner_active() -> None:
    sent: list[dict[str, object]] = []

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    adapter = GeminiLiveAdapter(
        api_key="unit-test-secret",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    ctrl = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,
        auto_planner=_ScriptedPlanner(
            [AutoPlanStep(action="clarify", spoken_narration="Checking.")]
        ),
    )
    adapter._hooks = ctrl
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(
        intentText="Show walking directions",
        locale="en-IN",
        screenVersion=1,
        goalRev=1,
    )
    result = await adapter._dispatch_tool("perform_action", {"action": "tap", "elementId": "el_5"})
    assert result.get("handledByPlanner") is True
    assert not any(m.get("type") == "perform_action" for m in sent)
    await ctrl.close()


@pytest.mark.asyncio
async def test_request_v2_action_ids_are_session_scoped_across_reconnects() -> None:
    ids: list[str] = []

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    for _ in range(2):
        ctrl_ref: list[SessionController] = []

        async def send_json(payload: dict[str, object]) -> None:
            if payload.get("type") == "perform_action" and ctrl_ref:
                ids.append(str(payload["requestId"]))
                asyncio.create_task(
                    ctrl_ref[0]._handle_action_result(
                        ActionResultMessage(
                            requestId=str(payload["requestId"]),
                            action=str(payload["action"]),  # type: ignore[arg-type]
                            screenVersion=int(payload["screenVersion"]),  # type: ignore[arg-type]
                            goalRev=int(payload["goalRev"]),  # type: ignore[arg-type]
                            guidanceRev=int(payload["guidanceRev"]),  # type: ignore[arg-type]
                            executed=True,
                        )
                    )
                )

        ctrl = SessionController(
            settings=Settings(SAATHI_AGENT_MODE="deterministic"),
            send_json=send_json,
            send_bytes=send_bytes,
        )
        ctrl_ref.append(ctrl)
        ctrl.execution_mode = "auto"
        outcome = await ctrl.request_v2_action(action="open_app", app_name="Play Store")
        assert outcome.executed is True
        await ctrl.close()

    assert len(ids) == 2
    assert ids[0] != ids[1]
    assert all(req_id.startswith("act_") and req_id.count("_") == 2 for req_id in ids)


@pytest.mark.asyncio
async def test_live_screen_context_stays_synced_when_live_prompt_suppressed() -> None:
    from unittest.mock import AsyncMock

    class FakeLiveAdapter:
        mode = "gemini_live"
        model_id = "gemini-4-live"
        fixture_mode = False
        on_v2_screen_context = AsyncMock()
        on_v2_guidance = AsyncMock()
        on_v2_live_turn = AsyncMock()
        start = AsyncMock()
        stop = AsyncMock()

    async def send_json(payload: dict[str, object]) -> None:
        _ = payload

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    adapter = FakeLiveAdapter()
    ctrl = SessionController(
        settings=Settings(SAATHI_AGENT_MODE="deterministic"),
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,  # type: ignore[arg-type]
    )
    obs = _make_obs(
        app_package="com.google.android.apps.maps",
        app_label="Maps",
        screen_title="Directions",
        screen_version=9,
        elements=[UiElement(id="el_1", text="Directions", role="heading")],
    )
    ctrl.latest_v2_obs = obs
    ctrl.latest_intent = TaskIntentMessage(
        intentText="Show walking directions",
        locale="en-IN",
        screenVersion=9,
        goalRev=1,
    )
    await ctrl._run_v2_guidance_step(obs, suppress_live_prompt=True)
    assert adapter.on_v2_screen_context.await_count == 1
    # Repeated call for the same screenVersion must NOT send a duplicate context frame.
    await ctrl._run_v2_guidance_step(obs, suppress_live_prompt=True)
    assert adapter.on_v2_screen_context.await_count == 1
    await ctrl.close()
