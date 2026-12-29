export const WEB_SIM_APP_ID = "saathi.web.sim_clock" as const;

export const DAYS = ["SU", "MO", "TU", "WE", "TH", "FR", "SA"] as const;
export type DayCode = (typeof DAYS)[number];

export const SCREEN_NAMES = [
  "alarm_list",
  "timer",
  "alarm_edit",
  "time_picker",
  "repeat",
  "unknown",
] as const;
export type ScreenName = (typeof SCREEN_NAMES)[number];

export const CONTROL_ROLES = [
  "button",
  "tab",
  "checkbox",
  "switch",
  "time_hour",
  "time_minute",
  "period_am",
  "period_pm",
  "alarm_row",
  "back",
  "save",
] as const;
export type ControlRole = (typeof CONTROL_ROLES)[number];

export const CONTROL_KINDS = [
  "tab_alarm",
  "tab_timer",
  "add_alarm",
  "alarm_row",
  "hour_field",
  "minute_field",
  "period_am",
  "period_pm",
  "day_SU",
  "day_MO",
  "day_TU",
  "day_WE",
  "day_TH",
  "day_FR",
  "day_SA",
  "enable_switch",
  "save",
  "back",
  "repeat_open",
  "other",
] as const;
export type ControlKind = (typeof CONTROL_KINDS)[number];

export const SESSION_MODES = ["auto", "deterministic", "gemini_live"] as const;
export type RequestedSessionMode = (typeof SESSION_MODES)[number];

export const ACTIVE_MODES = ["gemini_live", "deterministic", "fixture"] as const;
export type ActiveSessionMode = (typeof ACTIVE_MODES)[number];

export const SESSION_STATUSES = [
  "listening",
  "thinking",
  "speaking",
  "paused",
  "disconnected",
] as const;
export type SessionStatus = (typeof SESSION_STATUSES)[number];

export const HINT_STATUSES = ["active", "completed", "clarify", "stuck"] as const;
export type HintStatus = (typeof HINT_STATUSES)[number];

export const INTERRUPT_REASONS = [
  "barge_in",
  "user_action",
  "language_change",
  "goal_change",
] as const;
export type InterruptReason = (typeof INTERRUPT_REASONS)[number];

export const PAUSE_REASONS = [
  "left_clock",
  "permission_revoked",
  "screen_locked",
  "user_pause",
] as const;
export type PauseReason = (typeof PAUSE_REASONS)[number];

export interface GoalSpec {
  hour24: number;
  minute: number;
  days: DayCode[];
  enabled: boolean;
}

export interface ControlItem {
  id: string;
  role: ControlRole;
  kind: ControlKind;
  label: string;
  checked: boolean | null;
  enabled: boolean;
  visible: boolean;
  selected: boolean | null;
  alarmId: string | null;
  hour24: number | null;
  minute: number | null;
  days: DayCode[] | null;
}

export interface PersistedAlarmSummary {
  alarmId: string;
  hour24: number;
  minute: number;
  days: DayCode[];
  enabled: boolean;
  daysKnown: boolean;
}

// --- Client -> Server Messages ---

export interface StartMessage {
  type: "start";
  clientKind: "web_sim";
  locale: string;
  micAvailable: boolean;
  goal: GoalSpec | null;
  mode: RequestedSessionMode;
  audioFrameProtocol?: number;
}

export interface LanguageMessage {
  type: "language";
  locale: string;
  source: "manual" | "spoken";
}

export interface GoalUpdateMessage {
  type: "goal_update";
  goalRev: number;
  hour24: number;
  minute: number;
  days: DayCode[];
  enabled: boolean;
}

export interface ControlsMessage {
  type: "controls";
  screen: ScreenName;
  screenRev: number;
  goalRev: number;
  guidanceRev: number;
  appId: typeof WEB_SIM_APP_ID;
  controls: ControlItem[];
  persistedAlarms: PersistedAlarmSummary[];
}

export interface HighlightResultMessage {
  type: "highlight_result";
  requestId: string;
  controlId: string;
  screenRev: number;
  goalRev: number;
  guidanceRev: number;
  rendered: boolean;
  reason: string | null;
}

export interface InterruptMessage {
  type: "interrupt";
  reason: InterruptReason;
  playbackGen: number;
}

export interface TextInputMessage {
  type: "text_input";
  text: string;
  screenRev: number;
  goalRev: number;
}

