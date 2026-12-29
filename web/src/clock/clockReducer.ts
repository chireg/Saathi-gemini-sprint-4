import {
  DAYS,
  WEB_SIM_APP_ID,
  type ControlItem,
  type ControlsMessage,
  type DayCode,
  type PersistedAlarmSummary,
  type ScreenName,
} from "../protocol";

export interface LocalAlarmRecord {
  alarmId: string;
  hour24: number;
  minute: number;
  days: DayCode[];
  enabled: boolean;
  /** Kept strictly local — NEVER serialized into WS messages! */
  localPersonalLabel: string;
}

export interface AlarmDraft {
  alarmId: string | null; // null when creating a brand new alarm
  hour12: number; // 1..12
  minute: number; // 0..59
  period: "AM" | "PM";
  days: DayCode[];
  enabled: boolean;
  /** Kept strictly local — NEVER serialized into WS messages! */
  localPersonalLabel: string;
}

export interface ClockState {
  screen: Exclude<ScreenName, "unknown">;
  alarms: LocalAlarmRecord[];
  draft: AlarmDraft | null;
  screenRev: number;
  /** Demo tool toggle: simulates unreadable day checkbox / repeat state. */
  simulateMissingChecked: boolean;
  nextAlarmSeq: number;
}

export type ClockAction =
  | { type: "SWITCH_TAB"; tab: "alarm_list" | "timer" }
  | { type: "OPEN_ADD_ALARM" }
  | { type: "OPEN_EDIT_ALARM"; alarmId: string }
  | { type: "SET_HOUR_12"; hour12: number }
  | { type: "SET_MINUTE"; minute: number }
  | { type: "SET_PERIOD"; period: "AM" | "PM" }
  | { type: "TOGGLE_DAY"; day: DayCode }
  | { type: "SET_DRAFT_ENABLED"; enabled: boolean }
  | { type: "SET_LOCAL_LABEL"; label: string }
  | { type: "BACK_DISCARD" }
  | { type: "SAVE_ALARM" }
  | { type: "TOGGLE_PERSISTED_ALARM"; alarmId: string }
  | { type: "RESET_DEMO" }
  | { type: "SEED_DUPLICATE_630" }
  | { type: "SEED_DISABLED_630" }
  | { type: "TOGGLE_MISSING_CHECKED" };

export function hour24To12(hour24: number): { hour12: number; period: "AM" | "PM" } {
  const period: "AM" | "PM" = hour24 >= 12 ? "PM" : "AM";
  const mod = hour24 % 12;
  return { hour12: mod === 0 ? 12 : mod, period };
}

export function hour12To24(hour12: number, period: "AM" | "PM"): number {
  const clamped = Math.max(1, Math.min(12, Math.floor(hour12)));
  if (period === "AM") {
    return clamped === 12 ? 0 : clamped;
  }
  return clamped === 12 ? 12 : clamped + 12;
}

export function formatTime12(hour24: number, minute: number): string {
  const { hour12, period } = hour24To12(hour24);
  const mm = String(minute).padStart(2, "0");
  return `${hour12}:${mm} ${period}`;
}

export function sortDays(days: DayCode[]): DayCode[] {
  const set = new Set(days);
  return DAYS.filter((d) => set.has(d));
}

export function createInitialClockState(): ClockState {
  return {
    screen: "alarm_list",
    alarms: [
      {
        alarmId: "a1",
        hour24: 7,
        minute: 15,
        days: ["MO", "TU", "WE", "TH", "FR"],
        enabled: true,
        localPersonalLabel: "Medicine reminder",
      },
    ],
    draft: null,
    screenRev: 1,
    simulateMissingChecked: false,
    nextAlarmSeq: 2,
  };
}

function makeDraftFromAlarm(alarm: LocalAlarmRecord): AlarmDraft {
  const { hour12, period } = hour24To12(alarm.hour24);
  return {
    alarmId: alarm.alarmId,
    hour12,
    minute: alarm.minute,
    period,
    days: sortDays(alarm.days),
    enabled: alarm.enabled,
    localPersonalLabel: alarm.localPersonalLabel,
  };
}

