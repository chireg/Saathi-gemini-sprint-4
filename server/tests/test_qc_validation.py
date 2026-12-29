"""Senior QC vertical-slice, cross-platform parity, and settings-side-effect tests.

Covers the exact gaps identified in the post-mortem:
1. Real Android/OnePlus Settings payload containing "Password & security" and
   "Passwords & accounts" must NOT be rejected or falsely trigger PRIVACY_RESTRICTED.
2. Actual credentials ("Enter password", "my password is", OTP, CVV, AIza..., emails,
   phones, banking packages) MUST still be strictly blocked.
3. Cross-platform contract parity between Python (protocol.py), Android
   (ProtocolModels.kt), and Web (protocol.ts) for v2 types, 14 SessionPhase states,
   13 ElementRole values, and 4 voice preset IDs.
4. Side-effect verification: voice_config actually mutates GeminiLiveAdapter's
   LiveConnectConfig speech_config & pacing directive (not merely storing a field).
5. Highlight rendering handshake (both rendered=True and rendered=False) plus
   screen-switch clear_highlight emission.
6. Local .env hygiene check (never printing secret values).
"""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
from pathlib import Path

import pytest

from app.config import Settings
from app.gemini_adapter import GeminiLiveAdapter
from app.protocol import parse_client_message
from app.session import SessionController


REPO_ROOT = Path(__file__).resolve().parents[2]


class _Recorder:
    def __init__(self) -> None:
        self.frames: list[dict[str, object]] = []

    async def send_json(self, payload: dict[str, object]) -> None:
        self.frames.append(payload)

    async def send_bytes(self, payload: bytes) -> None:
        _ = payload

    def of_type(self, frame_type: str) -> list[dict[str, object]]:
        return [f for f in self.frames if f.get("type") == frame_type]


async def _wait_for(predicate, timeout: float = 2.0) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(0.01)
    raise AssertionError("Timed out waiting for condition")


def test_cross_platform_contract_parity() -> None:
    py_proto = (REPO_ROOT / "server/app/protocol.py").read_text(encoding="utf-8")
    kt_proto = (
        REPO_ROOT
        / "android/app/src/main/java/com/saathi/app/protocol/ProtocolModels.kt"
    ).read_text(encoding="utf-8")
    ts_proto = (REPO_ROOT / "web/src/protocol.ts").read_text(encoding="utf-8")
    py_sm = (REPO_ROOT / "server/app/state_machine.py").read_text(encoding="utf-8")

    expected_phases = {
        "IDLE", "INITIALIZING", "CONNECTING", "CONNECTED", "LISTENING",
        "PROCESSING", "SPEAKING", "WAITING_FOR_USER", "RECONNECTING",
        "OFFLINE", "PAUSED", "PRIVACY_RESTRICTED", "FAILED", "TERMINATED",
    }
    for phase in expected_phases:
        assert f'"{phase}"' in py_sm, f"Missing phase {phase} in state_machine.py"
        assert f'"{phase}"' in kt_proto, f"Missing phase {phase} in ProtocolModels.kt"
        assert f'"{phase}"' in ts_proto, f"Missing phase {phase} in web/src/protocol.ts"

    expected_roles = {
        "button", "switch", "checkbox", "tab", "text_field", "list_item",
        "slider", "link", "dialog", "menu", "heading", "icon", "other",
    }
    for role in expected_roles:
        assert f'"{role}"' in py_proto, f"Missing role {role} in protocol.py"
        assert f'"{role}"' in kt_proto, f"Missing role {role} in ProtocolModels.kt"
        assert f'"{role}"' in ts_proto, f"Missing role {role} in web/src/protocol.ts"

    expected_v2_types = {
        "screen_observation", "task_intent", "privacy_state", "voice_config",
        "execution_mode", "action_result", "perform_action", "audio_end",
        "session_state", "typed_error", "agent_guidance", "task_completed",
    }
    for mtype in expected_v2_types:
        assert f'"{mtype}"' in py_proto, f"Missing type {mtype} in protocol.py"
        assert f'"{mtype}"' in kt_proto, f"Missing type {mtype} in ProtocolModels.kt"
        assert f'"{mtype}"' in ts_proto, f"Missing type {mtype} in web/src/protocol.ts"

    kt_helpers = (
        REPO_ROOT / "android/app/src/main/java/com/saathi/app/ui/AccessibilityHelpers.kt"
    ).read_text(encoding="utf-8")
    ts_audio = (REPO_ROOT / "web/src/audio/audioPipeline.ts").read_text(encoding="utf-8")
    for voice in ("Fola", "Kavi", "Meera", "Aarav"):
        assert f'"{voice}"' in kt_helpers, f"Missing voice {voice} in Android VoiceCatalog"
        assert voice in ts_audio, f"Missing voice {voice} in Web audioPipeline.ts"