export interface RepeatMessage {
  type: "repeat";
  screenRev: number;
  goalRev: number;
  guidanceRev: number;
}

export interface PauseMessage {
  type: "pause";
  reason: PauseReason;
}

export interface ResumeMessage {
  type: "resume";
  reason: "user_resume";
}

export interface StopMessage {
  type: "stop";
  reason: "user_stop";
}

export type ClientMessage =
  | StartMessage
  | LanguageMessage
  | GoalUpdateMessage
  | ControlsMessage
  | HighlightResultMessage
  | InterruptMessage
  | TextInputMessage
  | RepeatMessage
  | PauseMessage
  | ResumeMessage
  | StopMessage;

// --- Server -> Client Messages ---

export interface SessionReadyMessage {
  type: "session_ready";
  sessionId: string;
  modelId: string;
  mode: ActiveSessionMode;
  locale: string;
  audioInHz: number;
  audioOutHz: number;
  fixtureMode: boolean;
  audioFrameProtocol?: number;
}

export interface StateMessage {
  type: "state";
  status: SessionStatus;
  playbackGen: number;
}

export interface GoalMessage {
  type: "goal";
  goalRev: number;
  hour24: number;
  minute: number;
  days: DayCode[];
  enabled: boolean;
  confirmed: boolean;
}

export interface HintMessage {
  type: "hint";
  guidanceRev: number;
  screenRev: number;
  goalRev: number;
  locale: string;
  text: string;
  speak: boolean;
  playbackGen: number;
  status: HintStatus;
}

export interface HighlightMessage {
  type: "highlight";
  requestId: string;
  controlId: string;
  screenRev: number;
  goalRev: number;
  guidanceRev: number;
  cueLabel: string;
}

export interface ClearHighlightMessage {
  type: "clear_highlight";
  reason: string;
  screenRev: number;
  guidanceRev: number;
  playbackGen: number;
}

export interface TranscriptMessage {
  type: "transcript";
  role: "user" | "assistant";
  text: string;
  final: boolean;
}

export interface ErrorMessage {
  type: "error";
  code: string;
  message: string;
  recoverable: boolean;
}

export interface StoppedMessage {
  type: "stopped";
  reason: string;
}

export type ServerMessage =
  | SessionReadyMessage
  | StateMessage
  | GoalMessage
  | HintMessage
  | HighlightMessage
  | ClearHighlightMessage
  | TranscriptMessage
  | ErrorMessage
  | StoppedMessage;

// --- Runtime Validation Helpers (strict allowlist) ---

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function hasExactKeys(obj: Record<string, unknown>, allowed: readonly string[]): boolean {
  const keys = Object.keys(obj);
  if (keys.length !== allowed.length) return false;
  const set = new Set(allowed);
  return keys.every((k) => set.has(k));
}

function hasAllowedKeysWithOptional(
  obj: Record<string, unknown>,
  required: readonly string[],
  optional: readonly string[]
): boolean {
  const keys = Object.keys(obj);
  const reqSet = new Set(required);
  const optSet = new Set(optional);
  let requiredCount = 0;
  for (const k of keys) {
    if (reqSet.has(k)) {
      requiredCount += 1;
    } else if (!optSet.has(k)) {
      return false;
    }
  }
  return requiredCount === reqSet.size;
}

function isAudioFrameProtocol(v: unknown): v is number {
  return v === 0 || v === 1;
}

function isString(v: unknown): v is string {
  return typeof v === "string";
}

function isBool(v: unknown): v is boolean {
  return typeof v === "boolean";
}

function isNullableBool(v: unknown): v is boolean | null {
  return v === null || typeof v === "boolean";
}

function isNonNegInt(v: unknown): v is number {
  return typeof v === "number" && Number.isInteger(v) && v >= 0;
}

function isHour24(v: unknown): v is number {
  return typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= 23;
}

function isMinute(v: unknown): v is number {
  return typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= 59;
}

function isOneOf<T extends string>(v: unknown, list: readonly T[]): v is T {
  return typeof v === "string" && (list as readonly string[]).includes(v);
}

function isDayArray(v: unknown): v is DayCode[] {
  return Array.isArray(v) && v.every((d) => isOneOf(d, DAYS));
}

function isValidGoalSpec(v: unknown): v is GoalSpec {
  if (!isRecord(v)) return false;
  if (!hasExactKeys(v, ["hour24", "minute", "days", "enabled"])) return false;
  return isHour24(v.hour24) && isMinute(v.minute) && isDayArray(v.days) && isBool(v.enabled);
}

