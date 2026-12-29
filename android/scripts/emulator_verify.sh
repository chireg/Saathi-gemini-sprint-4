#!/usr/bin/env bash
set -euo pipefail

# Saathi Android Emulator Verification Helper
# Target AVD: Saathi_Pixel_8 (default)
# Target Clock: com.google.android.deskclock

AVD_NAME="${1:-Saathi_Pixel_8}"
ANDROID_HOME="${ANDROID_HOME:-$HOME/Library/Android/sdk}"
ADB="${ANDROID_HOME}/platform-tools/adb"
APK_PATH="$(cd "$(dirname "$0")/.." && pwd)/app/build/outputs/apk/debug/app-debug.apk"
CLOCK_PKG="com.google.android.deskclock"
SAATHI_PKG="com.saathi.app"

if [ ! -x "$ADB" ]; then
  echo "ERROR: adb not found at $ADB" >&2
  exit 1
fi

echo "==> Checking connected Android devices / emulators..."
DEVICES="$("$ADB" devices | awk 'NR>1 && $2=="device" {print $1}')"
if [ -z "$DEVICES" ]; then
  echo "No running emulator/device found."
  echo "Launch AVD manually on the host with:"
  echo "  ${ANDROID_HOME}/emulator/emulator -avd ${AVD_NAME} &"
  exit 2
fi

SERIAL="$(echo "$DEVICES" | head -n1)"
echo "Using device: $SERIAL"

echo "==> Verifying Google Clock (${CLOCK_PKG}) is installed..."
if ! "$ADB" -s "$SERIAL" shell pm list packages "$CLOCK_PKG" | grep -q "$CLOCK_PKG"; then
  echo "ERROR: ${CLOCK_PKG} is not installed on $SERIAL" >&2
  exit 3
fi
"$ADB" -s "$SERIAL" shell dumpsys package "$CLOCK_PKG" | grep -E "versionName=" | head -n1 || true

if [ -f "$APK_PATH" ]; then
  echo "==> Installing Saathi debug APK..."
  "$ADB" -s "$SERIAL" install -r "$APK_PATH"
else
  echo "NOTE: Debug APK not yet built at $APK_PATH (build first with: cd android && ./gradlew assembleDebug)"
fi

if [ "${SEED_TEST_ALARM:-false}" = "true" ]; then
  echo "==> Seeding disposable 06:30 AM test alarm via AlarmClock intent..."
  "$ADB" -s "$SERIAL" shell am start \
    -a android.intent.action.SET_ALARM \
    --ei android.intent.extra.alarm.HOUR 6 \
    --ei android.intent.extra.alarm.MINUTES 30 \
    --ez android.intent.extra.alarm.SKIP_UI false
  sleep 2
fi

echo "==> Opening Google Clock and dumping sanitized node metadata (no personal labels printed)..."
"$ADB" -s "$SERIAL" shell am start -n "${CLOCK_PKG}/com.android.deskclock.DeskClock" >/dev/null 2>&1 \
  || "$ADB" -s "$SERIAL" shell monkey -p "$CLOCK_PKG" -c android.intent.category.LAUNCHER 1 >/dev/null 2>&1
sleep 2

DUMP_PATH="/sdcard/saathi_clock_dump.xml"
"$ADB" -s "$SERIAL" shell uiautomator dump "$DUMP_PATH" >/dev/null
"$ADB" -s "$SERIAL" shell cat "$DUMP_PATH" | python3 -c '
import sys, xml.etree.ElementTree as ET
raw = sys.stdin.read()
root = ET.fromstring(raw)
print("Sanitized Google Clock node summary (resource-id | class | checkable | checked | selected | enabled | hasDesc):")
for n in root.iter("node"):
    rid = n.attrib.get("resource-id", "") or "(no-id)"
    cls = n.attrib.get("class", "").split(".")[-1]
    if "edit" in cls.lower() or n.attrib.get("password") == "true":
        continue
    checkable = n.attrib.get("checkable")
    checked = n.attrib.get("checked")
    selected = n.attrib.get("selected")
    enabled = n.attrib.get("enabled")
    if rid != "(no-id)" or checkable == "true" or selected == "true":
        has_desc = bool(n.attrib.get("content-desc"))
        print(f"  {rid} | {cls} | checkable={checkable} | checked={checked} | selected={selected} | enabled={enabled} | hasDesc={has_desc}")
'
"$ADB" -s "$SERIAL" shell rm -f "$DUMP_PATH"

cat <<'EOF'

==> Manual Verification Checklist:
1. Enable "Saathi Clock Guide" under Settings -> Accessibility (verify NO gesture/screenshot permissions requested).
2. Open Saathi, grant Microphone permission (or verify text-only fallback when denied), tap "Start Guidance".
3. Verify persistent notification with Stop action appears.
4. Switch to Google Clock:
   - Floating pill (>= 48dp Repeat / Stop) appears only on supported Clock screens.
   - Highlight ring sits cleanly over target control, respecting insets/rotation.
   - Tapping inside the highlighted ring passes straight through to Google Clock (touch-through).
   - Scrolling immediately clears the ring.
5. Switch away from Google Clock (e.g. Home/Settings) or lock screen:
   - Highlight ring clears immediately, audio stops, session pauses and requires explicit Resume.
EOF
