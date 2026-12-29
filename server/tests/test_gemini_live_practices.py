"""Gemini Live SDK & best-practices tests: defaults, session resumption toggle,
shared genai_client reuse, GoAway reconnect, thinking-mode turn deferral,
silent PCM chunk filtering, live voice switch reconnect, native async planner,
and compact screen context syncing.
"""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import time
from types import SimpleNamespace
from typing import Any

import pytest

from app.agent.auto_planner import AutoStepPlanner
from app.config import Settings
from app.gemini_adapter import GeminiLiveAdapter, VERIFIED_PRESET_VOICES
from app.narration import (
    ExpiryPolicy,
    NarrationCategory,
    NarrationPriority,
    NarrationRequest,
)
from app.protocol import ScreenObservationMessage, UiElement
from app.session import SessionController, create_adapter


_FAKE_GEMINI_KEY = "AIzaSyTESTKEY0000000000000000000000"


class _FakeLatencyTracker:
    def __init__(self) -> None:
        self.records: list[tuple[str, float]] = []

    def record(self, name: str, value: float) -> None:
        self.records.append((name, value))


class _FakeHooks:
    def __init__(self) -> None:
        self.states: list[str] = []
        self.transcripts: list[tuple[str, str, bool]] = []
        self.audio_out: list[tuple[bytes, int]] = []
        self.errors: list[tuple[str, str]] = []
        self.reconnect_calls: int = 0
        self.playback_gen: int = 0
        self.latency_tracker = _FakeLatencyTracker()

    def get_playback_gen(self) -> int:
        return self.playback_gen

    def get_state_snapshot(self) -> dict[str, object]:
        return {"screenVersion": 1}

    async def emit_state(self, status: str) -> None:
        self.states.append(status)

    async def emit_transcript(
        self, *, role: str, text: str, final: bool = True
    ) -> None:
        self.transcripts.append((role, text, final))

    async def emit_audio_out(
        self, *, pcm_24k: bytes, playback_gen: int
    ) -> None:
        self.audio_out.append((pcm_24k, playback_gen))

    async def emit_error(
        self, code: str, message: str, *, recoverable: bool = True
    ) -> None:
        _ = recoverable
        self.errors.append((code, message))

    async def reconnect_adapter(self) -> None:
        self.reconnect_calls += 1


class _FakeLiveSession:
    def __init__(self, messages: list[object]) -> None:
        self._messages = list(messages)
        self._delivered = False
        self.sent_client_content: list[dict[str, object]] = []

    async def receive(self):
        if self._delivered:
            return
        self._delivered = True
        for msg in self._messages:
            yield msg

    async def send_client_content(self, **kwargs: object) -> None:
        self.sent_client_content.append(kwargs)


class _FakeSharedGenaiClient:
    def __init__(self, messages: list[object] | None = None) -> None:
        self.connect_calls: list[dict[str, object]] = []
        self._messages = messages or []
        self.aio = SimpleNamespace(live=SimpleNamespace(connect=self._connect))

    @asynccontextmanager
    async def _connect(self, **kwargs: object):
        self.connect_calls.append(kwargs)
        yield _FakeLiveSession(self._messages)


def _make_obs(
    screen_version: int = 1,
    *,
    num_elements: int = 40,
) -> ScreenObservationMessage:
    elements = [
        UiElement(
            id=f"el_{i}",
            text=f"Button {i}",
            role="button",
            clickable=True,
            enabled=True,
            visible=True,
        )
        for i in range(num_elements)
    ]
    return ScreenObservationMessage(
        appPackage="com.example.demo",
        appLabel="DemoApp",
        screenTitle="Home",
        screenVersion=screen_version,
        timestampMs=1000 + screen_version * 100,
        viewportWidth=1080,
        viewportHeight=2400,
        elements=elements,
    )


def _make_narration_req(screen_version: int = 1) -> NarrationRequest:
    return NarrationRequest(
        session_id="sess-test",
        session_generation=1,
        task_id="task-1",
        goal_revision=1,
        screen_revision=screen_version,
        action_id=None,
        narration_id=f"nar-{screen_version}",
        playback_generation=0,
        creation_timestamp=time.monotonic() - 0.1,
        expiry_policy=ExpiryPolicy.ON_SCREEN_CHANGE,
        priority=NarrationPriority.HIGH,
        category=NarrationCategory.GUIDE_STEP,
        expected_task_state="guiding",
        text="Tap Continue.",
        locale="en-IN",
    )


