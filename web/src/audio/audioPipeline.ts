import {
  AudioFormatCode,
  ExpiryPolicyCode,
  NarrationCategoryCode,
  decodeAudioEnvelope,
  pcmDurationMs,
} from "./audioEnvelope";

const TARGET_LEAD_MIN_MS = 40;
const MAX_LEAD_BUFFER_MS = 200;
const MAX_CANCELLED_IDS = 64;

function nowMonotonicMs(): number {
  return typeof performance !== "undefined" && typeof performance.now === "function"
    ? performance.now()
    : Date.now();
}

export interface AudioLiveState {
  goalRev?: number;
  screenRev?: number;
}

export interface AudioDiagnostics {
  bufferedMs: number;
  chunksReceived: number;
  chunksPlayed: number;
  stalePacketsRejected: number;
  cancelledUtterances: number;
  underruns: number;
}

/**
 * Pure, testable playback generation guard.
 * Guarantees that any queued PCM audio or browser speechSynthesis utterance
 * belonging to an older generation is cancelled immediately on interrupt,
 * language change, goal change, or stop.
 */
export class PlaybackGuard {
  private currentGen = 0;
  private cancelListeners = new Set<() => void>();

  get generation(): number {
    return this.currentGen;
  }

  /** Accepts server generation if >= current, never rolling backwards. */
  syncServerGen(gen: number): number {
    if (gen > this.currentGen) {
      this.currentGen = gen;
    }
    return this.currentGen;
  }

  /** Resets local generation to the specified baseline (default 0) and cancels active output. */
  reset(gen = 0): void {
    this.currentGen = Math.max(0, gen);
    for (const fn of this.cancelListeners) {
      try {
        fn();
      } catch {
        // Never let a listener failure block other cancellations.
      }
    }
  }

  /** Advances local generation and cancels all active audio/TTS output. */
  interrupt(): number {
    this.currentGen += 1;
    for (const fn of this.cancelListeners) {
      try {
        fn();
      } catch {
        // Never let a listener failure block other cancellations.
      }
    }
    return this.currentGen;
  }

  isCurrent(gen: number): boolean {
    return gen === this.currentGen;
  }

  onCancel(listener: () => void): () => void {
    this.cancelListeners.add(listener);
    return () => {
      this.cancelListeners.delete(listener);
    };
  }
}

/** Downsamples mono Float32 samples and encodes as 16-bit signed LE PCM. */
export function float32ToPcm16Le(input: Float32Array, inputRate: number, outputRate = 16000): ArrayBuffer {
  const ratio = inputRate / outputRate;
  const outLength = Math.max(0, Math.floor(input.length / ratio));
  const buffer = new ArrayBuffer(outLength * 2);
  const view = new DataView(buffer);

  for (let i = 0; i < outLength; i++) {
    const start = Math.floor(i * ratio);
    const end = Math.min(input.length, Math.max(start + 1, Math.floor((i + 1) * ratio)));
    let sum = 0;
    for (let j = start; j < end; j++) {
      sum += input[j];
    }
    const sample = Math.max(-1, Math.min(1, sum / (end - start)));
    const int16 = sample < 0 ? Math.round(sample * 32768) : Math.round(sample * 32767);
    view.setInt16(i * 2, int16, true);
  }
  return buffer;
}

/** Decodes 16-bit signed LE PCM bytes to mono Float32Array in [-1, 1]. */
export function pcm16LeToFloat32(pcmBytes: ArrayBuffer): Float32Array<ArrayBuffer> {
  const view = new DataView(pcmBytes);
  const sampleCount = Math.floor(pcmBytes.byteLength / 2);
  const output = new Float32Array(new ArrayBuffer(sampleCount * 4));
  for (let i = 0; i < sampleCount; i++) {
    const s = view.getInt16(i * 2, true);
    output[i] = s / 32768;
  }
  return output;
}

