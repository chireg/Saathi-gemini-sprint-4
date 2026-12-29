import { describe, expect, it } from "vitest";
import {
  buildControlsPayload,
  clockReducer,
  computeControlsFingerprint,
  createInitialClockState,
  hour12To24,
  hour24To12,
} from "../clock/clockReducer";
import { validateClientMessage } from "../protocol";

describe("clockReducer and privacy-safe controls serialization", () => {
  it("converts 12h/24h time accurately including midnight and noon", () => {
    expect(hour12To24(12, "AM")).toBe(0);
    expect(hour12To24(12, "PM")).toBe(12);
    expect(hour12To24(6, "AM")).toBe(6);
    expect(hour12To24(6, "PM")).toBe(18);
    expect(hour24To12(0)).toEqual({ hour12: 12, period: "AM" });
    expect(hour24To12(12)).toEqual({ hour12: 12, period: "PM" });
    expect(hour24To12(18)).toEqual({ hour12: 6, period: "PM" });
  });

  it("toggles AM/PM independently without resetting hour or minute digits", () => {
    let state = createInitialClockState();
    state = clockReducer(state, { type: "OPEN_ADD_ALARM" });
    expect(state.draft?.hour12).toBe(6);
    expect(state.draft?.minute).toBe(30);
    expect(state.draft?.period).toBe("PM");

    state = clockReducer(state, { type: "SET_PERIOD", period: "AM" });
    expect(state.draft?.hour12).toBe(6);
    expect(state.draft?.minute).toBe(30);
    expect(state.draft?.period).toBe("AM");
  });

  it("discards unsaved draft on BACK_DISCARD and preserves persisted alarms", () => {
    let state = createInitialClockState();
    const initialCount = state.alarms.length;
    state = clockReducer(state, { type: "OPEN_ADD_ALARM" });
    state = clockReducer(state, { type: "SET_HOUR_12", hour12: 5 });
    state = clockReducer(state, { type: "BACK_DISCARD" });

    expect(state.screen).toBe("alarm_list");
    expect(state.draft).toBeNull();
    expect(state.alarms.length).toBe(initialCount);
  });

  it("saves a weekday 6:30 AM alarm after removing Sunday and Saturday", () => {
    let state = createInitialClockState();
    state = clockReducer(state, { type: "OPEN_ADD_ALARM" });
    state = clockReducer(state, { type: "SET_PERIOD", period: "AM" });
    state = clockReducer(state, { type: "TOGGLE_DAY", day: "SU" });
    state = clockReducer(state, { type: "TOGGLE_DAY", day: "SA" });
    state = clockReducer(state, { type: "SAVE_ALARM" });

    expect(state.screen).toBe("alarm_list");
    const saved = state.alarms.find((a) => a.hour24 === 6 && a.minute === 30);
    expect(saved).toBeDefined();
    expect(saved?.days).toEqual(["MO", "TU", "WE", "TH", "FR"]);
    expect(saved?.enabled).toBe(true);
  });

  it("NEVER leaks personal alarm labels into controls WS payload", () => {
    let state = createInitialClockState();
    state = clockReducer(state, { type: "OPEN_ADD_ALARM" });
    const revBeforeLabel = state.screenRev;
    state = clockReducer(state, {
      type: "SET_LOCAL_LABEL",
      label: "SUPER_SECRET_CLINIC_VISIT",
    });
    expect(state.screenRev).toBe(revBeforeLabel);

    const editPayload = buildControlsPayload(state, 1, 1);
    expect(validateClientMessage(editPayload)).toBe(true);
    expect(JSON.stringify(editPayload)).not.toContain("SUPER_SECRET_CLINIC_VISIT");
    expect(JSON.stringify(editPayload)).not.toContain("Medicine reminder");

    state = clockReducer(state, { type: "SAVE_ALARM" });
    const listPayload = buildControlsPayload(state, 1, 1);
    expect(validateClientMessage(listPayload)).toBe(true);
    expect(JSON.stringify(listPayload)).not.toContain("SUPER_SECRET_CLINIC_VISIT");
    expect(JSON.stringify(listPayload)).not.toContain("Medicine reminder");
  });

  it("handles demo toolbar seeds: duplicate 6:30, disabled 6:30, missing checked state", () => {
    let state = createInitialClockState();
    state = clockReducer(state, { type: "SEED_DUPLICATE_630" });
    expect(state.alarms.filter((a) => a.hour24 === 6 && a.minute === 30).length).toBe(2);

    state = clockReducer(state, { type: "SEED_DISABLED_630" });
    expect(state.alarms.some((a) => a.hour24 === 6 && a.minute === 30 && !a.enabled)).toBe(true);

    state = clockReducer(state, { type: "TOGGLE_MISSING_CHECKED" });
    state = clockReducer(state, { type: "OPEN_ADD_ALARM" });
    const payload = buildControlsPayload(state, 1, 1);
    const dayControl = payload.controls.find((c) => c.kind === "day_SU");
    expect(dayControl?.checked).toBeNull();
    expect(payload.persistedAlarms.every((a) => a.daysKnown === false)).toBe(true);
    expect(payload.persistedAlarms.every((a) => a.days.length === 0)).toBe(true);
  });

  it("computes identical fingerprint for duplicate snapshots regardless of screenRev", () => {
    const state = createInitialClockState();
    const p1 = buildControlsPayload(state, 0, 0);
    const p2 = buildControlsPayload({ ...state, screenRev: 99 }, 5, 10);
    expect(computeControlsFingerprint(p1)).toBe(computeControlsFingerprint(p2));
  });
});
