import { describe, expect, it } from "vitest";
import {
  WEB_SIM_APP_ID,
  parseServerMessage,
  serializeClientMessage,
  validateClientMessage,
  type ControlsMessage,
} from "../protocol";

describe("protocol strict allowlist codecs", () => {
  it("validates and serializes a valid start message", () => {
    const raw = serializeClientMessage({
      type: "start",
      clientKind: "web_sim",
      locale: "te-IN",
      micAvailable: true,
      goal: {
        hour24: 6,
        minute: 30,
        days: ["SU", "MO", "TU", "WE", "TH", "FR", "SA"],
        enabled: true,
      },
      mode: "auto",
    });
    expect(JSON.parse(raw)).toMatchObject({
      type: "start",
      clientKind: "web_sim",
      locale: "te-IN",
      mode: "auto",
    });
  });

  it("rejects extra/forbidden keys like coordinates or personalLabel on controls", () => {
    const validControls: ControlsMessage = {
      type: "controls",
      screen: "alarm_list",
      screenRev: 1,
      goalRev: 0,
      guidanceRev: 0,
      appId: WEB_SIM_APP_ID,
      controls: [
        {
          id: "r1_add_alarm",
          role: "button",
          kind: "add_alarm",
          label: "Add alarm",
          checked: null,
          enabled: true,
          visible: true,
          selected: null,
          alarmId: null,
          hour24: null,
          minute: null,
          days: null,
        },
      ],
      persistedAlarms: [],
    };
    expect(validateClientMessage(validControls)).toBe(true);

    const withCoords = {
      ...validControls,
      controls: [{ ...validControls.controls[0], x: 100, y: 200 }],
    };
    expect(validateClientMessage(withCoords)).toBe(false);

    const withLabel = {
      ...validControls,
      persistedAlarms: [
        {
          alarmId: "a1",
          hour24: 6,
          minute: 30,
          days: ["MO"],
          enabled: true,
          daysKnown: true,
          personalLabel: "Doctor visit",
        },
      ],
    };
    expect(validateClientMessage(withLabel)).toBe(false);
    expect(() => serializeClientMessage(withCoords as unknown as ControlsMessage)).toThrow();
  });

  it("rejects wrong appId on controls message", () => {
    expect(
      validateClientMessage({
        type: "controls",
        screen: "alarm_list",
        screenRev: 1,
        goalRev: 0,
        guidanceRev: 0,
        appId: "com.evil.other_app",
        controls: [],
        persistedAlarms: [],
      })
    ).toBe(false);
  });

  it("validates highlight_result, interrupt, language, repeat, pause, resume, stop", () => {
    expect(
      validateClientMessage({
        type: "highlight_result",
        requestId: "req_1",
        controlId: "r12_su",
        screenRev: 12,
        goalRev: 3,
        guidanceRev: 8,
        rendered: true,
        reason: null,
      })
    ).toBe(true);

    expect(
      validateClientMessage({
        type: "interrupt",
        reason: "language_change",
        playbackGen: 2,
      })
    ).toBe(true);

    expect(
      validateClientMessage({
        type: "language",
        locale: "hi-IN",
        source: "manual",
      })
    ).toBe(true);

    expect(
      validateClientMessage({
        type: "repeat",
        screenRev: 1,
        goalRev: 1,
        guidanceRev: 1,
      })
    ).toBe(true);

    expect(validateClientMessage({ type: "pause", reason: "left_clock" })).toBe(true);
    expect(validateClientMessage({ type: "resume", reason: "user_resume" })).toBe(true);
    expect(validateClientMessage({ type: "stop", reason: "user_stop" })).toBe(true);
  });

  it("parses valid server messages and rejects malformed or extra-key messages", () => {
    const ready = parseServerMessage(
      JSON.stringify({
        type: "session_ready",
        sessionId: "s1",
        modelId: "deterministic-local",
        mode: "deterministic",
        locale: "te-IN",
        audioInHz: 16000,
        audioOutHz: 24000,
        fixtureMode: false,
      })
    );
    expect(ready?.type).toBe("session_ready");

    const hint = parseServerMessage(
      JSON.stringify({
        type: "hint",
        guidanceRev: 2,
        screenRev: 3,
        goalRev: 1,
        locale: "hi-IN",
        text: "रविवार बंद करें",
        speak: true,
        playbackGen: 4,
        status: "active",
      })
    );
    expect(hint?.type).toBe("hint");

    const extraField = parseServerMessage(
      JSON.stringify({
        type: "stopped",
        reason: "user_stop",
        secretToken: "oops",
      })
    );
    expect(extraField).toBeNull();
    expect(parseServerMessage("not-json")).toBeNull();
  });
});