/** Computes normalized RMS amplitude in [0, 1] for 16-bit signed LE mono PCM. */
export function computePcm16Rms(pcmBytes: ArrayBuffer): number {
  const sampleCount = Math.floor(pcmBytes.byteLength / 2);
  if (sampleCount === 0) return 0;
  const view = new DataView(pcmBytes);
  let sumSquares = 0;
  for (let i = 0; i < sampleCount; i++) {
    const normalized = view.getInt16(i * 2, true) / 32768;
    sumSquares += normalized * normalized;
  }
  return Math.sqrt(sumSquares / sampleCount);
}

export interface VadSilenceGateOptions {
  rmsThreshold?: number;
  hangoverMs?: number;
  sampleRate?: number;
}

/**
 * Pure client-side VAD silence gate for Free-Tier Gemini Live audio streaming.
 * Passes frames immediately on speech onset (RMS >= rmsThreshold) and holds the
 * gate open for `hangoverMs` after speech stops before dropping pure silence.
 */
export class VadSilenceGate {
  readonly rmsThreshold: number;
  readonly hangoverMs: number;
  readonly sampleRate: number;
  private remainingHangoverMs = 0;
  private speechActive = false;

  constructor(options: VadSilenceGateOptions = {}) {
    this.rmsThreshold = options.rmsThreshold ?? 0.006;
    this.hangoverMs = options.hangoverMs ?? 800;
    this.sampleRate = options.sampleRate ?? 16000;
  }

  get isOpen(): boolean {
    return this.speechActive || this.remainingHangoverMs > 0;
  }

  shouldTransmit(pcmBytes: ArrayBuffer): boolean {
    const sampleCount = Math.floor(pcmBytes.byteLength / 2);
    if (sampleCount === 0) return false;

    const rms = computePcm16Rms(pcmBytes);
    if (rms >= this.rmsThreshold) {
      this.speechActive = true;
      this.remainingHangoverMs = this.hangoverMs;
      return true;
    }

    if (this.remainingHangoverMs > 0) {
      const frameDurationMs = (sampleCount / this.sampleRate) * 1000;
      this.remainingHangoverMs = Math.max(0, this.remainingHangoverMs - frameDurationMs);
      if (this.remainingHangoverMs === 0) {
        this.speechActive = false;
      }
      return true;
    }

    this.speechActive = false;
    return false;
  }

  reset(): void {
    this.remainingHangoverMs = 0;
    this.speechActive = false;
  }
}

export type MicStatus = "ready" | "active" | "denied" | "unavailable";

export interface SpeechRecognitionResultEventLike {
  results: ArrayLike<{
    isFinal: boolean;
    0: { transcript: string };
  }>;
}

export interface SpeechRecognitionLike {
  lang: string;
  continuous: boolean;
  interimResults: boolean;
  onstart: (() => void) | null;
  onspeechstart: (() => void) | null;
  onresult: ((ev: SpeechRecognitionResultEventLike) => void) | null;
  onerror: ((ev: { error: string }) => void) | null;
  onend: (() => void) | null;
  start(): void;
  stop(): void;
  abort(): void;
}

function getSpeechRecognitionCtor(): (new () => SpeechRecognitionLike) | null {
  if (typeof window === "undefined") return null;
  const w = window as unknown as Record<string, unknown>;
  const ctor = w.SpeechRecognition ?? w.webkitSpeechRecognition;
  return typeof ctor === "function" ? (ctor as new () => SpeechRecognitionLike) : null;
}

export interface VoiceProfile {
  id: string;
  pitch: number;
  rateMult: number;
  preferredGender: "female" | "male";
  indexHint: number;
  genderSlot: number;
}

export const VOICE_PROFILES: Readonly<Record<string, VoiceProfile>> = {
  Fola: { id: "Fola", pitch: 1.0, rateMult: 1.0, preferredGender: "female", indexHint: 0, genderSlot: 0 },
  Kavi: { id: "Kavi", pitch: 0.9, rateMult: 0.92, preferredGender: "male", indexHint: 1, genderSlot: 0 },
  Meera: { id: "Meera", pitch: 1.12, rateMult: 1.04, preferredGender: "female", indexHint: 2, genderSlot: 1 },
  Aarav: { id: "Aarav", pitch: 0.84, rateMult: 0.96, preferredGender: "male", indexHint: 3, genderSlot: 1 },
};

