import { describe, expect, it } from "vitest";
import {
  SIMULATED_APPS,
  buildScreenObservation,
  createInitialMultiAppState,
  multiAppReducer,
} from "../simulator/multiAppSimulator";
import {
  parseServerMessageV2,
  serializeClientMessageV2,
  validateClientMessageV2,
} from "../protocol";

describe("multiAppSimulator & Protocol v2 observation emission", () => {
  it("exposes all 8 simulated apps including Banking/UPI sensitive flag", () => {
    const ids = SIMULATED_APPS.map((a) => a.id);
    expect(ids).toEqual([
      "clock",
      "settings",
      "contacts",
      "calendar",
      "gallery",
      "maps",
      "shopping",
      "banking",
    ]);
    expect(SIMULATED_APPS.find((a) => a.id === "banking")?.sensitive).toBe(true);
    expect(SIMULATED_APPS.filter((a) => a.sensitive)).toHaveLength(1);
  });

  it("emits valid Protocol v2 screen_observation with boundsNorm and parent/child IDs for every app", () => {
    let state = createInitialMultiAppState();

    for (const app of SIMULATED_APPS) {
      state = multiAppReducer(state, { type: "SWITCH_APP", app: app.id });
      const obs = buildScreenObservation(state, 1, 2, 1735389000000);
      expect(validateClientMessageV2(obs)).toBe(true);
      expect(() => serializeClientMessageV2(obs)).not.toThrow();
      expect(obs.appPackage).toBe(app.packageName);
      expect(obs.elements.length).toBeGreaterThan(0);

      for (const el of obs.elements) {
        if (el.boundsNorm) {
          expect(el.boundsNorm).toHaveLength(4);
          expect(el.boundsNorm[2]).toBeGreaterThanOrEqual(el.boundsNorm[0]);
          expect(el.boundsNorm[3]).toBeGreaterThanOrEqual(el.boundsNorm[1]);
        }
      }

      if (app.id === "settings") {
        const btRow = obs.elements.find((e) => e.id === "el_row_bluetooth");
        const btSwitch = obs.elements.find((e) => e.id === "el_bluetooth_switch");
        expect(btRow?.childIds).toContain("el_bluetooth_switch");
        expect(btSwitch?.parentId).toBe("el_row_bluetooth");
        expect(btSwitch?.checked).toBe(false);
      }

      if (app.id === "banking") {
        expect(obs.sensitiveDetected).toBe(true);
        expect(obs.elements.every((e) => e.sensitiveRedacted)).toBe(true);
        expect(obs.elements.every((e) => e.text === null)).toBe(true);
      } else {
        expect(obs.sensitiveDetected).toBe(false);
      }
    }
  });

  it("updates Settings Bluetooth and Display text size state cleanly", () => {
    let state = createInitialMultiAppState();
    state = multiAppReducer(state, { type: "SWITCH_APP", app: "settings" });
    state = multiAppReducer(state, { type: "TOGGLE_BLUETOOTH" });
    const btObs = buildScreenObservation(state);
    expect(btObs.elements.find((e) => e.id === "el_bluetooth_switch")?.checked).toBe(true);

    state = multiAppReducer(state, { type: "OPEN_DISPLAY_SETTINGS", open: true });
    state = multiAppReducer(state, { type: "SET_TEXT_SIZE", percent: 200 });
    const dispObs = buildScreenObservation(state);
    expect(dispObs.screenTitle).toBe("Display & text size");
    expect(dispObs.elements.find((e) => e.id === "el_text_size_200")?.selected).toBe(true);
  });

  it("parses Protocol v2 server frames alongside backward-compatible v1 frames", () => {
    const ss = parseServerMessageV2(
      JSON.stringify({
        type: "session_state",
        phase: "PRIVACY_RESTRICTED",
        reason: "pin_otp_detected",
        transitionSeq: 4,
        playbackGen: 2,
      })
    );
    expect(ss?.type).toBe("session_state");

    const err = parseServerMessageV2(
      JSON.stringify({
        type: "typed_error",
        diagnosticCode: "CONN_DROPPED",
        category: "connectivity",
        userMessage: "Connection dropped",
        recoveryAction: "Retry",
        retryable: true,
        retryAfterMs: 1000,
        targetUiState: "RECONNECTING",
      })
    );
    expect(err?.type).toBe("typed_error");

    const guidance = parseServerMessageV2(
      JSON.stringify({
        type: "agent_guidance",
        currentGoal: "Turn on Bluetooth",
        screenInterpretation: "Bluetooth is off",
        recommendedAction: "Tap Bluetooth switch",
        targetElementId: "el_bluetooth_switch",
        supportingEvidence: ["role=switch checked=false"],
        expectedNextState: "Bluetooth on",
        verificationCriteria: "checked == true",
        clarificationNeeded: false,
        clarificationQuestion: null,
        spokenInstruction: "Tap the Bluetooth switch.",
        safetyClassification: "safe",
        screenVersion: 3,
        guidanceRev: 1,
        routingLevel: 0,
        playbackGen: 1,
        cueLabel: "Bluetooth",
        highlightRendered: false,
      })
    );
    expect(guidance?.type).toBe("agent_guidance");

    const done = parseServerMessageV2(
      JSON.stringify({
        type: "task_completed",
        summary: "Bluetooth is now on.",
        verifiedEvidence: ["el_bluetooth_switch.checked == true"],
        totalSteps: 1,
        routingLevelsUsed: [0],
      })
    );
    expect(done?.type).toBe("task_completed");
  });
});