export function clockReducer(state: ClockState, action: ClockAction): ClockState {
  switch (action.type) {
    case "SWITCH_TAB": {
      if (state.screen === action.tab && state.draft === null) {
        return state;
      }
      return {
        ...state,
        screen: action.tab,
        draft: null,
        screenRev: state.screenRev + 1,
      };
    }

    case "OPEN_ADD_ALARM": {
      return {
        ...state,
        screen: "alarm_edit",
        draft: {
          alarmId: null,
          hour12: 6,
          minute: 30,
          period: "PM", // Intentional default PM so AM/PM recovery is naturally exercisable
          days: [...DAYS],
          enabled: true,
          localPersonalLabel: "",
        },
        screenRev: state.screenRev + 1,
      };
    }

    case "OPEN_EDIT_ALARM": {
      const target = state.alarms.find((a) => a.alarmId === action.alarmId);
      if (!target) return state;
      return {
        ...state,
        screen: "alarm_edit",
        draft: makeDraftFromAlarm(target),
        screenRev: state.screenRev + 1,
      };
    }

    case "SET_HOUR_12": {
      if (!state.draft) return state;
      const hour12 = Math.max(1, Math.min(12, Math.floor(action.hour12 || 1)));
      if (state.draft.hour12 === hour12) return state;
      return {
        ...state,
        draft: { ...state.draft, hour12 },
        screenRev: state.screenRev + 1,
      };
    }

    case "SET_MINUTE": {
      if (!state.draft) return state;
      const minute = Math.max(0, Math.min(59, Math.floor(action.minute || 0)));
      if (state.draft.minute === minute) return state;
      return {
        ...state,
        draft: { ...state.draft, minute },
        screenRev: state.screenRev + 1,
      };
    }

    case "SET_PERIOD": {
      if (!state.draft || state.draft.period === action.period) return state;
      // Independent AM/PM toggle: NEVER resets hour12 or minute digits!
      return {
        ...state,
        draft: { ...state.draft, period: action.period },
        screenRev: state.screenRev + 1,
      };
    }

    case "TOGGLE_DAY": {
      if (!state.draft) return state;
      const exists = state.draft.days.includes(action.day);
      const days = exists
        ? state.draft.days.filter((d) => d !== action.day)
        : sortDays([...state.draft.days, action.day]);
      return {
        ...state,
        draft: { ...state.draft, days },
        screenRev: state.screenRev + 1,
      };
    }

    case "SET_DRAFT_ENABLED": {
      if (!state.draft || state.draft.enabled === action.enabled) return state;
      return {
        ...state,
        draft: { ...state.draft, enabled: action.enabled },
        screenRev: state.screenRev + 1,
      };
    }

    case "SET_LOCAL_LABEL": {
      if (!state.draft) return state;
      // Strictly local: does NOT bump screenRev and is NEVER transmitted over WS.
      return {
        ...state,
        draft: { ...state.draft, localPersonalLabel: action.label },
      };
    }

    case "BACK_DISCARD": {
      // Discards unsaved draft and restores persisted alarm_list state.
      return {
        ...state,
        screen: "alarm_list",
        draft: null,
        screenRev: state.screenRev + 1,
      };
    }

    case "SAVE_ALARM": {
      if (!state.draft) return state;
      const hour24 = hour12To24(state.draft.hour12, state.draft.period);
      const sortedDays = sortDays(state.draft.days);
      if (state.draft.alarmId === null) {
        const alarmId = `a${state.nextAlarmSeq}`;
        const nextAlarm: LocalAlarmRecord = {
          alarmId,
          hour24,
          minute: state.draft.minute,
          days: sortedDays,
          enabled: state.draft.enabled,
          localPersonalLabel: state.draft.localPersonalLabel,
        };
        return {
          ...state,
          screen: "alarm_list",
          alarms: [...state.alarms, nextAlarm],
          draft: null,
          nextAlarmSeq: state.nextAlarmSeq + 1,
          screenRev: state.screenRev + 1,
        };
      }
      const nextAlarms = state.alarms.map((alarm) =>
        alarm.alarmId === state.draft!.alarmId
          ? {
              ...alarm,
              hour24,
              minute: state.draft!.minute,
              days: sortedDays,
              enabled: state.draft!.enabled,
              localPersonalLabel: state.draft!.localPersonalLabel,
            }
          : alarm
      );
      return {
        ...state,
        screen: "alarm_list",
        alarms: nextAlarms,
        draft: null,
        screenRev: state.screenRev + 1,
      };
    }

    case "TOGGLE_PERSISTED_ALARM": {
      const nextAlarms = state.alarms.map((a) =>
        a.alarmId === action.alarmId ? { ...a, enabled: !a.enabled } : a
      );
      return {
        ...state,
        alarms: nextAlarms,
        screenRev: state.screenRev + 1,
      };
    }

    case "RESET_DEMO": {
      const fresh = createInitialClockState();
      return {
        ...fresh,
        screenRev: state.screenRev + 1,
      };
    }

    case "SEED_DUPLICATE_630": {
      const firstId = `a${state.nextAlarmSeq}`;
      const secondId = `a${state.nextAlarmSeq + 1}`;
      const dupes: LocalAlarmRecord[] = [
        {
          alarmId: firstId,
          hour24: 6,
          minute: 30,
          days: ["MO", "TU", "WE", "TH", "FR"],
          enabled: true,
          localPersonalLabel: "Secret local label A",
        },
        {
          alarmId: secondId,
          hour24: 6,
          minute: 30,
          days: [...DAYS],
          enabled: true,
          localPersonalLabel: "Secret local label B",
        },
      ];
      return {
        ...state,
        screen: "alarm_list",
        draft: null,
        alarms: [...state.alarms, ...dupes],
        nextAlarmSeq: state.nextAlarmSeq + 2,
        screenRev: state.screenRev + 1,
      };
    }

    case "SEED_DISABLED_630": {
      const alarmId = `a${state.nextAlarmSeq}`;
      const disabledAlarm: LocalAlarmRecord = {
        alarmId,
        hour24: 6,
        minute: 30,
        days: ["MO", "TU", "WE", "TH", "FR"],
        enabled: false,
        localPersonalLabel: "Disabled local label",
      };
      return {
        ...state,
        screen: "alarm_list",
        draft: null,
        alarms: [...state.alarms, disabledAlarm],
        nextAlarmSeq: state.nextAlarmSeq + 1,
        screenRev: state.screenRev + 1,
      };
    }

    case "TOGGLE_MISSING_CHECKED": {
      return {
        ...state,
        simulateMissingChecked: !state.simulateMissingChecked,
        screenRev: state.screenRev + 1,
      };
    }
  }
}