def test_protocol_allows_settings_menu_labels_but_blocks_real_credentials() -> None:
    safe_obs = {
        "type": "screen_observation",
        "appPackage": "com.android.settings",
        "appLabel": "Settings",
        "screenTitle": "Settings",
        "screenVersion": 1,
        "timestampMs": 1000,
        "viewportWidth": 1080,
        "viewportHeight": 2400,
        "orientation": "portrait",
        "elements": [
            {"id": "el_1", "text": "Search settings", "role": "text_field", "clickable": True},
            {"id": "el_2", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": False},
            {"id": "el_3", "text": "Password & security", "role": "list_item", "clickable": True},
            {"id": "el_4", "text": "Passwords & accounts", "role": "list_item", "clickable": True},
        ],
        "sensitiveDetected": False,
    }
    parsed = parse_client_message(json.dumps(safe_obs))
    assert parsed.appPackage == "com.android.settings"
    assert len(parsed.elements) == 4

    forbidden_texts = [
        "Enter password",
        "Confirm password",
        "password=hunter2",
        "my password is secret",
        "Enter OTP 482910",
        "CVV code",
        "AIzaSyFakeKey1234567890",
        "api_key=abc123",
        "user@example.com",
        "+91 98765 43210",
    ]
    for bad in forbidden_texts:
        payload = dict(safe_obs)
        payload["elements"] = [{"id": "el_bad", "text": bad, "role": "other"}]
        with pytest.raises(Exception, match="disallowed|private|sensitive|credential|secret"):
            parse_client_message(json.dumps(payload))


async def test_android_settings_vertical_slice_rendered_true_and_false_and_clear() -> None:
    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "start",
                "clientKind": "android_clock",
                "locale": "en-IN",
                "micAvailable": True,
                "mode": "deterministic",
            })
        )
        await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

        settings_obs = {
            "type": "screen_observation",
            "appPackage": "com.android.settings",
            "appLabel": "Settings",
            "screenTitle": "Settings",
            "screenVersion": 1,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "orientation": "portrait",
            "elements": [
                {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": False, "enabled": True, "visible": True},
                {"id": "el_pw_menu", "text": "Password & security", "role": "list_item", "clickable": True, "enabled": True, "visible": True},
            ],
            "sensitiveDetected": False,
        }
        await ctrl.handle_raw_text(json.dumps(settings_obs))
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Bluetooth",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        await _wait_for(lambda: len(tx.of_type("highlight")) == 1)
        hl1 = tx.of_type("highlight")[0]
        assert hl1["controlId"] == "el_bt"
        assert ctrl.privacy_active is False

        # Reply rendered=True -> guidance must report highlightRendered=True
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "highlight_result",
                "requestId": hl1["requestId"],
                "controlId": hl1["controlId"],
                "screenRev": hl1["screenRev"],
                "goalRev": hl1["goalRev"],
                "guidanceRev": hl1["guidanceRev"],
                "rendered": True,
            })
        )
        await _wait_for(lambda: len(tx.of_type("agent_guidance")) == 1)
        assert tx.of_type("agent_guidance")[0]["highlightRendered"] is True

        # Switch screen -> must emit clear_highlight and verify rendered=False propagates honestly
        settings_obs_2 = dict(settings_obs, screenVersion=2, timestampMs=2000)
        await ctrl.handle_raw_text(json.dumps(settings_obs_2))
        await _wait_for(
            lambda: any(c["reason"] == "screen_change" for c in tx.of_type("clear_highlight"))
        )
        await _wait_for(lambda: len(tx.of_type("highlight")) == 2)
        hl2 = tx.of_type("highlight")[1]
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "highlight_result",
                "requestId": hl2["requestId"],
                "controlId": hl2["controlId"],
                "screenRev": hl2["screenRev"],
                "goalRev": hl2["goalRev"],
                "guidanceRev": hl2["guidanceRev"],
                "rendered": False,
                "reason": "bounds_offscreen",
            })
        )
        await _wait_for(lambda: len(tx.of_type("agent_guidance")) == 2)
        assert tx.of_type("agent_guidance")[1]["highlightRendered"] is False

        # Genuine banking screen -> must hard-lock PRIVACY_RESTRICTED and clear highlights
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "screen_observation",
                "appPackage": "com.google.android.apps.nbu.paisa.user",
                "screenVersion": 3,
                "timestampMs": 3000,
                "viewportWidth": 1080,
                "viewportHeight": 2400,
                "elements": [],
                "sensitiveDetected": True,
            })
        )
        await _wait_for(lambda: ctrl.privacy_active is True)
        await _wait_for(
            lambda: any(s["phase"] == "PRIVACY_RESTRICTED" for s in tx.of_type("session_state"))
        )
    finally:
        await ctrl.close()


