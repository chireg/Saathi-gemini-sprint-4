"""Phase 5 profiling & 600-step (simulated 30-min) endurance benchmark.

Measures local P50/P95/max latencies for:
- Screen change & TaskStateManager reconciliation
- SharedTargetResolver validation
- Narration coordinator relevance & milestone grouping
- 600-step endurance confirming bounded collections & <10% latency degradation.

Usage:
    server/.venv/bin/python server/scripts/profile_reliability_roadmap.py
"""

from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.agent.target_resolver import SharedTargetResolver
from app.agent.task_state import TaskStateManager
from app.narration import (
    ExpiryPolicy,
    NarrationCategory,
    NarrationCoordinator,
    NarrationLiveState,
    NarrationPriority,
    NarrationRequest,
)
from app.protocol import ScreenObservationMessage, UiElement


def _pct(samples: list[float], p: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    idx = int(round(p * (len(ordered) - 1)))
    return round(ordered[idx], 4)


def _stats(samples: list[float]) -> dict[str, float]:
    return {
        "p50_ms": _pct(samples, 0.50),
        "p95_ms": _pct(samples, 0.95),
        "max_ms": round(max(samples), 4) if samples else 0.0,
    }


def _make_obs(ver: int) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage="com.google.android.apps.maps",
        appLabel="Google Maps",
        screenTitle="Directions",
        screenVersion=ver,
        timestampMs=1000 + ver * 3000,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=[
            UiElement(
                id="el_origin",
                text="Chowmahalla Palace",
                role="other",
                visible=True,
                enabled=True,
                boundsNorm=[0.1, 0.1, 0.9, 0.16],
            ),
            UiElement(
                id="el_dest",
                text="Charminar",
                role="other",
                visible=True,
                enabled=True,
                boundsNorm=[0.1, 0.18, 0.9, 0.24],
            ),
            UiElement(
                id="el_walk",
                text="Walking",
                role="button",
                visible=True,
                enabled=True,
                clickable=True,
                boundsNorm=[0.1, 0.28, 0.4, 0.34],
            ),
        ],
    )


def main() -> int:
    total_steps = 600  # 1 step every 3s => simulated 30-minute session
    task_mgr = TaskStateManager()
    task_mgr.start_task(
        "Open Google Maps, find Charminar, set Chowmahalla Palace as starting location, select walking directions without starting navigation",
        goal_rev=1,
        execution_mode="auto",
    )
    narration = NarrationCoordinator()

    screen_ms: list[float] = []
    resolve_ms: list[float] = []
    narration_ms: list[float] = []
    step_total_ms: list[float] = []

    for i in range(1, total_steps + 1):
        obs = _make_obs(i)
        t_step = time.perf_counter()

        t0 = time.perf_counter()
        task_mgr.update_working_screen(obs, manual_user_action=(i % 25 == 0))
        task_mgr.reconcile_with_observation(obs)
        task_mgr.record_execution(
            action_id=f"a_{i}",
            action="scroll_down" if i % 4 == 0 else "tap",
            target_id="el_walk",
            screen_version=i,
            executed=(i % 15 != 0),
            reason="ok" if i % 15 != 0 else "tap_failed",
        )
        screen_ms.append((time.perf_counter() - t0) * 1000.0)

        t1 = time.perf_counter()
        res = SharedTargetResolver.resolve(obs, "el_walk", screen_version=i)
        assert res.ok
        resolve_ms.append((time.perf_counter() - t1) * 1000.0)

        t2 = time.perf_counter()
        req = NarrationRequest(
            session_id="s1",
            session_generation=1,
            task_id="t1",
            goal_revision=1,
            screen_revision=i,
            action_id=f"a_{i}",
            narration_id=narration.next_narration_id(),
            playback_generation=1,
            creation_timestamp=time.monotonic(),
            expiry_policy=ExpiryPolicy.ON_ACTION_COMPLETE,
            priority=NarrationPriority.NORMAL,
            category=NarrationCategory.MILESTONE_UPDATE,
            expected_task_state="auto",
            text="Selecting walking directions.",
            locale="en-IN",
        )
        ok, _ = narration.is_still_relevant(
            req,
            NarrationLiveState(
                session_generation=1,
                goal_revision=1,
                screen_revision=i,
                execution_mode="auto",
                paused=False,
                stopped=False,
                privacy_active=False,
                completed_goal_rev=-1,
            ),
        )
        assert ok
        narration_ms.append((time.perf_counter() - t2) * 1000.0)

        step_total_ms.append((time.perf_counter() - t_step) * 1000.0)

    first_100 = sum(step_total_ms[:100]) / 100.0
    last_100 = sum(step_total_ms[-100:]) / 100.0
    degradation_pct = round(((last_100 - first_100) / max(first_100, 1e-6)) * 100.0, 2)

    report = {
        "steps": total_steps,
        "simulated_minutes": 30,
        "screen_reconcile": _stats(screen_ms),
        "target_resolve": _stats(resolve_ms),
        "narration_check": _stats(narration_ms),
        "step_total": _stats(step_total_ms),
        "first_100_avg_ms": round(first_100, 4),
        "last_100_avg_ms": round(last_100, 4),
        "degradation_pct": degradation_pct,
        "bounded_records": len(task_mgr.execution.records),
        "bounded_failed_approaches": len(task_mgr.recovery.failed_approaches),
        "bounded_checkpoints": len(task_mgr.recovery.checkpoints),
        "pass_degradation_lt_10pct": degradation_pct < 10.0,
        "pass_bounds": (
            len(task_mgr.execution.records) <= 100
            and len(task_mgr.recovery.failed_approaches) <= 64
            and len(task_mgr.recovery.checkpoints) <= 16
        ),
    }
    print(json.dumps(report, indent=2))
    return 0 if (report["pass_degradation_lt_10pct"] and report["pass_bounds"]) else 1


if __name__ == "__main__":
    raise SystemExit(main())
