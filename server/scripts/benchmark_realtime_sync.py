"""Local & optional live latency benchmark for Saathi real-time sync pipeline.

Measures real P50, P95, and max latency over >= 30 iterations for:
- Local screen-change detection & observation ingestion
- Updated local screen context processing
- Audio interruption & obsolete narration cancellation response
- Local action validation-to-dispatch latency

Reports correctness counters (target 0):
- duplicate_instructions
- obsolete_narrations_after_action
- stale_actions

With ``--live``, additionally measures first useful cloud audio response latency
against ``gemini-4-live`` (reads ``GEMINI_API_KEY`` from ``.env`` via Settings
without ever printing it), cleanly separating local vs network/model latency.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

WORKSPACE_ROOT = Path(__file__).resolve().parents[2]
SERVER_ROOT = WORKSPACE_ROOT / "server"
if str(SERVER_ROOT) not in sys.path:
    sys.path.insert(0, str(SERVER_ROOT))

from app.config import Settings, get_settings  # noqa: E402
from app.gemini_adapter import SAATHI_SYSTEM_INSTRUCTION, build_gemini_tool_declarations  # noqa: E402
from app.protocol import (  # noqa: E402
    ExecutionModeMessage,
    InterruptMessage,
    ScreenObservationMessage,
    TaskIntentMessage,
    UiElement,
)
from app.session import SessionController, _semantic_screen_signature  # noqa: E402


def _percentile(samples: list[float], pct: float) -> float:
    if not samples:
        return 0.0
    ordered = sorted(samples)
    if len(ordered) == 1:
        return round(ordered[0], 3)
    rank = (pct / 100.0) * (len(ordered) - 1)
    lo = int(math.floor(rank))
    hi = int(math.ceil(rank))
    if lo == hi:
        return round(ordered[lo], 3)
    frac = rank - lo
    val = ordered[lo] * (1.0 - frac) + ordered[hi] * frac
    return round(val, 3)


def _stats(samples: list[float]) -> dict[str, Any]:
    if not samples:
        return {"count": 0, "p50_ms": 0.0, "p95_ms": 0.0, "max_ms": 0.0}
    return {
        "count": len(samples),
        "p50_ms": _percentile(samples, 50.0),
        "p95_ms": _percentile(samples, 95.0),
        "max_ms": round(max(samples), 3),
    }


def _make_obs(screen_version: int, label: str, element_id: str, app_pkg: str = "com.example.bench") -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_pkg,
        appLabel="BenchApp",
        activityName="MainActivity",
        screenTitle=label,
        screenVersion=screen_version,
        timestampMs=1_735_600_000_000 + screen_version * 100,
        viewportWidth=1080,
        viewportHeight=2400,
        sensitiveDetected=False,
        elements=[
            UiElement(
                id=element_id,
                text=label,
                role="button",
                clickable=True,
                visible=True,
                enabled=True,
            )
        ],
    )


class _RecordingBenchAdapter:
    mode = "gemini_live"
    model_id = "bench-stub"

    def __init__(self) -> None:
        self.contexts: list[int] = []
        self.guidance_events: list[tuple[int, str]] = []
        self.cancelled: list[str] = []
        self.interrupted: list[tuple[str, int]] = []

    async def on_v2_screen_context(self, obs: object) -> None:
        self.contexts.append(int(getattr(obs, "screenVersion", -1)))

    async def on_v2_guidance(
        self,
        guidance: object,
        locale: str,
        *,
        completed: bool = False,
        auto_executed: bool = False,
    ) -> None:
        _ = (locale, completed, auto_executed)
        self.guidance_events.append(
            (
                int(getattr(guidance, "screenVersion", -1)),
                str(getattr(guidance, "spokenInstruction", "")),
            )
        )

    async def on_execution_mode_changed(
        self,
        mode: str,
        *,
        handed_off: bool = False,
        active_goal: str | None = None,
    ) -> None:
        _ = (mode, handed_off, active_goal)

    async def on_interrupt(self, reason: str, playback_gen: int) -> None:
        self.interrupted.append((reason, playback_gen))

    def cancel_narrations(self, reason: str, preserve_categories: Any = None) -> int:
        _ = preserve_categories
        self.cancelled.append(reason)
        return 1

    async def on_pause(self, reason: str) -> None:
        _ = reason

    async def on_resume(self) -> None:
        pass

    async def stop(self) -> None:
        pass

    async def reconnect(self, snapshot: dict[str, object]) -> None:
        _ = snapshot


def _bench_settings() -> Settings:
    return Settings(
        SAATHI_AGENT_MODE="deterministic",
        SAATHI_ALLOW_AUTO_MODE=True,
    )


async def run_local_benchmarks(iterations: int) -> dict[str, Any]:
    sent: list[dict[str, object]] = []
    adapter = _RecordingBenchAdapter()

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)

    async def send_bytes(payload: bytes) -> None:
        _ = payload

    ctrl = SessionController(
        settings=_bench_settings(),
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,
    )
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Find settings", screenVersion=0))

    screen_detect_ms: list[float] = []
    context_proc_ms: list[float] = []
    interrupt_cancel_ms: list[float] = []
    action_dispatch_ms: list[float] = []

    duplicate_instructions = 0
    obsolete_narrations_after_action = 0
    stale_actions = 0

    last_instruction: str | None = None

    # 1. Screen-change detection & observation ingestion + duplicate detection
    for i in range(1, iterations + 1):
        obs = _make_obs(i, f"Screen {i}", f"el_{i}")
        t0 = time.perf_counter()
        await ctrl._handle_screen_observation(obs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        screen_detect_ms.append(elapsed_ms)

        # Duplicate accessibility event with same screenVersion/content must not duplicate guidance
        guidance_before = len([m for m in sent if m.get("type") == "agent_guidance"])
        dup_obs = _make_obs(i, f"Screen {i}", f"el_{i}")
        await ctrl._handle_screen_observation(dup_obs)
        guidance_after = len([m for m in sent if m.get("type") == "agent_guidance"])
        if guidance_after > guidance_before:
            duplicate_instructions += guidance_after - guidance_before

    for msg in sent:
        if msg.get("type") == "agent_guidance":
            instr = str(msg.get("spokenInstruction", "")).strip().lower()
            if instr and instr == last_instruction:
                duplicate_instructions += 1
            last_instruction = instr

    # 2. Updated local screen context processing (signature + adapter sync)
    base_ver = iterations + 1
    for i in range(iterations):
        obs = _make_obs(base_ver + i, f"Context {i}", f"ctx_{i}")
        t0 = time.perf_counter()
        _ = _semantic_screen_signature(obs)
        await ctrl._sync_live_screen_context(obs)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        context_proc_ms.append(elapsed_ms)

    # 3. Audio interruption & obsolete narration cancellation response
    try:
        from app.narration import (  # type: ignore[import-not-found]
            ExpiryPolicy,
            NarrationCategory,
            NarrationCoordinator,
            NarrationLiveState,
            NarrationPriority,
            NarrationRequest,
        )

        has_coordinator = True
    except ImportError:
        has_coordinator = False

    for i in range(iterations):
        cur_ver = base_ver + iterations + i
        obs = _make_obs(cur_ver, f"Interrupt {i}", f"int_{i}")
        ctrl.latest_v2_obs = obs

        coord = NarrationCoordinator() if has_coordinator else None
        req = None
        if coord is not None:
            req = NarrationRequest(
                session_id=ctrl.session_id,
                session_generation=ctrl._session_generation,
                task_id="bench_task",
                goal_revision=ctrl.domain.goal_rev,
                screen_revision=cur_ver - 1,
                action_id=f"act_{i}",
                narration_id=coord.next_narration_id(),
                playback_generation=ctrl.playback_gen,
                creation_timestamp=time.monotonic(),
                expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
                priority=NarrationPriority.LOW,
                category=NarrationCategory.PROGRESS_UPDATE,
                expected_task_state=ctrl.execution_mode,
                text=f"Opening screen {cur_ver}",
                locale="en-IN",
            )

        gen_before = ctrl.playback_gen
        t0 = time.perf_counter()
        await ctrl._handle_interrupt(
            InterruptMessage(reason="user_action", playbackGen=gen_before)
        )
        if coord is not None and req is not None:
            live_state = NarrationLiveState(
                session_generation=ctrl._session_generation,
                goal_revision=ctrl.domain.goal_rev,
                screen_revision=cur_ver,
                execution_mode=ctrl.execution_mode,
                paused=ctrl.paused,
                stopped=ctrl.stopped,
                privacy_active=ctrl.privacy_active,
                completed_goal_rev=ctrl._last_completed_goal_rev,
                active_task_id="bench_task",
                latest_app_package=obs.appPackage,
            )
            still_relevant, _ = coord.is_still_relevant(req, live_state)
            if still_relevant:
                obsolete_narrations_after_action += 1
            else:
                coord.record_cancelled(1)
        elapsed_ms = (time.perf_counter() - t0) * 1000.0
        interrupt_cancel_ms.append(elapsed_ms)

    # 4. Local action validation-to-dispatch latency (measured until perform_action emitted)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    action_base_ver = base_ver + iterations * 2 + 1
    for i in range(iterations):
        # Reset per-task cap so all iterations measure real validation-to-dispatch latency.
        if ctrl._auto_action_count >= ctrl._max_auto_actions_per_task:
            ctrl._auto_action_count = 0
        ver = action_base_ver + i
        target_id = f"btn_{i}"
        obs = _make_obs(ver, f"Action {i}", target_id, app_pkg="com.example.shop")
        ctrl.latest_v2_obs = obs
        dispatch_latency: list[float] = []
        t_start = time.perf_counter()

        async def _capture_send_json(payload: dict[str, object]) -> None:
            sent.append(payload)
            if payload.get("type") == "perform_action":
                dispatch_latency.append((time.perf_counter() - t_start) * 1000.0)
                req_id = str(payload.get("requestId", ""))
                if int(payload.get("screenVersion", -1)) != ver:
                    nonlocal stale_actions
                    stale_actions += 1
                pending = ctrl._pending_actions.get(req_id)
                if pending is not None and not pending.future.done():
                    from app.session import ActionOutcome

                    pending.future.set_result(ActionOutcome(executed=True, reason="bench_ok"))

        orig_send = ctrl._send_json
        ctrl._send_json = _capture_send_json
        try:
            await ctrl.request_v2_action(
                action="tap",
                target_element_id=target_id,
                screen_version=ver,
                guidance_rev=i + 1,
                cue_label=f"Tap {i}",
            )
        finally:
            ctrl._send_json = orig_send

        if dispatch_latency:
            action_dispatch_ms.append(dispatch_latency[0])

    # Stale action rejection check (old screen_version must never emit)
    before_stale = len([m for m in sent if m.get("type") == "perform_action"])
    stale_outcome = await ctrl.request_v2_action(
        action="tap",
        target_element_id="btn_old",
        screen_version=1,
        guidance_rev=999,
        cue_label="Stale",
    )
    after_stale = len([m for m in sent if m.get("type") == "perform_action"])
    if stale_outcome.executed or after_stale > before_stale:
        stale_actions += 1

    await ctrl.close()

    return {
        "iterations": iterations,
        "narration_coordinator_available": has_coordinator,
        "metrics": {
            "screen_change_detection_ms": _stats(screen_detect_ms),
            "context_processing_ms": _stats(context_proc_ms),
            "audio_interrupt_cancel_ms": _stats(interrupt_cancel_ms),
            "action_validation_dispatch_ms": _stats(action_dispatch_ms),
        },
        "counters": {
            "duplicate_instructions": duplicate_instructions,
            "obsolete_narrations_after_action": obsolete_narrations_after_action,
            "stale_actions": stale_actions,
        },
    }


async def run_live_benchmark() -> dict[str, Any]:
    """Measure first useful cloud audio response latency against gemini-4-live."""
    settings = get_settings()
    model_id = settings.gemini_live_model
    if not settings.has_real_gemini_key():
        return {
            "status": "SKIPPED",
            "model_id": model_id,
            "reason": "GEMINI_API_KEY is not configured in .env (placeholder or empty).",
            "connect_ms": None,
            "first_audio_response_ms": None,
        }

    api_key = settings.raw_gemini_api_key()
    assert api_key is not None

    def _redact(text: str) -> str:
        return text.replace(api_key, "[REDACTED]") if api_key else text

    try:
        from google import genai
        from google.genai import types

        t0 = time.perf_counter()
        client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
        config = types.LiveConnectConfig(
            response_modalities=["AUDIO"],
            system_instruction=types.Content(
                parts=[types.Part(text=SAATHI_SYSTEM_INSTRUCTION)]
            ),
            output_audio_transcription=types.AudioTranscriptionConfig(),
            tools=[types.Tool(function_declarations=build_gemini_tool_declarations())],
        )

        async with client.aio.live.connect(model=model_id, config=config) as session:
            connect_ms = (time.perf_counter() - t0) * 1000.0
            t_send = time.perf_counter()
            await session.send_client_content(
                turns=types.Content(
                    role="user",
                    parts=[types.Part(text="Say one short word: ready.")],
                ),
                turn_complete=True,
            )

            first_audio_ms: float | None = None
            audio_bytes = 0

            async def _recv() -> None:
                nonlocal first_audio_ms, audio_bytes
                async for msg in session.receive():
                    sc = getattr(msg, "server_content", None)
                    raw_data = getattr(msg, "data", None)
                    chunk_len = 0
                    if sc and getattr(sc, "model_turn", None):
                        for part in getattr(sc.model_turn, "parts", None) or []:
                            inline = getattr(part, "inline_data", None)
                            if inline and getattr(inline, "data", None):
                                chunk_len += len(bytes(inline.data))
                    if chunk_len == 0 and raw_data:
                        chunk_len = len(bytes(raw_data))
                    if chunk_len > 0:
                        if first_audio_ms is None:
                            first_audio_ms = (time.perf_counter() - t_send) * 1000.0
                        audio_bytes += chunk_len
                    if sc and getattr(sc, "turn_complete", False):
                        break

            await asyncio.wait_for(_recv(), timeout=20.0)
            return {
                "status": "OK" if first_audio_ms is not None else "NO_AUDIO",
                "model_id": model_id,
                "connect_ms": round(connect_ms, 2),
                "first_audio_response_ms": (
                    round(first_audio_ms, 2) if first_audio_ms is not None else None
                ),
                "audio_bytes": audio_bytes,
            }
    except Exception as exc:
        return {
            "status": "BLOCKED",
            "model_id": model_id,
            "reason": _redact(f"{type(exc).__name__}: {str(exc)[:240]}"),
            "connect_ms": None,
            "first_audio_response_ms": None,
        }


def main() -> int:
    parser = argparse.ArgumentParser(description="Benchmark Saathi real-time sync latency.")
    parser.add_argument(
        "--iterations",
        type=int,
        default=40,
        help="Iterations per local benchmark (minimum 30).",
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="Also measure first useful cloud audio latency against gemini-4-live.",
    )
    parser.add_argument(
        "--out",
        type=str,
        default=None,
        help="Optional path to write JSON benchmark report.",
    )
    args = parser.parse_args()
    iterations = max(30, int(args.iterations))

    local_report = asyncio.run(run_local_benchmarks(iterations))
    live_report: dict[str, Any] | None = None
    if args.live:
        live_report = asyncio.run(run_live_benchmark())

    report: dict[str, Any] = {
        "generated_at_utc": datetime.now(timezone.utc).isoformat(),
        "local": local_report,
        "cloud_live": live_report,
    }

    encoded = json.dumps(report, indent=2)
    if args.out:
        out_path = Path(args.out)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(encoded + "\n", encoding="utf-8")
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
