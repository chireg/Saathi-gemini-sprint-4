"""Live probe script for Gemini Live API (`gemini-4-live`).

Verifies GEMINI_API_KEY presence, opens a v1beta live session, streams a short
16 kHz PCM silence burst + text prompt triggering read_controls tool round trip,
and prints latency metrics WITHOUT printing secrets.
"""

from __future__ import annotations

import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.config import get_settings
from app.gemini_adapter import SAATHI_SYSTEM_INSTRUCTION, build_gemini_tool_declarations


async def main() -> int:
    settings = get_settings()
    if not settings.has_real_gemini_key():
        print("PROBE_SKIPPED: GEMINI_API_KEY is not configured (placeholder or empty).")
        return 2

    api_key = settings.raw_gemini_api_key()
    assert api_key is not None
    model_id = settings.gemini_live_model
    print(f"Probing model={model_id} api_version=v1beta ...")

    from google import genai
    from google.genai import types

    def _sanitize(text: str) -> str:
        return text.replace(api_key, "[REDACTED]") if api_key else text

    t0 = time.monotonic()
    client = genai.Client(api_key=api_key, http_options={"api_version": "v1beta"})
    config = types.LiveConnectConfig(
        response_modalities=["AUDIO"],
        system_instruction=types.Content(
            parts=[types.Part(text=SAATHI_SYSTEM_INSTRUCTION)]
        ),
        input_audio_transcription=types.AudioTranscriptionConfig(),
        output_audio_transcription=types.AudioTranscriptionConfig(),
        context_window_compression=types.ContextWindowCompressionConfig(
            sliding_window=types.SlidingWindow()
        ),
        session_resumption=types.SessionResumptionConfig(),
        tools=[types.Tool(function_declarations=build_gemini_tool_declarations())],
    )

    try:
        async with client.aio.live.connect(model=model_id, config=config) as session:
            t_connected = time.monotonic()
            print(f"CONNECTED in {(t_connected - t0) * 1000:.0f} ms")

            # Send 200 ms of 16 kHz mono s16le silence PCM
            silence_pcm = b"\x00\x00" * 3200
            await session.send_realtime_input(
                audio=types.Blob(data=silence_pcm, mime_type="audio/pcm;rate=16000")
            )
            await session.send_client_content(
                turns=types.Content(
                    role="user",
                    parts=[
                        types.Part(
                            text="Call read_controls once and reply with one word: ready."
                        )
                    ],
                ),
                turn_complete=True,
            )

            got_audio = False
            audio_bytes = 0
            got_tool = False
            tool_responded = False
            saw_post_tool_turn_complete = False
            first_response_ms: float | None = None

            async def consume() -> None:
                nonlocal got_audio, audio_bytes, got_tool, tool_responded
                nonlocal saw_post_tool_turn_complete, first_response_ms
                # In google-genai, session.receive() is a single-turn async generator;
                # loop across turns so the post-tool 24 kHz PCM AUDIO turn is consumed.
                while not (got_audio and saw_post_tool_turn_complete):
                    got_any_msg = False
                    async for msg in session.receive():
                        got_any_msg = True
                        sc = getattr(msg, "server_content", None)
                        tc = getattr(msg, "tool_call", None)
                        raw_data = getattr(msg, "data", None)
                        # Ignore non-turn metadata events (e.g. session_resumption_update)
                        if sc is None and tc is None and not raw_data:
                            continue
                        if first_response_ms is None:
                            first_response_ms = (time.monotonic() - t_connected) * 1000

                        chunk_len = 0
                        if sc and getattr(sc, "model_turn", None):
                            for part in getattr(sc.model_turn, "parts", None) or []:
                                inline = getattr(part, "inline_data", None)
                                if inline and getattr(inline, "data", None):
                                    chunk_len += len(bytes(inline.data))
                        if chunk_len == 0 and raw_data:
                            chunk_len = len(bytes(raw_data))
                        if chunk_len > 0:
                            got_audio = True
                            audio_bytes += chunk_len

                        if tc and getattr(tc, "function_calls", None):
                            got_tool = True
                            responses = [
                                types.FunctionResponse(
                                    id=fc.id,
                                    name=fc.name,
                                    response={"available": False, "probe": True},
                                    scheduling="WHEN_IDLE",
                                )
                                for fc in tc.function_calls
                            ]
                            await session.send_tool_response(function_responses=responses)
                            tool_responded = True
                            continue

                        if sc and getattr(sc, "turn_complete", False):
                            if tool_responded or not got_tool:
                                if got_audio:
                                    saw_post_tool_turn_complete = True
                                    break
                    if not got_any_msg:
                        break

            await asyncio.wait_for(consume(), timeout=20.0)
            print(
                f"PROBE_OK first_response_ms={first_response_ms or -1:.0f} "
                f"got_audio={got_audio} audio_bytes={audio_bytes} got_tool={got_tool}"
            )
        return 0
    except Exception as exc:
        sanitized = _sanitize(f"{type(exc).__name__}: {exc}")
        print(f"PROBE_FAILED: {sanitized}")
        lowered = sanitized.lower()
        if any(
            tok in lowered
            for tok in ("not found", "404", "unavailable", "unsupported", "not_found")
        ):
            print("Listing available models supporting bidiGenerateContent / live (no auto-substitution):")
            try:
                candidates: list[str] = []
                for m in client.models.list():
                    name = str(getattr(m, "name", "") or "")
                    actions = [
                        str(a) for a in (getattr(m, "supported_actions", None) or [])
                    ]
                    if "live" in name.lower() or any(
                        "bidigeneratecontent" in a.lower() for a in actions
                    ):
                        candidates.append(f"{name} (actions={actions})")
                if candidates:
                    for item in candidates:
                        print(f"  - {_sanitize(item)}")
                else:
                    print("  (none reported by client.models.list())")
            except Exception as list_exc:
                print(
                    f"  (failed to list models: {_sanitize(type(list_exc).__name__)})"
                )
        return 1


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