def test_voice_config_mutates_gemini_live_config_side_effects() -> None:
    adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
        voice_id="Fola",
        speech_rate=0.75,
    )
    cfg_slow = adapter.build_live_config("en-IN")
    sys_slow = cfg_slow.system_instruction.parts[0].text
    assert "slow" in sys_slow.lower()
    assert cfg_slow.speech_config.voice_config.prebuilt_voice_config.voice_name == "Fola"

    adapter._voice_id = "Kore"
    adapter._speech_rate = 1.30
    cfg_fast = adapter.build_live_config("hi-IN")
    sys_fast = cfg_fast.system_instruction.parts[0].text
    assert "brisk" in sys_fast.lower() or "fast" in sys_fast.lower() or "quick" in sys_fast.lower()
    assert cfg_fast.speech_config.voice_config.prebuilt_voice_config.voice_name == "Kore"


def test_env_hygiene_without_exposing_secrets() -> None:
    env_path = REPO_ROOT / ".env"
    if not env_path.is_file():
        pytest.skip(".env not present")
    mode = stat.S_IMODE(os.stat(env_path).st_mode)
    assert mode == 0o600, f".env permissions must be 0600, got {oct(mode)}"

    bad_whitespace: list[str] = []
    kv: dict[str, str] = {}
    for line in env_path.read_text(encoding="utf-8").splitlines():
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        if v != v.strip():
            bad_whitespace.append(k)
        kv[k] = v.strip()

    assert not bad_whitespace, f"Leading/trailing whitespace on .env keys: {bad_whitespace}"
    assert kv.get("ALLOW_FIXTURE_MODE", "false").lower() == "false"
    assert re.match(r"^(auto|gemini_live|deterministic)$", kv.get("SAATHI_AGENT_MODE", ""))


async def test_task_completion_clears_intent_and_stops_looping() -> None:
    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "start",
                "clientKind": "android_clock",
                "locale": "en-IN",
                "micAvailable": True,
                "mode": "deterministic",
            })
        )
        await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Bluetooth",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        done_obs = {
            "type": "screen_observation",
            "appPackage": "com.android.settings",
            "appLabel": "Settings",
            "screenTitle": "Bluetooth",
            "screenVersion": 1,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "orientation": "portrait",
            "elements": [
                {
                    "id": "el_bt",
                    "text": "Bluetooth",
                    "role": "switch",
                    "clickable": True,
                    "checkable": True,
                    "checked": True,
                    "enabled": True,
                    "visible": True,
                },
            ],
            "sensitiveDetected": False,
        }
        await ctrl.handle_raw_text(json.dumps(done_obs))
        await _wait_for(lambda: len(tx.of_type("task_completed")) == 1)
        assert ctrl.latest_intent is None
        guidance_count = len(tx.of_type("agent_guidance"))
        highlight_count = len(tx.of_type("highlight"))

        # Subsequent passive screen observations MUST NOT loop on the completed task.
        await ctrl.handle_raw_text(json.dumps(dict(done_obs, screenVersion=2, timestampMs=2000)))
        await ctrl.handle_raw_text(json.dumps(dict(done_obs, screenVersion=3, timestampMs=3000)))
        await asyncio.sleep(0.15)
        assert len(tx.of_type("agent_guidance")) == guidance_count
        assert len(tx.of_type("highlight")) == highlight_count
        assert len(tx.of_type("task_completed")) == 1
    finally:
        await ctrl.close()


async def test_repeat_and_second_task_sync_goal_rev_and_reemit_highlight() -> None:
    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "start",
                "clientKind": "android_clock",
                "locale": "en-IN",
                "micAvailable": True,
                "mode": "deterministic",
            })
        )
        await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

        obs_done = {
            "type": "screen_observation",
            "appPackage": "com.android.settings",
            "appLabel": "Settings",
            "screenTitle": "Settings",
            "screenVersion": 1,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "orientation": "portrait",
            "elements": [
                {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": True, "enabled": True, "visible": True},
                {"id": "el_wifi", "text": "Wi-Fi", "role": "switch", "clickable": True, "checkable": True, "checked": False, "enabled": True, "visible": True},
            ],
            "sensitiveDetected": False,
        }
        await ctrl.handle_raw_text(json.dumps(obs_done))
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Bluetooth",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        await _wait_for(lambda: len(tx.of_type("task_completed")) == 1)

        # Start 2nd task with goalRev=2 -> highlight MUST carry goalRev=2!
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Wi-Fi",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 2,
            })
        )
        await _wait_for(lambda: len(tx.of_type("highlight")) == 1)
        hl1 = tx.of_type("highlight")[0]
        assert hl1["controlId"] == "el_wifi"
        assert hl1["goalRev"] == 2
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "highlight_result",
                "requestId": hl1["requestId"],
                "controlId": hl1["controlId"],
                "screenRev": hl1["screenRev"],
                "goalRev": hl1["goalRev"],
                "guidanceRev": hl1["guidanceRev"],
                "rendered": True,
            })
        )
        await _wait_for(lambda: len(tx.of_type("agent_guidance")) == 2)

        # RepeatMessage in v2 mode must re-emit highlight at current screenVersion + guidance.
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "repeat",
                "screenRev": 1,
                "goalRev": 2,
                "guidanceRev": hl1["guidanceRev"],
            })
        )
        await _wait_for(lambda: len(tx.of_type("highlight")) == 2)
        hl2 = tx.of_type("highlight")[1]
        assert hl2["controlId"] == "el_wifi"
        assert hl2["screenRev"] == 1
        assert hl2["goalRev"] == 2
    finally:
        await ctrl.close()


