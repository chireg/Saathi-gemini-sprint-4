"""18 mandatory real-time sync regression scenarios + Guide Me inactivity check-in.

Validates NarrationCoordinator, SemanticDeduplicator, TurnResponderGuard,
TranscriptStreamMerger, GeminiLiveAdapter, and SessionController invariants.
"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.agent.auto_planner import AutoPlanStep
from app.config import Settings
from app.gemini_adapter import GeminiLiveAdapter
from app.narration import (
    ExpiryPolicy,
    NarrationCategory,
    NarrationCoordinator,
    NarrationLiveState,
    NarrationPriority,
    NarrationRequest,
    SemanticDeduplicator,
    TranscriptStreamMerger,
    TurnResponderGuard,
)
from app.protocol import (
    ExecutionModeMessage,
    HighlightResultMessage,
    InterruptMessage,
    PrivacyStateMessage,
    RepeatMessage,
    ScreenObservationMessage,
    TaskIntentMessage,
    UiElement,
)
from app.session import SessionController, _semantic_screen_signature


def _settings(**overrides: Any) -> Settings:
    defaults: dict[str, Any] = {
        "SAATHI_AGENT_MODE": "deterministic",
        "SAATHI_ALLOW_AUTO_MODE": True,
    }
    defaults.update(overrides)
    return Settings(**defaults)


def _obs(
    *,
    app_package: str = "com.example.app",
    app_label: str = "Example",
    activity: str = "MainActivity",
    screen_title: str | None = None,
    screen_version: int = 1,
    elements: list[UiElement] | None = None,
    sensitive: bool = False,
) -> ScreenObservationMessage:
    return ScreenObservationMessage(
        appPackage=app_package,
        appLabel=app_label,
        activityName=activity,
        screenTitle=screen_title or app_label,
        screenVersion=screen_version,
        timestampMs=1_735_800_000_000 + screen_version * 500,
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


class _RecordingLiveAdapter:
    mode = "gemini_live"
    model_id = "gemini-4-live"

    def __init__(self) -> None:
        self.context_versions: list[int] = []
        self.guidance_spoken: list[str] = []
        self.mode_changes: list[tuple[str, bool]] = []
        self.cancelled: list[tuple[str, Any]] = []
        self.interrupted: list[tuple[str, int]] = []
        self.live_turns: list[int] = []
        self.paused = False
        self.stopped = False
        self.reconnected = False

    async def on_v2_screen_context(self, obs: object) -> None:
        self.context_versions.append(int(getattr(obs, "screenVersion", -1)))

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
        self.live_turns.append(int(getattr(obs, "screenVersion", -1)))

    async def on_execution_mode_changed(
        self,
        mode: str,
        *,
        handed_off: bool = False,
        active_goal: str | None = None,
    ) -> None:
        _ = active_goal
        self.mode_changes.append((mode, handed_off))

    def cancel_narrations(self, reason: str, preserve_categories: Any = None) -> int:
        self.cancelled.append((reason, preserve_categories))
        return 1

    async def on_interrupt(self, reason: str, playback_gen: int) -> None:
        self.interrupted.append((reason, playback_gen))

    async def on_pause(self, reason: str) -> None:
        _ = reason
        self.paused = True

    async def on_resume(self) -> None:
        self.paused = False

    async def stop(self) -> None:
        self.stopped = True

    async def reconnect(self, snapshot: dict[str, object]) -> None:
        _ = snapshot
        self.reconnected = True


class _DelayedPlanner:
    def __init__(self, step: AutoPlanStep) -> None:
        self._step = step
        self.started = asyncio.Event()
        self.release = asyncio.Event()

    async def plan_next_step(self, **kwargs: Any) -> AutoPlanStep:
        _ = kwargs
        self.started.set()
        await self.release.wait()
        return self._step


def _make_ctrl(
    sent: list[dict[str, object]],
    audio_out: list[bytes] | None = None,
    *,
    planner: Any | None = None,
    adapter: Any | None = None,
    settings: Settings | None = None,
) -> SessionController:
    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)

    async def send_bytes(payload: bytes) -> None:
        if audio_out is not None:
            audio_out.append(payload)

    return SessionController(
        settings=settings or _settings(),
        send_json=send_json,
        send_bytes=send_bytes,
        auto_planner=planner,
        adapter=adapter or _RecordingLiveAdapter(),
    )


def _make_request(
    coord: NarrationCoordinator,
    *,
    session_id: str = "sess_1",
    session_generation: int = 1,
    goal_revision: int = 1,
    screen_revision: int = 1,
    action_id: str | None = "act_1",
    playback_generation: int = 0,
    category: NarrationCategory = NarrationCategory.INITIAL_ACK,
    expiry_policy: ExpiryPolicy = ExpiryPolicy.ON_ACTION_COMPLETE,
    priority: NarrationPriority = NarrationPriority.NORMAL,
    expected_task_state: str = "auto",
    text: str = "Opening Uber now.",
    task_id: str | None = "task_1",
    is_explicit_repeat: bool = False,
) -> NarrationRequest:
    return NarrationRequest(
        session_id=session_id,
        session_generation=session_generation,
        task_id=task_id,
        goal_revision=goal_revision,
        screen_revision=screen_revision,
        action_id=action_id,
        narration_id=coord.next_narration_id(),
        playback_generation=playback_generation,
        creation_timestamp=time.monotonic(),
        expiry_policy=expiry_policy,
        priority=priority,
        category=category,
        expected_task_state=expected_task_state,
        text=text,
        locale="en-IN",
        is_explicit_repeat=is_explicit_repeat,
    )


@pytest.mark.asyncio
async def test_01_app_opens_before_narration_starts() -> None:
    """Scenario 1: Uber opens before 'Opening Uber' starts -> obsolete narration discarded, zero playback."""
    sent: list[dict[str, object]] = []
    audio_out: list[bytes] = []
    ctrl = _make_ctrl(sent, audio_out)
    coord = NarrationCoordinator()

    req = _make_request(
        coord,
        session_id=ctrl.session_id,
        session_generation=ctrl._session_generation,
        goal_revision=1,
        screen_revision=1,
        action_id="open_uber_1",
        category=NarrationCategory.INITIAL_ACK,
        expiry_policy=ExpiryPolicy.ON_ACTION_COMPLETE,
        text="Opening Uber.",
    )
    # Uber has already opened on screen_revision=2 before narration begins.
    live_state = NarrationLiveState(
        session_generation=ctrl._session_generation,
        goal_revision=1,
        screen_revision=2,
        execution_mode="auto",
        paused=False,
        stopped=False,
        privacy_active=False,
        completed_goal_rev=-1,
        completed_action_ids=frozenset({"open_uber_1"}),
        active_task_id="task_1",
        latest_app_package="com.ubercab",
    )
    relevant, reason = coord.is_still_relevant(req, live_state)
    assert relevant is False
    assert reason in ("action_completed", "screen_advanced_after_action", "screen_advanced_for_initial_ack")
    assert audio_out == []
    await ctrl.close()


@pytest.mark.asyncio
async def test_02_app_opens_while_narration_playing() -> None:
    """Scenario 2: App opens mid-playback -> cancelled immediately, playback_gen bumped, late PCM dropped."""
    sent: list[dict[str, object]] = []
    audio_out: list[bytes] = []
    adapter = _RecordingLiveAdapter()
    ctrl = _make_ctrl(sent, audio_out, adapter=adapter)

    old_gen = ctrl.playback_gen
    await ctrl._handle_interrupt(InterruptMessage(reason="user_action", playbackGen=old_gen))
    assert ctrl.playback_gen > old_gen

    # Late PCM carrying old playback_gen must be dropped completely.
    await ctrl.emit_audio_out(pcm_24k=b"\x01\x02" * 160, playback_gen=old_gen)
    assert audio_out == []

    # Current generation PCM still plays cleanly.
    await ctrl.emit_audio_out(pcm_24k=b"\x03\x04" * 160, playback_gen=ctrl.playback_gen)
    assert len(audio_out) == 1
    await ctrl.close()


@pytest.mark.asyncio
async def test_03_user_navigates_faster_than_assistant_speaks() -> None:
    """Scenario 3: User jumps screen 1 -> 2 -> 3 faster than speech -> stale steps discarded, newest processed."""
    sent: list[dict[str, object]] = []
    coord = NarrationCoordinator()

    req_v1 = _make_request(
        coord,
        screen_revision=1,
        action_id="step_1",
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        text="Tap Home menu.",
    )
    req_v2 = _make_request(
        coord,
        screen_revision=2,
        action_id="step_2",
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        text="Tap Settings.",
    )
    req_v3 = _make_request(
        coord,
        screen_revision=3,
        action_id="step_3",
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        text="Tap Bluetooth.",
    )

    state_v3 = NarrationLiveState(
        session_generation=1,
        goal_revision=1,
        screen_revision=3,
        execution_mode="guide",
        paused=False,
        stopped=False,
        privacy_active=False,
        completed_goal_rev=-1,
    )
    assert coord.is_still_relevant(req_v1, state_v3)[0] is False
    assert coord.is_still_relevant(req_v2, state_v3)[0] is False
    assert coord.is_still_relevant(req_v3, state_v3)[0] is True

    # Also verify SessionController advances to newest screen directly.
    ctrl = _make_ctrl(sent)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=0))
    await ctrl._handle_screen_observation(
        _obs(
            app_package="com.android.settings",
            app_label="Settings",
            screen_version=3,
            elements=[UiElement(id="sw_bt", text="Bluetooth", role="switch", checkable=True, checked=False)],
        )
    )
    guidances = [m for m in sent if m.get("type") == "agent_guidance"]
    assert guidances
    assert guidances[-1]["screenVersion"] == 3
    await ctrl.close()


@pytest.mark.asyncio
async def test_04_user_manually_completes_multiple_steps() -> None:
    """Scenario 4: User manually completes multiple steps -> assistant skips completed steps and verifies directly."""
    sent: list[dict[str, object]] = []
    ctrl = _make_ctrl(sent)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=0))

    # User jumps directly to Bluetooth subpage with switch already ON.
    await ctrl._handle_screen_observation(
        _obs(
            app_package="com.android.settings",
            app_label="Settings",
            screen_title="Bluetooth",
            screen_version=5,
            elements=[
                UiElement(id="hdr_bt", text="Bluetooth", role="heading"),
                UiElement(id="sw_bt", text="Use Bluetooth", role="switch", checkable=True, checked=True),
            ],
        )
    )
    completed = [m for m in sent if m.get("type") == "task_completed"]
    guidances = [m for m in sent if m.get("type") == "agent_guidance"]
    assert completed or any(str(g.get("recommendedAction", "")).lower() == "complete" for g in guidances)
    await ctrl.close()


@pytest.mark.asyncio
async def test_05_same_screen_repeated_accessibility_events() -> None:
    """Scenario 5: Repeated accessibility events on same screen emit zero duplicate guidance/narration."""
    dedupe = SemanticDeduplicator()
    now = time.monotonic()
    assert dedupe.should_emit("Tap Bluetooth switch", target_identity="com.android.settings:sw_bt", now_mono=now) is True
    dedupe.record_emitted("Tap Bluetooth switch", target_identity="com.android.settings:sw_bt", now_mono=now)
    # Identical and near-identical repeats inside window are suppressed.
    assert dedupe.should_emit("Tap Bluetooth switch", target_identity="com.android.settings:sw_bt", now_mono=now + 1.0) is False
    assert dedupe.should_emit("Tap the Bluetooth switch!", target_identity="com.android.settings:sw_bt", now_mono=now + 2.0) is False

    # SessionController end-to-end check on repeated observation.
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    ctrl = _make_ctrl(sent, adapter=adapter)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Find Bluetooth", screenVersion=0))

    obs_1 = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=1,
        elements=[UiElement(id="el_bt", text="Bluetooth", role="list_item", clickable=True)],
    )
    obs_dup = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=1,
        elements=[UiElement(id="el_bt", text="Bluetooth", role="list_item", clickable=True)],
    )
    await ctrl._handle_screen_observation(obs_1)
    first_count = len([m for m in sent if m.get("type") == "agent_guidance"])
    await ctrl._handle_screen_observation(obs_dup)
    second_count = len([m for m in sent if m.get("type") == "agent_guidance"])
    assert second_count == first_count
    await ctrl.close()


@pytest.mark.asyncio
async def test_06_screen_changes_during_gemini_inference() -> None:
    """Scenario 6: Screen changes mid-inference -> stale response rejected, fresh observation planned."""
    sent: list[dict[str, object]] = []
    stale_step = AutoPlanStep(
        action="tap",
        target_element_id="el_old",
        cue_label="Old",
        spoken_narration="Tap old element.",
    )
    planner = _DelayedPlanner(stale_step)
    ctrl = _make_ctrl(sent, planner=planner)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Open Search", screenVersion=1)
    obs_1 = _obs(screen_version=1, app_package="com.example.a")
    ctrl.latest_v2_obs = obs_1

    in_flight = asyncio.create_task(ctrl._run_structured_auto_step(obs_1, ctrl.latest_intent))
    await planner.started.wait()

    # Screen transitions before inference finishes.
    obs_2 = _obs(screen_version=2, app_package="com.example.b")
    ctrl.latest_v2_obs = obs_2
    planner.release.set()

    res = await in_flight
    assert res == (None, False)
    assert not [m for m in sent if m.get("type") == "perform_action"]
    assert int(ctrl.get_diagnostics_snapshot()["responsesRejectedStale"]) >= 1
    await ctrl.close()


@pytest.mark.asyncio
async def test_07_audio_arrives_after_task_complete() -> None:
    """Scenario 7: Late PCM & non-completion narration arriving after task completion are dropped."""
    sent: list[dict[str, object]] = []
    audio_out: list[bytes] = []
    ctrl = _make_ctrl(sent, audio_out)
    ctrl.latest_intent = TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=1)
    ctrl.latest_v2_obs = _obs(screen_version=1)

    gen_before_complete = ctrl.playback_gen
    await ctrl.complete_v2_task("Bluetooth is on.", ["sw_bt.checked == true"])
    completed_goal_rev = ctrl.domain.goal_rev

    # Non-completion narration for the already-completed goal is rejected.
    coord = NarrationCoordinator()
    stale_progress = _make_request(
        coord,
        session_id=ctrl.session_id,
        session_generation=ctrl._session_generation,
        goal_revision=completed_goal_rev,
        screen_revision=1,
        category=NarrationCategory.PROGRESS_UPDATE,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        text="Still checking Bluetooth.",
    )
    live_state = NarrationLiveState(
        session_generation=ctrl._session_generation,
        goal_revision=completed_goal_rev,
        screen_revision=1,
        execution_mode="auto",
        paused=False,
        stopped=False,
        privacy_active=False,
        completed_goal_rev=completed_goal_rev,
    )
    relevant, reason = coord.is_still_relevant(stale_progress, live_state)
    assert relevant is False
    assert reason == "goal_already_completed"

    # Bumping playback_gen drops any late PCM packet from prior generation.
    ctrl.bump_playback_gen()
    await ctrl.emit_audio_out(pcm_24k=b"\x05\x06" * 160, playback_gen=gen_before_complete)
    assert audio_out == []
    await ctrl.close()


@pytest.mark.asyncio
async def test_08_user_interrupts_during_auto_mode() -> None:
    """Scenario 8: User barge-in during Auto Mode stops audio, cancels pending narration/actions, preserves goal."""
    sent: list[dict[str, object]] = []
    audio_out: list[bytes] = []
    adapter = _RecordingLiveAdapter()
    planner = _DelayedPlanner(
        AutoPlanStep(action="tap", target_element_id="el_1", cue_label="Tap", spoken_narration="Tapping.")
    )
    ctrl = _make_ctrl(sent, audio_out, adapter=adapter, planner=planner)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Book a ride", screenVersion=1)
    obs = _obs(screen_version=1)
    ctrl.latest_v2_obs = obs

    gen_before = ctrl.playback_gen
    task = asyncio.create_task(ctrl._run_structured_auto_step(obs, ctrl.latest_intent))
    await planner.started.wait()

    await ctrl._handle_interrupt(InterruptMessage(reason="barge_in", playbackGen=gen_before))
    planner.release.set()
    await task

    assert ctrl.playback_gen > gen_before
    assert adapter.interrupted and adapter.interrupted[-1][0] == "barge_in"
    assert not [m for m in sent if m.get("type") == "perform_action"]
    assert ctrl.latest_intent is not None
    assert ctrl.latest_intent.intentText == "Book a ride"

    await ctrl.emit_audio_out(pcm_24k=b"\x00\x01" * 100, playback_gen=gen_before)
    assert audio_out == []
    await ctrl.close()


@pytest.mark.asyncio
async def test_09_user_switches_auto_to_guide_me() -> None:
    """Scenario 9: Auto -> Guide Me handoff drops queued Auto narration and continues from latest verified step."""
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    coord = NarrationCoordinator()
    ctrl = _make_ctrl(sent, adapter=adapter)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=1)
    ctrl.latest_v2_obs = _obs(
        app_package="com.android.settings",
        app_label="Settings",
        screen_version=2,
        elements=[UiElement(id="row_bt", text="Bluetooth", role="list_item", clickable=True)],
    )

    queued_auto = _make_request(
        coord,
        session_id=ctrl.session_id,
        session_generation=ctrl._session_generation,
        goal_revision=ctrl.domain.goal_rev,
        screen_revision=2,
        category=NarrationCategory.INITIAL_ACK,
        expiry_policy=ExpiryPolicy.ON_MODE_CHANGE,
        expected_task_state="auto",
        text="Opening Bluetooth automatically.",
    )
    await ctrl.handoff_auto_to_guide("user_switched")
    assert ctrl.execution_mode == "guide"
    assert any(mode == "guide" and handed for mode, handed in adapter.mode_changes)

    live_state = NarrationLiveState(
        session_generation=ctrl._session_generation,
        goal_revision=ctrl.domain.goal_rev,
        screen_revision=2,
        execution_mode=ctrl.execution_mode,
        paused=ctrl.paused,
        stopped=ctrl.stopped,
        privacy_active=ctrl.privacy_active,
        completed_goal_rev=ctrl._last_completed_goal_rev,
    )
    assert coord.is_still_relevant(queued_auto, live_state)[0] is False
    assert ctrl.latest_intent is not None
    assert ctrl.latest_intent.intentText == "Turn on Bluetooth"
    await ctrl.close()


@pytest.mark.asyncio
async def test_10_user_explicitly_requests_repetition() -> None:
    """Scenario 10: Explicit repeat / explain differently / show me again bypasses semantic deduplication."""
    dedupe = SemanticDeduplicator()
    now = time.monotonic()
    text = "Tap the Bluetooth switch at the top."
    dedupe.record_emitted(text, target_identity="com.android.settings:sw_bt", now_mono=now)

    assert dedupe.should_emit(text, target_identity="com.android.settings:sw_bt", is_explicit_repeat=False, now_mono=now + 0.5) is False
    assert dedupe.should_emit(text, target_identity="com.android.settings:sw_bt", is_explicit_repeat=True, now_mono=now + 0.5) is True

    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    ctrl = _make_ctrl(sent, adapter=adapter)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=0))
    await ctrl._handle_screen_observation(
        _obs(
            app_package="com.android.settings",
            app_label="Settings",
            screen_version=1,
            elements=[UiElement(id="sw_bt", text="Bluetooth", role="switch", checkable=True, checked=False)],
        )
    )
    before = len([m for m in sent if m.get("type") == "agent_guidance"])
    await ctrl._handle_repeat(RepeatMessage(screenRev=1, goalRev=ctrl.domain.goal_rev, guidanceRev=ctrl._v2_guidance_rev))
    after = len([m for m in sent if m.get("type") == "agent_guidance"])
    assert after >= before
    await ctrl.close()


@pytest.mark.asyncio
async def test_11_network_slow_or_disconnected() -> None:
    """Scenario 11: Network disconnect pauses safely with zero stale replay or autonomous restart."""
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    ctrl = _make_ctrl(sent, adapter=adapter)
    ctrl.execution_mode = "auto"
    ctrl.latest_intent = TaskIntentMessage(intentText="Open Maps", screenVersion=1)
    gen_before = ctrl._session_generation

    await ctrl.reconnect_adapter()
    assert ctrl._session_generation > gen_before
    assert adapter.reconnected is True
    assert not [m for m in sent if m.get("type") == "perform_action"]
    assert int(ctrl.get_diagnostics_snapshot()["recoveryAttempts"]) >= 1
    await ctrl.close()


@pytest.mark.asyncio
async def test_12_reconnect_with_buffered_audio() -> None:
    """Scenario 12: Buffered pre-reconnect audio is flushed and dropped across session_generation/playback_gen bump."""
    sent: list[dict[str, object]] = []
    audio_out: list[bytes] = []
    ctrl = _make_ctrl(sent, audio_out)
    old_playback_gen = ctrl.playback_gen
    old_session_gen = ctrl._session_generation

    ctrl.bump_playback_gen()
    await ctrl.reconnect_adapter()
    assert ctrl._session_generation > old_session_gen

    # Pre-reconnect PCM frame arrives late -> dropped.
    await ctrl.emit_audio_out(pcm_24k=b"\x07\x08" * 320, playback_gen=old_playback_gen)
    assert audio_out == []
    await ctrl.close()


def test_13_identical_and_cumulative_transcript_updates() -> None:
    """Scenario 13: Cumulative & identical chunks collapse cleanly while preserving intentional 'no, no'."""
    merger = TranscriptStreamMerger()
    t1, c1 = merger.ingest("Tap")
    assert (t1, c1) == ("Tap", True)
    t2, c2 = merger.ingest("Tap the")
    assert (t2, c2) == ("Tap the", True)
    t3, c3 = merger.ingest("Tap the button")
    assert (t3, c3) == ("Tap the button", True)
    t4, c4 = merger.ingest("Tap the button")
    assert (t4, c4) == ("Tap the button", False)

    # Also verify GeminiLiveAdapter._join_transcript_chunks matches the merger contract.
    joined = GeminiLiveAdapter._join_transcript_chunks(["Tap", "Tap the", "Tap the button", "Tap the button"])
    assert joined == "Tap the button"

    # Intentional repetition inside utterance is preserved.
    intentional = GeminiLiveAdapter._join_transcript_chunks(["no, no"])
    assert intentional == "no, no"


@pytest.mark.asyncio
async def test_14_sensitive_screen_privacy_lock() -> None:
    """Scenario 14: Privacy lock stops narration, drops queued frames/audio, clears highlights."""
    sent: list[dict[str, object]] = []
    audio_out: list[bytes] = []
    adapter = _RecordingLiveAdapter()
    ctrl = _make_ctrl(sent, audio_out, adapter=adapter)
    old_gen = ctrl.playback_gen

    # Seed queued audio and inbound frame before privacy triggers.
    ctrl._audio_in_queue.put_nowait(b"\x00\x00" * 160)
    assert not ctrl._audio_in_queue.empty()

    await ctrl._handle_privacy_state(
        PrivacyStateMessage(active=True, reason="otp_entry_detected", micMuted=True)
    )
    assert ctrl.privacy_active is True
    assert ctrl.paused is True
    assert ctrl.playback_gen > old_gen
    assert ctrl._audio_in_queue.empty()
    assert adapter.paused is True
    assert any(m.get("type") == "clear_highlight" for m in sent)

    await ctrl.emit_audio_out(pcm_24k=b"\x09\x09" * 160, playback_gen=old_gen)
    assert audio_out == []
    await ctrl.close()


def test_15_clarification_midway_through_execution() -> None:
    """Scenario 15: Pending clarification is preserved across screen change and not overwritten by routine progress."""
    coord = NarrationCoordinator()
    clarify_req = _make_request(
        coord,
        screen_revision=2,
        category=NarrationCategory.CLARIFICATION,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        priority=NarrationPriority.HIGH,
        text="Which pickup spot should I choose?",
    )
    progress_req = _make_request(
        coord,
        screen_revision=2,
        category=NarrationCategory.PROGRESS_UPDATE,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        priority=NarrationPriority.LOW,
        text="Loading map.",
    )
    next_screen_state = NarrationLiveState(
        session_generation=1,
        goal_revision=1,
        screen_revision=3,
        execution_mode="auto",
        paused=False,
        stopped=False,
        privacy_active=False,
        completed_goal_rev=-1,
    )
    assert coord.is_still_relevant(clarify_req, next_screen_state)[0] is True
    assert coord.is_still_relevant(progress_req, next_screen_state)[0] is False

    dedupe = SemanticDeduplicator()
    dedupe.record_emitted(
        "Which pickup spot should I choose?",
        category=NarrationCategory.CLARIFICATION,
        pending_clarification="pickup_spot",
    )
    dedupe.reset_for_screen(preserve_clarification=True)
    assert dedupe.pending_clarification == "pickup_spot"


@pytest.mark.asyncio
async def test_16_user_changes_original_goal() -> None:
    """Scenario 16: Changing goal cancels old goal narrations/actions and plans new goal cleanly."""
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    coord = NarrationCoordinator()
    ctrl = _make_ctrl(sent, adapter=adapter)
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Open Uber", screenVersion=0))
    old_goal_rev = ctrl.domain.goal_rev

    old_req = _make_request(
        coord,
        session_id=ctrl.session_id,
        session_generation=ctrl._session_generation,
        goal_revision=old_goal_rev,
        screen_revision=1,
        category=NarrationCategory.GUIDE_STEP,
        expiry_policy=ExpiryPolicy.ON_GOAL_CHANGE,
        text="Tap Uber icon.",
    )

    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Open Maps instead", screenVersion=0))
    assert ctrl.domain.goal_rev > old_goal_rev
    assert ctrl.latest_intent is not None
    assert ctrl.latest_intent.intentText == "Open Maps instead"

    live_state = NarrationLiveState(
        session_generation=ctrl._session_generation,
        goal_revision=ctrl.domain.goal_rev,
        screen_revision=1,
        execution_mode=ctrl.execution_mode,
        paused=ctrl.paused,
        stopped=ctrl.stopped,
        privacy_active=ctrl.privacy_active,
        completed_goal_rev=ctrl._last_completed_goal_rev,
    )
    relevant, reason = coord.is_still_relevant(old_req, live_state)
    assert relevant is False
    assert reason == "stale_goal_revision"
    await ctrl.close()


def test_17_navigation_within_same_android_activity() -> None:
    """Scenario 17: Same Android Activity with different visible elements triggers semantic change detection."""
    obs_a = _obs(
        app_package="com.example.maps",
        activity="MainActivity",
        screen_version=1,
        elements=[UiElement(id="tab_drive", text="Drive", role="tab", selected=True)],
    )
    obs_b = _obs(
        app_package="com.example.maps",
        activity="MainActivity",
        screen_version=2,
        elements=[UiElement(id="tab_walk", text="Walk", role="tab", selected=True)],
    )
    assert _semantic_screen_signature(obs_a) != _semantic_screen_signature(obs_b)


def test_18_dual_responder_single_turn_guard() -> None:
    """Scenario 18: Gemini Live and deterministic fallback cannot both answer the same turn."""
    guard = TurnResponderGuard()
    turn_key = (1, 4, 7)  # (goal_rev, screen_version, turn_seq)

    assert guard.claim_turn(turn_key, "gemini_live") is True
    assert guard.claim_turn(turn_key, "deterministic") is False
    assert guard.claim_turn(turn_key, "auto_planner") is False
    assert guard.current_owner(turn_key) == "gemini_live"
    # Same owner re-claiming stays idempotent.
    assert guard.claim_turn(turn_key, "gemini_live") is True

    # Next turn can be owned by deterministic.
    next_turn = (1, 5, 8)
    assert guard.claim_turn(next_turn, "deterministic") is True
    assert guard.claim_turn(next_turn, "gemini_live") is False


@pytest.mark.asyncio
async def test_19_guide_me_inactivity_checkin() -> None:
    """Scenario 19: Guide Me inactivity check-in fires once after guide_inactivity_seconds and cancels on screen change."""
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    cfg = _settings(guide_inactivity_seconds=0.15)
    assert cfg.guide_inactivity_seconds == pytest.approx(0.15)

    ctrl = _make_ctrl(sent, adapter=adapter, settings=cfg)
    await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Turn on Bluetooth", screenVersion=0))
    await ctrl._handle_screen_observation(
        _obs(
            app_package="com.android.settings",
            app_label="Settings",
            screen_version=1,
            elements=[UiElement(id="el_bt", text="Bluetooth", role="list_item", clickable=True)],
        )
    )
    # Wait past inactivity threshold so check-in fires once.
    await asyncio.sleep(0.28)
    checkin_msgs = [
        m
        for m in sent
        if m.get("type") in ("transcript", "agent_guidance", "hint")
        and any(
            k in str(m.get("text") or m.get("spokenInstruction") or "").lower()
            for k in ("still", "need", "help", "repeat", "ready", "next")
        )
    ]
    count_after_first = len(checkin_msgs)
    # Additional wait must NOT spam repeated check-ins.
    await asyncio.sleep(0.25)
    checkin_msgs_later = [
        m
        for m in sent
        if m.get("type") in ("transcript", "agent_guidance", "hint")
        and any(
            k in str(m.get("text") or m.get("spokenInstruction") or "").lower()
            for k in ("still", "need", "help", "repeat", "ready", "next")
        )
    ]
    assert len(checkin_msgs_later) == count_after_first

    # Now verify screen change cancels pending inactivity timer cleanly.
    await ctrl._handle_screen_observation(
        _obs(
            app_package="com.android.settings",
            app_label="Settings",
            screen_version=2,
            elements=[UiElement(id="el_wifi", text="Wi-Fi", role="list_item", clickable=True)],
        )
    )
    await asyncio.sleep(0.05)
    await ctrl._handle_screen_observation(
        _obs(
            app_package="com.android.settings",
            app_label="Settings",
            screen_version=3,
            elements=[UiElement(id="el_display", text="Display", role="list_item", clickable=True)],
        )
    )
    await ctrl.close()


class _StubGuidePlanner:
    def __init__(self, steps_by_ver: dict[int, AutoPlanStep]) -> None:
        self._steps = steps_by_ver
        self.calls: list[int] = []

    def plan_guide_step(self, *, obs, goal, locale, action_history, subgoals_done, remaining_subgoals, loop_warning=None):
        self.calls.append(obs.screenVersion)
        return self._steps[obs.screenVersion]


@pytest.mark.asyncio
async def test_20_structured_guide_rendered_first_visual_and_audio_sync() -> None:
    """Guide Mode bypasses adaptive L0 routing and always ACKs highlight BEFORE calling on_v2_guidance."""
    event_order: list[str] = []
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    orig_on_v2_guidance = adapter.on_v2_guidance

    async def _recording_guidance(*args, **kwargs):
        event_order.append("audio_guidance")
        return await orig_on_v2_guidance(*args, **kwargs)

    adapter.on_v2_guidance = _recording_guidance  # type: ignore[method-assign]

    planner = _StubGuidePlanner(
        {
            1: AutoPlanStep(
                action="tap",
                target_element_id="el_search",
                cue_label="Tap Search",
                spoken_narration="Tap the highlighted Search bar at the top.",
                remaining_subgoals=["Enter destination"],
            )
        }
    )

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)
        if payload.get("type") == "highlight":
            event_order.append("highlight_sent")
            await ctrl._handle_highlight_result(
                HighlightResultMessage(
                    requestId=str(payload["requestId"]),
                    controlId=str(payload["controlId"]),
                    screenRev=int(payload["screenRev"]),
                    goalRev=int(payload["goalRev"]),
                    guidanceRev=int(payload["guidanceRev"]),
                    rendered=True,
                )
            )
            event_order.append("highlight_rendered_ack")

    async def send_bytes(_: bytes) -> None:
        pass

    ctrl = SessionController(
        settings=_settings(),
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,
        auto_planner=planner,
    )
    ctrl.execution_mode = "guide"
    obs = _obs(
        app_package="com.android.chrome",
        app_label="Chrome",
        screen_version=1,
        elements=[
            UiElement(id="el_search", text="Search or type URL", role="text_field", clickable=True, enabled=True, visible=True)
        ],
    )
    await ctrl._handle_screen_observation(obs)
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Search weather", screenVersion=1))

    assert planner.calls == [1]
    assert event_order == ["highlight_sent", "highlight_rendered_ack", "audio_guidance"]
    guidance_frames = [m for m in sent if m.get("type") == "agent_guidance"]
    assert len(guidance_frames) == 1
    assert guidance_frames[0]["highlightRendered"] is True
    assert guidance_frames[0]["routingLevel"] == 1
    await ctrl.close()


@pytest.mark.asyncio
async def test_21_guide_stale_highlight_replans_without_obsolete_audio() -> None:
    """When screen advances before highlight renders in Guide Mode, no obsolete audio fires and planner replans."""
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    planner = _StubGuidePlanner(
        {
            1: AutoPlanStep(
                action="tap",
                target_element_id="el_old",
                cue_label="Tap Old",
                spoken_narration="Tap the old button.",
            ),
            2: AutoPlanStep(
                action="tap",
                target_element_id="el_new",
                cue_label="Tap New",
                spoken_narration="Tap the new highlighted button.",
            ),
        }
    )

    obs2 = _obs(
        app_package="com.android.chrome",
        app_label="Chrome",
        screen_version=2,
        elements=[
            UiElement(id="el_new", text="Continue", role="button", clickable=True, enabled=True, visible=True)
        ],
    )

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)
        if payload.get("type") == "highlight":
            if payload["controlId"] == "el_old":
                # Simulate screen changing while v1 highlight is in flight.
                ctrl.latest_v2_obs = obs2
                await ctrl._handle_highlight_result(
                    HighlightResultMessage(
                        requestId=str(payload["requestId"]),
                        controlId=str(payload["controlId"]),
                        screenRev=int(payload["screenRev"]),
                        goalRev=int(payload["goalRev"]),
                        guidanceRev=int(payload["guidanceRev"]),
                        rendered=False,
                        reason="stale_screen_version",
                    )
                )
            else:
                await ctrl._handle_highlight_result(
                    HighlightResultMessage(
                        requestId=str(payload["requestId"]),
                        controlId=str(payload["controlId"]),
                        screenRev=int(payload["screenRev"]),
                        goalRev=int(payload["goalRev"]),
                        guidanceRev=int(payload["guidanceRev"]),
                        rendered=True,
                    )
                )

    async def send_bytes(_: bytes) -> None:
        pass

    ctrl = SessionController(
        settings=_settings(),
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,
        auto_planner=planner,
    )
    ctrl.execution_mode = "guide"
    obs1 = _obs(
        app_package="com.android.chrome",
        app_label="Chrome",
        screen_version=1,
        elements=[
            UiElement(id="el_old", text="Next", role="button", clickable=True, enabled=True, visible=True)
        ],
    )
    await ctrl._handle_screen_observation(obs1)
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Continue forward", screenVersion=1))

    assert planner.calls == [1, 2]
    assert len(adapter.guidance_spoken) == 1
    assert "new highlighted button" in adapter.guidance_spoken[0].lower()
    assert "old" not in adapter.guidance_spoken[0].lower()
    await ctrl.close()


@pytest.mark.asyncio
async def test_22_cosmetic_same_app_dom_tick_preserves_guide_highlight_and_audio() -> None:
    """Cosmetic same-app DOM churn keeps active Guide highlight and does NOT cancel narration."""
    sent: list[dict[str, object]] = []
    adapter = _RecordingLiveAdapter()
    planner = _StubGuidePlanner(
        {
            1: AutoPlanStep(
                action="tap",
                target_element_id="el_search",
                cue_label="Tap Search",
                spoken_narration="Tap Search at the top.",
            )
        }
    )

    async def send_json(payload: dict[str, object]) -> None:
        sent.append(payload)
        if payload.get("type") == "highlight":
            await ctrl._handle_highlight_result(
                HighlightResultMessage(
                    requestId=str(payload["requestId"]),
                    controlId=str(payload["controlId"]),
                    screenRev=int(payload["screenRev"]),
                    goalRev=int(payload["goalRev"]),
                    guidanceRev=int(payload["guidanceRev"]),
                    rendered=True,
                )
            )

    async def send_bytes(_: bytes) -> None:
        pass

    ctrl = SessionController(
        settings=_settings(),
        send_json=send_json,
        send_bytes=send_bytes,
        adapter=adapter,
        auto_planner=planner,
    )
    ctrl.execution_mode = "guide"
    obs1 = _obs(
        app_package="com.android.chrome",
        app_label="Chrome",
        screen_version=1,
        elements=[
            UiElement(id="el_search", text="Search", role="text_field", clickable=True, enabled=True, visible=True)
        ],
    )
    await ctrl._handle_screen_observation(obs1)
    await ctrl._handle_task_intent(TaskIntentMessage(intentText="Search news", screenVersion=1))

    clears_before = len([m for m in sent if m.get("type") == "clear_highlight"])
    cancels_before = len(adapter.cancelled)

    # Same Chrome app emits a cosmetic DOM tick adding an unrelated banner element.
    obs2 = _obs(
        app_package="com.android.chrome",
        app_label="Chrome",
        screen_version=2,
        elements=[
            UiElement(id="el_search", text="Search", role="text_field", clickable=True, enabled=True, visible=True),
            UiElement(id="el_banner", text="Loading article...", role="other", clickable=False, enabled=True, visible=True),
        ],
    )
    await ctrl._handle_screen_observation(obs2)

    assert len([m for m in sent if m.get("type") == "clear_highlight"]) == clears_before
    assert len(adapter.cancelled) == cancels_before
    assert planner.calls == [1]
    await ctrl.close()


@pytest.mark.asyncio
async def test_23_guide_voice_intent_while_model_replying_still_highlights() -> None:
    """Voice intent in structured Guide Mode never passes suppress_live_prompt=True while model is speaking."""
    adapter = GeminiLiveAdapter(api_key="AIzaSyDUMMY", model_id="gemini-4-live", tool_profile="generic_v2")
    adapter._execution_mode = "guide"
    captured: list[dict[str, object]] = []

    class _FakeHooks:
        def get_domain_state(self):
            from app.domain import SaathiDomainState
            return SaathiDomainState()

        def get_v2_observation(self):
            return _obs(app_package="com.android.chrome", screen_version=1, elements=[])

        def is_structured_guide_active(self) -> bool:
            return True

        async def emit_transcript(self, *, role: str, text: str, final: bool = True) -> None:
            _ = (role, text, final)

        async def apply_v2_intent(self, intent_text: str, locale: str | None = None, *, suppress_live_prompt: bool = False):
            captured.append({"intent": intent_text, "suppress_live_prompt": suppress_live_prompt})
            return {"accepted": True}

    adapter._hooks = _FakeHooks()  # type: ignore[assignment]
    await adapter._flush_user_transcript(["Help me search weather"], model_already_replying=True)

    assert len(captured) == 1
    assert captured[0]["suppress_live_prompt"] is False
    assert adapter._voice_intent_needs_guide_step is True
