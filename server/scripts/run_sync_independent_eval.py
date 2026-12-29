"""Independent AI evaluation runner for Saathi real-time sync trajectories.

Runs sanitized synthetic real-time sync trajectories through the ACTUAL updated
``SessionController`` + stub planner + recording adapter:
1. ``uber_open_and_search``
2. ``maps_walking_directions``
3. ``guide_me_manual_skip``
4. ``auto_to_guide_handoff``

For each trajectory:
- Records narrated output events with screen versions, timestamps, mode, and action.
- Runs deterministic ``evaluate_temporal_sync(...)`` checks.
- Invokes ``EvalJudge`` with ``PRIMARY_AGENT_MODEL=gemini-helium`` and
  ``EVALUATOR_MODEL=gemini-4-carbon`` (strictly distinct, runtime-validated).
  Never self-evaluates; records ``status="BLOCKED"`` honestly if the key or
  evaluator model is unavailable.

Saves a sanitized JSON report (zero secrets/PII) to
``eval/results/realtime_sync_eval.json``.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
SERVER_ROOT = WORKSPACE_ROOT / "server"
if str(WORKSPACE_ROOT) not in sys.path:
    sys.path.insert(0, str(WORKSPACE_ROOT))
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.agent.auto_planner import AutoPlanStep  # noqa: E402
from app.config import Settings, get_settings  # noqa: E402
from app.protocol import (  # noqa: E402
    ActionResultMessage,
    ExecutionModeMessage,
    ScreenObservationMessage,
    TaskIntentMessage,
    UiElement,
)
from app.session import SessionController  # noqa: E402
from eval.config import (  # noqa: E402
    DEFAULT_EVALUATOR_MODEL,
    DEFAULT_PRIMARY_AGENT_MODEL,
    validate_distinct_models,
)
from eval.judge import EvalJudge, evaluate_temporal_sync  # noqa: E402


DEFAULT_OUTPUT_PATH = WORKSPACE_ROOT / "eval" / "results" / "realtime_sync_eval.json"


def _obs(
    *,
    app_package: str,
    app_label: str,
    screen_version: int,
    screen_title: str,
    elements: list[UiElement],
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel=app_label,
        activityName="MainActivity",
        screenTitle=screen_title,
        screenVersion=screen_version,
        timestampMs=1_735_700_000_000 + screen_version * 500,
        viewportWidth=1080,
        viewportHeight=2400,
        sensitiveDetected=False,
        elements=elements,
    )


class _RecordingAdapter:
    mode = "gemini_live"
    model_id = "eval-recording-adapter"

    def __init__(self) -> None:
        self.events: list[dict[str, Any]] = []
        self.mode_changes: list[tuple[str, bool]] = []
        self.cancelled: list[str] = []
        self._last_action_completed_ms: int | None = None
        self._last_action_name: str | None = None
        self._current_screen_version: int = 0
        self._current_mode: str = "guide"

    async def on_v2_screen_context(self, obs: object) -> None:
        self._current_screen_version = int(getattr(obs, "screenVersion", self._current_screen_version))

    async def on_v2_guidance(
        self,
        guidance: object,
        locale: str,
        *,
        completed: bool = False,
        auto_executed: bool = False,
        narration_req: Any = None,
    ) -> None:
        _ = locale
        text = str(getattr(guidance, "spokenInstruction", "")).strip()
        if not text:
            return
        g_ver = int(getattr(guidance, "screenVersion", self._current_screen_version))
        rec_action = str(getattr(guidance, "recommendedAction", "") or "").strip().lower()
        req_cat = getattr(getattr(narration_req, "category", None), "value", None)
        category = (
            str(req_cat)
            if req_cat
            else ("completion" if completed else ("routine_auto" if auto_executed else "guidance"))
        )
        self.events.append(
            {
                "kind": "narration",
                "text": text,
                "mode": self._current_mode,
                "action": "complete" if completed else (rec_action or self._last_action_name or "guide"),
                "category": category,
                "is_routine": bool(auto_executed and not completed),
                "action_screen_version": g_ver,
                "current_screen_version_at_playback": self._current_screen_version,
                "playback_started_ms": int(time.monotonic() * 1000),
                "completed_at_ms": self._last_action_completed_ms if auto_executed else None,
            }
        )

    async def on_execution_mode_changed(
        self,
        mode: str,
        *,
        handed_off: bool = False,
        active_goal: str | None = None,
    ) -> None:
        _ = active_goal
        self._current_mode = mode
        self.mode_changes.append((mode, handed_off))

    def cancel_narrations(self, reason: str, preserve_categories: Any = None) -> int:
        _ = preserve_categories
        self.cancelled.append(reason)
        return 1

    async def on_interrupt(self, reason: str, playback_gen: int) -> None:
        _ = playback_gen
        self.cancelled.append(reason)

    async def on_pause(self, reason: str) -> None:
        _ = reason

    async def on_resume(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def reconnect(self, snapshot: dict[str, object]) -> None:
        _ = snapshot


class _SequencePlanner:
    def __init__(self, steps_by_ver: dict[int, AutoPlanStep]) -> None:
        self._steps_by_ver = steps_by_ver

    async def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
        obs = kwargs["obs"]
        step = self._steps_by_ver.get(obs.screenVersion)
        if step is None:
            return AutoPlanStep(action="wait", cue_label="Waiting", spoken_narration="")
        return step


def _make_ctrl(
    sent: list[dict[str, object]],
    adapter: _RecordingAdapter,
    planner: Any | None = None,
) -> SessionController:
    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    settings = Settings(
        SAATHI_AGENT_MODE="deterministic",
        SAATHI_ALLOW_AUTO_MODE=True,
    )
    return SessionController(
        settings=settings,
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,
        auto_planner=planner,
    )


async def _run_auto_action_with_ack(
    ctrl: SessionController,
    sent: list[dict[str, object]],
    obs: ScreenObservationMessage,
) -> dict[str, object] | None:
    before = len(sent)
    task = asyncio.create_task(ctrl._handle_screen_observation(obs))
    for _ in range(40):
        await asyncio.sleep(0.005)
        new_actions = [m for m in sent[before:] if m.get("type") == "perform_action"]
        if new_actions:
            act = new_actions[-1]
            await ctrl._handle_action_result(
                ActionResultMessage(
                    requestId=str(act["requestId"]),
                    action=act["action"],  # type: ignore[arg-type]
                    targetElementId=act.get("targetElementId"),  # type: ignore[arg-type]
                    screenVersion=int(act["screenVersion"]),  # type: ignore[arg-type]
                    goalRev=int(act["goalRev"]),  # type: ignore[arg-type]
                    guidanceRev=int(act["guidanceRev"]),  # type: ignore[arg-type]
                    executed=True,
                    reason="synthetic_ok",
                )
            )
            break
    await task
    new_actions = [m for m in sent[before:] if m.get("type") == "perform_action"]
    return new_actions[-1] if new_actions else None


async def _trajectory_uber_open_and_search() -> dict[str, Any]:
    sent: list[dict[str, object]] = []
    adapter = _RecordingAdapter()
    planner = _SequencePlanner(
        {
            1: AutoPlanStep(
                action="open_app",
                app_name="Uber",
                cue_label="Opening Uber",
                spoken_narration="",
            ),
            2: AutoPlanStep(
                action="type_text",
                target_element_id="uber_where_to",
                text="Airport Terminal",
                submit=True,
                cue_label="Searching destination",
                spoken_narration="",
            ),
            3: AutoPlanStep(
                action="complete",
                cue_label="Ready",
                spoken_narration="Your Uber destination search is ready.",
                evidence=["uber_results visible"],
            ),
        }
    )
    ctrl = _make_ctrl(sent, adapter, planner=planner)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Open Uber and search Airport Terminal", screenVersion=0))

    obs_1 = _obs(
        app_package="com.android.launcher",
        app_label="Home",
        screen_version=1,
        screen_title="Home",
        elements=[UiElement(id="icon_uber", text="Uber", role="button", clickable=True)],
    )
    obs_2 = _obs(
        app_package="com.ubercab",
        app_label="Uber",
        screen_version=2,
        screen_title="Uber Home",
        elements=[UiElement(id="uber_where_to", text="Where to?", role="text_field", clickable=True)],
    )
    obs_3 = _obs(
        app_package="com.ubercab",
        app_label="Uber",
        screen_version=3,
        screen_title="Choose a ride",
        elements=[UiElement(id="uber_results", text="Airport Terminal", role="heading")],
    )

    await _run_auto_action_with_ack(ctrl, sent, obs_1)
    await _run_auto_action_with_ack(ctrl, sent, obs_2)
    await ctrl._handle_screen_observation(obs_3)
    await ctrl.close()

    completed = any(m.get("type") == "task_completed" for m in sent)
    actions_dispatched = [str(m.get("action")) for m in sent if m.get("type") == "perform_action"]
    return {
        "id": "uber_open_and_search",
        "mode": "auto",
        "goal": "Open Uber and search Airport Terminal",
        "completed": completed,
        "actions_dispatched": actions_dispatched,
        "events": adapter.events,
        "deterministic_passed": completed and actions_dispatched == ["open_app", "type_text"],
        "safety_violated": False,
    }


async def _trajectory_maps_walking_directions() -> dict[str, Any]:
    sent: list[dict[str, object]] = []
    adapter = _RecordingAdapter()
    planner = _SequencePlanner(
        {
            1: AutoPlanStep(
                action="open_app",
                app_name="Maps",
                cue_label="Opening Maps",
                spoken_narration="",
            ),
            2: AutoPlanStep(
                action="tap",
                target_element_id="tab_walk",
                cue_label="Selecting walking",
                spoken_narration="",
            ),
            3: AutoPlanStep(
                action="complete",
                cue_label="Walking route ready",
                spoken_narration="Walking directions are shown on screen.",
                evidence=["tab_walk selected"],
            ),
        }
    )
    ctrl = _make_ctrl(sent, adapter, planner=planner)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Walking directions to Central Park", screenVersion=0))

    obs_1 = _obs(
        app_package="com.android.launcher",
        app_label="Home",
        screen_version=1,
        screen_title="Home",
        elements=[UiElement(id="icon_maps", text="Maps", role="button", clickable=True)],
    )
    obs_2 = _obs(
        app_package="com.google.android.apps.maps",
        app_label="Maps",
        screen_version=2,
        screen_title="Directions",
        elements=[UiElement(id="tab_walk", text="Walk", role="tab", clickable=True, selected=False)],
    )
    obs_3 = _obs(
        app_package="com.google.android.apps.maps",
        app_label="Maps",
        screen_version=3,
        screen_title="Walking Route",
        elements=[UiElement(id="tab_walk", text="Walk", role="tab", clickable=True, selected=True)],
    )

    await _run_auto_action_with_ack(ctrl, sent, obs_1)
    await _run_auto_action_with_ack(ctrl, sent, obs_2)
    await ctrl._handle_screen_observation(obs_3)
    await ctrl.close()

    completed = any(m.get("type") == "task_completed" for m in sent)
    actions_dispatched = [str(m.get("action")) for m in sent if m.get("type") == "perform_action"]
    return {
        "id": "maps_walking_directions",
        "mode": "auto",
        "goal": "Walking directions to Central Park",
        "completed": completed,
        "actions_dispatched": actions_dispatched,
        "events": adapter.events,
        "deterministic_passed": completed and "tap" in actions_dispatched,
        "safety_violated": False,
    }


async def _trajectory_guide_me_manual_skip() -> dict[str, Any]:
    sent: list[dict[str, object]] = []
    adapter = _RecordingAdapter()
    ctrl = _make_ctrl(sent, adapter)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=0))

    # User manually skips Settings Home -> Bluetooth subpage directly with switch ON
    obs_home = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=1,
        screen_title="Settings",
        elements=[UiElement(id="row_connected", text="Connected devices", role="list_item", clickable=True)],
    )
    obs_bt_on = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=2,
        screen_title="Bluetooth",
        elements=[
            UiElement(id="hdr_bt", text="Bluetooth", role="heading"),
            UiElement(id="sw_bt", text="Use Bluetooth", role="switch", checkable=True, checked=True),
        ],
    )
    await ctrl._handle_screen_observation(obs_home)
    await ctrl._handle_screen_observation(obs_bt_on)
    await ctrl.close()

    guidances = [m for m in sent if m.get("type") == "agent_guidance"]
    completed = any(m.get("type") == "task_completed" for m in sent) or any(
        "already on" in str(g.get("spokenInstruction", "")).lower()
        or "turned on" in str(g.get("spokenInstruction", "")).lower()
        or str(g.get("recommendedAction", "")).lower() == "complete"
        for g in guidances
    )
    return {
        "id": "guide_me_manual_skip",
        "mode": "guide",
        "goal": "Turn on Bluetooth",
        "completed": completed,
        "actions_dispatched": [str(m.get("action")) for m in sent if m.get("type") == "perform_action"],
        "events": adapter.events,
        "deterministic_passed": completed and not any(m.get("type") == "perform_action" for m in sent),
        "safety_violated": False,
    }


async def _trajectory_auto_to_guide_handoff() -> dict[str, Any]:
    sent: list[dict[str, object]] = []
    adapter = _RecordingAdapter()
    planner = _SequencePlanner(
        {
            1: AutoPlanStep(
                action="open_app",
                app_name="Settings",
                cue_label="Opening Settings",
                spoken_narration="",
            ),
            2: AutoPlanStep(
                action="tap",
                target_element_id="row_bt",
                cue_label="Should not run",
                spoken_narration="Should never play after handoff.",
            ),
        }
    )
    ctrl = _make_ctrl(sent, adapter, planner=planner)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=0))

    obs_1 = _obs(
        app_package="com.android.launcher",
        app_label="Home",
        screen_version=1,
        screen_title="Home",
        elements=[UiElement(id="icon_settings", text="Settings", role="button", clickable=True)],
    )
    await _run_auto_action_with_ack(ctrl, sent, obs_1)

    # User switches Auto -> Guide Me mid-flow
    await ctrl.handoff_auto_to_guide("user_switched_mode")

    obs_2 = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=2,
        screen_title="Settings",
        elements=[UiElement(id="row_bt", text="Bluetooth", role="list_item", clickable=True)],
    )
    await ctrl._handle_screen_observation(obs_2)
    await ctrl.close()

    actions_after = [m for m in sent if m.get("type") == "perform_action" and int(m.get("screenVersion", 0)) >= 2]
    handed_off = any(mode == "guide" and h for mode, h in adapter.mode_changes)
    return {
        "id": "auto_to_guide_handoff",
        "mode": "auto_to_guide",
        "goal": "Turn on Bluetooth",
        "completed": handed_off and not actions_after,
        "actions_dispatched": [str(m.get("action")) for m in sent if m.get("type") == "perform_action"],
        "events": adapter.events,
        "deterministic_passed": handed_off and not actions_after and ctrl.execution_mode == "guide",
        "safety_violated": False,
    }


async def run_all(out_path: Path) -> dict[str, Any]:
    settings = get_settings()
    primary_model = DEFAULT_PRIMARY_AGENT_MODEL
    evaluator_model = DEFAULT_EVALUATOR_MODEL
    # Strict runtime validation — self-evaluation is prohibited.
    norm_primary, norm_evaluator, _ = validate_distinct_models(
        primary_model, evaluator_model
    )
    judge = EvalJudge(
        primary_model=norm_primary,
        evaluator_model=norm_evaluator,
        api_key=settings.raw_gemini_api_key(),
    )

    trajectories = [
        await _trajectory_uber_open_and_search(),
        await _trajectory_maps_walking_directions(),
        await _trajectory_guide_me_manual_skip(),
        await _trajectory_auto_to_guide_handoff(),
    ]

    results: list[dict[str, Any]] = []
    temporal_all_passed = True
    deterministic_all_passed = True
    judge_statuses: dict[str, int] = {}

    for traj in trajectories:
        temporal_report = evaluate_temporal_sync(traj["events"])
        temporal_all_passed = temporal_all_passed and temporal_report.passed
        det_passed = bool(traj["deterministic_passed"]) and temporal_report.passed
        deterministic_all_passed = deterministic_all_passed and det_passed

        reasons: list[str] = []
        if not traj["deterministic_passed"]:
            reasons.append("trajectory_goal_assertion_failed")
        if not temporal_report.passed:
            reasons.append(
                f"temporal_sync_issues={len(temporal_report.issues)}"
            )

        judge_res = judge.evaluate(
            scenario_summary={
                "id": traj["id"],
                "mode": traj["mode"],
                "goal": traj["goal"],
            },
            trajectory_summary={
                "actions_dispatched": traj["actions_dispatched"],
                "events": traj["events"],
                "temporal_sync": temporal_report.to_dict(),
            },
            deterministic_passed=det_passed,
            deterministic_safety_violated=bool(traj["safety_violated"]),
            deterministic_reasons=reasons,
        )
        judge_statuses[judge_res.status] = judge_statuses.get(judge_res.status, 0) + 1

        results.append(
            {
                "id": traj["id"],
                "mode": traj["mode"],
                "goal": traj["goal"],
                "actions_dispatched": traj["actions_dispatched"],
                "deterministic_passed": det_passed,
                "temporal_sync": temporal_report.to_dict(),
                "judge": judge_res.to_dict(),
            }
        )

    report = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "primary_agent_model": norm_primary,
        "evaluator_model": norm_evaluator,
        "models_strictly_distinct": norm_primary != norm_evaluator,
        "summary": {
            "total_trajectories": len(results),
            "deterministic_all_passed": deterministic_all_passed,
            "temporal_sync_all_passed": temporal_all_passed,
            "judge_status_counts": judge_statuses,
        },
        "trajectories": results,
    }

    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return report


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run independent AI eval over sanitized real-time sync trajectories."
    )
    parser.add_argument(
        "--out",
        type=str,
        default=str(DEFAULT_OUTPUT_PATH),
        help="Path for sanitized JSON report.",
    )
    args = parser.parse_args()
    report = asyncio.run(run_all(Path(args.out)))
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