function isValidControlItem(v: unknown): v is ControlItem {
  if (!isRecord(v)) return false;
  if (
    !hasExactKeys(v, [
      "id",
      "role",
      "kind",
      "label",
      "checked",
      "enabled",
      "visible",
      "selected",
      "alarmId",
      "hour24",
      "minute",
      "days",
    ])
  ) {
    return false;
  }
  return (
    isString(v.id) &&
    isOneOf(v.role, CONTROL_ROLES) &&
    isOneOf(v.kind, CONTROL_KINDS) &&
    isString(v.label) &&
    isNullableBool(v.checked) &&
    isBool(v.enabled) &&
    isBool(v.visible) &&
    isNullableBool(v.selected) &&
    (v.alarmId === null || isString(v.alarmId)) &&
    (v.hour24 === null || isHour24(v.hour24)) &&
    (v.minute === null || isMinute(v.minute)) &&
    (v.days === null || isDayArray(v.days))
  );
}

function isValidPersistedAlarm(v: unknown): v is PersistedAlarmSummary {
  if (!isRecord(v)) return false;
  if (!hasExactKeys(v, ["alarmId", "hour24", "minute", "days", "enabled", "daysKnown"])) {
    return false;
  }
  return (
    isString(v.alarmId) &&
    isHour24(v.hour24) &&
    isMinute(v.minute) &&
    isDayArray(v.days) &&
    isBool(v.enabled) &&
    isBool(v.daysKnown)
  );
}

export function validateClientMessage(value: unknown): value is ClientMessage {
  if (!isRecord(value) || !isString(value.type)) return false;

  switch (value.type) {
    case "start":
      return (
        hasAllowedKeysWithOptional(
          value,
          ["type", "clientKind", "locale", "micAvailable", "goal", "mode"],
          ["audioFrameProtocol"]
        ) &&
        value.clientKind === "web_sim" &&
        isString(value.locale) &&
        isBool(value.micAvailable) &&
        (value.goal === null || isValidGoalSpec(value.goal)) &&
        isOneOf(value.mode, SESSION_MODES) &&
        (value.audioFrameProtocol === undefined || isAudioFrameProtocol(value.audioFrameProtocol))
      );
    case "language":
      return (
        hasExactKeys(value, ["type", "locale", "source"]) &&
        isString(value.locale) &&
        (value.source === "manual" || value.source === "spoken")
      );
    case "goal_update":
      return (
        hasExactKeys(value, ["type", "goalRev", "hour24", "minute", "days", "enabled"]) &&
        isNonNegInt(value.goalRev) &&
        isHour24(value.hour24) &&
        isMinute(value.minute) &&
        isDayArray(value.days) &&
        isBool(value.enabled)
      );
    case "controls":
      return (
        hasExactKeys(value, [
          "type",
          "screen",
          "screenRev",
          "goalRev",
          "guidanceRev",
          "appId",
          "controls",
          "persistedAlarms",
        ]) &&
        isOneOf(value.screen, SCREEN_NAMES) &&
        isNonNegInt(value.screenRev) &&
        isNonNegInt(value.goalRev) &&
        isNonNegInt(value.guidanceRev) &&
        value.appId === WEB_SIM_APP_ID &&
        Array.isArray(value.controls) &&
        value.controls.every(isValidControlItem) &&
        Array.isArray(value.persistedAlarms) &&
        value.persistedAlarms.every(isValidPersistedAlarm)
      );
    case "highlight_result":
      return (
        hasExactKeys(value, [
          "type",
          "requestId",
          "controlId",
          "screenRev",
          "goalRev",
          "guidanceRev",
          "rendered",
          "reason",
        ]) &&
        isString(value.requestId) &&
        isString(value.controlId) &&
        isNonNegInt(value.screenRev) &&
        isNonNegInt(value.goalRev) &&
        isNonNegInt(value.guidanceRev) &&
        isBool(value.rendered) &&
        (value.reason === null || isString(value.reason))
      );
    case "interrupt":
      return (
        hasExactKeys(value, ["type", "reason", "playbackGen"]) &&
        isOneOf(value.reason, INTERRUPT_REASONS) &&
        isNonNegInt(value.playbackGen)
      );
    case "text_input":
      return (
        hasExactKeys(value, ["type", "text", "screenRev", "goalRev"]) &&
        isString(value.text) &&
        value.text.length <= 500 &&
        isNonNegInt(value.screenRev) &&
        isNonNegInt(value.goalRev)
      );
    case "repeat":
      return (
        hasExactKeys(value, ["type", "screenRev", "goalRev", "guidanceRev"]) &&
        isNonNegInt(value.screenRev) &&
        isNonNegInt(value.goalRev) &&
        isNonNegInt(value.guidanceRev)
      );
    case "pause":
      return (
        hasExactKeys(value, ["type", "reason"]) &&
        isOneOf(value.reason, PAUSE_REASONS)
      );
    case "resume":
      return hasExactKeys(value, ["type", "reason"]) && value.reason === "user_resume";
    case "stop":
      return hasExactKeys(value, ["type", "reason"]) && value.reason === "user_stop";
    default:
      return false;
  }
}