# ---------------------------------------------------------------------------
# 1. Settings defaults & redacted summary
# ---------------------------------------------------------------------------


def test_settings_defaults_and_redacted_summary(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("GEMINI_LIVE_MODEL", raising=False)
    monkeypatch.delenv("ENABLE_SESSION_RESUMPTION", raising=False)
    monkeypatch.delenv("TRUST_PROXY_HEADERS", raising=False)

    cfg = Settings(_env_file=None, SAATHI_AGENT_MODE="deterministic")
    assert cfg.gemini_live_model == "gemini-live-1"
    assert cfg.enable_session_resumption is True
    assert cfg.trust_proxy_headers is True

    summary = cfg.redacted_summary()
    assert summary["enableSessionResumption"] is True
    assert summary["trustProxyHeaders"] is True
    assert summary["geminiLiveModel"] == "gemini-live-1"


# ---------------------------------------------------------------------------
# 2. session_resumption config toggle
# ---------------------------------------------------------------------------


def test_build_live_config_omits_session_resumption_when_disabled() -> None:
    disabled = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=False,
    )
    cfg_off = disabled.build_live_config("en-IN")
    assert getattr(cfg_off, "session_resumption", None) is None

    enabled = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=True,
    )
    cfg_on = enabled.build_live_config("en-IN")
    assert getattr(cfg_on, "session_resumption", None) is not None


# ---------------------------------------------------------------------------
# 3. Shared genai_client reuse & create_adapter DEFAULT_VOICE_ID
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_shared_genai_client_reused_and_default_voice_id_honored(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from google import genai

    def _forbid_client_creation(*args: object, **kwargs: object) -> None:
        raise AssertionError("genai.Client() must not be called when shared client is provided")

    monkeypatch.setattr(genai, "Client", _forbid_client_creation)

    shared_client = _FakeSharedGenaiClient()
    cfg = Settings(
        _env_file=None,
        SAATHI_AGENT_MODE="gemini_live",
        GEMINI_API_KEY=_FAKE_GEMINI_KEY,
        DEFAULT_VOICE_ID="Kore",
        ENABLE_SESSION_RESUMPTION=False,
    )
    adapter = create_adapter(cfg, genai_client=shared_client)
    assert isinstance(adapter, GeminiLiveAdapter)
    assert adapter._voice_id == "Kore"
    assert adapter._genai_client is shared_client
    assert adapter._enable_session_resumption is False

    hooks = _FakeHooks()
    adapter._hooks = hooks
    adapter._stop_event.set()
    # Flip stop_event off just for _run_loop, then stop after connect sets listening.
    adapter._stop_event.clear()

    async def _stop_on_listening(status: str) -> None:
        hooks.states.append(status)
        if status == "listening":
            adapter._stop_event.set()

    hooks.emit_state = _stop_on_listening  # type: ignore[method-assign]
    await adapter._run_loop("en-IN")

    assert len(shared_client.connect_calls) == 1
    assert shared_client.connect_calls[0]["model"] == cfg.gemini_live_model


# ---------------------------------------------------------------------------
# 4. GoAway triggers proactive graceful reconnect without gemini_live_error
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_go_away_triggers_proactive_reconnect_without_error() -> None:
    adapter = GeminiLiveAdapter(api_key=_FAKE_GEMINI_KEY)
    hooks = _FakeHooks()
    adapter._hooks = hooks

    go_away_msg = SimpleNamespace(go_away=SimpleNamespace(time_left="45s"))
    await adapter._receive_loop(_FakeLiveSession([go_away_msg]))

    if adapter._reconnect_task is not None:
        await adapter._reconnect_task

    assert hooks.reconnect_calls == 1
    assert hooks.errors == []
    assert not any(code == "gemini_live_error" for code, _ in hooks.errors)


# ---------------------------------------------------------------------------
# 5. thinking_level=LOW defers turn_complete until interaction_status=IDLE
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_thinking_low_defers_turn_complete_until_idle() -> None:
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        thinking_level="LOW",
    )
    hooks = _FakeHooks()
    adapter._hooks = hooks

    msg_in_progress = SimpleNamespace(
        server_content=SimpleNamespace(
            output_transcription=SimpleNamespace(text="Working on it"),
            model_turn=None,
            turn_complete=True,
            interaction_status="IN_PROGRESS",
            interrupted=False,
            input_transcription=None,
        )
    )
    msg_idle = SimpleNamespace(
        server_content=SimpleNamespace(
            output_transcription=SimpleNamespace(text=" now."),
            model_turn=None,
            turn_complete=True,
            interaction_status="IDLE",
            interrupted=False,
            input_transcription=None,
        )
    )

    class _TwoStepSession:
        def __init__(self) -> None:
            self._step = 0

        async def receive(self):
            if self._step == 0:
                self._step = 1
                yield msg_in_progress
                # Assert turn was NOT finalized yet before yielding IDLE.
                assert "listening" not in hooks.states
                assert not any(final for _, _, final in hooks.transcripts)
                yield msg_idle
            adapter._stop_event.set()

    await adapter._receive_loop(_TwoStepSession())

    assert "listening" in hooks.states
    final_assistant = [t for role, t, final in hooks.transcripts if role == "assistant" and final]
    assert len(final_assistant) == 1
    assert "Working on it" in final_assistant[0]