const DAY_ENGLISH_NAMES: Record<DayCode, string> = {
  SU: "Sunday",
  MO: "Monday",
  TU: "Tuesday",
  WE: "Wednesday",
  TH: "Thursday",
  FR: "Friday",
  SA: "Saturday",
};

export function makeControlId(screenRev: number, suffix: string): string {
  return `r${screenRev}_${suffix}`;
}

export function buildControlsPayload(
  state: ClockState,
  goalRev: number,
  guidanceRev: number
): ControlsMessage {
  const rev = state.screenRev;
  const controls: ControlItem[] = [
    {
      id: makeControlId(rev, "tab_alarm"),
      role: "tab",
      kind: "tab_alarm",
      label: "Alarm",
      checked: null,
      enabled: true,
      visible: true,
      selected: state.screen === "alarm_list" || state.screen === "alarm_edit",
      alarmId: null,
      hour24: null,
      minute: null,
      days: null,
    },
    {
      id: makeControlId(rev, "tab_timer"),
      role: "tab",
      kind: "tab_timer",
      label: "Timer",
      checked: null,
      enabled: true,
      visible: true,
      selected: state.screen === "timer",
      alarmId: null,
      hour24: null,
      minute: null,
      days: null,
    },
  ];

  if (state.screen === "alarm_list") {
    controls.push({
      id: makeControlId(rev, "add_alarm"),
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
    });

    for (const alarm of state.alarms) {
      // Strictly omit alarm.localPersonalLabel!
      controls.push({
        id: makeControlId(rev, `alarm_${alarm.alarmId}`),
        role: "alarm_row",
        kind: "alarm_row",
        label: formatTime12(alarm.hour24, alarm.minute),
        checked: null,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: alarm.alarmId,
        hour24: alarm.hour24,
        minute: alarm.minute,
        days: state.simulateMissingChecked ? null : sortDays(alarm.days),
      });
      controls.push({
        id: makeControlId(rev, `switch_${alarm.alarmId}`),
        role: "switch",
        kind: "enable_switch",
        label: `Enable ${formatTime12(alarm.hour24, alarm.minute)}`,
        checked: alarm.enabled,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: alarm.alarmId,
        hour24: alarm.hour24,
        minute: alarm.minute,
        days: state.simulateMissingChecked ? null : sortDays(alarm.days),
      });
    }
  } else if (state.screen === "alarm_edit" && state.draft) {
    const draftHour24 = hour12To24(state.draft.hour12, state.draft.period);
    controls.push(
      {
        id: makeControlId(rev, "hour"),
        role: "time_hour",
        kind: "hour_field",
        label: String(state.draft.hour12),
        checked: null,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: state.draft.alarmId,
        hour24: draftHour24,
        minute: state.draft.minute,
        days: null,
      },
      {
        id: makeControlId(rev, "minute"),
        role: "time_minute",
        kind: "minute_field",
        label: String(state.draft.minute).padStart(2, "0"),
        checked: null,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: state.draft.alarmId,
        hour24: draftHour24,
        minute: state.draft.minute,
        days: null,
      },
      {
        id: makeControlId(rev, "am"),
        role: "period_am",
        kind: "period_am",
        label: "AM",
        checked: null,
        enabled: true,
        visible: true,
        selected: state.draft.period === "AM",
        alarmId: state.draft.alarmId,
        hour24: draftHour24,
        minute: state.draft.minute,
        days: null,
      },
      {
        id: makeControlId(rev, "pm"),
        role: "period_pm",
        kind: "period_pm",
        label: "PM",
        checked: null,
        enabled: true,
        visible: true,
        selected: state.draft.period === "PM",
        alarmId: state.draft.alarmId,
        hour24: draftHour24,
        minute: state.draft.minute,
        days: null,
      }
    );

    for (const day of DAYS) {
      controls.push({
        id: makeControlId(rev, day.toLowerCase()),
        role: "checkbox",
        kind: `day_${day}`,
        label: DAY_ENGLISH_NAMES[day],
        checked: state.simulateMissingChecked ? null : state.draft.days.includes(day),
        enabled: true,
        visible: true,
        selected: null,
        alarmId: state.draft.alarmId,
        hour24: null,
        minute: null,
        days: null,
      });
    }

    controls.push(
      {
        id: makeControlId(rev, "enable"),
        role: "switch",
        kind: "enable_switch",
        label: "Alarm enabled",
        checked: state.draft.enabled,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: state.draft.alarmId,
        hour24: draftHour24,
        minute: state.draft.minute,
        days: null,
      },
      {
        id: makeControlId(rev, "back"),
        role: "back",
        kind: "back",
        label: "Back",
        checked: null,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: null,
        hour24: null,
        minute: null,
        days: null,
      },
      {
        id: makeControlId(rev, "save"),
        role: "save",
        kind: "save",
        label: "Save",
        checked: null,
        enabled: true,
        visible: true,
        selected: null,
        alarmId: state.draft.alarmId,
        hour24: draftHour24,
        minute: state.draft.minute,
        days: state.simulateMissingChecked ? null : sortDays(state.draft.days),
      }
    );
  }

  const persistedAlarms: PersistedAlarmSummary[] = state.alarms.map((alarm) => ({
    alarmId: alarm.alarmId,
    hour24: alarm.hour24,
    minute: alarm.minute,
    days: state.simulateMissingChecked ? [] : sortDays(alarm.days),
    enabled: alarm.enabled,
    daysKnown: !state.simulateMissingChecked,
  }));

  return {
    type: "controls",
    screen: state.screen,
    screenRev: rev,
    goalRev,
    guidanceRev,
    appId: WEB_SIM_APP_ID,
    controls,
    persistedAlarms,
  };
}

/**
 * Canonical observation fingerprint ignoring revision numbers so duplicate
 * snapshots are suppressed cleanly without masking real UI changes.
 */
export function computeControlsFingerprint(msg: ControlsMessage): string {
  const semanticControls = msg.controls.map((c) => ({
    role: c.role,
    kind: c.kind,
    label: c.label,
    checked: c.checked,
    enabled: c.enabled,
    visible: c.visible,
    selected: c.selected,
    alarmId: c.alarmId,
    hour24: c.hour24,
    minute: c.minute,
    days: c.days,
  }));
  return JSON.stringify({
    screen: msg.screen,
    appId: msg.appId,
    controls: semanticControls,
    persistedAlarms: msg.persistedAlarms,
  });
}