export function serializeClientMessage(msg: ClientMessage): string {
  if (!validateClientMessage(msg)) {
    throw new Error(`Refusing to send invalid client message of type "${String((msg as { type?: unknown }).type)}"`);
  }
  return JSON.stringify(msg);
}

export function parseServerMessage(raw: string): ServerMessage | null {
  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isRecord(parsed) || !isString(parsed.type)) return null;

  switch (parsed.type) {
    case "session_ready":
      if (
        hasAllowedKeysWithOptional(
          parsed,
          [
            "type",
            "sessionId",
            "modelId",
            "mode",
            "locale",
            "audioInHz",
            "audioOutHz",
            "fixtureMode",
          ],
          ["audioFrameProtocol"]
        ) &&
        isString(parsed.sessionId) &&
        isString(parsed.modelId) &&
        isOneOf(parsed.mode, ACTIVE_MODES) &&
        isString(parsed.locale) &&
        isNonNegInt(parsed.audioInHz) &&
        isNonNegInt(parsed.audioOutHz) &&
        isBool(parsed.fixtureMode) &&
        (parsed.audioFrameProtocol === undefined ||
          isAudioFrameProtocol(parsed.audioFrameProtocol))
      ) {
        return parsed as unknown as SessionReadyMessage;
      }
      return null;

    case "state":
      if (
        hasExactKeys(parsed, ["type", "status", "playbackGen"]) &&
        isOneOf(parsed.status, SESSION_STATUSES) &&
        isNonNegInt(parsed.playbackGen)
      ) {
        return parsed as unknown as StateMessage;
      }
      return null;

    case "goal":
      if (
        hasExactKeys(parsed, [
          "type",
          "goalRev",
          "hour24",
          "minute",
          "days",
          "enabled",
          "confirmed",
        ]) &&
        isNonNegInt(parsed.goalRev) &&
        isHour24(parsed.hour24) &&
        isMinute(parsed.minute) &&
        isDayArray(parsed.days) &&
        isBool(parsed.enabled) &&
        isBool(parsed.confirmed)
      ) {
        return parsed as unknown as GoalMessage;
      }
      return null;

    case "hint":
      if (
        hasExactKeys(parsed, [
          "type",
          "guidanceRev",
          "screenRev",
          "goalRev",
          "locale",
          "text",
          "speak",
          "playbackGen",
          "status",
        ]) &&
        isNonNegInt(parsed.guidanceRev) &&
        isNonNegInt(parsed.screenRev) &&
        isNonNegInt(parsed.goalRev) &&
        isString(parsed.locale) &&
        isString(parsed.text) &&
        isBool(parsed.speak) &&
        isNonNegInt(parsed.playbackGen) &&
        isOneOf(parsed.status, HINT_STATUSES)
      ) {
        return parsed as unknown as HintMessage;
      }
      return null;

    case "highlight":
      if (
        hasExactKeys(parsed, [
          "type",
          "requestId",
          "controlId",
          "screenRev",
          "goalRev",
          "guidanceRev",
          "cueLabel",
        ]) &&
        isString(parsed.requestId) &&
        isString(parsed.controlId) &&
        isNonNegInt(parsed.screenRev) &&
        isNonNegInt(parsed.goalRev) &&
        isNonNegInt(parsed.guidanceRev) &&
        isString(parsed.cueLabel)
      ) {
        return parsed as unknown as HighlightMessage;
      }
      return null;

    case "clear_highlight":
      if (
        hasExactKeys(parsed, ["type", "reason", "screenRev", "guidanceRev", "playbackGen"]) &&
        isString(parsed.reason) &&
        isNonNegInt(parsed.screenRev) &&
        isNonNegInt(parsed.guidanceRev) &&
        isNonNegInt(parsed.playbackGen)
      ) {
        return parsed as unknown as ClearHighlightMessage;
      }
      return null;

    case "transcript":
      if (
        hasExactKeys(parsed, ["type", "role", "text", "final"]) &&
        (parsed.role === "user" || parsed.role === "assistant") &&
        isString(parsed.text) &&
        isBool(parsed.final)
      ) {
        return parsed as unknown as TranscriptMessage;
      }
      return null;

    case "error":
      if (
        hasExactKeys(parsed, ["type", "code", "message", "recoverable"]) &&
        isString(parsed.code) &&
        isString(parsed.message) &&
        isBool(parsed.recoverable)
      ) {
        return parsed as unknown as ErrorMessage;
      }
      return null;

    case "stopped":
      if (hasExactKeys(parsed, ["type", "reason"]) && isString(parsed.reason)) {
        return parsed as unknown as StoppedMessage;
      }
      return null;

    default:
      return null;
  }
}