const FEMALE_VOICE_HINTS =
  /female|woman|zira|samantha|veena|lekha|priya|aditi|heera|kalpana|karen|moira|tessa|victoria|ava|susan|aria|jenny|neerja|swara|shruti|tanya|kanya|amelie|alice/i;
const MALE_VOICE_HINTS =
  /\bmale\b|\bman\b|david|mark|rishi|daniel|alex|fred|george|ravi|prabhat|madhur|mohan|guy|oliver|thomas|arjun|aaron|gordon/i;

export function getVoiceProfile(voiceId: string): VoiceProfile {
  const normalized = voiceId.trim().toLowerCase();
  for (const profile of Object.values(VOICE_PROFILES)) {
    if (profile.id.toLowerCase() === normalized) {
      return profile;
    }
  }
  return VOICE_PROFILES.Fola;
}

export function computeEffectiveSpeechRate(speechRate: number, voiceId: string): number {
  const safeRate = Number.isFinite(speechRate) ? speechRate : 1.0;
  const profile = getVoiceProfile(voiceId);
  return Math.max(0.6, Math.min(1.6, Number((safeRate * profile.rateMult).toFixed(4))));
}

/**
 * Selects a distinct speechSynthesis voice matching the requested locale and
 * voice profile. Falls back cleanly by language prefix, gender hints, and
 * deterministic index cycling when multiple voices share a locale.
 */
export function selectSpeechVoice<T extends { name: string; lang: string }>(
  voices: readonly T[],
  locale: string,
  voiceId: string
): T | null {
  if (!voices || voices.length === 0) return null;

  const normLocale = locale.trim().toLowerCase().replace(/_/g, "-");
  const baseLang = normLocale.split("-")[0] || normLocale;
  const profile = getVoiceProfile(voiceId);

  const exactMatches = voices.filter(
    (v) => v.lang.trim().toLowerCase().replace(/_/g, "-") === normLocale
  );
  const langMatches =
    exactMatches.length > 0
      ? exactMatches
      : voices.filter((v) => {
          const vLang = v.lang.trim().toLowerCase().replace(/_/g, "-");
          return vLang === baseLang || vLang.startsWith(`${baseLang}-`);
        });

  if (langMatches.length === 0) return null;
  if (langMatches.length === 1) return langMatches[0];

  const genderRegex =
    profile.preferredGender === "female" ? FEMALE_VOICE_HINTS : MALE_VOICE_HINTS;
  const genderMatches = langMatches.filter((v) => genderRegex.test(v.name));
  if (genderMatches.length > 0) {
    return genderMatches[profile.genderSlot % genderMatches.length];
  }

  return langMatches[profile.indexHint % langMatches.length];
}

export interface AudioPipelineCallbacks {
  onPcmChunk: (pcm16Buffer: ArrayBuffer) => void;
  onTranscriptInput: (text: string) => void;
  onBargeIn: () => void;
  onMicStatusChange: (status: MicStatus) => void;
  onError: (code: "mic_denied" | "mic_unavailable" | "speech_unsupported") => void;
}

export interface AudioPipelineOptions {
  vadEnabled?: boolean;
  vadRmsThreshold?: number;
  vadHangoverMs?: number;
}

/**
 * Dual-mode audio pipeline supporting:
 * 1. `gemini_live`: AudioWorklet 16 kHz s16le PCM capture + 24 kHz s16le PCM playback queue
 * 2. `deterministic`: Browser SpeechRecognition + speechSynthesis
 * Both share the strict local `PlaybackGuard`.
 */
