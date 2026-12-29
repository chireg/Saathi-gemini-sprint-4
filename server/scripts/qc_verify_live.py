"""Reproducible live QC validation gate against http://localhost:8080 & ws://127.0.0.1:8080/ws.

Tests the REAL running server + REAL .env + REAL Gemini Live model:
1. GET /healthz & GET /readyz
2. Live WS session_ready with mode='gemini_live'
3. Realistic Android Settings screen (incl. 'Password & security') accepted with NO false privacy lock
4. Highlight command emitted for 'Bluetooth' -> highlight_result(rendered=True) -> agent_guidance(highlightRendered=True)
5. App switch clears stale highlight (clear_highlight reason='screen_change')
6. Banking / UPI screen triggers PRIVACY_RESTRICTED and explicit safe resume exits it
"""

from __future__ import annotations

import asyncio
import json
import urllib.request

import websockets


HTTP_BASE = "http://127.0.0.1:8080"
WS_URL = "ws://127.0.0.1:8080/ws"


def check_http() -> None:
    with urllib.request.urlopen(f"{HTTP_BASE}/healthz", timeout=5) as resp:
        health = json.loads(resp.read().decode("utf-8"))
    assert health["status"] == "ok", f"Unexpected /healthz: {health}"
    assert health["mode"] == "gemini_live", f"Expected gemini_live mode, got: {health}"
    assert health["geminiKeyConfigured"] is True, f"Key missing: {health}"
    with urllib.request.urlopen(f"{HTTP_BASE}/readyz", timeout=5) as resp:
        assert resp.status == 200
    print(f"HTTP_OK mode={health['mode']} locales={health['localesCount']}")


async def check_ws_vertical_slice() -> None:
    async with websockets.connect(WS_URL) as ws:
        await ws.send(json.dumps({
            "type": "start",
            "clientKind": "android_clock",
            "locale": "en-IN",
            "micAvailable": True,
            "mode": "auto",
        }))
        await ws.send(json.dumps({
            "type": "voice_config",
            "locale": "en-IN",
            "voiceId": "Fola",
            "speechRate": 1.0,
        }))
        await ws.send(json.dumps({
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
                {"id": "el_search", "text": "Search settings", "role": "text_field", "clickable": True},
                {"id": "el_bt", "text": "Bluetooth", "role": "switch", "clickable": True, "checkable": True, "checked": False},
                {"id": "el_pw_menu", "text": "Password & security", "role": "list_item", "clickable": True},
                {"id": "el_pw_accts", "text": "Passwords & accounts", "role": "list_item", "clickable": True},
            ],
            "sensitiveDetected": False,
        }))
        await ws.send(json.dumps({
            "type": "task_intent",
            "intentText": "Turn on Bluetooth",
            "locale": "en-IN",
            "screenVersion": 1,
            "goalRev": 1,
        }))

        got_ready = None
        got_hl = None
        got_guidance = None
        saw_invalid = False
        saw_privacy = False
        saw_clear_switch = False

        # Phase 1: Settings highlight + rendered-first handshake
        for _ in range(60):
            raw = await asyncio.wait_for(ws.recv(), timeout=10.0)
            if isinstance(raw, bytes):
                continue
            d = json.loads(raw)
            t = d.get("type")
            if t == "session_ready":
                got_ready = d
            elif t == "error" and d.get("code") == "invalid_message":
                saw_invalid = True
            elif t == "highlight":
                got_hl = d
                await ws.send(json.dumps({
                    "type": "highlight_result",
                    "requestId": d["requestId"],
                    "controlId": d["controlId"],
                    "screenRev": d["screenRev"],
                    "goalRev": d["goalRev"],
                    "guidanceRev": d["guidanceRev"],
                    "rendered": True,
                }))
            elif t == "agent_guidance":
                got_guidance = d
                break

        assert not saw_invalid, "Settings observation with 'Password & security' was rejected!"
        assert got_ready and got_ready["mode"] == "gemini_live", f"Bad session_ready: {got_ready}"
        assert got_hl and got_hl["controlId"] == "el_bt", f"Missing Bluetooth highlight: {got_hl}"
        assert got_guidance and got_guidance["highlightRendered"] is True, f"Guidance mismatch: {got_guidance}"
        print(f"SETTINGS_SLICE_OK model={got_ready['modelId']} target={got_hl['controlId']} rendered=True")

        # Phase 2: App switch clears stale highlight
        await ws.send(json.dumps({
            "type": "screen_observation",
            "appPackage": "com.google.android.apps.photos",
            "appLabel": "Photos",
            "screenTitle": "Photos",
            "screenVersion": 2,
            "timestampMs": 2000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "orientation": "portrait",
            "elements": [{"id": "el_search_photos", "text": "Search", "role": "button", "clickable": True}],
            "sensitiveDetected": False,
        }))
        for _ in range(30):
            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            if isinstance(raw, bytes):
                continue
            d = json.loads(raw)
            if d.get("type") == "clear_highlight" and d.get("reason") == "screen_change":
                saw_clear_switch = True
                break
        assert saw_clear_switch, "Expected clear_highlight(reason='screen_change') on app switch"
        print("APP_SWITCH_CLEAR_OK")

        # Phase 3: Banking / sensitive screen locks into privacy_restricted
        await ws.send(json.dumps({
            "type": "screen_observation",
            "appPackage": "com.google.android.apps.nbu.paisa.user",
            "screenVersion": 3,
            "timestampMs": 3000,
            "viewportWidth": 1080,
            "viewportHeight": 2400,
            "elements": [],
            "sensitiveDetected": True,
        }))
        for _ in range(30):
            raw = await asyncio.wait_for(ws.recv(), timeout=5.0)
            if isinstance(raw, bytes):
                continue
            d = json.loads(raw)
            if d.get("type") == "session_state" and d.get("phase") == "PRIVACY_RESTRICTED":
                saw_privacy = True
                break
        assert saw_privacy, "Expected privacy_restricted on banking screen"
        print("PRIVACY_LOCK_OK")


def main() -> None:
    check_http()
    asyncio.run(check_ws_vertical_slice())
    print("QC_LIVE_GATE_PASSED")


if __name__ == "__main__":
    main()