# ---------------------------------------------------------------------------
# 6. Empty & leading <= 4-byte all-zero 24 kHz PCM chunks filtered
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_silent_and_empty_pcm_chunks_filtered_before_ttfa_and_emit() -> None:
    adapter = GeminiLiveAdapter(api_key=_FAKE_GEMINI_KEY)
    hooks = _FakeHooks()
    adapter._hooks = hooks
    req = _make_narration_req()
    adapter._active_turn_narration_req = req
    adapter._active_turn_playback_gen = 0

    real_pcm = b"\x12\x34" * 160
    msg_junk = SimpleNamespace(
        server_content=SimpleNamespace(
            model_turn=SimpleNamespace(
                parts=[
                    SimpleNamespace(inline_data=SimpleNamespace(data=b"")),
                    SimpleNamespace(inline_data=SimpleNamespace(data=b"\x00\x00")),
                    SimpleNamespace(inline_data=SimpleNamespace(data=b"\x00\x00\x00\x00")),
                ]
            ),
            turn_complete=False,
            interrupted=False,
            input_transcription=None,
            output_transcription=None,
        )
    )
    msg_real = SimpleNamespace(
        server_content=SimpleNamespace(
            model_turn=SimpleNamespace(
                parts=[
                    SimpleNamespace(inline_data=SimpleNamespace(data=real_pcm)),
                ]
            ),
            turn_complete=True,
            interrupted=False,
            input_transcription=None,
            output_transcription=None,
        )
    )

    class _PcmSession:
        def __init__(self) -> None:
            self._step = 0

        async def receive(self):
            if self._step == 0:
                self._step = 1
                yield msg_junk
                assert hooks.audio_out == []
                assert "speaking" not in hooks.states
                assert hooks.latency_tracker.records == []
                yield msg_real
            adapter._stop_event.set()

    await adapter._receive_loop(_PcmSession())

    assert hooks.audio_out == [(real_pcm, 0)]
    assert "speaking" in hooks.states
    ttfa_records = [r for r in hooks.latency_tracker.records if r[0] == "obs_to_first_audio_ms"]
    assert len(ttfa_records) == 1
    assert ttfa_records[0][1] >= 0.0


# ---------------------------------------------------------------------------
# 7. on_voice_config_changed triggers reconnect for verified preset voice
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_voice_config_change_triggers_reconnect_while_running() -> None:
    voices = sorted(VERIFIED_PRESET_VOICES)
    assert len(voices) >= 2
    initial_voice, target_voice = voices[0], voices[1]

    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        voice_id=initial_voice,
    )
    hooks = _FakeHooks()
    adapter._hooks = hooks
    adapter._stop_event.clear()
    adapter._paused = False
    adapter._runner_task = asyncio.create_task(asyncio.sleep(10))

    try:
        await adapter.on_voice_config_changed(target_voice, 1.0)
        assert adapter._voice_id == target_voice
        assert adapter._reconnect_task is not None
        await adapter._reconnect_task
        assert hooks.reconnect_calls == 1
    finally:
        adapter._runner_task.cancel()
        try:
            await adapter._runner_task
        except asyncio.CancelledError:
            pass


