"""Regression tests for real-time audio sync, SAAT v1 framing, and outbound locking.

Covers:
1. Deterministic outbound-lock race condition (`emit_audio_out` revalidates inside lock).
2. `SAAT` v1 binary envelope round-trip & `audioFrameProtocol` 0 vs 1 negotiation.
3. Audio after cancellation, screen navigation, and task completion (category survival).
4. Rapid successive actions (no FIFO backlog; never falls back to raw `plan.cue_label`).
5. Reconnection with buffered audio & mid-flight task change.
6. Guide <-> Auto switch cancelling obsolete pending narration.
7. Sensitive screen transition blocking audio atomically inside outbound lock.
8. Long-running 32-action workflow verifying bounded diagnostics/queues & zero stale leaks.
9. English (`en-IN`), Hindi (`hi-IN`), and Telugu (`te-IN`) milestone & action-result phrasing.
10. All 16 fields exposed in `get_diagnostics_snapshot()["audio"]`.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.agent.auto_planner import AutoPlanStep
from app.audio_envelope import (
    AUDIO_ENVELOPE_MAGIC,
    AUDIO_FRAME_PROTOCOL_V1,
    HEADER_SIZE,
    MAX_META_JSON_BYTES,
    AudioFormatCode,
    ExpiryPolicyCode,
    NarrationCategoryCode,
    decode_audio_envelope,
    encode_audio_envelope,
    pcm_duration_ms,
)
from app.config import Settings
from app.gemini_adapter import GeminiLiveAdapter
from app.narration import (
    ExpiryPolicy,
    NarrationCategory,
    NarrationCoordinator,
    NarrationPriority,
    build_action_result_narration,
    to_envelope_category_code,
    to_envelope_expiry_code,
)
from app.protocol import (
    ActionResultMessage,
    ExecutionModeMessage,
    InterruptMessage,
    PrivacyStateMessage,
    ScreenObservationMessage,
    SessionReadyMessage,
    StartMessage,
    TaskIntentMessage,
    UiElement,
)
from app.session import SessionController

EXPECTED_AUDIO_DIAG_KEYS = frozenset(
    {
        "audio_frame_protocol",
        "chunks_sent",
        "bytes_sent",
        "stale_packets_rejected_server",
        "obsolete_narrations_cancelled",
        "routine_narrations_suppressed",
        "playback_generation",
        "active_narration_id",
        "active_narration_category",
        "source_screen_version",
        "active_screen_version",
        "last_action_exec_ms",
        "last_narration_to_action_skew_ms",
        "enable_versioned_audio_framing",
        "enable_time_bounded_audio",
        "enable_step_narration",
    }
)


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "SAATHI_AGENT_MODE": "deterministic",
        "SAATHI_ALLOW_AUTO_MODE": True,
        "SAATHI_ENABLE_VERSIONED_AUDIO_FRAMING": True,
        "SAATHI_ENABLE_TIME_BOUNDED_AUDIO": True,
        "SAATHI_ENABLE_STEP_NARRATION": True,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _obs(
    *,
    app_package: str = "com.example.maps",
    app_label: str = "Maps",
    screen_version: int = 1,
    elements: list[UiElement] | None = None,
    sensitive: bool = False,
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel=app_label,
        activityName="MainActivity",
        screenTitle=app_label,
        screenVersion=screen_version,
        timestampMs=1_735_900_000_000 + screen_version * 400,
        viewportWidth=1080,
        viewportHeight=2400,
        sensitiveDetected=sensitive,
        elements=elements
        or [
            UiElement(
                id="el_search",
                text="Search",
                role="button",
                clickable=True,
                visible=True,
                enabled=True,
            )
        ],
    )


class _FakeAdapter:
    mode = "gemini_live"
    model_id = "gemini-live-1"

    def __init__(self) -> None:
        self.cancelled: list[tuple[str, Any]] = []
        self.guidance: list[str] = []
        self.mode_changes: list[tuple[str, bool]] = []
        self.paused = False
        self.stopped = False

    async def on_v2_screen_context(self, obs: object, *, compact: bool = False) -> None:
        _ = (obs, compact)

    async def on_v2_guidance(
        self,
        guidance: object,
        locale: str,
        *,
        completed: bool = False,
        auto_executed: bool = False,
    ) -> None:
        _ = (locale, completed, auto_executed)
        self.guidance.append(str(getattr(guidance, "spokenInstruction", "")))

    def cancel_narrations(self, reason: str, preserve_categories: Any = None) -> int:
        self.cancelled.append((reason, preserve_categories))
        return 1

    async def on_execution_mode_change(self, mode: str, *, auto_enabled: bool) -> None:
        self.mode_changes.append((mode, auto_enabled))

    async def on_interrupt(self, reason: str, playback_gen: int) -> None:
        _ = (reason, playback_gen)

    async def on_pause(self, reason: str = "paused") -> None:
        _ = reason
        self.paused = True

    async def on_resume(self) -> None:
        self.paused = False

    async def stop(self) -> None:
        self.stopped = True


def _make_controller(
    *,
    settings: Settings | None = None,
) -> tuple[SessionController, list[dict[str, Any]], list[bytes]]:
    json_out: list[dict[str, Any]] = []
    bytes_out: list[bytes] = []

    async def send_json(payload: dict[str, Any]) -> None:
        json_out.append(payload)

    async def send_bytes(payload: bytes) -> None:
        bytes_out.append(payload)

    ctrl = SessionController(
        settings=settings or _settings(),
        send_json=send_json,
        send_bytes=send_bytes,
    )
    return ctrl, json_out, bytes_out


@pytest.mark.asyncio
async def test_outbound_lock_race_rejects_stale_playback_gen_deterministically() -> None:
    ctrl, _json_out, bytes_out = _make_controller()
    old_gen = ctrl.playback_gen
    before_rejected = ctrl.get_diagnostics_snapshot()["audio"]["stale_packets_rejected_server"]

    # Hold _outbound_lock so emit_audio_out blocks deterministically BEFORE revalidation.
    await ctrl._outbound_lock.acquire()
    task = asyncio.create_task(
        ctrl.emit_audio_out(
            pcm_24k=b"\x01\x02" * 240,
            playback_gen=old_gen,
            turn_id="turn-race",
            sequence_number=0,
        )
    )
    # Yield so the task actually enters `async with self._outbound_lock:`.
    await asyncio.sleep(0.01)
    assert not task.done()

    # Bump playback_gen while emit_audio_out is blocked on the lock.
    ctrl.playback_gen = old_gen + 1
    ctrl._outbound_lock.release()

    sent = await task
    assert sent is False
    assert bytes_out == []
    assert (
        ctrl.get_diagnostics_snapshot()["audio"]["stale_packets_rejected_server"]
        == before_rejected + 1
    )


@pytest.mark.asyncio
async def test_sensitive_screen_transition_blocks_audio_atomically_inside_lock() -> None:
    ctrl, _json_out, bytes_out = _make_controller()
    old_gen = ctrl.playback_gen

    await ctrl._outbound_lock.acquire()
    task = asyncio.create_task(
        ctrl.emit_audio_out(
            pcm_24k=b"\x03\x04" * 240,
            playback_gen=old_gen,
        )
    )
    await asyncio.sleep(0.01)
    assert not task.done()

    # Flip privacy_active atomically before releasing the lock.
    ctrl.privacy_active = True
    ctrl._outbound_lock.release()

    sent = await task
    assert sent is False
    assert bytes_out == []
    assert ctrl.get_diagnostics_snapshot()["audio"]["stale_packets_rejected_server"] >= 1


@pytest.mark.asyncio
async def test_saat_v1_envelope_round_trip_and_protocol_negotiation() -> None:
    assert pcm_duration_ms(48_000) == 1000.0
    assert pcm_duration_ms(32_000, sample_rate=16_000) == 1000.0

    raw_pcm = bytes(range(16))
    encoded = encode_audio_envelope(
        protocol_version=AUDIO_FRAME_PROTOCOL_V1,
        session_id="sess_test",
        turn_id="turn_1",
        narration_id="nar_1",
        action_id="act_1",
        goal_revision=3,
        source_screen_version=9,
        playback_generation=7,
        sequence_number=2,
        narration_category=NarrationCategoryCode.TASK_COMPLETION,
        audio_format=AudioFormatCode.PCM_24K_MONO_S16LE,
        expiry_policy=ExpiryPolicyCode.ON_GOAL_CHANGE,
        pcm=raw_pcm,
    )
    assert encoded[:4] == AUDIO_ENVELOPE_MAGIC
    assert len(encoded) > HEADER_SIZE
    decoded = decode_audio_envelope(encoded)
    assert decoded is not None
    assert decoded.is_legacy_raw is False
    assert decoded.protocol_version == 1
    assert decoded.session_id == "sess_test"
    assert decoded.turn_id == "turn_1"
    assert decoded.narration_id == "nar_1"
    assert decoded.action_id == "act_1"
    assert decoded.goal_revision == 3
    assert decoded.source_screen_version == 9
    assert decoded.playback_generation == 7
    assert decoded.sequence_number == 2
    assert decoded.narration_category == NarrationCategoryCode.TASK_COMPLETION
    assert decoded.expiry_policy == ExpiryPolicyCode.ON_GOAL_CHANGE
    assert decoded.pcm == raw_pcm

    # Legacy raw bytes without SAAT magic decode cleanly.
    legacy = decode_audio_envelope(raw_pcm)
    assert legacy is not None
    assert legacy.is_legacy_raw is True
    assert legacy.protocol_version == 0
    assert legacy.pcm == raw_pcm

    # Malformed SAAT frames return None.
    assert decode_audio_envelope(AUDIO_ENVELOPE_MAGIC + b"\x01") is None
    bad_meta = bytearray(encoded)
    bad_meta[24] = (MAX_META_JSON_BYTES + 1) >> 8
    bad_meta[25] = (MAX_META_JSON_BYTES + 1) & 0xFF
    assert decode_audio_envelope(bytes(bad_meta)) is None

    # Negotiate protocol=1 on start/session_ready.
    ctrl_v1, json_v1, bytes_v1 = _make_controller()
    await ctrl_v1._handle_start(StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1))
    ready_v1 = [m for m in json_v1 if m.get("type") == "session_ready"]
    assert ready_v1 and ready_v1[-1]["audioFrameProtocol"] == 1
    SessionReadyMessage.model_validate(ready_v1[-1])
    assert await ctrl_v1.emit_audio_out(pcm_24k=raw_pcm, playback_gen=ctrl_v1.playback_gen)
    assert bytes_v1[-1][:4] == AUDIO_ENVELOPE_MAGIC
    await ctrl_v1.close()

    # Negotiate protocol=0 (legacy client).
    ctrl_v0, json_v0, bytes_v0 = _make_controller()
    await ctrl_v0._handle_start(StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=0))
    ready_v0 = [m for m in json_v0 if m.get("type") == "session_ready"]
    assert ready_v0 and ready_v0[-1]["audioFrameProtocol"] == 0
    assert await ctrl_v0.emit_audio_out(pcm_24k=raw_pcm, playback_gen=ctrl_v0.playback_gen)
    assert bytes_v0[-1] == raw_pcm
    await ctrl_v0.close()

    # Rollback flag forces legacy protocol=0 even when client requests 1.
    ctrl_off, json_off, bytes_off = _make_controller(
        settings=_settings(SAATHI_ENABLE_VERSIONED_AUDIO_FRAMING=False)
    )
    await ctrl_off._handle_start(StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1))
    ready_off = [m for m in json_off if m.get("type") == "session_ready"]
    assert ready_off and ready_off[-1]["audioFrameProtocol"] == 0
    assert await ctrl_off.emit_audio_out(pcm_24k=raw_pcm, playback_gen=ctrl_off.playback_gen)
    assert bytes_off[-1] == raw_pcm
    await ctrl_off.close()


@pytest.mark.asyncio
async def test_audio_after_cancel_navigation_and_completion_category_survival() -> None:
    ctrl, _json_out, bytes_out = _make_controller()
    await ctrl._handle_start(StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1))
    await ctrl._handle_screen_observation(_obs(screen_version=1))
    await ctrl._handle_task_intent(
        TaskIntentMessage(intentText="Open directions", locale="en-IN", screenVersion=1, goalRev=1)
    )

    progress_req = ctrl.build_narration_request(
        text="Opening directions.",
        category=NarrationCategory.ACTION_PROGRESS,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        priority=NarrationPriority.NORMAL,
        screen_revision=1,
    )
    completion_req = ctrl.build_narration_request(
        text="Directions are ready.",
        category=NarrationCategory.TASK_COMPLETION,
        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
        priority=NarrationPriority.HIGH,
        screen_revision=1,
    )

    # Expected screen navigation advances screenVersion 1 -> 2.
    await ctrl._handle_screen_observation(_obs(screen_version=2))
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x01\x00" * 120,
            playback_gen=ctrl.playback_gen,
            narration_req=progress_req,
        )
        is False
    )
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x01\x00" * 120,
            playback_gen=ctrl.playback_gen,
            narration_req=completion_req,
        )
        is True
    )
    env = decode_audio_envelope(bytes_out[-1])
    assert env is not None
    assert env.narration_category == NarrationCategoryCode.TASK_COMPLETION

    # Task completion drops stale ACTION_PROGRESS while TASK_COMPLETION still passes.
    ctrl.narration.record_completed_goal(ctrl.domain.goal_rev) if hasattr(
        ctrl.narration, "record_completed_goal"
    ) else None
    await ctrl.complete_v2_task("Directions are ready.", ["Directions visible"])
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x02\x00" * 120,
            playback_gen=ctrl.playback_gen,
            narration_req=progress_req,
        )
        is False
    )

    # Cancellation (interrupt) drops everything belonging to the old generation.
    old_gen = ctrl.playback_gen
    await ctrl._handle_interrupt(InterruptMessage(reason="user_action", playbackGen=old_gen))
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x03\x00" * 120,
            playback_gen=old_gen,
            narration_req=completion_req,
        )
        is False
    )
    await ctrl.close()


@pytest.mark.asyncio
async def test_rapid_successive_actions_no_fifo_backlog_and_no_cue_label_fallback() -> None:
    # 1. Verify GeminiLiveAdapter replaces stale pending narration instead of FIFO queuing.
    adapter = GeminiLiveAdapter(
        api_key="test-key",
        model_id="gemini-live-1",
    )
    adapter._model_speaking = True
    req_old = NarrationCoordinator().next_narration_id()
    adapter._pending_v2_guidance = "Old progress sentence"
    adapter._pending_v2_guidance_req = None
    _ = req_old
    adapter.cancel_narrations("superseded_by_newer_step")
    assert adapter._pending_v2_guidance is None

    # 2. Verify executed Auto step NEVER falls back to raw plan.cue_label when spoken is empty.
    ctrl, json_out, _bytes_out = _make_controller()
    ctrl._adapter = _FakeAdapter()
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    obs = _obs(screen_version=1)
    await ctrl._handle_screen_observation(obs)

    class _SilentPlanner:
        async def aplan_next_step(self, *args: Any, **kwargs: Any) -> AutoPlanStep:
            _ = (args, kwargs)
            return AutoPlanStep(
                subgoals_done=[],
                remaining_subgoals=["continue"],
                action="tap",
                target_element_id="el_search",
                cue_label="RAW_INTERNAL_CUE_BTN_99",
                spoken_narration="",
                evidence=["Search button"],
            )

    ctrl._auto_planner = _SilentPlanner()
    ctrl._settings = _settings(SAATHI_ENABLE_STEP_NARRATION=False)

    async def _exec_ok(*args: Any, **kwargs: Any) -> Any:
        _ = (args, kwargs)
        return type("Outcome", (), {"executed": True, "reason": "ok", "action_id": "act_1"})()

    ctrl.request_v2_action = _exec_ok  # type: ignore[method-assign]
    intent = TaskIntentMessage(intentText="Search maps", locale="en-IN", screenVersion=1, goalRev=1)
    await ctrl._handle_task_intent(intent)
    guidance_msgs = [m for m in json_out if m.get("type") == "agent_guidance"]
    for g in guidance_msgs:
        assert "RAW_INTERNAL_CUE_BTN_99" not in g.get("spokenInstruction", "")
    await ctrl.close()


@pytest.mark.asyncio
async def test_reconnect_with_buffered_audio_and_guide_auto_switch_cancels_narration() -> None:
    ctrl, _json_out, bytes_out = _make_controller()
    fake = _FakeAdapter()
    await ctrl._handle_start(StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1))
    ctrl._adapter = fake
    await ctrl._handle_screen_observation(_obs(screen_version=1))
    await ctrl._handle_task_intent(
        TaskIntentMessage(intentText="Book a cab", locale="en-IN", screenVersion=1, goalRev=1)
    )
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
    stale_req = ctrl.build_narration_request(
        text="Opening cab app.",
        category=NarrationCategory.ACTION_PROGRESS,
        expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
        priority=NarrationPriority.NORMAL,
        screen_revision=1,
    )
    old_gen = ctrl.playback_gen

    # Switch Auto -> Guide: cancels obsolete pending narration & invalidates auto-mode narration.
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    assert any(reason == "handoff_to_guide" for reason, _ in fake.cancelled)
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x01\x01" * 120,
            playback_gen=old_gen,
            narration_req=stale_req,
        )
        is False
    )

    # User changes task midway after reconnect: old goalRevision audio rejected.
    ctrl._session_generation += 1
    await ctrl._handle_task_intent(
        TaskIntentMessage(intentText="Check weather", locale="en-IN", screenVersion=2, goalRev=2)
    )
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x02\x02" * 120,
            playback_gen=ctrl.playback_gen,
            narration_req=stale_req,
        )
        is False
    )
    assert bytes_out == []
    await ctrl.close()


@pytest.mark.asyncio
async def test_long_running_32_action_workflow_bounded_diagnostics_and_zero_stale_leaks() -> None:
    ctrl, _json_out, bytes_out = _make_controller()
    await ctrl._handle_start(StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1))
    await ctrl._handle_task_intent(
        TaskIntentMessage(intentText="Long workflow", locale="en-IN", screenVersion=1, goalRev=1)
    )

    stale_leaks = 0
    for step in range(1, 33):
        prev_gen = ctrl.playback_gen
        await ctrl._handle_screen_observation(_obs(screen_version=step))
        stale_req = ctrl.build_narration_request(
            text=f"Step {step}",
            category=NarrationCategory.ACTION_PROGRESS,
            expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
            priority=NarrationPriority.NORMAL,
            screen_revision=step - 1,
        )
        if step > 1:
            if await ctrl.emit_audio_out(
                pcm_24k=b"\x01\x00" * 40,
                playback_gen=prev_gen,
                narration_req=stale_req,
            ):
                stale_leaks += 1

        fresh_req = ctrl.build_narration_request(
            text=f"Fresh {step}",
            category=NarrationCategory.ACTION_PROGRESS,
            expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
            priority=NarrationPriority.NORMAL,
            screen_revision=step,
        )
        assert (
            await ctrl.emit_audio_out(
                pcm_24k=b"\x02\x00" * 40,
                playback_gen=ctrl.playback_gen,
                narration_req=fresh_req,
                turn_id=f"turn-{step}",
                sequence_number=0,
            )
            is True
        )

    assert stale_leaks == 0
    audio_diag = ctrl.get_diagnostics_snapshot()["audio"]
    assert audio_diag["chunks_sent"] == 32
    assert audio_diag["stale_packets_rejected_server"] == 31
    assert len(bytes_out) == 32
    assert all(len(q) <= 256 for q in ctrl.latency_tracker._samples.values())
    await ctrl.close()


def test_multilingual_milestone_and_action_result_phrasing_en_hi_te() -> None:
    coord = NarrationCoordinator()

    # English
    en_open, _ = coord.build_milestone_narration("open_app", app_name="Maps", locale="en-IN")
    en_origin, _ = coord.build_milestone_narration(
        "type_text", text="Indiranagar", target_label="Starting location", locale="en-IN"
    )
    en_walk, _ = coord.build_milestone_narration("tap", target_label="Walking", locale="en-IN")
    assert en_open == "Opening Maps."
    assert en_origin == "Setting starting point to Indiranagar."
    assert en_walk == "Selecting walking directions."
    assert (
        build_action_result_narration("open_app", executed=True, app_name="Maps", locale="en-IN")
        == "Opened Maps."
    )

    # Hindi
    hi_open, _ = coord.build_milestone_narration("open_app", app_name="Maps", locale="hi-IN")
    hi_walk, _ = coord.build_milestone_narration("tap", target_label="Walking", locale="hi-IN")
    assert hi_open and "Maps" in hi_open and "खोल" in hi_open
    assert hi_walk and "पैदल" in hi_walk
    hi_res = build_action_result_narration(
        "open_app", executed=True, app_name="Maps", locale="hi-IN"
    )
    assert hi_res and "Maps" in hi_res

    # Telugu
    te_open, _ = coord.build_milestone_narration("open_app", app_name="Maps", locale="te-IN")
    te_walk, _ = coord.build_milestone_narration("tap", target_label="Walking", locale="te-IN")
    assert te_open and "Maps" in te_open and "తెరుస్తున్నాను" in te_open
    assert te_walk and "నడక" in te_walk
    te_res = build_action_result_narration(
        "open_app", executed=True, app_name="Maps", locale="te-IN"
    )
    assert te_res and "Maps" in te_res and "తెరిచాను" in te_res

    # Envelope code mapping covers all 9 categories & 5 expiry policies.
    for cat in NarrationCategory:
        assert 1 <= to_envelope_category_code(cat) <= 9
    for exp in ExpiryPolicy:
        assert 1 <= to_envelope_expiry_code(exp) <= 5

    # Raw element IDs stripped from spoken output.
    sanitized = build_action_result_narration(
        "tap", executed=False, target_label="el_12345 directions", locale="en-IN"
    )
    assert sanitized is not None
    assert "el_12345" not in sanitized


def test_diagnostics_snapshot_exposes_all_16_audio_fields() -> None:
    ctrl, _json_out, _bytes_out = _make_controller()
    snap = ctrl.get_diagnostics_snapshot()
    assert "audio" in snap
    audio = snap["audio"]
    assert set(audio.keys()) == EXPECTED_AUDIO_DIAG_KEYS
    assert len(audio) == 16


@pytest.mark.asyncio
async def test_unsolicited_audio_gets_live_narration_id_and_survives_screen_tick() -> None:
    ctrl, _json_out, bytes_out = _make_controller()
    await ctrl._handle_start(
        StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1)
    )
    ok = await ctrl.emit_audio_out(
        pcm_24k=b"\x01\x00" * 480,
        playback_gen=0,
        narration_req=None,
        turn_id="turn_greet",
        sequence_number=0,
    )
    assert ok is True
    assert len(bytes_out) == 1
    env = decode_audio_envelope(bytes_out[0])
    assert env is not None
    assert env.playback_generation == 0
    assert env.narration_id == "live_turn_greet"
    assert env.expiry_policy == ExpiryPolicyCode.ON_GOAL_CHANGE
    await ctrl.close()


@pytest.mark.asyncio
async def test_short_remarks_preserve_active_goal_and_continuations_merge() -> None:
    ctrl, _json_out, _bytes_out = _make_controller()
    await ctrl._handle_start(
        StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1)
    )
    await ctrl._handle_screen_observation(_obs(screen_version=1))
    await ctrl.apply_v2_intent("Open Google Maps and find walking directions to Charminar")
    orig_goal = ctrl.latest_intent.intentText  # type: ignore[union-attr]
    orig_rev = ctrl.domain.goal_rev

    adapter = GeminiLiveAdapter(api_key="test-key", model_id="gemini-live-1")
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._execution_mode = "guide"
    adapter._last_voice_intent_at = time.monotonic()

    # Short remarks must NEVER overwrite active goal or bump goal_rev.
    for remark in ("okay", "I tapped it", "what next", "thanks"):
        await adapter._flush_user_transcript([remark], model_already_replying=False)
        assert ctrl.latest_intent is not None
        assert ctrl.latest_intent.intentText == orig_goal
        assert ctrl.domain.goal_rev == orig_rev

    # Mid-sentence continuation within 12s appends instead of replacing.
    await adapter._flush_user_transcript(["from Chowmahalla Palace"], model_already_replying=False)
    assert ctrl.latest_intent is not None
    assert "Charminar" in ctrl.latest_intent.intentText
    assert "Chowmahalla Palace" in ctrl.latest_intent.intentText

    # Duplicate substring within 3s does not bump goal_rev.
    rev_before = ctrl.domain.goal_rev
    res = await ctrl.apply_v2_intent("find walking directions")
    assert res.get("deduped") is True
    assert ctrl.domain.goal_rev == rev_before
    await ctrl.close()


def test_auto_planner_defaults_to_minimal_thinking_and_disables_afc() -> None:
    from unittest.mock import MagicMock
    from app.agent.auto_planner import AutoStepPlanner

    mock_client = MagicMock()
    mock_resp = MagicMock()
    mock_resp.text = '{"action":"wait","cue_label":"Wait","spoken_narration":""}'
    mock_client.models.generate_content.return_value = mock_resp

    planner = AutoStepPlanner(
        api_key="test-key",
        model_id="gemini-helium",
        thinking_level="MINIMAL",
        genai_client=mock_client,
    )
    planner.plan_guide_step(
        obs=_obs(screen_version=1),
        goal="Open Maps",
        locale="en-IN",
        action_history=[],
        subgoals_done=[],
        remaining_subgoals=[],
    )
    cfg = mock_client.models.generate_content.call_args.kwargs["config"]
    assert cfg.max_output_tokens == 320
    assert cfg.automatic_function_calling.disable is True
    assert str(cfg.thinking_config.thinking_level).upper().endswith("MINIMAL")


@pytest.mark.asyncio
async def test_screen_change_emits_screen_change_and_preserves_guide_and_live_speech() -> None:
    adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl, json_out, _bytes_out = _make_controller()
    ctrl._adapter = adapter
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    await ctrl._handle_start(
        StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1)
    )
    await ctrl._handle_screen_observation(_obs(screen_version=1))
    await ctrl._handle_task_intent(
        TaskIntentMessage(
            intentText="Open Settings", locale="en-IN", screenVersion=1, goalRev=1
        )
    )

    guide_req = ctrl.build_narration_request(
        text="Tap Display.",
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
        priority=NarrationPriority.NORMAL,
        screen_revision=1,
        ttl_seconds=8.0,
    )
    adapter._active_turn_narration_req = guide_req
    adapter._model_speaking = True
    adapter._active_turn_cancelled = False

    # Screen advances while speaking: must emit "screen_change" (not "narration_cancelled")
    # and keep active ON_GOAL_CHANGE speech alive.
    await ctrl._handle_screen_observation(_obs(screen_version=2))
    clears = [m for m in json_out if m.get("type") == "clear_highlight"]
    assert clears
    assert all(m.get("reason") != "narration_cancelled" for m in clears)
    assert any(m.get("reason") == "screen_change" for m in clears)
    assert adapter._active_turn_cancelled is False

    # Active conversational live turn (active_req=None) also survives screen_change.
    adapter._active_turn_narration_req = None
    adapter._model_speaking = True
    await ctrl._handle_screen_observation(_obs(screen_version=3))
    assert adapter._active_turn_cancelled is False

    # Explicit barge_in / user_stop still cancels immediately.
    adapter.cancel_narrations("barge_in")
    assert adapter._active_turn_cancelled is True
    await ctrl.close()


@pytest.mark.asyncio
async def test_auto_milestone_narration_general_tap_and_survives_fast_action() -> None:
    from app.narration import NarrationCoordinator

    coord = NarrationCoordinator()
    txt, grp = coord.build_milestone_narration("tap", target_label="Display", locale="en-IN")
    assert txt == "Tapping Display."
    assert grp == "tap:display"
    dup_txt, _ = coord.build_milestone_narration(
        "tap", target_label="Display", prev_milestone_group=grp, locale="en-IN"
    )
    assert dup_txt is None
    assert (
        build_action_result_narration(
            "adjust_slider", executed=True, target_label="Brightness", locale="en-IN"
        )
        == "Adjusted Brightness."
    )
    assert (
        build_action_result_narration(
            "tap", executed=True, target_label="Display", locale="en-IN"
        )
        == "Tapped Display."
    )

    ctrl, _json_out, _bytes_out = _make_controller()
    await ctrl._handle_start(
        StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1)
    )
    ctrl.execution_mode = "auto"
    await ctrl._handle_screen_observation(_obs(screen_version=1))
    m_req = ctrl.build_narration_request(
        text="Opening Settings.",
        category=NarrationCategory.MILESTONE_UPDATE,
        expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
        priority=NarrationPriority.NORMAL,
        action_id="auto_v1_1",
        screen_revision=1,
        expected_task_state="auto",
        ttl_seconds=6.0,
    )
    ctrl.record_completed_action("auto_v1_1")
    await ctrl._handle_screen_observation(_obs(screen_version=2))
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x02\x00" * 120,
            playback_gen=ctrl.playback_gen,
            narration_req=m_req,
        )
        is True
    )
    # Switching to guide cancels ON_MODE_CHANGE auto narration immediately.
    ctrl.execution_mode = "guide"
    assert (
        await ctrl.emit_audio_out(
            pcm_24k=b"\x02\x00" * 120,
            playback_gen=ctrl.playback_gen,
            narration_req=m_req,
        )
        is False
    )
    await ctrl.close()


@pytest.mark.asyncio
async def test_splash_screen_guard_blocks_premature_completion() -> None:
    class _CompletePlanner:
        async def aplan_guide_step(self, **kwargs):  # type: ignore[no-untyped-def]
            _ = kwargs
            return AutoPlanStep(
                action="complete",
                spoken_narration="Uber is open.",
                evidence=["el_1"],
            )

    ctrl, json_out, _bytes_out = _make_controller(
        settings=_settings(GEMINI_API_KEY="test-key", SAATHI_AGENT_MODE="gemini_live")
    )
    ctrl._adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl._auto_planner = _CompletePlanner()
    ctrl.execution_mode = "guide"
    splash_obs = _obs(
        app_package="com.ubercab",
        app_label="Uber",
        screen_version=14,
        elements=[
            UiElement(
                id="el_1",
                role="other",
                text="",
                contentDescription="Uber",
                clickable=False,
                enabled=True,
                visible=True,
                boundsNorm=[0.0, 0.0, 1.0, 1.0],
            )
        ],
    )
    await ctrl._handle_screen_observation(splash_obs)
    intent = TaskIntentMessage(
        intentText="Open Uber", locale="en-IN", screenVersion=14, goalRev=1
    )
    ctrl.latest_intent = intent
    res = await ctrl._run_structured_guide_step(splash_obs, intent)
    assert res is not None
    assert res[1] is False
    assert ctrl.latest_intent is intent
    assert not any(m.get("type") == "task_completed" for m in json_out)
    await ctrl.close()


@pytest.mark.asyncio
async def test_compound_goal_tracks_remainder_and_speaks_followup_offer() -> None:
    from app.agent.task_state import TaskStateManager

    mgr = TaskStateManager()
    reqs = mgr.start_task(
        "Open Settings and increase the brightness",
        goal_rev=1,
        locale="en-IN",
        execution_mode="auto",
    )
    kinds = [r.kind for r in reqs if not r.is_constraint]
    assert "open_app" in kinds
    assert "generic" in kinds

    settings_obs = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=2,
        elements=[
            UiElement(
                id="el_1",
                role="list_item",
                text="Display & brightness",
                visible=True,
                enabled=True,
                boundsNorm=[0.05, 0.2, 0.95, 0.3],
            ),
            UiElement(
                id="el_2",
                role="slider",
                text="Brightness",
                visible=True,
                enabled=True,
                boundsNorm=[0.1, 0.4, 0.9, 0.48],
            ),
            UiElement(
                id="el_3",
                role="button",
                text="Back",
                visible=True,
                enabled=True,
                boundsNorm=[0.0, 0.05, 0.15, 0.12],
            ),
        ],
    )
    mgr.reconcile_with_observation(settings_obs)
    can_done, _missing = mgr.can_complete(obs_evidence=[])
    assert can_done is False
    can_done_ev, _ = mgr.can_complete(obs_evidence=["el_2:Brightness=80%"])
    assert can_done_ev is True

    # Verify Auto completion combines summary + offer_prompt into spokenInstruction.
    class _DoneWithOfferPlanner:
        async def aplan_next_step(self, **kwargs):  # type: ignore[no-untyped-def]
            _ = kwargs
            return AutoPlanStep(
                action="complete",
                spoken_narration="I turned up the brightness.",
                offer_prompt="Would you like me to turn on adaptive brightness too?",
                suggested_next_step="Turn on adaptive brightness",
                evidence=["el_2:Brightness"],
            )

    adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl, json_out, _bytes_out = _make_controller(
        settings=_settings(
            GEMINI_API_KEY="test-key",
            SAATHI_AGENT_MODE="gemini_live",
            ALLOW_AUTO_MODE=True,
        ),
    )
    ctrl._adapter = adapter
    ctrl._auto_planner = _DoneWithOfferPlanner()
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    ctrl.execution_mode = "auto"
    await ctrl._handle_screen_observation(settings_obs)
    intent = TaskIntentMessage(
        intentText="Open Settings and increase the brightness",
        locale="en-IN",
        screenVersion=2,
        goalRev=1,
    )
    ctrl.latest_intent = intent
    ctrl.task_state.start_task(
        intent.intentText, goal_rev=1, locale="en-IN", execution_mode="auto"
    )
    ctrl.task_state.reconcile_with_observation(settings_obs)
    res = await ctrl._run_structured_auto_step(settings_obs, intent)
    assert res is not None and res[1] is True
    assert "Would you like me to turn on adaptive brightness too?" in res[0].spokenInstruction  # type: ignore[union-attr]
    queued_items: list[str] = []
    while not adapter._text_queue.empty():
        q_text, _ = adapter._text_queue.get_nowait()
        queued_items.append(q_text)
    assert any("Would you like me to turn on adaptive brightness too?" in q for q in queued_items)
    assert any(m.get("type") == "task_completed" for m in json_out)
    await ctrl.close()


@pytest.mark.asyncio
async def test_adjust_slider_allowed_when_multiple_sliders_share_label() -> None:
    ctrl, json_out, _bytes_out = _make_controller(
        settings=_settings(ALLOW_AUTO_MODE=True)
    )
    await ctrl._handle_start(
        StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1)
    )
    ctrl.execution_mode = "auto"
    obs = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=1,
        elements=[
            UiElement(
                id="el_14",
                role="slider",
                text="Brightness",
                visible=True,
                enabled=True,
                boundsNorm=[0.1, 0.3, 0.9, 0.38],
            ),
            UiElement(
                id="el_15",
                role="slider",
                text="Brightness",
                visible=True,
                enabled=True,
                boundsNorm=[0.1, 0.5, 0.9, 0.58],
            ),
        ],
    )
    await ctrl._handle_screen_observation(obs)
    task = asyncio.create_task(
        ctrl.request_v2_action(
            action="adjust_slider",
            target_element_id="el_14",
            slider_percent=80,
            screen_version=1,
            guidance_rev=1,
            cue_label="Adjust brightness",
            source_obs=obs,
        )
    )
    for _ in range(20):
        reqs = [m for m in json_out if m.get("type") == "perform_action"]
        if reqs:
            await ctrl._handle_action_result(
                ActionResultMessage(
                    requestId=reqs[0]["requestId"],  # type: ignore[arg-type]
                    action="adjust_slider",
                    targetElementId="el_14",
                    screenVersion=1,
                    goalRev=ctrl.domain.goal_rev,
                    guidanceRev=1,
                    executed=True,
                )
            )
            break
        await asyncio.sleep(0.01)
    outcome = await task
    assert outcome.executed is True
    await ctrl.close()


@pytest.mark.asyncio
async def test_on_v2_guidance_while_speaking_queues_pending_without_overlap() -> None:
    from app.protocol import AgentGuidanceMessage

    adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl, _json_out, _bytes_out = _make_controller()
    ctrl._adapter = adapter
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    await ctrl._handle_start(
        StartMessage(clientKind="android_clock", locale="en-IN", audioFrameProtocol=1)
    )
    await ctrl._handle_screen_observation(_obs(screen_version=1))
    ctrl.latest_intent = TaskIntentMessage(
        intentText="Open Settings", locale="en-IN", screenVersion=1, goalRev=1
    )
    adapter._model_speaking = True
    req1 = ctrl.build_narration_request(
        text="Tap Display.",
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
        priority=NarrationPriority.NORMAL,
        screen_revision=1,
        ttl_seconds=8.0,
    )
    req2 = ctrl.build_narration_request(
        text="Tap Brightness.",
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
        priority=NarrationPriority.NORMAL,
        screen_revision=2,
        ttl_seconds=8.0,
    )
    g1 = AgentGuidanceMessage(
        currentGoal="Open Settings",
        screenInterpretation="Settings",
        recommendedAction="tap",
        supportingEvidence=[],
        expectedNextState="Display opens",
        verificationCriteria="Screen updates",
        spokenInstruction="Tap Display.",
        safetyClassification="safe",
        screenVersion=1,
        guidanceRev=1,
        routingLevel=1,
        playbackGen=1,
        highlightRendered=True,
    )
    g2 = g1.model_copy(
        update={"screenVersion": 2, "guidanceRev": 2, "spokenInstruction": "Tap Brightness."}
    )
    await adapter.on_v2_guidance(g1, "en-IN", narration_req=req1)
    await adapter.on_v2_guidance(g2, "en-IN", narration_req=req2)
    # While speaking, no [VERIFIED_GUIDANCE_V2] prompt is pushed straight into _text_queue
    # (ignoring any [SCREEN_CONTEXT_V2] queued earlier by _handle_screen_observation);
    # only the latest pending guidance is retained.
    queued_guidance: list[str] = []
    while not adapter._text_queue.empty():
        q_txt, _ = adapter._text_queue.get_nowait()
        if q_txt.startswith("[VERIFIED_GUIDANCE_V2]"):
            queued_guidance.append(q_txt)
    assert queued_guidance == []
    assert adapter._pending_v2_guidance is not None
    assert "Tap Brightness." in adapter._pending_v2_guidance
    await ctrl.close()


@pytest.mark.asyncio
async def test_guide_step_deduplicates_identical_step_across_screen_versions() -> None:
    class _SameOpenSettingsPlanner:
        async def aplan_guide_step(self, **kwargs):  # type: ignore[no-untyped-def]
            _ = kwargs
            return AutoPlanStep(
                action="open_app",
                app_name="Settings",
                spoken_narration="Please open Settings.",
                cue_label="Settings",
            )

    adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl, _json_out, _bytes_out = _make_controller(
        settings=_settings(GEMINI_API_KEY="test-key", SAATHI_AGENT_MODE="gemini_live")
    )
    ctrl._adapter = adapter
    ctrl._auto_planner = _SameOpenSettingsPlanner()
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    ctrl.execution_mode = "guide"

    launcher_v1 = _obs(
        app_package="com.android.launcher",
        app_label="Home",
        screen_version=1,
        elements=[
            UiElement(id="el_1", role="icon", text="Chrome", visible=True, enabled=True),
        ],
    )
    launcher_v2 = _obs(
        app_package="com.android.launcher",
        app_label="Home",
        screen_version=2,
        elements=[
            UiElement(id="el_1", role="icon", text="Chrome", visible=True, enabled=True),
        ],
    )
    intent = TaskIntentMessage(
        intentText="Open Settings", locale="en-IN", screenVersion=1, goalRev=1
    )
    ctrl.latest_intent = intent
    await ctrl._handle_screen_observation(launcher_v1)
    res1 = await ctrl._run_structured_guide_step(launcher_v1, intent)
    assert res1 is not None and res1[0] is not None
    assert "Swipe up from the bottom" in res1[0].spokenInstruction

    # Count only [VERIFIED_GUIDANCE_V2] prompts (ignore [SCREEN_CONTEXT_V2]).
    guidance_prompts_1 = 0
    while not adapter._text_queue.empty():
        q_txt, _ = adapter._text_queue.get_nowait()
        if q_txt.startswith("[VERIFIED_GUIDANCE_V2]"):
            guidance_prompts_1 += 1
    assert guidance_prompts_1 == 1

    # Second identical plan on v2 must NOT re-emit duplicate speech.
    await ctrl._handle_screen_observation(launcher_v2)
    res2 = await ctrl._run_structured_guide_step(launcher_v2, intent)
    assert res2 is not None
    guidance_prompts_2 = 0
    while not adapter._text_queue.empty():
        q_txt, _ = adapter._text_queue.get_nowait()
        if q_txt.startswith("[VERIFIED_GUIDANCE_V2]"):
            guidance_prompts_2 += 1
    assert guidance_prompts_2 == 0
    await ctrl.close()


@pytest.mark.asyncio
async def test_launcher_open_app_highlights_visible_icon_on_home() -> None:
    class _OpenSettingsPlanner:
        async def aplan_guide_step(self, **kwargs):  # type: ignore[no-untyped-def]
            _ = kwargs
            return AutoPlanStep(
                action="open_app",
                app_name="Settings",
                target_element_id=None,
                spoken_narration="",
                cue_label="Settings",
            )

    adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl, json_out, _bytes_out = _make_controller(
        settings=_settings(GEMINI_API_KEY="test-key", SAATHI_AGENT_MODE="gemini_live")
    )
    ctrl._adapter = adapter
    ctrl._auto_planner = _OpenSettingsPlanner()
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    ctrl.execution_mode = "guide"

    launcher_obs = _obs(
        app_package="com.android.launcher",
        app_label="Home",
        screen_version=1,
        elements=[
            UiElement(id="el_1", role="icon", text="Chrome", visible=True, enabled=True),
            UiElement(id="el_2", role="icon", text="Settings", visible=True, enabled=True),
        ],
    )
    intent = TaskIntentMessage(
        intentText="Open Settings", locale="en-IN", screenVersion=1, goalRev=1
    )
    ctrl.latest_intent = intent
    await ctrl._handle_screen_observation(launcher_obs)

    async def _ack_highlight() -> None:
        from app.protocol import HighlightResultMessage

        for _ in range(30):
            reqs = [m for m in json_out if m.get("type") == "highlight"]
            if reqs:
                await ctrl._handle_highlight_result(
                    HighlightResultMessage(
                        requestId=reqs[0]["requestId"],
                        controlId=reqs[0]["controlId"],
                        screenRev=reqs[0]["screenRev"],
                        goalRev=reqs[0]["goalRev"],
                        guidanceRev=reqs[0]["guidanceRev"],
                        rendered=True,
                    )
                )
                return
            await asyncio.sleep(0.01)

    ack_task = asyncio.create_task(_ack_highlight())
    res = await ctrl._run_structured_guide_step(launcher_obs, intent)
    await ack_task
    assert res is not None and res[0] is not None
    assert res[0].targetElementId == "el_2"
    await ctrl.close()


@pytest.mark.asyncio
async def test_active_goal_preserved_on_status_questions_and_non_verb_remarks() -> None:
    adapter = GeminiLiveAdapter(api_key="test-key", tool_profile="generic_v2")
    ctrl, _json_out, _bytes_out = _make_controller(
        settings=_settings(GEMINI_API_KEY="test-key", SAATHI_AGENT_MODE="gemini_live")
    )
    ctrl._adapter = adapter
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    adapter._execution_mode = "guide"
    ctrl.execution_mode = "guide"

    original = "Open Settings and increase the screen brightness"
    ctrl.latest_intent = TaskIntentMessage(
        intentText=original, locale="en-IN", screenVersion=1, goalRev=1
    )
    ctrl.task_state.start_task(
        original, goal_rev=1, locale="en-IN", execution_mode="guide"
    )
    # Simulate 30 seconds elapsed since goal started.
    adapter._last_voice_intent_at = time.monotonic() - 30.0

    await adapter._flush_user_transcript(["Where is Settings?"])
    assert ctrl.latest_intent.intentText == original

    await adapter._flush_user_transcript(["I am on the home screen right now"])
    assert ctrl.latest_intent.intentText == original

    await adapter._flush_user_transcript(["Can you see my screen?"])
    assert ctrl.latest_intent.intentText == original

    planner_ctx = ctrl.task_state.to_planner_context()
    assert "recent_user_notes:" in planner_ctx
    assert "Where is Settings?" in planner_ctx
    assert "I am on the home screen right now" in planner_ctx
    assert "Can you see my screen?" in planner_ctx

    # Explicit new task verb still switches the goal cleanly.
    await adapter._flush_user_transcript(["Open Maps and find Charminar"])
    assert ctrl.latest_intent.intentText == "Open Maps and find Charminar"
    await ctrl.close()


def test_to_planner_context_includes_last_four_scrubbed_notes() -> None:
    from app.agent.task_state import TaskStateManager

    mgr = TaskStateManager()
    mgr.start_task("Open Settings and adjust brightness", goal_rev=1, locale="en-IN")
    mgr.conversation.notes.extend(
        [
            "user: oldest remark",
            "user: second remark",
            "user: email me at alice@example.com",
            "user: otp 482910",
            "user: still on home screen",
        ]
    )
    ctx = mgr.to_planner_context()
    assert "recent_user_notes:" in ctx
    assert "oldest remark" not in ctx
    assert "second remark" in ctx
    assert "still on home screen" in ctx
    assert "alice@example.com" not in ctx
    assert "482910" not in ctx
    assert "[REDACTED]" in ctx