async def test_minor_screen_version_drift_rebinds_or_rejects_on_nav() -> None:
    from app.protocol import ScreenObservationMessage

    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        obs_v5 = ScreenObservationMessage.model_validate({
            "type": "screen_observation",
            "appPackage": "com.android.settings",
            "screenVersion": 5,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "enabled": True, "visible": True},
            ],
        })
        obs_v6 = ScreenObservationMessage.model_validate({
            "type": "screen_observation",
            "appPackage": "com.android.settings",
            "screenVersion": 6,
            "timestampMs": 1500,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_header", "text": "Connections", "role": "heading", "enabled": True, "visible": True},
                {"id": "el_bt_new", "text": "Bluetooth", "role": "switch", "clickable": True, "enabled": True, "visible": True},
            ],
        })
        ctrl.latest_v2_obs = obs_v6

        async def _auto_ack() -> None:
            await _wait_for(lambda: len(tx.of_type("highlight")) == 1)
            hl = tx.of_type("highlight")[0]
            assert hl["controlId"] == "el_bt_new"
            assert hl["screenRev"] == 6
            await ctrl.handle_raw_text(
                json.dumps({
                    "type": "highlight_result",
                    "requestId": hl["requestId"],
                    "controlId": hl["controlId"],
                    "screenRev": hl["screenRev"],
                    "goalRev": hl["goalRev"],
                    "guidanceRev": hl["guidanceRev"],
                    "rendered": True,
                })
            )

        ack_task = asyncio.create_task(_auto_ack())
        outcome = await ctrl.request_v2_highlight(
            element_id="el_bt",
            screen_version=5,
            guidance_rev=1,
            cue_label="Bluetooth",
            source_obs=obs_v5,
        )
        await ack_task
        assert outcome.rendered is True

        # Different app / screen -> must reject as stale_screen_version.
        obs_other_app = ScreenObservationMessage.model_validate({
            "type": "screen_observation",
            "appPackage": "com.google.android.apps.photos",
            "screenVersion": 6,
            "timestampMs": 2000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_share", "text": "Share", "role": "button", "clickable": True, "enabled": True, "visible": True},
            ],
        })
        ctrl.latest_v2_obs = obs_other_app
        rejected = await ctrl.request_v2_highlight(
            element_id="el_bt",
            screen_version=5,
            guidance_rev=2,
            cue_label="Bluetooth",
            source_obs=obs_v5,
        )
        assert rejected.rendered is False
        assert rejected.reason == "stale_screen_version"
    finally:
        await ctrl.close()


async def test_no_playback_gen_bump_and_observation_coalescing() -> None:
    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        # Coalescing test: pause worker by not calling start, enqueue 4 screen obs, verify only latest remains.
        ctrl._v2_active = True
        for ver in (1, 2, 3, 4):
            await ctrl.handle_raw_text(
                json.dumps({
                    "type": "screen_observation",
                    "appPackage": "com.android.settings",
                    "screenVersion": ver,
                    "timestampMs": 1000 + ver * 100,
                    "viewportWidth": 1080,
                    "viewportHeight": 2400,
                    "elements": [
                        {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": False, "enabled": True, "visible": True},
                    ],
                })
            )
        # Queue must hold at most 1 ScreenObservationMessage (the latest)
        await _wait_for(lambda: ctrl.latest_v2_obs is not None and ctrl.latest_v2_obs.screenVersion == 4)

        # Guidance step MUST NOT bump playback_gen.
        initial_gen = ctrl.playback_gen
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Bluetooth",
                "locale": "en-IN",
                "screenVersion": 4,
                "goalRev": 1,
            })
        )
        await _wait_for(lambda: len(tx.of_type("highlight")) == 1)
        assert ctrl.playback_gen == initial_gen
    finally:
        await ctrl.close()