# ---------------------------------------------------------------------------
# 8. AutoStepPlanner native async via client.aio.models.generate_content
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_auto_step_planner_async_methods_use_aio_client() -> None:
    calls: list[dict[str, Any]] = []
    plan_json = json.dumps(
        {
            "subgoals_done": [],
            "remaining_subgoals": ["Tap Button 0"],
            "action": "tap",
            "target_element_id": "el_0",
            "cue_label": "Tap",
            "spoken_narration": "Tap Button 0.",
            "evidence": ["el_0 visible"],
        }
    )

    async def _async_generate_content(**kwargs: Any) -> object:
        calls.append(kwargs)
        return SimpleNamespace(text=plan_json)

    def _forbid_sync_generate_content(**kwargs: Any) -> object:
        raise AssertionError("Sync client.models.generate_content must not be called")

    fake_client = SimpleNamespace(
        aio=SimpleNamespace(
            models=SimpleNamespace(generate_content=_async_generate_content)
        ),
        models=SimpleNamespace(generate_content=_forbid_sync_generate_content),
    )

    planner = AutoStepPlanner(
        api_key=_FAKE_GEMINI_KEY,
        model_id="gemini-helium",
        thinking_level="LOW",
        genai_client=fake_client,
    )
    obs = _make_obs(1, num_elements=3)

    step_auto = await planner.aplan_next_step(
        obs=obs,
        goal="Open Button 0",
        locale="en-IN",
        action_history=[],
        subgoals_done=[],
        remaining_subgoals=[],
    )
    assert step_auto.action == "tap"
    assert step_auto.target_element_id == "el_0"

    step_guide = await planner.aplan_guide_step(
        obs=obs,
        goal="Guide me to Button 0",
        locale="en-IN",
        action_history=[],
        subgoals_done=[],
        remaining_subgoals=[],
    )
    assert step_guide.action == "tap"
    assert step_guide.target_element_id == "el_0"
    assert len(calls) == 2


# ---------------------------------------------------------------------------
# 9. _sync_live_screen_context sends compact=True when structured planner active
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_sync_live_screen_context_sends_compact_when_planner_active() -> None:
    recorded_calls: list[tuple[ScreenObservationMessage, bool]] = []

    class _CompactAwareAdapter:
        mode = "gemini_live"

        async def on_v2_screen_context(
            self, obs: ScreenObservationMessage, *, compact: bool = False
        ) -> None:
            recorded_calls.append((obs, compact))

        async def close(self) -> None:
            pass

        async def stop(self) -> None:
            pass

    async def _noop_json(payload: dict[str, object]) -> None:
        pass

    async def _noop_bytes(payload: bytes) -> None:
        pass

    adapter = _CompactAwareAdapter()
    ctrl = SessionController(
        settings=Settings(
            _env_file=None,
            SAATHI_AGENT_MODE="gemini_live",
            GEMINI_API_KEY=_FAKE_GEMINI_KEY,
            ALLOW_AUTO_MODE=True,
        ),
        send_json=_noop_json,
        send_bytes=_noop_bytes,
        adapter=adapter,  # type: ignore[arg-type]
        auto_planner=object(),
    )
    try:
        ctrl.execution_mode = "auto"
        obs = _make_obs(1, num_elements=40)
        await ctrl._sync_live_screen_context(obs)
        assert len(recorded_calls) == 1
        assert recorded_calls[0][1] is True

        # Also verify GeminiLiveAdapter.on_v2_screen_context(compact=True) omits elements JSON.
        live_adapter = GeminiLiveAdapter(api_key=_FAKE_GEMINI_KEY)
        live_adapter._stop_event.clear()
        live_adapter._paused = False
        await live_adapter.on_v2_screen_context(obs, compact=True)
        queued_text, turn_complete = live_adapter._text_queue.get_nowait()
        assert turn_complete is False
        assert queued_text.startswith("[SCREEN_CONTEXT_V2] ")
        payload = json.loads(queued_text[len("[SCREEN_CONTEXT_V2] ") :])
        assert "elements" not in payload
        assert payload["elementCount"] == 40
    finally:
        await ctrl.close()