export const WS_BEARER_SUBPROTOCOL_PREFIX = "saathi.bearer." as const;

export function buildWebSocketUrl(loc: Pick<Location, "protocol" | "host"> = window.location): string {
  const wsProto = loc.protocol === "https:" ? "wss:" : "ws:";
  return `${wsProto}//${loc.host}/ws`;
}

export function buildWebSocketProtocols(token?: string | null): string[] | undefined {
  if (typeof token !== "string") return undefined;
  const trimmed = token.trim();
  if (!trimmed) return undefined;
  return [`${WS_BEARER_SUBPROTOCOL_PREFIX}${trimmed}`];
}

// ============================================================================
// Protocol v2 — Generic App-Agnostic UI Observation & Guidance Contracts
// Strictly additive: all v1 Clock models & validators above remain 100% intact.
// ============================================================================

export const ELEMENT_ROLES = [
  "button",
  "switch",
  "checkbox",
  "tab",
  "text_field",
  "list_item",
  "slider",
  "link",
  "dialog",
  "menu",
  "heading",
  "icon",
  "other",
] as const;
export type ElementRole = (typeof ELEMENT_ROLES)[number];

export const ORIENTATIONS = ["portrait", "landscape"] as const;
export type ScreenOrientation = (typeof ORIENTATIONS)[number];

export const SAFETY_CLASSIFICATIONS = [
  "safe",
  "caution",
  "privacy_blocked",
  "refused",
] as const;
export type SafetyClassification = (typeof SAFETY_CLASSIFICATIONS)[number];

export const SESSION_PHASES = [
  "IDLE",
  "INITIALIZING",
  "CONNECTING",
  "CONNECTED",
  "LISTENING",
  "PROCESSING",
  "SPEAKING",
  "WAITING_FOR_USER",
  "RECONNECTING",
  "OFFLINE",
  "PAUSED",
  "PRIVACY_RESTRICTED",
  "FAILED",
  "TERMINATED",
] as const;
export type SessionPhase = (typeof SESSION_PHASES)[number];

export const ERROR_CATEGORIES = [
  "recoverable",
  "retryable",
  "user_action_required",
  "permission",
  "authentication",
  "connectivity",
  "model",
  "safety",
  "fatal",
] as const;
export type ErrorCategory = (typeof ERROR_CATEGORIES)[number];

export interface UiElement {
  id: string;
  parentId: string | null;
  childIds: string[];
  text: string | null;
  contentDescription: string | null;
  resourceId: string | null;
  role: ElementRole;
  boundsNorm: [number, number, number, number] | null;
  clickable: boolean;
  scrollable: boolean;
  checkable: boolean;
  checked: boolean | null;
  enabled: boolean;
  selected: boolean | null;
  visible: boolean;
  sensitiveRedacted: boolean;
}

// --- Client -> Server (v2) ---

export interface ScreenObservationMessage {
  type: "screen_observation";
  appPackage: string;
  appLabel: string | null;
  activityName: string | null;
  screenTitle: string | null;
  screenVersion: number;
  timestampMs: number;
  viewportWidth: number;
  viewportHeight: number;
  orientation: ScreenOrientation;
  elements: UiElement[];
  sensitiveDetected: boolean;
  visualFallbackAllowed: boolean;
  visualSummary: string | null;
  goalRev: number;
  guidanceRev: number;
}

