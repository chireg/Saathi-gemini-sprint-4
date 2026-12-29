# Saathi — Kaggle Submission Checklist & Quick Android Capture Guide

> **Note on Competition Rules:** Because the competition's official **Overview** and **Rules** pages were not accessible from this environment, exact competition-specific word limits, video duration limits, and cover-image pixel requirements are marked **`NOT VERIFIED`**. Verify those 3 numbers on the Kaggle submission form before clicking **Submit**.

---

## 1. Ready-to-Use Submission Manifest

| File | Dimensions / Size | Purpose |
|---|---|---|
| [`saathi-kaggle-writeup.md`](../../saathi-kaggle-writeup.md) | ~215-word summary + ~1,350-word body | Main Kaggle Writeup + copy-paste Title/Subtitle/Short Description |
| [`cover-image.png`](cover-image.png) | `1600×900` @2× (16:9 PNG) | Kaggle Writeup cover / thumbnail |
| [`architecture-diagram.png`](architecture-diagram.png) | `1600×1180` @2× | Exact codebase architecture diagram |
| [`flow-diagram.png`](flow-diagram.png) | `1600×900` @2× | Runtime control loop diagram |
| [`security-privacy-architecture.png`](security-privacy-architecture.png) | `1600×920` @2× | Defense-in-depth privacy & safety diagram |
| [`android-storyboard.png`](android-storyboard.png) | `1920×920` @2× | 6-screen storyboard of **latest Android app v0.1.5** (`Saathi_Pixel_8` emulator) |
| [`android_00_launch.png`](android_00_launch.png) – [`android_06_drawer.png`](android_06_drawer.png) | `1080×2400` PNGs | Latest Onboarding, Home, SkyLive, Language & Voice, Settings, Live Overlay Orb, & Human-Control Drawer (`v0.1.5`, DND ON) |
| [`workflow-storyboard.png`](workflow-storyboard.png) | `1600×1280` @2× | 4-step storyboard of **real live Cloud Run Web Demo** |
| [`live_01_landing.png`](live_01_landing.png) | `1440×900` @2× | Live Cloud Run Landing Page (logged out) |
| [`live_02_demo_home.png`](live_02_demo_home.png) | `1440×900` @2× | Live Cloud Run Demo Sandbox home |
| [`live_03_guidance_active.png`](live_03_guidance_active.png) | `1440×900` @2× | Live Gemini Live Telugu highlight on Bluetooth toggle |
| [`live_04_privacy_or_stop.png`](live_04_privacy_or_stop.png) | `1440×900` @2× | Real human **Stop** takeover on live demo |
| [`video-script.md`](video-script.md) | 1:55 (≤ 2:00) + optional +45s | Shot-by-shot narration script for YouTube Unlisted upload |

---

## 2. Optional 3-Minute Android Capture (If You Plug In Your Phone Now)

Physical Android Google Maps captures (`Charminar → Chowmahalla Palace`) are currently **`BLOCKED`** because no phone was attached over USB (`adb devices -l` empty). To add real Android screenshots & video right now:

```bash
# 1. Plug in & unlock your phone, approve USB debugging, verify:
adb devices -l

# 2. Turn on Do Not Disturb & collapse notification shade (no notifications/PII!)
adb shell cmd notification set_dnd alarms
adb shell cmd statusbar collapse

# 3. Forward local backend if running Auto Mode (skip if using deployed Cloud Run for Guide Me)
adb reverse tcp:8080 tcp:8080

# 4. Start screen recording (stop with Ctrl+C when done)
adb shell screenrecord --time-limit 180 /sdcard/saathi_guide_me_run.mp4

# 5. Run in Saathi (Guide Me first):
#    "Show me walking directions from Charminar to Chowmahalla Palace."
#    Capture each step cleanly (never show email/home address/notifications):
adb exec-out screencap -p > docs/submission/01_request.png
adb exec-out screencap -p > docs/submission/02_maps_opened.png
adb exec-out screencap -p > docs/submission/03_start_set.png
adb exec-out screencap -p > docs/submission/04_destination_set.png
adb exec-out screencap -p > docs/submission/05_walking_selected.png
adb exec-out screencap -p > docs/submission/06_route_shown.png
adb exec-out screencap -p > docs/submission/07_human_intervention.png

# 6. Pull recording & clean phone
adb pull /sdcard/saathi_guide_me_run.mp4 docs/submission/saathi_guide_me_run.mp4
adb shell rm -f /sdcard/saathi_guide_me_run.mp4
```

Then replace `<UNLISTED_YOUTUBE_URL>` in `saathi-kaggle-writeup.md` (and optionally `SAATHI_DEMO_YOUTUBE_URL` in `web/src/config/demoVideo.ts`).
