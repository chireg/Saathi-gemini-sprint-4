# Saathi Demo Video Script (Shot-by-Shot)

- **Target length:** **1:55** (stays safely under the common **2:00** Kaggle video limit; optional +45s extension below if your competition allows 3:00).
- **Visibility:** Upload to YouTube as **Unlisted** (no login required to watch).
- **Primary story:** Real Android phone running **Saathi** on Google Maps — *"Show me walking directions from Charminar to Chowmahalla Palace."*
- **Privacy rule:** Turn on Do Not Disturb (`adb shell cmd notification set_dnd alarms`), hide notifications, never show account email, home address, phone number, or API keys.

---

## Pre-Recording Checklist (2 Minutes)

```bash
# 1. Confirm phone connected and awake
adb devices -l

# 2. Enable Do Not Disturb and collapse notification shade
adb shell cmd notification set_dnd alarms
adb shell cmd statusbar collapse

# 3. Forward local backend if testing Auto Mode (or leave on Cloud Run for Guide Me)
adb reverse tcp:8080 tcp:8080

# 4. Record full Android screen (stop cleanly with Ctrl+C when done)
adb shell screenrecord --time-limit 180 /sdcard/saathi_demo_raw.mp4
adb pull /sdcard/saathi_demo_raw.mp4 docs/submission/saathi_guide_me_run.mp4
adb shell rm -f /sdcard/saathi_demo_raw.mp4
```

*Tip: Record your voiceover cleanly on your laptop/phone mic in a quiet room, then drop it over the screen recording in any editor (iMovie, CapCut, DaVinci Resolve).*

---

## Main Script (1:55 — Fits ≤ 2:00 Limit)

| Time | Shot / Visual on Screen | Exact Narration Line (Read Calmly) |
|---|---|---|
| **0:00 – 0:12** | **Cover Card (`cover-image.png`) → Quick cut to Android home screen with Saathi open.** On-screen text: *"Saathi · Voice-first mobile guidance"*. | "For millions of older adults in India, everyday phone apps feel overwhelming—one wrong tap can feel irreversible. Meet **Saathi**, a calm, voice-first companion powered by Gemini Live." |
| **0:12 – 0:24** | **Saathi app in Guide Me mode.** Show the user speaking or typing: *"Show me walking directions from Charminar to Chowmahalla Palace."* | "I’m asking Saathi, in read-only **Guide Me** mode: *‘Show me walking directions from Charminar to Chowmahalla Palace.’* Notice I want **Charminar** as the start point—not my current location." |
| **0:24 – 0:40** | **Google Maps opens with Saathi’s floating `56dp` orb and amber highlight ring.** Saathi highlights Directions / Start field; user taps the highlighted control. | "Saathi reads structured labels locally through Android Accessibility—with **zero screenshots**—and lights up one verified button at a time. It speaks one calm step in my language, and waits for me to tap." |
| **0:40 – 0:58** | **Start point set to `Charminar`, then Destination set to `Chowmahalla Palace`.** Show amber highlight moving to each field and Saathi’s caption updating after each screen change. | "Here I set **Charminar** as the start point and **Chowmahalla Palace** as the destination. Saathi only advances after verifying the updated screen—it never guesses or says ‘done’ too early." |
| **0:58 – 1:12** | **Walking tab highlighted → tapped → full route visible** showing `Charminar`, `Chowmahalla Palace`, **Walking** selected, route line, and distance/time. Pause 2 full seconds so judges can verify. | "Now it highlights the **Walking** tab. I tap it—both landmarks match, Walking mode is selected, and the full route is clearly visible. Saathi won’t tap Start navigation unless I ask." |
| **1:12 – 1:26** | **Human takeover + Privacy safety beat.** Tap the `56dp` floating orb drawer → tap **Stop** (highlight clears instantly). Quick cut to `security-privacy-architecture.png`. | "The human is always in control. Expanding the orb lets me pause, switch modes, or hit **Stop** to clear everything immediately. On banking, UPI, PIN, or OTP screens, Saathi pauses and mutes the mic automatically." |
| **1:26 – 1:42** | **Architecture diagram (`architecture-diagram.png`) → quick flash of live Cloud Run web demo (`live_03_guidance_active.png`) showing Telugu cue on Bluetooth.** | "Under the hood, a FastAPI backend on Cloud Run pairs **Gemini Live (`gemini-live-1`)** for voice with **`gemini-helium`** for fast step planning, **`gemini-4-neon`** for tie-breaking, and **`gemini-4-carbon`** as an independent evaluator—supporting **15 Indian languages**." |
| **1:42 – 1:55** | **End card with key verified numbers + links** (`93.3% held-out accuracy`, `0 safety/privacy violations`, `548 tests passing`, GitHub URL, Cloud Run URL). | "In independent 60-scenario evaluations, Saathi jumped from 40% to **93.3% held-out accuracy** with zero safety or privacy violations. Try the live Guide Me demo on Cloud Run or explore the code on GitHub." |

---

## Optional Extension (+45s, If Competition Allows 3:00)

| Time | Shot / Visual | Exact Narration Line |
|---|---|---|
| **1:55 – 2:20** | **Optional Auto Mode run** on Android (local backend with `ALLOW_AUTO_MODE=true`): Saathi opens Maps, fills Charminar & Chowmahalla Palace, selects Walking, stops before Start. User taps **Stop / Switch to Guide Me** mid-flight. | "Users who want hands-free help can opt in to guarded **Auto Mode**. Here Saathi completes the same route step by step, stops before launching live navigation, and hands straight back to Guide Me the instant I tap Stop." |
| **2:20 – 2:40** | **Wrong-tab recovery beat** (tap Transit manually → Saathi calmly guides back to Walking without repeating the goal) + **548-test summary card**. | "If I tap the wrong tab—like Transit—Saathi recovers calmly without making me repeat my goal. The repo ships with **548 passing automated tests**, full privacy guardrails, and an honest Play Store audit." |