# ---------------------------------------------------------------------------
# 10. Mode switching, voice config, language dedupe & reconnect greeting guards
# ---------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_mode_switch_does_not_reinject_prompts_with_structured_planners() -> None:
    from app.protocol import ExecutionModeMessage, TaskIntentMessage

    sent_json: list[dict[str, object]] = []

    async def _send_json(payload: dict[str, object]) -> None:
        sent_json.append(payload)

    async def _send_bytes(payload: bytes) -> None:
        _ = payload

    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        tool_profile="generic_v2",
    )
    ctrl = SessionController(
        settings=Settings(
            _env_file=None,
            SAATHI_AGENT_MODE="gemini_live",
            GEMINI_API_KEY=_FAKE_GEMINI_KEY,
            ALLOW_AUTO_MODE=True,
        ),
        send_json=_send_json,
        send_bytes=_send_bytes,
        adapter=adapter,  # type: ignore[arg-type]
        auto_planner=object(),
    )
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    adapter._paused = False
    try:
        # Duplicate initial guide message is a no-op
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
        assert adapter._text_queue.empty()

        # Switching guide -> auto with structured planner active emits no prompt
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        assert ctrl.execution_mode == "auto"
        assert adapter._text_queue.empty()

        # Switching auto -> guide after a completed task does not trigger handoff or prompt
        ctrl.latest_intent = TaskIntentMessage(
            intentText="Open Clock",
            locale="en-IN",
            screenVersion=1,
            goalRev=1,
        )
        ctrl.domain.goal_rev = 1
        ctrl._v2_completed_once = True
        ctrl._last_completed_goal_rev = 1
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="guide"))
        assert ctrl.execution_mode == "guide"
        assert adapter._text_queue.empty()

        # Switching back auto -> guide again still emits zero greeting/language/mode prompts
        await ctrl._handle_execution_mode(ExecutionModeMessage(executionMode="auto"))
        assert adapter._text_queue.empty()
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_apply_language_change_noop_when_already_locked() -> None:
    sent_json: list[dict[str, object]] = []

    async def _send_json(payload: dict[str, object]) -> None:
        sent_json.append(payload)

    async def _send_bytes(payload: bytes) -> None:
        _ = payload

    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        tool_profile="generic_v2",
    )
    ctrl = SessionController(
        settings=Settings(
            _env_file=None,
            SAATHI_AGENT_MODE="gemini_live",
            GEMINI_API_KEY=_FAKE_GEMINI_KEY,
            ALLOW_AUTO_MODE=True,
        ),
        send_json=_send_json,
        send_bytes=_send_bytes,
        adapter=adapter,  # type: ignore[arg-type]
    )
    adapter._hooks = ctrl  # type: ignore[assignment]
    adapter._stop_event.clear()
    try:
        await ctrl.apply_language_change("hi-IN", source="manual")
        assert ctrl.domain.locale == "hi-IN"
        assert ctrl._explicit_locale == "hi-IN"
        queued_text, _ = adapter._text_queue.get_nowait()
        assert "[reply_language locale=hi-IN" in queued_text

        # Repeating the same locked locale must be a no-op
        sent_json.clear()
        await ctrl.apply_language_change("hi-IN", source="manual")
        assert adapter._text_queue.empty()
        assert sent_json == []

        # Switching to a genuinely different locale still emits confirmation
        await ctrl.apply_language_change("te-IN", source="manual")
        assert ctrl.domain.locale == "te-IN"
        queued_text2, _ = adapter._text_queue.get_nowait()
        assert "[reply_language locale=te-IN" in queued_text2
    finally:
        await ctrl.close()


@pytest.mark.asyncio
async def test_voice_config_unchanged_enqueues_nothing() -> None:
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        voice_id="Fola",
        speech_rate=1.0,
    )
    adapter._hooks = object()  # type: ignore[assignment]
    adapter._stop_event.clear()
    adapter._paused = False

    await adapter.on_voice_config_changed("Fola", 1.0)
    assert adapter._text_queue.empty()


@pytest.mark.asyncio
async def test_reconnect_skips_session_started_greeting() -> None:
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        voice_id="Fola",
        speech_rate=1.0,
    )
    adapter._hooks = _FakeHooks()
    run_loop_calls: list[tuple[str, bool]] = []

    async def _fake_run_loop(locale: str, *, send_greeting: bool = True) -> None:
        run_loop_calls.append((locale, send_greeting))

    adapter._run_loop = _fake_run_loop  # type: ignore[method-assign]
    await adapter.reconnect({"locale": "hi-IN", "reason": "go_away"})
    assert adapter._runner_task is not None
    await adapter._runner_task
    assert run_loop_calls == [("hi-IN", False)]


