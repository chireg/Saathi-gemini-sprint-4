import React, { useCallback, useEffect, useReducer, useRef, useState } from "react";
import {
  SaathiAudioPipeline,
  type MicStatus,
} from "./audio/audioPipeline";
import {
  buildControlsPayload,
  clockReducer,
  computeControlsFingerprint,
  createInitialClockState,
  type ClockAction,
} from "./clock/clockReducer";
import { Button, Dialog, Input, Select } from "./components/ui";
import { FloatingAssistant } from "./components/FloatingAssistant";
import type { RectBox } from "./components/floatingPosition";
import { GuidanceBar } from "./components/GuidanceBar";
import type { SkyLiveState } from "./components/SkyLiveVisualizer";
import { HighlightOverlay } from "./components/HighlightOverlay";
import { CaregiverSetupScreen } from "./components/screens/CaregiverSetupScreen";
import { CompletionScreen } from "./components/screens/CompletionScreen";
import { ConnectivityScreen } from "./components/screens/ConnectivityScreen";
import { ErrorEmptyScreen } from "./components/screens/ErrorEmptyScreen";
import {
  EVERYDAY_EXAMPLES,
  type ExamplePrompt,
} from "./components/screens/HomeScreen";
import { LandingPage } from "./components/screens/LandingPage";
import {
  AlarmIcon,
  BagIcon,
  BluetoothIcon,
  GlobeIcon,
  ImageIcon,
  SaathiMark,
  SettingsIcon,
  TextSizeIcon,
} from "./components/screens/Icons";
import { LanguageVoiceScreen } from "./components/screens/LanguageVoiceScreen";
import { MultiAppPhone } from "./components/screens/MultiAppPhone";
import { OnboardingScreen } from "./components/screens/OnboardingScreen";
import { PermissionScreen } from "./components/screens/PermissionScreen";
import { PrivacyModeScreen } from "./components/screens/PrivacyModeScreen";
import {
  SettingsScreen,
  type FontScaleMode,
  type ThemeMode,
} from "./components/screens/SettingsScreen";
import { SplashScreen } from "./components/screens/SplashScreen";
import {
  EXPERIMENTAL_LOCALES,
  PRIORITY_LOCALES,
  applyDocumentLanguage,
  getLanguageEntry,
  loadSavedLocale,
  saveLocale,
} from "./languages";
import {
  WEB_SIM_APP_ID,
  buildWebSocketProtocols,
  buildWebSocketUrl,
  parseServerMessageV2,
  serializeClientMessageV2,
  type ActiveSessionMode,
  type AgentGuidanceMessage,
  type ClientMessageV2,
  type GoalMessage,
  type GoalSpec,
  type HighlightMessage,
  type HighlightResultMessage,
  type SessionStatus,
} from "./protocol";
import {
  TranscriptStreamMerger,
  shouldInterruptAudioForClearReason,
} from "./transcriptMerger";
import {
  DEFAULT_RECONNECT_DELAYS_MS,
  WsLifecycleController,
  type ReconnectingState,
  type WebSocketLike,
} from "./wsLifecycle";
import {
  DEMO_VISIBLE_APP_IDS,
  buildScreenObservation,
  createInitialMultiAppState,
  getAppMeta,
  multiAppReducer,
  type MultiAppAction,
  type MultiAppState,
} from "./simulator/multiAppSimulator";

const DEMO_QUICK_PHRASES = [
  { label: "Turn on Bluetooth", text: "Turn on Bluetooth" },
  { label: "Turn on Wi-Fi", text: "Turn on Wi-Fi" },
  { label: "Add Honey to cart", text: "Add Forest Honey Jar to my cart" },
  { label: "Switch to Hindi", text: "Switch to Hindi" },
] as const;

const CONTROLS_DEBOUNCE_MS = 120;
const RECONNECT_DELAYS_MS = DEFAULT_RECONNECT_DELAYS_MS;
const SESSION_TOKEN_STORAGE_KEY = "saathi.sessionToken";

type OverlayView =
  | "landing"
  | "home"
  | "settings"
  | "language_voice"
  | "caregiver"
  | "permissions"
  | "privacy_preview"
  | "splash";

function resolveInitialView(): OverlayView {
  try {
    if (window.location.hash === "#demo") return "home";
    const params = new URLSearchParams(window.location.search);
    if (params.get("view") === "demo") return "home";
  } catch {
    // Ignore URL errors in non-browser environments.
  }
  return "landing";
}

function toGoalSpec(goal: GoalMessage | null): GoalSpec | null {
  if (!goal || !goal.confirmed) return null;
  return {
    hour24: goal.hour24,
    minute: goal.minute,
    days: goal.days,
    enabled: goal.enabled,
  };
}

function loadStorage<T extends string>(key: string, fallback: T): T {
  try {
    const val = window.localStorage.getItem(key);
    return (val as T) || fallback;
  } catch {
    return fallback;
  }
}

function saveStorage(key: string, val: string): void {
  try {
    window.localStorage.setItem(key, val);
  } catch {
    // Ignore storage errors in private browsing.
  }
}