export interface TaskIntentMessage {
  type: "task_intent";
  intentText: string;
  locale: string;
  screenVersion: number;
  goalRev: number;
  resumedAfterDisconnect?: boolean;
}

export interface PrivacyStateMessage {
  type: "privacy_state";
  active: boolean;
  reason: string;
  micMuted: boolean;
  userConfirmedResume: boolean;
}

export interface VoiceConfigMessage {
  type: "voice_config";
  locale: string;
  voiceId: string;
  speechRate: number;
}

export type ExecutionMode = "guide" | "auto";
export type ActionKind =
  | "tap"
  | "long_press"
  | "scroll_down"
  | "scroll_up"
  | "swipe_left"
  | "swipe_right"
  | "adjust_slider"
  | "navigate_back"
  | "go_home"
  | "open_app"
  | "type_text";

export interface ExecutionModeMessage {
  type: "execution_mode";
  executionMode: ExecutionMode;
}

export interface ActionResultMessage {
  type: "action_result";
  requestId: string;
  action: ActionKind;
  targetElementId: string | null;
  screenVersion: number;
  goalRev: number;
  guidanceRev: number;
  executed: boolean;
  reason: string | null;
}

export interface AudioEndMessage {
  type: "audio_end";
  reason?: string;
}

export interface PerformActionMessage {
  type: "perform_action";
  requestId: string;
  action: ActionKind;
  targetElementId: string | null;
  text: string | null;
  appName: string | null;
  submit?: boolean;
  sliderPercent?: number | null;
  screenVersion: number;
  goalRev: number;
  guidanceRev: number;
  cueLabel: string;
}

export type ClientMessageV2 =
  | ClientMessage
  | ScreenObservationMessage
  | TaskIntentMessage
  | PrivacyStateMessage
  | VoiceConfigMessage
  | ExecutionModeMessage
  | ActionResultMessage
  | AudioEndMessage;

// --- Server -> Client (v2) ---

export interface SessionStateMessage {
  type: "session_state";
  phase: SessionPhase;
  reason: string | null;
  transitionSeq: number;
  playbackGen: number;
}

export interface TypedErrorMessage {
  type: "typed_error";
  diagnosticCode: string;
  category: ErrorCategory;
  userMessage: string;
  recoveryAction: string;
  retryable: boolean;
  retryAfterMs: number | null;
  targetUiState: string;
}

export interface AgentGuidanceMessage {
  type: "agent_guidance";
  currentGoal: string;
  screenInterpretation: string;
  recommendedAction: string;
  targetElementId: string | null;
  supportingEvidence: string[];
  expectedNextState: string;
  verificationCriteria: string;
  clarificationNeeded: boolean;
  clarificationQuestion: string | null;
  spokenInstruction: string;
  safetyClassification: SafetyClassification;
  screenVersion: number;
  guidanceRev: number;
  routingLevel: 0 | 1 | 2 | 3;
  playbackGen: number;
  cueLabel: string | null;
  highlightRendered: boolean;
}

export interface TaskCompletedMessage {
  type: "task_completed";
  summary: string;
  verifiedEvidence: string[];
  totalSteps: number;
  routingLevelsUsed: Array<0 | 1 | 2 | 3>;
  suggestedNextStep?: string | null;
  offerPrompt?: string | null;
}

export type ServerMessageV2 =
  | ServerMessage
  | SessionStateMessage
  | TypedErrorMessage
  | AgentGuidanceMessage
  | TaskCompletedMessage
  | PerformActionMessage;

// --- v2 Runtime Validation Helpers ---

function isBoundsNorm(v: unknown): v is [number, number, number, number] {
  if (!Array.isArray(v) || v.length !== 4) return false;
  if (!v.every((n) => typeof n === "number" && Number.isFinite(n) && n >= 0 && n <= 1)) {
    return false;
  }
  return v[2] >= v[0] && v[3] >= v[1];
}

function isRoutingLevel(v: unknown): v is 0 | 1 | 2 | 3 {
  return typeof v === "number" && Number.isInteger(v) && v >= 0 && v <= 3;
}