# ---------------------------------------------------------------------------
# 11. Inactivity close (WS 1008 / 409 ABORTED) bounded single resume
# ---------------------------------------------------------------------------


class _FakeCloseError(Exception):
    def __init__(
        self,
        message: str,
        *,
        code: int | None = None,
        status_code: int | None = None,
        status: str | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.status = status


class _RaisingLiveSession:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc

    async def receive(self):
        raise self._exc
        yield  # pragma: no cover

    async def send_client_content(self, **kwargs: object) -> None:
        _ = kwargs


class _RaisingSharedGenaiClient:
    def __init__(self, exc: BaseException) -> None:
        self._exc = exc
        self.aio = SimpleNamespace(live=SimpleNamespace(connect=self._connect))

    @asynccontextmanager
    async def _connect(self, **kwargs: object):
        _ = kwargs
        yield _RaisingLiveSession(self._exc)


@pytest.mark.asyncio
async def test_inactivity_1008_with_handle_triggers_single_bounded_reconnect() -> None:
    exc_1008 = _FakeCloseError(
        "received 1008 (policy violation): Operation aborted due to inactivity",
        code=1008,
    )
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=True,
        genai_client=_RaisingSharedGenaiClient(exc_1008),
    )
    adapter._resumption_handle = "resume-handle-abc"
    hooks = _FakeHooks()
    adapter._hooks = hooks
    adapter._stop_event.clear()

    await adapter._run_loop("en-IN", send_greeting=False)
    if adapter._reconnect_task is not None:
        await adapter._reconnect_task

    assert adapter._inactivity_reconnect_attempts == 1
    assert hooks.reconnect_calls == 1
    assert hooks.errors == []
    assert "disconnected" not in hooks.states


@pytest.mark.asyncio
async def test_consecutive_1008_does_not_loop_and_emits_error() -> None:
    exc_1008 = _FakeCloseError(
        "received 1008 (policy violation): aborted",
        code=1008,
    )
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=True,
        genai_client=_RaisingSharedGenaiClient(exc_1008),
    )
    adapter._resumption_handle = "resume-handle-abc"
    hooks = _FakeHooks()
    adapter._hooks = hooks
    adapter._stop_event.clear()

    # First 1008 schedules one proactive reconnect without error.
    await adapter._run_loop("en-IN", send_greeting=False)
    if adapter._reconnect_task is not None:
        await adapter._reconnect_task
    assert hooks.reconnect_calls == 1
    assert hooks.errors == []

    # Second consecutive 1008 before valid traffic must NOT reconnect again.
    await adapter._run_loop("en-IN", send_greeting=False)
    assert adapter._reconnect_task is None
    assert hooks.reconnect_calls == 1
    assert len(hooks.errors) == 1
    assert hooks.errors[0][0] == "gemini_live_error"
    assert "disconnected" in hooks.states


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("handle", "enable_resumption", "exc"),
    [
        (None, True, _FakeCloseError("1008 policy violation", code=1008)),
        ("   ", True, _FakeCloseError("1008 policy violation", code=1008)),
        ("handle-1", False, _FakeCloseError("1008 policy violation", code=1008)),
        ("handle-1", True, _FakeCloseError("1007 invalid argument", code=1007)),
        ("handle-1", True, _FakeCloseError("403 permission_denied", status_code=403)),
        ("handle-1", True, _FakeCloseError("429 quota exceeded", status_code=429)),
        (
            "handle-1",
            True,
            _FakeCloseError("1008 API key not valid", code=1008),
        ),
        (
            "handle-1",
            True,
            _FakeCloseError("1008 unauthenticated", code=1008),
        ),
        (
            "handle-1",
            True,
            _FakeCloseError("400 INVALID_ARGUMENT", status_code=400),
        ),
        (
            "handle-1",
            True,
            _FakeCloseError("401 UNAUTHENTICATED", status_code=401),
        ),
    ],
)
async def test_non_resumable_or_auth_errors_emit_error_immediately(
    handle: str | None,
    enable_resumption: bool,
    exc: BaseException,
) -> None:
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=enable_resumption,
        genai_client=_RaisingSharedGenaiClient(exc),
    )
    adapter._resumption_handle = handle
    hooks = _FakeHooks()
    adapter._hooks = hooks
    adapter._stop_event.clear()

    await adapter._run_loop("en-IN", send_greeting=False)

    assert adapter._reconnect_task is None
    assert hooks.reconnect_calls == 0
    assert adapter._inactivity_reconnect_attempts == 0
    assert len(hooks.errors) == 1
    assert hooks.errors[0][0] == "gemini_live_error"
    assert "disconnected" in hooks.states