function saveSessionToken(token: string | null): void {
  try {
    if (token && token.trim()) {
      window.sessionStorage.setItem(SESSION_TOKEN_STORAGE_KEY, token.trim());
    } else {
      window.sessionStorage.removeItem(SESSION_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage errors in private browsing.
  }
}

function loadInitialSessionToken(): string | null {
  try {
    const rawHash = window.location.hash;
    if (rawHash && rawHash.length > 1) {
      const hashBody = rawHash.slice(1);
      const params = new URLSearchParams(hashBody);
      const hashToken = params.get("token")?.trim();
      if (hashToken) {
        saveSessionToken(hashToken);
        params.delete("token");
        const remaining = params.toString();
        const nextUrl = `${window.location.pathname}${window.location.search}${remaining ? `#${remaining}` : ""}`;
        window.history.replaceState(null, "", nextUrl);
        return hashToken;
      }
    }
  } catch {
    // Ignore URL/history access errors.
  }
  try {
    const stored = window.sessionStorage.getItem(SESSION_TOKEN_STORAGE_KEY)?.trim();
    return stored || null;
  } catch {
    return null;
  }
}

export const App: React.FC = () => {
  const [locale, setLocale] = useState<string>(() => loadSavedLocale());
  const [theme, setTheme] = useState<ThemeMode>(() =>
    loadStorage<ThemeMode>("saathi.theme", "system")
  );
  const [fontScale, setFontScale] = useState<FontScaleMode>(() =>
    loadStorage<FontScaleMode>("saathi.fontScale", "100")
  );
  const [reducedMotion, setReducedMotion] = useState<boolean>(
    () => loadStorage<string>("saathi.reducedMotion", "false") === "true"
  );
  const [voiceId, setVoiceId] = useState<string>(() =>
    loadStorage("saathi.voiceId", "Fola")
  );
  const [speechRate, setSpeechRate] = useState<number>(() => {
    const saved = Number(loadStorage("saathi.speechRate", "1.0"));
    return Number.isFinite(saved) && saved >= 0.5 && saved <= 2.0 ? saved : 1.0;
  });

  const [clockState, dispatchClock] = useReducer(
    clockReducer,
    undefined,
    createInitialClockState
  );
  const [multiState, dispatchMulti] = useReducer(
    multiAppReducer,
    undefined,
    () => ({ ...createInitialMultiAppState(), activeApp: "settings" as const })
  );

  const [activeView, setActiveView] = useState<OverlayView>(() => resolveInitialView());
  const [sessionActive, setSessionActive] = useState(false);
  const [, setIsConnecting] = useState(false);
  const [status, setStatus] = useState<SessionStatus>("disconnected");
  const [activeMode, setActiveMode] = useState<ActiveSessionMode | null>(null);
  const [micStatus, setMicStatus] = useState<MicStatus>("ready");
  const [captionText, setCaptionText] = useState("");
  const [captionStatus, setCaptionStatus] = useState<
    "idle" | "active" | "completed" | "clarify" | "stuck"
  >("idle");
  const [goal, setGoal] = useState<GoalMessage | null>(null);
  const [v2GoalRev, setV2GoalRev] = useState(0);
  const [guidanceRev, setGuidanceRev] = useState(0);
  const [v2GuidanceRev, setV2GuidanceRev] = useState(0);
  const [highlight, setHighlight] = useState<HighlightMessage | null>(null);
  const [v2Guidance, setV2Guidance] = useState<AgentGuidanceMessage | null>(null);
  const [highlightBox, setHighlightBox] = useState<RectBox | null>(null);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [privacyActive, setPrivacyActive] = useState(false);
  const [completedSummary, setCompletedSummary] = useState<string | null>(null);
  const [showOnboarding, setShowOnboarding] = useState(false);
  const [reconnecting, setReconnecting] = useState<ReconnectingState>({
    active: false,
    attempt: 0,
    maxAttempts: RECONNECT_DELAYS_MS.length,
  });
  const [authDialogOpen, setAuthDialogOpen] = useState(false);
  const [authRequiredReason, setAuthRequiredReason] = useState<string | null>(null);
  const [tokenInput, setTokenInput] = useState("");
  const [tokenInputError, setTokenInputError] = useState<string | null>(null);

  const wsRef = useRef<WebSocketLike | null>(null);
  const connectionGenRef = useRef(0);
  const authTokenInitializedRef = useRef(false);
  const authTokenRef = useRef<string | null>(null);
  const authRequiredRef = useRef(false);
  if (!authTokenInitializedRef.current) {
    authTokenInitializedRef.current = true;
    authTokenRef.current = loadInitialSessionToken();
  }
  const wsLifecycleRef = useRef<WsLifecycleController | null>(null);
  const pipelineRef = useRef<SaathiAudioPipeline | null>(null);
  const assistantTranscriptMergerRef = useRef(new TranscriptStreamMerger());
  const lastFingerprintRef = useRef<string>("");
  const controlsTimerRef = useRef<number | null>(null);
  const reconnectTimerRef = useRef<number | null>(null);
  const reconnectAttemptRef = useRef(0);
  const intentionalStopRef = useRef(false);
  const pendingTextRef = useRef<string | null>(null);
  const pendingExampleRef = useRef<{ example: ExamplePrompt; nextState: MultiAppState } | null>(null);

  const clockStateRef = useRef(clockState);
  const multiStateRef = useRef(multiState);
  const goalRef = useRef(goal);
  const v2GoalRevRef = useRef(v2GoalRev);
  const guidanceRevRef = useRef(guidanceRev);
  const v2GuidanceRevRef = useRef(v2GuidanceRev);
  const localeRef = useRef(locale);
  const sessionActiveRef = useRef(sessionActive);
  const activeModeRef = useRef(activeMode);
  const statusRef = useRef(status);
  const privacyActiveRef = useRef(privacyActive);
  const voiceIdRef = useRef(voiceId);
  const speechRateRef = useRef(speechRate);

  clockStateRef.current = clockState;
  multiStateRef.current = multiState;
  goalRef.current = goal;
  v2GoalRevRef.current = v2GoalRev;
  guidanceRevRef.current = guidanceRev;
  v2GuidanceRevRef.current = v2GuidanceRev;
  localeRef.current = locale;
  sessionActiveRef.current = sessionActive;
  activeModeRef.current = activeMode;
  statusRef.current = status;
  privacyActiveRef.current = privacyActive;
  voiceIdRef.current = voiceId;
  speechRateRef.current = speechRate;

  const langEntry = getLanguageEntry(locale);
  const strings = langEntry.strings;

  useEffect(() => {
    applyDocumentLanguage(locale);
  }, [locale]);

  useEffect(() => {
    const root = document.documentElement;
    saveStorage("saathi.theme", theme);
    if (theme !== "system") {
      root.setAttribute("data-theme", theme);
      root.setAttribute("data-resolved-theme", theme);
      return;
    }

    root.removeAttribute("data-theme");
    const mql =
      typeof window !== "undefined" && typeof window.matchMedia === "function"
        ? window.matchMedia("(prefers-color-scheme: dark)")
        : null;
    const applyResolved = (isDark: boolean) => {
      root.setAttribute("data-resolved-theme", isDark ? "dark" : "light");
    };
    applyResolved(mql?.matches ?? false);
    if (!mql) return;

    const listener = (ev: MediaQueryListEvent) => applyResolved(ev.matches);
    if (typeof mql.addEventListener === "function") {
      mql.addEventListener("change", listener);
      return () => mql.removeEventListener("change", listener);
    }
    mql.addListener(listener);
    return () => mql.removeListener(listener);
  }, [theme]);

  useEffect(() => {
    document.documentElement.setAttribute("data-font-scale", fontScale);
    saveStorage("saathi.fontScale", fontScale);
  }, [fontScale]);

  useEffect(() => {
    document.documentElement.setAttribute("data-reduced-motion", String(reducedMotion));
    saveStorage("saathi.reducedMotion", String(reducedMotion));
  }, [reducedMotion]);

  useEffect(() => {
    let cancelled = false;
    const probeHealth = async () => {
      try {
        let res = await fetch("/api/health", { cache: "no-store" });
        if (!res.ok) {
          res = await fetch("/healthz", { cache: "no-store" });
        }
        if (!res.ok || cancelled) return;
        const data = (await res.json()) as { authRequired?: unknown };
        if (cancelled) return;
        const requiresAuth = data?.authRequired === true;
        authRequiredRef.current = requiresAuth;
        if (requiresAuth && !authTokenRef.current?.trim()) {
          setAuthRequiredReason("AUTH_REQUIRED");
          setAuthDialogOpen(true);
        }
      } catch {
        // Ignore network failures during initial health probe.
      }
    };
    void probeHealth();
    return () => {
      cancelled = true;
    };
  }, []);

  const clearReconnectTimer = useCallback(() => {
    if (reconnectTimerRef.current !== null) {
      window.clearTimeout(reconnectTimerRef.current);
      reconnectTimerRef.current = null;
    }
  }, []);

  const sendJson = useCallback((msg: ClientMessageV2): boolean => {
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      return false;
    }
    const encoded = serializeClientMessageV2(msg);
    ws.send(encoded);
    return true;
  }, []);

  const sendControlsSnapshot = useCallback(
    (force = false) => {
      if (privacyActiveRef.current) return;
      const payload = buildControlsPayload(
        clockStateRef.current,
        goalRef.current?.goalRev ?? 0,
        guidanceRevRef.current
      );
      const fp = computeControlsFingerprint(payload);
      if (!force && fp === lastFingerprintRef.current) {
        return;
      }
      if (sendJson(payload)) {
        lastFingerprintRef.current = fp;
      }
    },
    [sendJson]
  );

  const sendScreenObservation = useCallback(
    (nextState = multiStateRef.current) => {
      if (!sessionActiveRef.current) return;
      const obs = buildScreenObservation(
        nextState,
        goalRef.current?.goalRev ?? 0,
        guidanceRevRef.current
      );
      sendJson(obs);
    },
    [sendJson]
  );

  const interruptAndClear = useCallback(
    (reason: "barge_in" | "user_action" | "language_change" | "goal_change") => {
      setHighlight(null);
      setV2Guidance(null);
      const gen = pipelineRef.current ? pipelineRef.current.guard.interrupt() : 0;
      sendJson({ type: "interrupt", reason, playbackGen: gen });
    },
    [sendJson]
  );

  const enterPrivacyMode = useCallback(
    (reason: string) => {
      setPrivacyActive(true);
      setHighlight(null);
      setV2Guidance(null);
      pipelineRef.current?.guard.interrupt();
      pipelineRef.current?.stop();
      setStatus("paused");
      sendJson({
        type: "privacy_state",
        active: true,
        reason,
        micMuted: true,
        userConfirmedResume: false,
      });
    },
    [sendJson]
  );

  const resumeFromPrivacy = useCallback(() => {
    setPrivacyActive(false);
    if (multiStateRef.current.activeApp === "banking") {
      dispatchMulti({ type: "SWITCH_APP", app: "settings" });
    }
    sendJson({
      type: "privacy_state",
      active: false,
      reason: "user_confirmed_safe_resume",
      micMuted: false,
      userConfirmedResume: true,
    });
    if (sessionActiveRef.current) {
      setStatus("listening");
      if (activeModeRef.current) {
        pipelineRef.current?.start(activeModeRef.current, localeRef.current).catch(() => undefined);
      }
      sendControlsSnapshot(true);
    }
  }, [sendControlsSnapshot, sendJson]);

  const handlePreviewVoice = useCallback(
    (nextVoiceId: string, rate: number) => {
      pipelineRef.current?.previewVoice(nextVoiceId, rate, localeRef.current);
    },
    []
  );

  const handleVoiceChange = useCallback(
    (nextVoiceId: string) => {
      setVoiceId(nextVoiceId);
      voiceIdRef.current = nextVoiceId;
      saveStorage("saathi.voiceId", nextVoiceId);
      pipelineRef.current?.setVoiceConfig(nextVoiceId, speechRateRef.current);
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        sendJson({
          type: "voice_config",
          locale: localeRef.current,
          voiceId: nextVoiceId,
          speechRate: speechRateRef.current,
        });
      }
    },
    [sendJson]
  );

  const handleSpeechRateChange = useCallback(
    (nextRate: number) => {
      const clamped = Number(Math.max(0.65, Math.min(1.5, nextRate)).toFixed(2));
      setSpeechRate(clamped);
      speechRateRef.current = clamped;
      saveStorage("saathi.speechRate", String(clamped));
      pipelineRef.current?.setVoiceConfig(voiceIdRef.current, clamped);
      if (wsRef.current?.readyState === WebSocket.OPEN) {
        sendJson({
          type: "voice_config",
          locale: localeRef.current,
          voiceId: voiceIdRef.current,
          speechRate: clamped,
        });
      }
      // Play immediate short preview feedback when user changes speaking pace
      const paceWord =
        clamped <= 0.85 ? "Slow pace." : clamped >= 1.2 ? "Brisk pace." : "Normal pace.";
      pipelineRef.current?.previewVoice(
        voiceIdRef.current,
        clamped,
        localeRef.current,
        `${paceWord} I am ${voiceIdRef.current}.`
      );
    },
    [sendJson]
  );

  // Initialize audio pipeline once
  useEffect(() => {
    const pipeline = new SaathiAudioPipeline({
      onPcmChunk: (buf) => {
        if (privacyActiveRef.current) return;
        const ws = wsRef.current;
        if (ws && ws.readyState === WebSocket.OPEN) {
          ws.send(buf);
        }
      },
      onTranscriptInput: (text) => {
        if (privacyActiveRef.current) return;
        sendJson({
          type: "text_input",
          text,
          screenRev: clockStateRef.current.screenRev,
          goalRev: goalRef.current?.goalRev ?? 0,
        });
      },
      onBargeIn: () => {
        setHighlight(null);
        sendJson({
          type: "interrupt",
          reason: "barge_in",
          playbackGen: pipeline.guard.generation,
        });
      },
      onMicStatusChange: (nextStatus) => {
        setMicStatus(nextStatus);
      },
      onError: (code) => {
        const s = getLanguageEntry(localeRef.current).strings;
        if (code === "mic_denied") {
          setErrorText(s.errorMicDenied);
        } else if (code === "mic_unavailable") {
          setErrorText(s.errorMicUnavailable);
        } else {
          setErrorText(s.errorSpeechUnsupported);
        }
      },
    });
    pipeline.setVoiceConfig(voiceIdRef.current, speechRateRef.current);
    pipelineRef.current = pipeline;

    return () => {
      wsLifecycleRef.current?.stop();
      pipeline.dispose();
      pipelineRef.current = null;
      if (controlsTimerRef.current !== null) {
        window.clearTimeout(controlsTimerRef.current);
      }
    };
  }, [clearReconnectTimer, sendJson]);

  const handleServerMessage = useCallback(
    (raw: string) => {
      const msg = parseServerMessageV2(raw);
      if (!msg) return;

      switch (msg.type) {
        case "session_ready": {
          pipelineRef.current?.guard.reset(0);
          assistantTranscriptMergerRef.current.reset();
          wsLifecycleRef.current?.markSessionReady();
          reconnectAttemptRef.current = 0;
          setIsConnecting(false);
          setReconnecting({
            active: false,
            attempt: 0,
            maxAttempts: RECONNECT_DELAYS_MS.length,
          });
          setActiveMode(msg.mode);
          setSessionActive(true);
          setShowOnboarding(false);
          setCompletedSummary(null);
          setStatus("listening");
          setErrorText(null);
          lastFingerprintRef.current = "";
          setGuidanceRev(0);
          guidanceRevRef.current = 0;
          setV2GuidanceRev(0);
          v2GuidanceRevRef.current = 0;

          if (pendingExampleRef.current) {
            const { example, nextState } = pendingExampleRef.current;
            pendingExampleRef.current = null;
            if (nextState.activeApp === "clock") {
              sendControlsSnapshot(true);
              sendJson({
                type: "text_input",
                text: example.prompt,
                screenRev: clockStateRef.current.screenRev,
                goalRev: goalRef.current?.goalRev ?? 0,
              });
            } else {
              sendJson(
                buildScreenObservation(nextState, v2GoalRevRef.current, v2GuidanceRevRef.current)
              );
              sendJson({
                type: "task_intent",
                intentText: example.prompt,
                locale: localeRef.current,
                screenVersion: nextState.screenVersion,
                goalRev: v2GoalRevRef.current,
              });
            }
          } else if (multiStateRef.current.activeApp !== "clock") {
            sendJson(
              buildScreenObservation(
                multiStateRef.current,
                v2GoalRevRef.current,
                v2GuidanceRevRef.current
              )
            );
          } else {
            sendControlsSnapshot(true);
          }

          pipelineRef.current?.start(msg.mode, localeRef.current).catch(() => undefined);

          if (pendingTextRef.current) {
            const textToSend = pendingTextRef.current;
            pendingTextRef.current = null;
            if (multiStateRef.current.activeApp !== "clock") {
              sendJson(
                buildScreenObservation(
                  multiStateRef.current,
                  v2GoalRevRef.current,
                  v2GuidanceRevRef.current
                )
              );
              sendJson({
                type: "task_intent",
                intentText: textToSend,
                locale: localeRef.current,
                screenVersion: multiStateRef.current.screenVersion,
                goalRev: v2GoalRevRef.current,
              });
            } else {
              sendJson({
                type: "text_input",
                text: textToSend,
                screenRev: clockStateRef.current.screenRev,
                goalRev: goalRef.current?.goalRev ?? 0,
              });
            }
          }
          break;
        }
        case "state": {
          pipelineRef.current?.guard.syncServerGen(msg.playbackGen);
          setStatus(msg.status);
          break;
        }
        case "session_state": {
          if (msg.reason === "handoff_to_guide" || msg.reason === "mode_switch") {
            pipelineRef.current?.guard.interrupt();
          }
          pipelineRef.current?.guard.syncServerGen(msg.playbackGen);
          if (msg.phase === "PRIVACY_RESTRICTED") {
            setPrivacyActive(true);
            setHighlight(null);
            setStatus("paused");
          } else if (msg.phase === "LISTENING") {
            setStatus("listening");
          } else if (msg.phase === "PROCESSING") {
            setStatus("thinking");
          } else if (msg.phase === "SPEAKING") {
            setStatus("speaking");
          } else if (msg.phase === "PAUSED" || msg.phase === "WAITING_FOR_USER") {
            setStatus("paused");
          } else if (msg.phase === "TERMINATED") {
            setSessionActive(false);
            setStatus("disconnected");
          }
          break;
        }
        case "goal": {
          setGoal(msg);
          break;
        }
        case "hint": {
          setGuidanceRev((prev) => {
            const next = Math.max(prev, msg.guidanceRev);
            guidanceRevRef.current = next;
            return next;
          });
          setCaptionText(msg.text);
          setCaptionStatus(msg.status);
          if (msg.speak && !privacyActiveRef.current) {
            pipelineRef.current?.speakHint(msg.text, msg.locale, msg.playbackGen);
          }
          break;
        }
        case "agent_guidance": {
          if (multiStateRef.current.activeApp !== "clock") {
            setV2GuidanceRev((prev) => {
              const next = Math.max(prev, msg.guidanceRev);
              v2GuidanceRevRef.current = next;
              return next;
            });
          } else {
            setGuidanceRev((prev) => {
              const next = Math.max(prev, msg.guidanceRev);
              guidanceRevRef.current = next;
              return next;
            });
          }
          setV2Guidance(msg);
          setCaptionText(msg.spokenInstruction);
          setCaptionStatus(msg.clarificationNeeded ? "clarify" : "active");
          if (msg.safetyClassification === "privacy_blocked") {
            setPrivacyActive(true);
            setHighlight(null);
          } else if (msg.targetElementId && !privacyActiveRef.current) {
            setHighlight((prev) =>
              prev && prev.controlId === msg.targetElementId && prev.screenRev === msg.screenVersion
                ? prev
                : {
                    type: "highlight",
                    requestId: `v2_${msg.screenVersion}_${msg.guidanceRev}_${msg.targetElementId}`,
                    controlId: msg.targetElementId!,
                    screenRev: msg.screenVersion,
                    goalRev: v2GoalRevRef.current,
                    guidanceRev: msg.guidanceRev,
                    cueLabel: (msg.cueLabel || msg.recommendedAction || "Tap here").slice(0, 28),
                  }
            );
          }
          break;
        }
        case "task_completed": {
          setCompletedSummary(msg.summary);
          setCaptionText(msg.summary);
          setCaptionStatus("completed");
          setHighlight(null);
          setV2Guidance(null);
          break;
        }
        case "highlight": {
          if (!privacyActiveRef.current) {
            if (multiStateRef.current.activeApp !== "clock" && msg.goalRev >= 0) {
              setV2GoalRev(msg.goalRev);
              v2GoalRevRef.current = msg.goalRev;
            }
            setHighlight(msg);
          }
          break;
        }
        case "clear_highlight": {
          setHighlight(null);
          setV2Guidance(null);
          if (multiStateRef.current.activeApp === "clock") {
            setGuidanceRev((prev) => {
              const next = Math.max(prev, msg.guidanceRev);
              guidanceRevRef.current = next;
              return next;
            });
          }
          if (shouldInterruptAudioForClearReason(msg.reason)) {
            pipelineRef.current?.guard.interrupt();
          }
          pipelineRef.current?.guard.syncServerGen(msg.playbackGen);
          break;
        }
        case "transcript": {
          if (msg.role === "assistant") {
            const merged = assistantTranscriptMergerRef.current.ingest(msg.text, msg.final);
            if (merged.changed && merged.text.trim() !== "") {
              setCaptionText(merged.text);
            }
          }
          break;
        }
        case "typed_error": {
          setErrorText(msg.userMessage || getLanguageEntry(localeRef.current).strings.errorGeneric);
          break;
        }
        case "error": {
          setErrorText(msg.message || getLanguageEntry(localeRef.current).strings.errorGeneric);
          break;
        }
        case "stopped": {
          wsLifecycleRef.current?.markStopped();
          intentionalStopRef.current = true;
          clearReconnectTimer();
          setHighlight(null);
          setV2Guidance(null);
          pipelineRef.current?.stop();
          setSessionActive(false);
          setStatus("disconnected");
          break;
        }
      }
    },
    [clearReconnectTimer, sendControlsSnapshot, sendJson]
  );

  const handleServerMessageRef = useRef(handleServerMessage);
  handleServerMessageRef.current = handleServerMessage;

  if (!wsLifecycleRef.current) {
    wsLifecycleRef.current = new WsLifecycleController({
      refs: {
        wsRef,
        connectionGenRef,
        intentionalStopRef,
        reconnectAttemptRef,
        reconnectTimerRef,
        authTokenRef,
      },
      reconnectDelaysMs: RECONNECT_DELAYS_MS,
      buildUrl: () => buildWebSocketUrl(),
      createWebSocket: (url, protocols) => {
        const resolved =
          protocols ?? buildWebSocketProtocols(authTokenRef.current);
        return resolved ? new WebSocket(url, resolved) : new WebSocket(url);
      },
      callbacks: {
        checkMicAvailability: async () =>
          (await pipelineRef.current?.checkMicAvailability()) ?? false,
        isSessionActive: () => sessionActiveRef.current,
        onOpen: (micAvailable) => {
          sendJson({
            type: "start",
            clientKind: "web_sim",
            locale: localeRef.current,
            micAvailable,
            goal: toGoalSpec(goalRef.current),
            mode: "auto",
            audioFrameProtocol: 1,
          });
          sendJson({
            type: "voice_config",
            locale: localeRef.current,
            voiceId: voiceIdRef.current,
            speechRate: speechRateRef.current,
          });
        },
        onTextMessage: (data) => {
          handleServerMessageRef.current(data);
        },
        onBinaryMessage: (data) => {
          if (!privacyActiveRef.current) {
            const activeScreenRev =
              multiStateRef.current.activeApp === "clock"
                ? clockStateRef.current.screenRev
                : multiStateRef.current.screenVersion;
            pipelineRef.current?.enqueueAudioFrame(data, {
              goalRev: goalRef.current?.goalRev ?? 0,
              screenRev: activeScreenRev,
            });
          }
        },
        onErrorText: (message) => {
          setErrorText(message);
        },
        onConnectionErrorText: () =>
          getLanguageEntry(localeRef.current).strings.errorConnection,
        onReconnectFailedText: () =>
          getLanguageEntry(localeRef.current).strings.reconnectFailedBanner,
        onAuthTokenChange: (nextToken) => {
          saveSessionToken(nextToken);
        },
        onAuthRequired: (reason) => {
          saveSessionToken(null);
          setAuthRequiredReason(reason);
          setTokenInputError(null);
          setAuthDialogOpen(true);
        },
        onConnectingChange: (connecting) => {
          setIsConnecting(connecting);
        },
        onClearTransientUi: () => {
          setHighlight(null);
          setV2Guidance(null);
        },
        onStopAudioPipeline: () => {
          pipelineRef.current?.stop();
        },
        onSessionActiveChange: (active) => {
          setSessionActive(active);
        },
        onStatusChange: (nextStatus) => {
          setStatus(nextStatus);
        },
        onReconnectingChange: (state) => {
          setReconnecting(state);
        },
      },
    });
  }

  const connectAndStart = useCallback(async (isReconnect = false) => {
    if (authRequiredRef.current && !authTokenRef.current?.trim()) {
      setAuthRequiredReason("AUTH_REQUIRED");
      setTokenInputError(null);
      setAuthDialogOpen(true);
      return;
    }
    await wsLifecycleRef.current?.connectAndStart(isReconnect);
  }, []);

  const handlePause = useCallback(() => {
    setHighlight(null);
    pipelineRef.current?.guard.interrupt();
    pipelineRef.current?.stop();
    sendJson({ type: "pause", reason: "user_pause" });
    setStatus("paused");
  }, [sendJson]);

  const handleStop = useCallback(() => {
    setReconnecting({
      active: false,
      attempt: 0,
      maxAttempts: RECONNECT_DELAYS_MS.length,
    });
    setHighlight(null);
    setV2Guidance(null);
    setV2GoalRev(0);
    v2GoalRevRef.current = 0;
    setGuidanceRev(0);
    guidanceRevRef.current = 0;
    setV2GuidanceRev(0);
    v2GuidanceRevRef.current = 0;
    pendingExampleRef.current = null;
    setPrivacyActive(false);
    assistantTranscriptMergerRef.current.reset();
    pipelineRef.current?.stop();
    sendJson({ type: "stop", reason: "user_stop" });
    wsLifecycleRef.current?.stop();
    setSessionActive(false);
    setStatus("disconnected");
  }, [sendJson]);

  const handleStart = useCallback(() => {
    setActiveView("home");
    setCompletedSummary(null);
    pipelineRef.current?.unlockPlayback();
    connectAndStart(false).catch(() => undefined);
  }, [connectAndStart]);

  const handleSubmitSessionToken = useCallback(
    (e: React.FormEvent<HTMLFormElement>) => {
      e.preventDefault();
      const cleaned = tokenInput.trim();
      if (!cleaned) {
        setTokenInputError("Please paste a valid session token.");
        return;
      }
      authTokenRef.current = cleaned;
      saveSessionToken(cleaned);
      setTokenInput("");
      setTokenInputError(null);
      setAuthRequiredReason(null);
      setAuthDialogOpen(false);
      setErrorText(null);
      pipelineRef.current?.unlockPlayback();
      connectAndStart(false).catch(() => undefined);
    },
    [connectAndStart, tokenInput]
  );

  const handleResetSessionToken = useCallback(() => {
    authTokenRef.current = null;
    saveSessionToken(null);
    setTokenInput("");
    setTokenInputError(null);
    setAuthRequiredReason("AUTH_REQUIRED");
    setAuthDialogOpen(true);
  }, []);

  const handleResume = useCallback(() => {
    pipelineRef.current?.unlockPlayback();
    setErrorText(null);
    const ws = wsRef.current;
    if (!ws || ws.readyState !== WebSocket.OPEN) {
      connectAndStart(false).catch(() => undefined);
      return;
    }
    sendJson({ type: "resume", reason: "user_resume" });
    setStatus("listening");
    if (activeModeRef.current) {
      pipelineRef.current?.start(activeModeRef.current, localeRef.current).catch(() => undefined);
    }
    if (multiStateRef.current.activeApp !== "clock") {
      sendScreenObservation(multiStateRef.current);
    } else {
      sendControlsSnapshot(true);
    }
  }, [connectAndStart, sendControlsSnapshot, sendJson, sendScreenObservation]);

  const handleRepeat = useCallback(() => {
    const isClock = multiStateRef.current.activeApp === "clock";
    sendJson({
      type: "repeat",
      screenRev: isClock
        ? clockStateRef.current.screenRev
        : multiStateRef.current.screenVersion,
      goalRev: isClock ? (goalRef.current?.goalRev ?? 0) : v2GoalRevRef.current,
      guidanceRev: isClock ? guidanceRevRef.current : v2GuidanceRevRef.current,
    });
  }, [sendJson]);

  const handleLocaleChange = useCallback(
    (nextLocale: string) => {
      setLocale(nextLocale);
      saveLocale(nextLocale);
      applyDocumentLanguage(nextLocale);
      pipelineRef.current?.setLocale(nextLocale);
      if (sessionActiveRef.current) {
        interruptAndClear("language_change");
        sendJson({ type: "language", locale: nextLocale, source: "manual" });
      }
    },
    [interruptAndClear, sendJson]
  );

  const handleSendText = useCallback(
    (text: string) => {
      pipelineRef.current?.unlockPlayback();
      setErrorText(null);
      setCompletedSummary(null);
      if (!sessionActiveRef.current) {
        pendingTextRef.current = text;
        connectAndStart(false).catch(() => undefined);
        return;
      }
      interruptAndClear("barge_in");
      if (multiStateRef.current.activeApp !== "clock") {
        sendScreenObservation(multiStateRef.current);
        sendJson({
          type: "task_intent",
          intentText: text,
          locale: localeRef.current,
          screenVersion: multiStateRef.current.screenVersion,
          goalRev: v2GoalRevRef.current,
        });
      } else {
        sendJson({
          type: "text_input",
          text,
          screenRev: clockStateRef.current.screenRev,
          goalRev: goalRef.current?.goalRev ?? 0,
        });
      }
    },
    [connectAndStart, interruptAndClear, sendJson, sendScreenObservation]
  );

  const handlePickExample = useCallback(
    (example: ExamplePrompt) => {
      pipelineRef.current?.unlockPlayback();
      setErrorText(null);
      setCompletedSummary(null);
      setHighlight(null);
      setV2Guidance(null);

      let next = multiAppReducer(multiStateRef.current, { type: "SWITCH_APP", app: example.app });
      dispatchMulti({ type: "SWITCH_APP", app: example.app });
      if (example.app === "settings" && (example.id === "ex_text_size" || example.id === "ex_bluetooth")) {
        next = multiAppReducer(next, { type: "OPEN_DISPLAY_SETTINGS", open: false });
        dispatchMulti({ type: "OPEN_DISPLAY_SETTINGS", open: false });
      }
      multiStateRef.current = next;

      setCaptionText(
        example.app === "clock"
          ? "Ready to help set your morning alarm."
          : `Opened ${example.app.charAt(0).toUpperCase() + example.app.slice(1)}. Ready for "${example.label}".`
      );
      setCaptionStatus("active");

      if (sessionActiveRef.current) {
        if (example.app === "clock") {
          sendControlsSnapshot(true);
          sendJson({
            type: "text_input",
            text: example.prompt,
            screenRev: clockStateRef.current.screenRev,
            goalRev: goalRef.current?.goalRev ?? 0,
          });
        } else {
          sendScreenObservation(next);
          sendJson({
            type: "task_intent",
            intentText: example.prompt,
            locale: localeRef.current,
            screenVersion: next.screenVersion,
            goalRev: v2GoalRevRef.current,
          });
        }
      } else {
        pendingExampleRef.current = { example, nextState: next };
        connectAndStart(false).catch(() => undefined);
      }
    },
    [connectAndStart, sendControlsSnapshot, sendJson, sendScreenObservation]
  );

  const handleClockAction = useCallback(
    (action: ClockAction) => {
      setHighlight(null);
      if (
        sessionActiveRef.current &&
        statusRef.current !== "paused" &&
        action.type !== "SET_LOCAL_LABEL"
      ) {
        interruptAndClear("user_action");
      }
      dispatchClock(action);
    },
    [interruptAndClear]
  );

  const handleMultiAction = useCallback(
    (action: MultiAppAction) => {
      setV2Guidance(null);
      setHighlight(null);
      const next = multiAppReducer(multiStateRef.current, action);
      multiStateRef.current = next;
      dispatchMulti(action);

      if (action.type === "SWITCH_APP") {
        // Always clear stale simulated guidance and reset revisions when switching apps
        setCaptionText("");
        setCaptionStatus("idle");
        setGuidanceRev(0);
        guidanceRevRef.current = 0;
        setV2GuidanceRev(0);
        v2GuidanceRevRef.current = 0;
        if (action.app === "banking") {
          enterPrivacyMode("sensitive_banking_screen");
          sendScreenObservation(next);
          return;
        }
      }

      if (privacyActiveRef.current && action.type === "SWITCH_APP" && action.app !== "banking") {
        setPrivacyActive(false);
      }

      if (action.type === "SET_TEXT_SIZE") {
        setCaptionText(`Text size updated to ${action.percent}%.`);
        setCaptionStatus("completed");
      } else if (action.type === "TOGGLE_BLUETOOTH") {
        setCaptionText(
          next.settings.bluetoothEnabled
            ? "Bluetooth is now turned on."
            : "Bluetooth is now turned off."
        );
        setCaptionStatus("active");
      }

      if (sessionActiveRef.current) {
        if (action.type === "SWITCH_APP" && action.app === "clock") {
          sendControlsSnapshot(true);
        } else {
          sendScreenObservation(next);
        }
      }
    },
    [enterPrivacyMode, sendControlsSnapshot, sendScreenObservation]
  );

  const handleResetDemo = useCallback(() => {
    setHighlight(null);
    setV2Guidance(null);
    setV2GoalRev(0);
    v2GoalRevRef.current = 0;
    setGuidanceRev(0);
    guidanceRevRef.current = 0;
    setV2GuidanceRev(0);
    v2GuidanceRevRef.current = 0;
    pendingExampleRef.current = null;
    setPrivacyActive(false);
    setCompletedSummary(null);
    lastFingerprintRef.current = "";
    dispatchClock({ type: "RESET_DEMO" });
    setGoal(null);
    setGuidanceRev(0);
    guidanceRevRef.current = 0;
    setCaptionText("");
    setCaptionStatus("idle");
    setErrorText(null);
  }, []);

  // Debounce Clock v1 controls observation (120 ms)
  useEffect(() => {
    if (!sessionActive || status === "paused" || privacyActive) return;
    if (controlsTimerRef.current !== null) {
      window.clearTimeout(controlsTimerRef.current);
    }
    controlsTimerRef.current = window.setTimeout(() => {
      controlsTimerRef.current = null;
      sendControlsSnapshot(false);
    }, CONTROLS_DEBOUNCE_MS);

    return () => {
      if (controlsTimerRef.current !== null) {
        window.clearTimeout(controlsTimerRef.current);
      }
    };
  }, [clockState.screenRev, sessionActive, status, privacyActive, sendControlsSnapshot]);

  const handleHighlightResult = useCallback(
    (result: HighlightResultMessage) => {
      if (result.rendered) {
        if (multiStateRef.current.activeApp !== "clock") {
          setV2GuidanceRev((prev) => {
            const next = Math.max(prev, result.guidanceRev);
            v2GuidanceRevRef.current = next;
            return next;
          });
        } else {
          setGuidanceRev((prev) => {
            const next = Math.max(prev, result.guidanceRev);
            guidanceRevRef.current = next;
            return next;
          });
        }
      }
      sendJson(result);
    },
    [sendJson]
  );

  const modeLabel =
    activeMode === "gemini_live"
      ? strings.modeGeminiLive
      : activeMode === "fixture"
        ? "Demo Mode"
        : "Local Voice Mode";

  const currentSkyState: SkyLiveState = privacyActive
    ? "privacy_mode"
    : reconnecting.active
      ? "reconnecting"
      : captionStatus === "completed"
        ? "completed"
        : !sessionActive
          ? "idle"
          : status === "listening"
            ? "listening"
            : status === "thinking"
              ? "understanding"
              : status === "speaking"
                ? "speaking"
                : status === "paused"
                  ? "waiting_for_user"
                  : "idle";

  return (
    <div className="app-shell" dir={langEntry.dir} data-sky-state={currentSkyState}>
      <div className="ambient-bg" aria-hidden="true">
        <span className="pool pool-1" />
        <span className="pool pool-2" />
        <span className="pool pool-3" />
      </div>
      <header className="app-header">
        <div className="header-inner">
          <div className="header-brand">
            <span className="brand-emblem" aria-hidden="true">
              <SaathiMark size={44} />
            </span>
            <div>
              <h1 className="brand-title">{strings.appName}</h1>
              <p className="brand-tagline">Calm voice-first step-by-step guide</p>
            </div>
          </div>

          <div className="header-controls">
            <nav className="header-nav-pills" aria-label="Primary navigation">
              <button
                type="button"
                className={`header-nav-pill ${activeView === "landing" ? "is-active" : ""}`}
                onClick={() => setActiveView("landing")}
                data-testid="nav-landing-btn"
              >
                Overview
              </button>
              <button
                type="button"
                className={`header-nav-pill ${activeView === "home" ? "is-active" : ""}`}
                onClick={() => setActiveView("home")}
                data-testid="nav-demo-btn"
              >
                Live Demo
              </button>
            </nav>

            <div className="header-lang-wrap">
              <label htmlFor="saathi-locale-select" className="sr-only">
                {strings.languageLabel}
              </label>
              <Select
                id="saathi-locale-select"
                className="header-lang-select"
                selectClassName="language-select"
                value={locale}
                onChange={(e) => handleLocaleChange(e.target.value)}
                aria-label={strings.languageLabel}
              >
                <optgroup label="Priority">
                  {PRIORITY_LOCALES.map((entry) => (
                    <option key={entry.locale} value={entry.locale}>
                      {entry.nativeName} — {entry.englishName}
                    </option>
                  ))}
                </optgroup>
                <optgroup label="Experimental (voice)">
                  {EXPERIMENTAL_LOCALES.map((entry) => (
                    <option key={entry.locale} value={entry.locale}>
                      {entry.nativeName} — {entry.englishName} (experimental)
                    </option>
                  ))}
                </optgroup>
              </Select>
            </div>

            <span className="mode-chip" data-testid="mode-badge">
              {modeLabel}
            </span>

            <button
              type="button"
              className="btn-icon header-icon-btn"
              onClick={() =>
                setActiveView((prev) => (prev === "language_voice" ? "home" : "language_voice"))
              }
              aria-label="Language and voice settings"
              data-testid="open-language-voice-btn"
            >
              <GlobeIcon size={19} />
            </button>

            <button
              type="button"
              className="btn-icon header-icon-btn"
              onClick={() =>
                setActiveView((prev) => (prev === "settings" ? "home" : "settings"))
              }
              aria-label="Settings"
              data-testid="open-settings-btn"
            >
              <SettingsIcon size={19} />
            </button>

            <Button
              variant="tertiary"
              size="sm"
              className="header-guide-btn"
              onClick={() => {
                setActiveView("home");
                setShowOnboarding((prev) => !prev);
              }}
              aria-expanded={showOnboarding}
              data-testid="open-onboarding-btn"
            >
              {strings.helpGuideButton}
            </Button>
          </div>
        </div>

        {(strings.draftNotice || langEntry.tier === "experimental") && (
          <div className="header-notice-bar">
            {strings.draftNotice && (
              <span className="draft-chip" role="note">
                {strings.draftNotice}
              </span>
            )}
            {langEntry.tier === "experimental" && (
              <span className="draft-chip draft-chip-exp" role="note">
                <span className="exp-badge">experimental</span>{" "}
                {strings.experimentalVoiceNotice}
              </span>
            )}
          </div>
        )}
      </header>

      {activeView === "landing" && (
        <LandingPage
          onLaunchDemo={() => setActiveView("home")}
          onTryExample={(example) => {
            setActiveView("home");
            handlePickExample(example);
          }}
        />
      )}

      {activeView === "splash" && (
        <main className="single-screen-wrap">
          <SplashScreen onReady={() => setActiveView("home")} />
        </main>
      )}

      {activeView === "settings" && (
        <main className="single-screen-wrap">
          <SettingsScreen
            theme={theme}
            fontScale={fontScale}
            reducedMotion={reducedMotion}
            voiceId={voiceId}
            speechRate={speechRate}
            onThemeChange={setTheme}
            onFontScaleChange={setFontScale}
            onReducedMotionChange={setReducedMotion}
            onSpeechRateChange={handleSpeechRateChange}
            onOpenCaregiver={() => setActiveView("caregiver")}
            onOpenLanguageVoice={() => setActiveView("language_voice")}
            onOpenPrivacyPreview={() => setActiveView("privacy_preview")}
            onOpenPermissions={() => setActiveView("permissions")}
            onBack={() => setActiveView("home")}
          />
        </main>
      )}

      {activeView === "language_voice" && (
        <main className="single-screen-wrap">
          <LanguageVoiceScreen
            locale={locale}
            voiceId={voiceId}
            speechRate={speechRate}
            onLocaleChange={handleLocaleChange}
            onVoiceChange={handleVoiceChange}
            onSpeechRateChange={handleSpeechRateChange}
            onPreviewVoice={handlePreviewVoice}
            onBack={() => setActiveView("home")}
          />
        </main>
      )}

      {activeView === "caregiver" && (
        <main className="single-screen-wrap">
          <CaregiverSetupScreen
            locale={locale}
            voiceId={voiceId}
            speechRate={speechRate}
            onLocaleChange={handleLocaleChange}
            onVoiceChange={handleVoiceChange}
            onSpeechRateChange={handleSpeechRateChange}
            onPreviewVoice={handlePreviewVoice}
            onBack={() => setActiveView("settings")}
          />
        </main>
      )}

      {activeView === "permissions" && (
        <main className="single-screen-wrap">
          <PermissionScreen
            onAllow={() => {
              setActiveView("home");
              handleStart();
            }}
            onUseTextInstead={() => setActiveView("home")}
            onBack={() => setActiveView("settings")}
          />
        </main>
      )}

      {activeView === "privacy_preview" && (
        <main className="single-screen-wrap">
          <PrivacyModeScreen
            onResumeSafely={() => setActiveView("home")}
            onLeaveSensitiveApp={() => setActiveView("home")}
          />
        </main>
      )}

      {activeView === "home" && (
        <>
          {showOnboarding && (
            <OnboardingScreen
              locale={locale}
              onLocaleChange={handleLocaleChange}
              onStartGuidance={handleStart}
              onDismiss={() => setShowOnboarding(false)}
            />
          )}

          {reconnecting.active && (
            <div className="inline-status-wrap">
              <ConnectivityScreen
                attempt={reconnecting.attempt}
                maxAttempts={reconnecting.maxAttempts}
                onRetry={handleResume}
                onUseLocalVoice={() => {
                  clearReconnectTimer();
                  setReconnecting({
                    active: false,
                    attempt: 0,
                    maxAttempts: RECONNECT_DELAYS_MS.length,
                  });
                }}
              />
            </div>
          )}

          {completedSummary && (
            <div className="inline-status-wrap">
              <CompletionScreen
                summary={completedSummary}
                onAskSomethingElse={() => {
                  setCompletedSummary(null);
                  setCaptionStatus("idle");
                }}
                onFinish={() => {
                  setCompletedSummary(null);
                  handleStop();
                }}
              />
            </div>
          )}

          <div className="demo-disclaimer-banner" role="note" data-testid="web-demo-disclaimer">
            <span>
              <strong>Note:</strong> This browser demo is slightly buggy because it reuses
              screen-guidance code built for our native Android app. For the smoothest
              experience, watch the{" "}
              <button
                type="button"
                className="demo-inline-link"
                onClick={() => {
                  setActiveView("landing");
                  window.setTimeout(() => {
                    document
                      .getElementById("saathi-video-section")
                      ?.scrollIntoView({ behavior: "smooth", block: "start" });
                  }, 50);
                }}
              >
                video walkthrough
              </button>{" "}
              or try the Android app.
            </span>
          </div>

          <div className="demo-quick-bar" role="group" aria-label="Quick-try tasks">
            <span className="demo-quick-label">Quick try:</span>
            {EVERYDAY_EXAMPLES.map((example) => (
              <button
                key={example.id}
                type="button"
                className="example-chip demo-quick-chip"
                onClick={() => handlePickExample(example)}
                data-testid={`example-chip-${example.id}`}
              >
                <span className="example-chip-icon" aria-hidden="true">
                  {example.icon === "bluetooth" ? (
                    <BluetoothIcon size={16} />
                  ) : example.icon === "text" ? (
                    <TextSizeIcon size={16} />
                  ) : example.icon === "alarm" ? (
                    <AlarmIcon size={16} />
                  ) : example.icon === "shopping" ? (
                    <BagIcon size={16} />
                  ) : (
                    <ImageIcon size={16} />
                  )}
                </span>
                <span>{example.label}</span>
              </button>
            ))}
          </div>

          <main className="workspace-grid">
            <div className="clock-stage">
              <MultiAppPhone
                multiState={multiState}
                clockState={clockState}
                strings={strings}
                onMultiAction={handleMultiAction}
                onClockAction={handleClockAction}
                onResumeFromPrivacy={resumeFromPrivacy}
                highlightedElementId={v2Guidance?.targetElementId ?? null}
                visibleAppIds={DEMO_VISIBLE_APP_IDS}
              />
            </div>

            <GuidanceBar
              strings={strings}
              sessionActive={sessionActive}
              status={status}
              micStatus={micStatus}
              captionText={captionText}
              captionStatus={captionStatus}
              goal={goal}
              errorText={errorText}
              reconnecting={reconnecting}
              privacyActive={privacyActive}
              showVisualizer={true}
              showClockGoalBox={multiState.activeApp === "clock"}
              quickPhrases={
                multiState.activeApp === "clock" ? undefined : DEMO_QUICK_PHRASES
              }
              onStart={handleStart}
              onPause={handlePause}
              onStop={handleStop}
              onResume={handleResume}
              onRepeat={handleRepeat}
              onResetDemo={handleResetDemo}
              onSendText={handleSendText}
            />
          </main>

          {errorText && !sessionActive && !reconnecting.active && (
            <div className="inline-status-wrap">
              <ErrorEmptyScreen
                message={errorText}
                onRecover={() => {
                  setErrorText(null);
                  handleStart();
                }}
              />
            </div>
          )}
        </>
      )}

      <HighlightOverlay
        highlight={highlight}
        activeAppId={
          multiState.activeApp === "clock"
            ? WEB_SIM_APP_ID
            : getAppMeta(multiState.activeApp).packageName
        }
        currentScreenRev={
          multiState.activeApp === "clock"
            ? clockState.screenRev
            : multiState.screenVersion
        }
        currentGoalRev={
          multiState.activeApp === "clock" ? (goal?.goalRev ?? 0) : v2GoalRev
        }
        currentGuidanceRev={
          multiState.activeApp === "clock" ? guidanceRev : v2GuidanceRev
        }
        onResult={handleHighlightResult}
        onClearLocal={() => setHighlight(null)}
        onBoxChange={setHighlightBox}
      />

      {sessionActive && (
        <FloatingAssistant
          sessionActive={sessionActive}
          status={status}
          strings={strings}
          targetRect={highlightBox}
          privacyActive={privacyActive}
          onStart={handleStart}
          onPause={handlePause}
          onResume={handleResume}
          onRepeat={handleRepeat}
          onTogglePrivacy={() => {
            if (privacyActive) {
              resumeFromPrivacy();
            } else {
              enterPrivacyMode("user_manual_privacy");
            }
          }}
          onStop={handleStop}
        />
      )}

      <Dialog
        open={authDialogOpen}
        onClose={() => {
          setAuthDialogOpen(false);
          setTokenInputError(null);
        }}
        title="Session Token Required"
        description={
          authRequiredReason === "AUTH_EXPIRED"
            ? "Your session token expired. Paste a newly minted bearer token to reconnect."
            : authRequiredReason === "AUTH_INVALID"
              ? "The server rejected the session token. Paste a valid bearer token to connect."
              : "This server requires authentication. Paste a minted session bearer token to connect."
        }
        size="sm"
        closeLabel="Close session token dialog"
      >
        <form onSubmit={handleSubmitSessionToken} className="auth-token-form">
          <Input
            label="Session token"
            type="password"
            value={tokenInput}
            onChange={(e) => {
              setTokenInput(e.target.value);
              if (tokenInputError) setTokenInputError(null);
            }}
            placeholder="Paste bearer token"
            autoComplete="off"
            spellCheck={false}
            error={tokenInputError ?? undefined}
            helperText="Stored only for this browser tab in sessionStorage."
            data-testid="session-token-input"
          />
          <div
            style={{
              display: "flex",
              justifyContent: "flex-end",
              gap: "0.5rem",
              marginTop: "1rem",
            }}
          >
            {authTokenRef.current && (
              <Button
                type="button"
                variant="tertiary"
                size="sm"
                onClick={handleResetSessionToken}
              >
                Clear
              </Button>
            )}
            <Button
              type="button"
              variant="secondary"
              size="sm"
              onClick={() => {
                setAuthDialogOpen(false);
                setTokenInputError(null);
              }}
            >
              Cancel
            </Button>
            <Button type="submit" variant="primary" size="sm" data-testid="session-token-submit">
              Connect
            </Button>
          </div>
        </form>
      </Dialog>
    </div>
  );
};

export default App;