async def test_gemini_live_defers_v2_guidance_while_model_speaking() -> None:
    from types import SimpleNamespace

    adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    adapter._model_speaking = True
    guidance = SimpleNamespace(
        spokenInstruction="Tap Bluetooth.",
        cueLabel="Bluetooth",
        recommendedAction="Tap the highlighted control",
        targetElementId="el_bt",
        safetyClassification="safe",
        screenVersion=2,
        guidanceRev=1,
        highlightRendered=True,
    )
    await adapter.on_v2_guidance(guidance, "en-IN", completed=False)
    assert adapter._text_queue.empty(), "Must defer while model is speaking"
    assert adapter._pending_v2_guidance is not None
    assert "VERIFIED_GUIDANCE_V2" in adapter._pending_v2_guidance

    # Completion replaces older pending prompt (latest-wins).
    done_guidance = SimpleNamespace(
        spokenInstruction="Bluetooth is now turned on.",
        cueLabel=None,
        recommendedAction="Task verified complete",
        targetElementId=None,
        safetyClassification="safe",
        screenVersion=3,
        guidanceRev=2,
        highlightRendered=False,
    )
    await adapter.on_v2_guidance(done_guidance, "en-IN", completed=True)
    assert adapter._text_queue.empty()
    assert "verified complete" in (adapter._pending_v2_guidance or "").lower()

    # When not speaking, enqueues immediately.
    adapter._model_speaking = False
    adapter._pending_v2_guidance = None
    await adapter.on_v2_guidance(guidance, "en-IN", completed=False)
    assert not adapter._text_queue.empty()
    enqueued_text, turn_complete = adapter._text_queue.get_nowait()
    assert turn_complete is True
    assert "Tap Bluetooth" in enqueued_text


async def test_live_session_routes_local_only_and_hands_off_to_gemini_live() -> None:
    from unittest.mock import AsyncMock

    tx = _Recorder()

    class FakeLiveAdapter:
        mode = "gemini_live"
        model_id = "gemini-4-live"
        fixture_mode = False
        on_v2_screen_context = AsyncMock()
        on_v2_guidance = AsyncMock()
        on_v2_live_turn = AsyncMock()
        on_voice_config_changed = AsyncMock()
        on_language_changed = AsyncMock()
        start = AsyncMock()
        stop = AsyncMock()

    adapter = FakeLiveAdapter()
    settings = Settings(
        SAATHI_AGENT_MODE="auto",
        GEMINI_API_KEY="unit-test-fake-key-value",
        PRIMARY_AGENT_MODEL="gemini-helium",
        OPTIONAL_TIEBREAKER_MODEL="gemini-4-neon",
        GEMINI_LIVE_MODEL="gemini-4-live",
    )
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,  # type: ignore[arg-type]
    )
    try:
        runtime = ctrl._ensure_generic_runtime()
        assert runtime is not None
        assert runtime.router.routing_mode == "local_only"

        # Send a complex screen where L0 has no confident match -> MUST NOT call REST LLM,
        # MUST hand off directly to adapter.on_v2_live_turn.
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "screen_observation",
                "appPackage": "com.example.custom",
                "appLabel": "Custom App",
                "screenTitle": "Dashboard",
                "screenVersion": 1,
                "timestampMs": 1000,
                "viewportWidth": 1080,
                "viewportHeight": 2400,
                "elements": [
                    {"id": "el_a", "text": "Alpha", "role": "button", "clickable": True, "enabled": True, "visible": True},
                    {"id": "el_b", "text": "Beta", "role": "button", "clickable": True, "enabled": True, "visible": True},
                ],
            })
        )
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Inspect quarterly diagnostics panel",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        await _wait_for(lambda: adapter.on_v2_live_turn.await_count == 1)
        kwargs = adapter.on_v2_live_turn.await_args.kwargs
        assert kwargs["intent_text"] == "Inspect quarterly diagnostics panel"
        assert kwargs["locale"] == "en-IN"
        adapter.on_v2_guidance.assert_not_awaited()
    finally:
        await ctrl.close()


async def test_complete_task_tool_and_caution_highlight_guard() -> None:
    from app.protocol import ScreenObservationMessage

    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    adapter._hooks = ctrl  # type: ignore[assignment]
    try:
        pay_obs = ScreenObservationMessage.model_validate({
            "type": "screen_observation",
            "appPackage": "com.example.shop",
            "screenVersion": 3,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_pay", "text": "Pay Now", "role": "button", "clickable": True, "enabled": True, "visible": True},
            ],
        })
        ctrl.latest_v2_obs = pay_obs
        blocked = await ctrl.request_v2_highlight(
            element_id="el_pay",
            screen_version=3,
            guidance_rev=1,
            cue_label="Pay Now",
        )
        assert blocked.rendered is False
        assert blocked.reason == "caution_confirmation_required"

        # Invoke complete_task through GeminiLiveAdapter._dispatch_tool
        await ctrl.apply_v2_intent("Open shopping cart", suppress_live_prompt=True)
        res = await adapter._dispatch_tool(
            "complete_task",
            {"summary": "Cart is open.", "evidence": ["screenTitle==Cart"]},
        )
        assert res["completed"] is True
        assert ctrl.latest_intent is None
        assert len(tx.of_type("task_completed")) == 1
        assert any(c["reason"] == "task_completed" for c in tx.of_type("clear_highlight"))
    finally:
        await ctrl.close()