@pytest.mark.asyncio
async def test_valid_server_content_resets_inactivity_reconnect_attempts() -> None:
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=True,
    )
    adapter._resumption_handle = "resume-handle-abc"
    adapter._inactivity_reconnect_attempts = 1
    hooks = _FakeHooks()
    adapter._hooks = hooks

    msg = SimpleNamespace(
        server_content=SimpleNamespace(
            output_transcription=SimpleNamespace(text="Still here."),
            model_turn=None,
            turn_complete=True,
            interrupted=False,
            input_transcription=None,
        )
    )
    await adapter._receive_loop(_FakeLiveSession([msg]))

    assert adapter._inactivity_reconnect_attempts == 0

    # Tool calls also reset the counter.
    adapter._inactivity_reconnect_attempts = 1
    tool_msg = SimpleNamespace(tool_call=SimpleNamespace(function_calls=[]))
    await adapter._receive_loop(_FakeLiveSession([tool_msg]))

    assert adapter._inactivity_reconnect_attempts == 0


def test_is_resumable_inactivity_close_accepts_409_aborted() -> None:
    adapter = GeminiLiveAdapter(
        api_key=_FAKE_GEMINI_KEY,
        enable_session_resumption=True,
    )
    adapter._resumption_handle = "resume-handle-xyz"
    adapter._stop_event.clear()

    assert adapter._is_resumable_inactivity_close(
        _FakeCloseError("409 ABORTED", status_code=409, status="ABORTED")
    )
    assert adapter._is_resumable_inactivity_close(
        _FakeCloseError("Operation closed due to inactivity timeout")
    )
    adapter._stop_event.set()
    assert not adapter._is_resumable_inactivity_close(
        _FakeCloseError("received 1008", code=1008)
    )


@pytest.mark.asyncio
async def test_auto_mode_dispatches_open_app_from_saathi_foreground_screen() -> None:
    from app.agent.auto_planner import AutoPlanStep

    sent_json: list[dict[str, object]] = []

    async def _send_json(payload: dict[str, object]) -> None:
        sent_json.append(payload)

    async def _send_bytes(payload: bytes) -> None:
        _ = payload

    class _OpenMapsPlanner:
        async def aplan_next_step(self, **_kwargs: object) -> AutoPlanStep:
            return AutoPlanStep(
                subgoals_done=[],
                remaining_subgoals=["Open Maps", "Find Charminar"],
                action="open_app",
                app_name="Maps",
                cue_label="Opening Maps",
                spoken_narration="Opening Google Maps.",
            )

    ctrl = SessionController(
        settings=Settings(
            _env_file=None,
            SAATHI_AGENT_MODE="gemini_live",
            GEMINI_API_KEY=_FAKE_GEMINI_KEY,
            ALLOW_AUTO_MODE=True,
        ),
        send_json=_send_json,
        send_bytes=_send_bytes,
        auto_planner=_OpenMapsPlanner(),
    )
    try:
        ctrl.execution_mode = "auto"
        ctrl.latest_v2_obs = ScreenObservationMessage(
            appPackage="com.saathi.app",
            appLabel="Saathi",
            screenTitle="SkyLive",
            screenVersion=1,
            timestampMs=1_700_000_000_000,
            viewportWidth=1080,
            viewportHeight=2400,
            elements=[
                UiElement(
                    id="el_1",
                    resourceId="liveModeToggleButton",
                    text="Auto Mode",
                    role="button",
                    clickable=True,
                    enabled=True,
                    visible=True,
                    boundsNorm=[0.55, 0.04, 0.85, 0.08],
                )
            ],
        )
        res = await ctrl.apply_v2_intent("Open Maps and find Charminar")
        assert res["accepted"] is True
        assert res["hasObservation"] is True
        actions = [m for m in sent_json if m.get("type") == "perform_action"]
        assert len(actions) == 1
        assert actions[0]["action"] == "open_app"
        assert actions[0]["appName"] == "Maps"
    finally:
        await ctrl.close()