export class SaathiAudioPipeline {
  readonly guard = new PlaybackGuard();
  readonly vadGate: VadSilenceGate;
  private vadEnabled: boolean;
  private callbacks: AudioPipelineCallbacks;
  private mode: "gemini_live" | "deterministic" | "fixture" = "deterministic";
  private locale = "te-IN";
  private voiceId = "Fola";
  private speechRate = 1.0;

  // Web Audio capture state
  private mediaStream: MediaStream | null = null;
  private captureCtx: AudioContext | null = null;
  private workletNode: AudioWorkletNode | null = null;
  private sourceNode: MediaStreamAudioSourceNode | null = null;

  // Web Audio 24 kHz playback state
  private playbackCtx: AudioContext | null = null;
  private nextPlayTime = 0;
  private activeSources = new Set<AudioBufferSourceNode>();

  // Time-bounded jitter buffer telemetry (monotonic performance.now())
  private chunksReceived = 0;
  private chunksPlayed = 0;
  private stalePacketsRejected = 0;
  private cancelledUtterances = 0;
  private underruns = 0;
  private bufferedUntilMs = 0;
  private activeUtteranceGen: number | null = null;
  private activeNarrationId = "";
  private cancelledNarrationIds = new Set<string>();

  // Deterministic SpeechRecognition state
  private recognition: SpeechRecognitionLike | null = null;
  private recognitionWanted = false;

  // Unsubscribe from guard
  private unsubCancel: () => void;

  constructor(callbacks: AudioPipelineCallbacks, options: AudioPipelineOptions = {}) {
    this.callbacks = callbacks;
    this.vadEnabled = options.vadEnabled ?? true;
    this.vadGate = new VadSilenceGate({
      rmsThreshold: options.vadRmsThreshold,
      hangoverMs: options.vadHangoverMs,
      sampleRate: 16000,
    });
    this.unsubCancel = this.guard.onCancel(() => {
      this.stopAllOutput();
    });
  }

  setLocale(locale: string): void {
    this.locale = locale;
    if (this.recognition) {
      try {
        this.recognition.lang = locale;
      } catch {
        // Ignore if engine cannot update mid-session.
      }
    }
  }

  setVoiceConfig(voiceId: string, speechRate: number): void {
    const profile = getVoiceProfile(voiceId);
    this.voiceId = profile.id;
    this.speechRate = Number.isFinite(speechRate)
      ? Math.max(0.5, Math.min(2.0, speechRate))
      : 1.0;
  }

  getVoiceConfig(): { voiceId: string; speechRate: number } {
    return { voiceId: this.voiceId, speechRate: this.speechRate };
  }