async def test_language_switch_persists_and_syncs_to_android() -> None:
    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    adapter._hooks = ctrl  # type: ignore[assignment]
    ctrl._adapter = adapter
    try:
        await ctrl.apply_language_change("hi-IN", source="spoken")
        assert ctrl.domain.locale == "hi-IN"
        assert ctrl._explicit_locale == "hi-IN"
        assert adapter._active_locale == "hi-IN"

        # Silent HintMessage emitted so Android saves hi-IN without duplicate local TTS
        hints = tx.of_type("hint")
        assert len(hints) == 1
        assert hints[0]["locale"] == "hi-IN"
        assert hints[0]["speak"] is False

        # A stale TaskIntentMessage carrying en-IN MUST NOT revert the locked language!
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Bluetooth",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        await _wait_for(lambda: ctrl.latest_intent is not None)
        assert ctrl.domain.locale == "hi-IN"
        assert ctrl.latest_intent.locale == "hi-IN"

        # Subsequent VoiceConfigMessage with stale locale also MUST NOT revert hi-IN!
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "voice_config",
                "locale": "en-IN",
                "voiceId": "Kore",
                "speechRate": 1.0,
            })
        )
        await _wait_for(lambda: ctrl.voice_id == "Kore")
        assert ctrl.domain.locale == "hi-IN"

        # Outbound live payloads carry locked replyLocale == hi-IN
        await adapter.on_v2_live_turn(
            obs=type("Obs", (), {
                "appPackage": "com.android.settings",
                "appLabel": "Settings",
                "screenTitle": "Settings",
                "screenVersion": 2,
                "sensitiveDetected": False,
                "elements": [],
            })(),
            intent_text="Turn on Bluetooth",
            locale="en-IN",
            guidance_rev=1,
        )
        queued = []
        while not adapter._text_queue.empty():
            queued.append(adapter._text_queue.get_nowait())
        assert any("LOCKED REPLY LANGUAGE: hi-IN" in t for t, _ in queued)
        live_prompts = [(t, tc) for t, tc in queued if t.startswith("[LIVE_STEP_REQUEST]")]
        assert len(live_prompts) == 1
        prompt, tc = live_prompts[0]
        assert tc is True
        assert '"replyLocale":"hi-IN"' in prompt
    finally:
        await ctrl.close()