export function isValidUiElement(v: unknown): v is UiElement {
  if (!isRecord(v)) return false;
  return (
    isString(v.id) &&
    (v.parentId === null || isString(v.parentId)) &&
    Array.isArray(v.childIds) &&
    v.childIds.every(isString) &&
    (v.text === null || (isString(v.text) && v.text.length <= 160)) &&
    (v.contentDescription === null ||
      (isString(v.contentDescription) && v.contentDescription.length <= 160)) &&
    (v.resourceId === null || isString(v.resourceId)) &&
    isOneOf(v.role, ELEMENT_ROLES) &&
    (v.boundsNorm === null || isBoundsNorm(v.boundsNorm)) &&
    isBool(v.clickable) &&
    isBool(v.scrollable) &&
    isBool(v.checkable) &&
    isNullableBool(v.checked) &&
    isBool(v.enabled) &&
    isNullableBool(v.selected) &&
    isBool(v.visible) &&
    isBool(v.sensitiveRedacted)
  );
}

export function validateClientMessageV2(value: unknown): value is ClientMessageV2 {
  if (validateClientMessage(value)) return true;
  if (!isRecord(value) || !isString(value.type)) return false;

  switch (value.type) {
    case "screen_observation":
      return (
        hasExactKeys(value, [
          "type",
          "appPackage",
          "appLabel",
          "activityName",
          "screenTitle",
          "screenVersion",
          "timestampMs",
          "viewportWidth",
          "viewportHeight",
          "orientation",
          "elements",
          "sensitiveDetected",
          "visualFallbackAllowed",
          "visualSummary",
          "goalRev",
          "guidanceRev",
        ]) &&
        isString(value.appPackage) &&
        (value.appLabel === null || isString(value.appLabel)) &&
        (value.activityName === null || isString(value.activityName)) &&
        (value.screenTitle === null || isString(value.screenTitle)) &&
        isNonNegInt(value.screenVersion) &&
        isNonNegInt(value.timestampMs) &&
        typeof value.viewportWidth === "number" &&
        Number.isInteger(value.viewportWidth) &&
        value.viewportWidth > 0 &&
        typeof value.viewportHeight === "number" &&
        Number.isInteger(value.viewportHeight) &&
        value.viewportHeight > 0 &&
        isOneOf(value.orientation, ORIENTATIONS) &&
        Array.isArray(value.elements) &&
        value.elements.length <= 200 &&
        value.elements.every(isValidUiElement) &&
        isBool(value.sensitiveDetected) &&
        isBool(value.visualFallbackAllowed) &&
        (value.visualSummary === null ||
          (isString(value.visualSummary) && value.visualSummary.length <= 400)) &&
        isNonNegInt(value.goalRev) &&
        isNonNegInt(value.guidanceRev)
      );
    case "task_intent": {
      const legacy = hasExactKeys(value, ["type", "intentText", "locale", "screenVersion", "goalRev"]);
      const withResume = hasExactKeys(value, [
        "type",
        "intentText",
        "locale",
        "screenVersion",
        "goalRev",
        "resumedAfterDisconnect",
      ]);
      return (
        (legacy || withResume) &&
        isString(value.intentText) &&
        value.intentText.length >= 1 &&
        value.intentText.length <= 400 &&
        isString(value.locale) &&
        isNonNegInt(value.screenVersion) &&
        isNonNegInt(value.goalRev) &&
        (!withResume || isBool(value.resumedAfterDisconnect))
      );
    }
    case "privacy_state":
      return (
        hasExactKeys(value, ["type", "active", "reason", "micMuted", "userConfirmedResume"]) &&
        isBool(value.active) &&
        isString(value.reason) &&
        value.reason.length >= 1 &&
        value.reason.length <= 128 &&
        isBool(value.micMuted) &&
        isBool(value.userConfirmedResume)
      );
    case "voice_config":
      return (
        hasExactKeys(value, ["type", "locale", "voiceId", "speechRate"]) &&
        isString(value.locale) &&
        isString(value.voiceId) &&
        value.voiceId.length <= 64 &&
        typeof value.speechRate === "number" &&
        Number.isFinite(value.speechRate) &&
        value.speechRate >= 0.5 &&
        value.speechRate <= 2.0
      );
    default:
      return false;
  }
}

export function serializeClientMessageV2(msg: ClientMessageV2): string {
  if (!validateClientMessageV2(msg)) {
    throw new Error(
      `Refusing to send invalid client v2 message of type "${String((msg as { type?: unknown }).type)}"`
    );
  }
  return JSON.stringify(msg);
}