  async checkMicAvailability(): Promise<boolean> {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      this.callbacks.onMicStatusChange("unavailable");
      return false;
    }
    return true;
  }

  async start(mode: "gemini_live" | "deterministic" | "fixture", locale: string): Promise<boolean> {
    this.mode = mode;
    this.locale = locale;
    if (mode === "gemini_live") {
      return this.startPcmCapture();
    }
    return this.startBrowserSpeechRecognition();
  }

  private async startPcmCapture(): Promise<boolean> {
    if (typeof navigator === "undefined" || !navigator.mediaDevices?.getUserMedia) {
      this.callbacks.onMicStatusChange("unavailable");
      this.callbacks.onError("mic_unavailable");
      return false;
    }

    try {
      const stream = await navigator.mediaDevices.getUserMedia({
        audio: {
          echoCancellation: true,
          noiseSuppression: true,
          autoGainControl: true,
          channelCount: 1,
        },
        video: false,
      });
      this.mediaStream = stream;

      const ctx = new AudioContext();
      this.captureCtx = ctx;
      await ctx.audioWorklet.addModule("/pcm-worklet.js");

      const source = ctx.createMediaStreamSource(stream);
      const worklet = new AudioWorkletNode(ctx, "saathi-pcm-capture", {
        processorOptions: {
          targetSampleRate: 16000,
          chunkSamples: 1600,
        },
      });
      this.vadGate.reset();
      worklet.port.onmessage = (ev: MessageEvent<ArrayBuffer>) => {
        if (ev.data instanceof ArrayBuffer) {
          if (!this.vadEnabled || this.vadGate.shouldTransmit(ev.data)) {
            this.callbacks.onPcmChunk(ev.data);
          }
        }
      };

      // Route through a muted gain node so audio is processed without speaker feedback.
      const silentGain = ctx.createGain();
      silentGain.gain.value = 0;
      source.connect(worklet);
      worklet.connect(silentGain);
      silentGain.connect(ctx.destination);

      this.sourceNode = source;
      this.workletNode = worklet;
      this.callbacks.onMicStatusChange("active");
      return true;
    } catch (err) {
      const name = err instanceof Error ? err.name : "";
      if (name === "NotAllowedError" || name === "PermissionDeniedError") {
        this.callbacks.onMicStatusChange("denied");
        this.callbacks.onError("mic_denied");
      } else {
        this.callbacks.onMicStatusChange("unavailable");
        this.callbacks.onError("mic_unavailable");
      }
      return false;
    }
  }

  private async startBrowserSpeechRecognition(): Promise<boolean> {
    const Ctor = getSpeechRecognitionCtor();
    if (!Ctor) {
      this.callbacks.onMicStatusChange("unavailable");
      this.callbacks.onError("speech_unsupported");
      return false;
    }

    // Request mic permission explicitly so denied state is surfaced cleanly.
    if (navigator.mediaDevices?.getUserMedia) {
      try {
        const tempStream = await navigator.mediaDevices.getUserMedia({ audio: true });
        for (const t of tempStream.getTracks()) t.stop();
      } catch (err) {
        const name = err instanceof Error ? err.name : "";
        if (name === "NotAllowedError" || name === "PermissionDeniedError") {
          this.callbacks.onMicStatusChange("denied");
          this.callbacks.onError("mic_denied");
        } else {
          this.callbacks.onMicStatusChange("unavailable");
          this.callbacks.onError("mic_unavailable");
        }
        return false;
      }
    }

    this.recognitionWanted = true;
    const rec = new Ctor();
    rec.lang = this.locale;
    rec.continuous = true;
    rec.interimResults = true;

    rec.onstart = () => {
      this.callbacks.onMicStatusChange("active");
    };
    rec.onspeechstart = () => {
      this.guard.interrupt();
      this.callbacks.onBargeIn();
    };
    rec.onresult = (ev) => {
      for (let i = 0; i < ev.results.length; i++) {
        const res = ev.results[i];
        if (res.isFinal) {
          const text = res[0]?.transcript?.trim();
          if (text) {
            this.callbacks.onTranscriptInput(text);
          }
        }
      }
    };
    rec.onerror = (ev) => {
      if (ev.error === "not-allowed" || ev.error === "service-not-allowed") {
        this.recognitionWanted = false;
        this.callbacks.onMicStatusChange("denied");
        this.callbacks.onError("mic_denied");
      }
    };
    rec.onend = () => {
      if (this.recognitionWanted) {
        try {
          rec.start();
        } catch {
          // Ignore rapid restart exceptions.
        }
      }
    };

    try {
      rec.start();
      this.recognition = rec;
      return true;
    } catch {
      this.callbacks.onMicStatusChange("unavailable");
      this.callbacks.onError("speech_unsupported");
      return false;
    }
  }

  /**
   * Synchronously creates/resumes the 24 kHz playback AudioContext inside a
   * user click gesture so Chrome/Safari autoplay policies never mute live audio.
   */
  unlockPlayback(): void {
    if (typeof AudioContext === "undefined") return;
    if (!this.playbackCtx) {
      this.playbackCtx = new AudioContext({ sampleRate: 24000 });
    }
    this.nextPlayTime = this.playbackCtx.currentTime;
    this.playbackCtx.resume().catch(() => undefined);
  }

  /** Plays a 24 kHz s16le PCM chunk if it matches the active generation. */
  enqueuePcm24k(chunk: ArrayBuffer, playbackGen: number): void {
    if (!this.guard.isCurrent(playbackGen)) {
      return;
    }
    if (typeof AudioContext === "undefined") return;
    if (!this.playbackCtx) {
      this.playbackCtx = new AudioContext({ sampleRate: 24000 });
      this.nextPlayTime = this.playbackCtx.currentTime;
    }
    const ctx = this.playbackCtx;
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => undefined);
    }

    const floats = pcm16LeToFloat32(chunk);
    if (floats.length === 0) return;

    const audioBuffer = ctx.createBuffer(1, floats.length, 24000);
    audioBuffer.copyToChannel(floats, 0);

    // Re-check generation immediately before creating/starting the source node
    // so an interrupt/reconnect firing concurrently cannot leak buffered audio.
    if (!this.guard.isCurrent(playbackGen)) {
      return;
    }

    const src = ctx.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(ctx.destination);

    const startAt = Math.max(ctx.currentTime + 0.02, this.nextPlayTime);
    this.nextPlayTime = startAt + audioBuffer.duration;
    this.activeSources.add(src);
    src.onended = () => {
      this.activeSources.delete(src);
      try {
        src.disconnect();
      } catch {
        // Ignore already-disconnected nodes.
      }
    };
    src.start(startAt);
  }

  /**
   * Decodes a `SAAT` v1 binary audio frame (or legacy raw PCM frame),
   * validates freshness against playback generation and live revisions without
   * rewriting the packet's generation, and enforces a <= 200 ms scheduled lead cap.
   */
  enqueueAudioFrame(frame: ArrayBuffer, liveState?: AudioLiveState): boolean {
    this.chunksReceived += 1;
    const env = decodeAudioEnvelope(frame);
    if (!env) {
      this.stalePacketsRejected += 1;
      return false;
    }

    // Never assign the receiver's current playbackGeneration to a framed packet.
    const packetGen = env.isLegacyRaw ? this.guard.generation : env.playbackGeneration;
    if (packetGen < this.guard.generation) {
      this.stalePacketsRejected += 1;
      return false;
    }
    if (packetGen > this.guard.generation) {
      this.stopAllOutput();
      this.guard.syncServerGen(packetGen);
    }

    if (!env.isLegacyRaw) {
      if (env.narrationId && this.cancelledNarrationIds.has(env.narrationId)) {
        this.stalePacketsRejected += 1;
        return false;
      }

      if (
        liveState?.goalRev !== undefined &&
        liveState.goalRev > 0 &&
        env.goalRevision > 0 &&
        env.goalRevision < liveState.goalRev
      ) {
        this.stalePacketsRejected += 1;
        return false;
      }

      const survivesScreenChange =
        env.expiryPolicy === ExpiryPolicyCode.NEVER ||
        env.expiryPolicy === ExpiryPolicyCode.ON_GOAL_CHANGE ||
        env.expiryPolicy === ExpiryPolicyCode.ON_MODE_CHANGE ||
        env.narrationCategory === NarrationCategoryCode.SAFETY_WARNING ||
        env.narrationCategory === NarrationCategoryCode.CLARIFICATION ||
        env.narrationCategory === NarrationCategoryCode.TASK_COMPLETION;

      if (
        !survivesScreenChange &&
        liveState?.screenRev !== undefined &&
        env.sourceScreenVersion > 0 &&
        env.sourceScreenVersion < liveState.screenRev
      ) {
        this.stalePacketsRejected += 1;
        return false;
      }
    }

    if (
      !env.isLegacyRaw &&
      this.activeUtteranceGen === packetGen &&
      this.activeNarrationId &&
      env.narrationId &&
      env.narrationId !== this.activeNarrationId
    ) {
      this.stopAllOutput();
    }

    const sampleRate =
      env.audioFormat === AudioFormatCode.PCM_16K_MONO_S16LE ? 16000 : 24000;
    const durationMs = pcmDurationMs(env.pcm.byteLength, sampleRate);
    if (durationMs <= 0) {
      return false;
    }

    const now = nowMonotonicMs();
    const currentBufferedMs = Math.max(0, this.bufferedUntilMs - now);
    if (
      this.chunksPlayed > 0 &&
      currentBufferedMs === 0 &&
      this.activeUtteranceGen === packetGen &&
      env.sequenceNumber > 0
    ) {
      this.underruns += 1;
    }

    const leadMs = Math.min(
      MAX_LEAD_BUFFER_MS,
      Math.max(TARGET_LEAD_MIN_MS, currentBufferedMs)
    );
    this.bufferedUntilMs = Math.min(now + MAX_LEAD_BUFFER_MS, now + leadMs + durationMs);
    this.activeUtteranceGen = packetGen;
    this.activeNarrationId = env.narrationId;
    this.chunksPlayed += 1;

    if (typeof AudioContext === "undefined") {
      return true;
    }

    if (!this.playbackCtx) {
      this.playbackCtx = new AudioContext({ sampleRate: 24000 });
      this.nextPlayTime = this.playbackCtx.currentTime;
    }
    const ctx = this.playbackCtx;
    if (ctx.state === "suspended") {
      ctx.resume().catch(() => undefined);
    }

    const pcmCopy = new ArrayBuffer(env.pcm.byteLength);
    new Uint8Array(pcmCopy).set(env.pcm);
    const floats = pcm16LeToFloat32(pcmCopy);
    if (floats.length === 0) {
      return false;
    }

    const audioBuffer = ctx.createBuffer(1, floats.length, sampleRate);
    audioBuffer.copyToChannel(floats, 0);

    // Final gate immediately before starting playback.
    if (!this.guard.isCurrent(packetGen)) {
      this.stalePacketsRejected += 1;
      return false;
    }

    const src = ctx.createBufferSource();
    src.buffer = audioBuffer;
    src.connect(ctx.destination);

    const minStart = ctx.currentTime + TARGET_LEAD_MIN_MS / 1000;
    const startAt = Math.max(minStart, this.nextPlayTime);
    this.nextPlayTime = startAt + audioBuffer.duration;
    this.activeSources.add(src);
    src.onended = () => {
      this.activeSources.delete(src);
      try {
        src.disconnect();
      } catch {
        // Ignore already-disconnected nodes.
      }
    };
    src.start(startAt);
    return true;
  }

  /** Returns privacy-safe jitter buffer telemetry (zero audio/transcript content). */
  getAudioDiagnostics(): AudioDiagnostics {
    const now = nowMonotonicMs();
    const bufferedMs = Math.max(0, Math.min(MAX_LEAD_BUFFER_MS, this.bufferedUntilMs - now));
    return {
      bufferedMs: Math.round(bufferedMs * 100) / 100,
      chunksReceived: this.chunksReceived,
      chunksPlayed: this.chunksPlayed,
      stalePacketsRejected: this.stalePacketsRejected,
      cancelledUtterances: this.cancelledUtterances,
      underruns: this.underruns,
    };
  }

  private applyVoiceToUtterance(
    utterance: SpeechSynthesisUtterance,
    locale: string,
    voiceId: string,
    speechRate: number,
    synth: SpeechSynthesis
  ): void {
    const profile = getVoiceProfile(voiceId);
    utterance.lang = locale;
    utterance.rate = computeEffectiveSpeechRate(speechRate, profile.id);
    utterance.pitch = profile.pitch;
    if (typeof synth.getVoices === "function") {
      try {
        const matched = selectSpeechVoice(synth.getVoices(), locale, profile.id);
        if (matched) {
          utterance.voice = matched;
        }
      } catch {
        // Ignore sandboxed getVoices errors.
      }
    }
  }

  /** Plays an immediate short preview using the configured voice profile & pace. */
  previewVoice(
    voiceId?: string,
    speechRate?: number,
    locale?: string,
    phrase?: string
  ): void {
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      return;
    }
    const targetVoiceId = getVoiceProfile(voiceId ?? this.voiceId).id;
    const targetRate = speechRate ?? this.speechRate;
    const targetLocale = locale ?? this.locale;
    try {
      const synth = window.speechSynthesis;
      synth.cancel();
      const text =
        phrase || `Hello, I am ${targetVoiceId}. I will guide you one calm step at a time.`;
      const utterance = new SpeechSynthesisUtterance(text);
      this.applyVoiceToUtterance(utterance, targetLocale, targetVoiceId, targetRate, synth);
      synth.speak(utterance);
    } catch {
      // Ignore TTS issues in sandboxed/headless environments.
    }
  }

  /** Speaks a localized hint via browser speechSynthesis guarded by playbackGen. */
  speakHint(text: string, locale: string, playbackGen: number): void {
    if (this.mode === "gemini_live") {
      // In Gemini Live mode audio arrives as 24 kHz PCM binary frames.
      return;
    }
    if (playbackGen < this.guard.generation) {
      return;
    }
    this.guard.syncServerGen(playbackGen);
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      return;
    }
    const synth = window.speechSynthesis;
    synth.cancel();

    const genAtQueue = this.guard.generation;
    const utterance = new SpeechSynthesisUtterance(text);
    this.applyVoiceToUtterance(utterance, locale, this.voiceId, this.speechRate, synth);

    // Double-check generation right before queueing/starting.
    if (!this.guard.isCurrent(genAtQueue)) {
      return;
    }
    synth.speak(utterance);
  }

  stopAllOutput(): void {
    const hadActiveAudio =
      this.activeSources.size > 0 || this.bufferedUntilMs > nowMonotonicMs();
    if (hadActiveAudio) {
      this.cancelledUtterances += 1;
      if (this.activeNarrationId) {
        this.cancelledNarrationIds.add(this.activeNarrationId);
        while (this.cancelledNarrationIds.size > MAX_CANCELLED_IDS) {
          const oldest = this.cancelledNarrationIds.values().next().value;
          if (oldest === undefined) break;
          this.cancelledNarrationIds.delete(oldest);
        }
      }
    }
    this.bufferedUntilMs = 0;
    this.activeUtteranceGen = null;
    this.activeNarrationId = "";

    // Stop all queued 24 kHz PCM sources.
    for (const src of this.activeSources) {
      try {
        src.onended = null;
        src.stop();
        src.disconnect();
      } catch {
        // Ignore already-stopped nodes.
      }
    }
    this.activeSources.clear();
    this.nextPlayTime = this.playbackCtx ? this.playbackCtx.currentTime : 0;

    // Cancel browser speech synthesis immediately.
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore sandboxed TTS errors.
      }
    }
  }

  stop(): void {
    this.recognitionWanted = false;
    this.vadGate.reset();
    this.guard.interrupt();

    if (this.recognition) {
      try {
        this.recognition.onend = null;
        this.recognition.abort();
      } catch {
        // Ignore abort errors.
      }
      this.recognition = null;
    }

    if (this.workletNode) {
      try {
        this.workletNode.disconnect();
      } catch {
        // Ignore disconnect errors.
      }
      this.workletNode = null;
    }

    if (this.sourceNode) {
      try {
        this.sourceNode.disconnect();
      } catch {
        // Ignore disconnect errors.
      }
      this.sourceNode = null;
    }

    if (this.captureCtx) {
      this.captureCtx.close().catch(() => undefined);
      this.captureCtx = null;
    }

    if (this.mediaStream) {
      for (const track of this.mediaStream.getTracks()) {
        track.stop();
      }
      this.mediaStream = null;
    }

    this.callbacks.onMicStatusChange("ready");
  }

  dispose(): void {
    this.stop();
    this.unsubCancel();
    if (this.playbackCtx) {
      this.playbackCtx.close().catch(() => undefined);
      this.playbackCtx = null;
    }
    this.nextPlayTime = 0;
  }
}