async def test_auto_mode_executes_safe_tap_and_completes() -> None:
    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    try:
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "start",
                "clientKind": "android_clock",
                "locale": "en-IN",
                "micAvailable": True,
                "mode": "deterministic",
            })
        )
        await _wait_for(lambda: len(tx.of_type("session_ready")) == 1)

        await ctrl.handle_raw_text(
            json.dumps({"type": "execution_mode", "executionMode": "auto"})
        )
        await _wait_for(lambda: ctrl.execution_mode == "auto")

        obs_off = {
            "type": "screen_observation",
            "appPackage": "com.android.settings",
            "appLabel": "Settings",
            "screenTitle": "Connected devices",
            "screenVersion": 1,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "orientation": "portrait",
            "elements": [
                {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": False, "enabled": True, "visible": True},
            ],
        }
        await ctrl.handle_raw_text(json.dumps(obs_off))
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Turn on Bluetooth",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        await _wait_for(lambda: len(tx.of_type("perform_action")) == 1)
        act = tx.of_type("perform_action")[0]
        assert act["action"] == "tap"
        assert act["targetElementId"] == "el_bt"

        await ctrl.handle_raw_text(
            json.dumps({
                "type": "action_result",
                "requestId": act["requestId"],
                "action": "tap",
                "targetElementId": "el_bt",
                "screenVersion": 1,
                "goalRev": act["goalRev"],
                "guidanceRev": act["guidanceRev"],
                "executed": True,
            })
        )
        await _wait_for(lambda: len(tx.of_type("agent_guidance")) == 1)
        assert ctrl._auto_action_count == 1
        assert "Tapping Bluetooth" in tx.of_type("agent_guidance")[0]["spokenInstruction"]

        # Next screen shows Bluetooth checked -> completes and stops!
        obs_on = dict(
            obs_off,
            screenVersion=2,
            timestampMs=2000,
            elements=[
                {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": True, "enabled": True, "visible": True},
            ],
        )
        await ctrl.handle_raw_text(json.dumps(obs_on))
        await _wait_for(lambda: len(tx.of_type("task_completed")) == 1)
        assert ctrl.latest_intent is None
        assert ctrl._auto_action_count == 0
    finally:
        await ctrl.close()


async def test_auto_mode_safety_gates_and_guide_mode_block() -> None:
    from app.protocol import ScreenObservationMessage

    tx = _Recorder()
    settings = Settings(saathi_agent_mode="deterministic", allow_fixture_mode=False)
    ctrl = SessionController(
        settings=settings,
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    adapter._hooks = ctrl  # type: ignore[assignment]
    try:
        # Default GUIDE mode MUST block perform_action.
        blocked_guide = await adapter._dispatch_tool(
            "perform_action",
            {"action": "open_app", "appName": "Settings", "screenVersion": 0, "guidanceRev": 1},
        )
        assert blocked_guide["executed"] is False
        assert blocked_guide["reason"] == "auto_mode_disabled"
        assert len(tx.of_type("perform_action")) == 0

        # Switch to AUTO mode.
        ctrl.execution_mode = "auto"

        # Blocked financial app on open_app.
        blocked_app = await adapter._dispatch_tool(
            "perform_action",
            {"action": "open_app", "appName": "Google Pay", "screenVersion": 0, "guidanceRev": 1},
        )
        assert blocked_app["executed"] is False
        assert blocked_app["reason"] == "privacy_blocked_app"

        # Safe open_app works even with latest_v2_obs is None!
        async def _ack_open() -> None:
            await _wait_for(lambda: len(tx.of_type("perform_action")) == 1)
            act = tx.of_type("perform_action")[0]
            assert act["action"] == "open_app"
            assert act["appName"] == "Settings"
            await ctrl.handle_raw_text(
                json.dumps({
                    "type": "action_result",
                    "requestId": act["requestId"],
                    "action": "open_app",
                    "screenVersion": act["screenVersion"],
                    "goalRev": act["goalRev"],
                    "guidanceRev": act["guidanceRev"],
                    "executed": True,
                })
            )

        ack_task = asyncio.create_task(_ack_open())
        open_res = await adapter._dispatch_tool(
            "perform_action",
            {"action": "open_app", "appName": "Settings", "screenVersion": 0, "guidanceRev": 1},
        )
        await ack_task
        assert open_res["executed"] is True

        # Caution button ("Pay Now") hard-blocked even in AUTO mode.
        ctrl.latest_v2_obs = ScreenObservationMessage.model_validate({
            "type": "screen_observation",
            "appPackage": "com.example.shop",
            "screenVersion": 3,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_pay", "text": "Pay Now", "role": "button", "clickable": True, "enabled": True, "visible": True},
            ],
        })
        blocked_pay = await adapter._dispatch_tool(
            "perform_action",
            {"action": "tap", "elementId": "el_pay", "screenVersion": 3, "guidanceRev": 2},
        )
        assert blocked_pay["executed"] is False
        assert blocked_pay["reason"] == "caution_confirmation_required"

        # Step budget cap (12 auto actions).
        ctrl._auto_action_count = 12
        capped = await ctrl.request_v2_action(action="scroll_down", screen_version=3, guidance_rev=3)
        assert capped.executed is False
        assert capped.reason == "auto_step_limit_reached"
    finally:
        await ctrl.close()


async def test_audio_end_triggers_adapter_send_audio_end_immediately() -> None:
    from unittest.mock import AsyncMock

    tx = _Recorder()

    class FakeAudioAdapter:
        mode = "gemini_live"
        model_id = "gemini-4-live"
        fixture_mode = False
        send_audio_end = AsyncMock()
        stop = AsyncMock()

    adapter = FakeAudioAdapter()
    ctrl = SessionController(
        settings=Settings(saathi_agent_mode="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=adapter,  # type: ignore[arg-type]
    )
    try:
        await ctrl.handle_raw_text(json.dumps({"type": "audio_end", "reason": "vad_silence"}))
        adapter.send_audio_end.assert_awaited_once()
    finally:
        await ctrl.close()


async def test_compact_live_turn_dedupes_screen_context_and_waits_on_download_progress() -> None:
    from unittest.mock import AsyncMock

    tx = _Recorder()
    live_adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    live_adapter.on_v2_screen_context = AsyncMock()  # type: ignore[method-assign]
    live_adapter.on_v2_progress_wait = AsyncMock()  # type: ignore[method-assign]
    ctrl = SessionController(
        settings=Settings(saathi_agent_mode="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
        adapter=live_adapter,
    )
    live_adapter._hooks = ctrl  # type: ignore[assignment]
    try:
        ctrl.execution_mode = "auto"
        await ctrl.handle_raw_text(
            json.dumps({
                "type": "task_intent",
                "intentText": "Download Uber",
                "locale": "en-IN",
                "screenVersion": 1,
                "goalRev": 1,
            })
        )
        # Play Store screen with Install -> routes to compact on_v2_live_turn WITHOUT duplicate on_v2_screen_context!
        install_obs = {
            "type": "screen_observation",
            "appPackage": "com.android.vending",
            "appLabel": "Play Store",
            "screenTitle": "Uber",
            "screenVersion": 2,
            "timestampMs": 1000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_inst", "text": "Install", "role": "button", "clickable": True, "enabled": True, "visible": True},
                {"id": "el_desc", "text": "Request a ride", "role": "other", "enabled": True, "visible": True},
            ],
        }
        await ctrl.handle_raw_text(json.dumps(install_obs))
        await _wait_for(lambda: not live_adapter._text_queue.empty())
        prompt, tc = live_adapter._text_queue.get_nowait()
        assert tc is True
        assert prompt.startswith("[LIVE_STEP_REQUEST]")
        assert "el_inst|button|Install|" in prompt
        live_adapter.on_v2_screen_context.assert_not_awaited()

        # Downloading/Installing screen with Cancel and NO Open -> wait calmly, suppress % tick chatter!
        prog_1 = {
            "type": "screen_observation",
            "appPackage": "com.android.vending",
            "appLabel": "Play Store",
            "screenTitle": "Uber",
            "screenVersion": 3,
            "timestampMs": 2000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [
                {"id": "el_pct", "text": "Downloading 25%", "role": "other", "enabled": True, "visible": True},
                {"id": "el_cancel", "text": "Cancel", "role": "button", "clickable": True, "enabled": True, "visible": True},
            ],
        }
        prog_2 = dict(
            prog_1,
            screenVersion=4,
            timestampMs=3000,
            elements=[
                {"id": "el_pct", "text": "Installing 82%", "role": "other", "enabled": True, "visible": True},
                {"id": "el_cancel", "text": "Cancel", "role": "button", "clickable": True, "enabled": True, "visible": True},
            ],
        )
        await ctrl.handle_raw_text(json.dumps(prog_1))
        await ctrl.handle_raw_text(json.dumps(prog_2))
        await _wait_for(lambda: live_adapter.on_v2_progress_wait.await_count == 1)
        await asyncio.sleep(0.05)
        assert live_adapter.on_v2_progress_wait.await_count == 1
        assert len(tx.of_type("perform_action")) == 0

        # Open button appears -> immediately resumes live turn!
        ready_obs = dict(
            prog_1,
            screenVersion=5,
            timestampMs=4000,
            elements=[
                {"id": "el_open", "text": "Open", "role": "button", "clickable": True, "enabled": True, "visible": True},
            ],
        )
        await ctrl.handle_raw_text(json.dumps(ready_obs))
        await _wait_for(lambda: not live_adapter._text_queue.empty())
        ready_prompt, _ = live_adapter._text_queue.get_nowait()
        assert "el_open|button|Open|" in ready_prompt
    finally:
        await ctrl.close()


async def test_proactive_next_step_offer_accept_and_dismiss() -> None:
    tx = _Recorder()
    ctrl = SessionController(
        settings=Settings(saathi_agent_mode="deterministic"),
        send_json=tx.send_json,
        send_bytes=tx.send_bytes,
    )
    adapter = GeminiLiveAdapter(
        api_key="dummy-key-never-called",
        model_id="gemini-4-live",
        tool_profile="generic_v2",
    )
    adapter._hooks = ctrl  # type: ignore[assignment]
    ctrl._adapter = adapter
    try:
        # Offer generated on Uber install completion.
        res = await adapter._dispatch_tool(
            "complete_task",
            {
                "summary": "Uber is installed.",
                "evidence": ["el_open visible"],
                "suggestedNextStep": "Open Uber and help set up an account",
                "offerPrompt": "Uber is ready! Would you like me to open it and help set up your account?",
            },
        )
        assert res["completed"] is True
        assert res["hasNextStepOffer"] is True
        assert ctrl.latest_intent is None
        assert ctrl.has_pending_next_step() is True
        tc_frames = tx.of_type("task_completed")
        assert tc_frames[-1]["suggestedNextStep"] == "Open Uber and help set up an account"
        assert "help set up your account" in tc_frames[-1]["offerPrompt"]

        # Spoken "yes" / "haan" accepts offer and promotes suggestedNextStep to active intent!
        await adapter._flush_user_transcript(["haan"])
        assert ctrl.has_pending_next_step() is False
        assert ctrl.latest_intent is not None
        assert ctrl.latest_intent.intentText == "Open Uber and help set up an account"

        # Fresh offer dismissed cleanly by spoken "no thanks".
        await ctrl.complete_v2_task(
            "Uber is open.",
            suggested_next_step="Set up ride payment",
            offer_prompt="Want help setting up your account?",
        )
        assert ctrl.has_pending_next_step() is True
        await adapter._flush_user_transcript(["no thanks"])
        assert ctrl.has_pending_next_step() is False
        assert ctrl.latest_intent is None
    finally:
        await ctrl.close()