export function parseServerMessageV2(raw: string): ServerMessageV2 | null {
  const v1 = parseServerMessage(raw);
  if (v1) return v1;

  let parsed: unknown;
  try {
    parsed = JSON.parse(raw);
  } catch {
    return null;
  }
  if (!isRecord(parsed) || !isString(parsed.type)) return null;

  switch (parsed.type) {
    case "session_state":
      if (
        hasExactKeys(parsed, ["type", "phase", "reason", "transitionSeq", "playbackGen"]) &&
        isOneOf(parsed.phase, SESSION_PHASES) &&
        (parsed.reason === null || isString(parsed.reason)) &&
        isNonNegInt(parsed.transitionSeq) &&
        isNonNegInt(parsed.playbackGen)
      ) {
        return parsed as unknown as SessionStateMessage;
      }
      return null;

    case "typed_error":
      if (
        hasExactKeys(parsed, [
          "type",
          "diagnosticCode",
          "category",
          "userMessage",
          "recoveryAction",
          "retryable",
          "retryAfterMs",
          "targetUiState",
        ]) &&
        isString(parsed.diagnosticCode) &&
        isOneOf(parsed.category, ERROR_CATEGORIES) &&
        isString(parsed.userMessage) &&
        isString(parsed.recoveryAction) &&
        isBool(parsed.retryable) &&
        (parsed.retryAfterMs === null || isNonNegInt(parsed.retryAfterMs)) &&
        isString(parsed.targetUiState)
      ) {
        return parsed as unknown as TypedErrorMessage;
      }
      return null;

    case "agent_guidance":
      if (
        hasExactKeys(parsed, [
          "type",
          "currentGoal",
          "screenInterpretation",
          "recommendedAction",
          "targetElementId",
          "supportingEvidence",
          "expectedNextState",
          "verificationCriteria",
          "clarificationNeeded",
          "clarificationQuestion",
          "spokenInstruction",
          "safetyClassification",
          "screenVersion",
          "guidanceRev",
          "routingLevel",
          "playbackGen",
          "cueLabel",
          "highlightRendered",
        ]) &&
        isString(parsed.currentGoal) &&
        isString(parsed.screenInterpretation) &&
        isString(parsed.recommendedAction) &&
        (parsed.targetElementId === null || isString(parsed.targetElementId)) &&
        Array.isArray(parsed.supportingEvidence) &&
        parsed.supportingEvidence.every(isString) &&
        isString(parsed.expectedNextState) &&
        isString(parsed.verificationCriteria) &&
        isBool(parsed.clarificationNeeded) &&
        (parsed.clarificationQuestion === null || isString(parsed.clarificationQuestion)) &&
        isString(parsed.spokenInstruction) &&
        isOneOf(parsed.safetyClassification, SAFETY_CLASSIFICATIONS) &&
        isNonNegInt(parsed.screenVersion) &&
        isNonNegInt(parsed.guidanceRev) &&
        isRoutingLevel(parsed.routingLevel) &&
        isNonNegInt(parsed.playbackGen) &&
        (parsed.cueLabel === null || isString(parsed.cueLabel)) &&
        isBool(parsed.highlightRendered)
      ) {
        return parsed as unknown as AgentGuidanceMessage;
      }
      return null;

    case "task_completed": {
      const hasLegacyKeys = hasExactKeys(parsed, [
        "type",
        "summary",
        "verifiedEvidence",
        "totalSteps",
        "routingLevelsUsed",
      ]);
      const hasOfferKeys = hasExactKeys(parsed, [
        "type",
        "summary",
        "verifiedEvidence",
        "totalSteps",
        "routingLevelsUsed",
        "suggestedNextStep",
        "offerPrompt",
      ]);
      if (
        (hasLegacyKeys || hasOfferKeys) &&
        isString(parsed.summary) &&
        Array.isArray(parsed.verifiedEvidence) &&
        parsed.verifiedEvidence.every(isString) &&
        isNonNegInt(parsed.totalSteps) &&
        Array.isArray(parsed.routingLevelsUsed) &&
        parsed.routingLevelsUsed.every(isRoutingLevel) &&
        (!hasOfferKeys ||
          ((parsed.suggestedNextStep === null || isString(parsed.suggestedNextStep)) &&
            (parsed.offerPrompt === null || isString(parsed.offerPrompt))))
      ) {
        return parsed as unknown as TaskCompletedMessage;
      }
      return null;
    }

    default:
      return null;
  }
}
