/**
 * Versioned binary audio envelope (`SAAT` v1) for real-time audio framing.
 * Byte-for-byte identical to Python (`server/app/audio_envelope.py`) and
 * Kotlin (`android/.../audio/AudioEnvelope.kt`).
 *
 * Layout:
 * - [0..4): ASCII magic `SAAT` (0x53 0x41 0x41 0x54)
 * - [4]: u8 protocolVersion (1)
 * - [5]: u8 audioFormat (1 = 24kHz mono PCM16 LE, 2 = 16kHz mono PCM16 LE)
 * - [6]: u8 narrationCategoryCode (1..9)
 * - [7]: u8 expiryPolicyCode (1..5)
 * - [8..12): u32 big-endian playbackGeneration
 * - [12..16): u32 big-endian sequenceNumber
 * - [16..20): u32 big-endian goalRevision
 * - [20..24): u32 big-endian sourceScreenVersion
 * - [24..26): u16 big-endian metaJsonLen (<= 512)
 * - [26 .. 26+metaJsonLen): UTF-8 compact JSON
 *     {"s":"<sessionId>","t":"<turnId>","n":"<narrationId>","a":"<actionId>"}
 *     (zero PII; empty strings omitted)
 * - [26+metaJsonLen .. end): raw PCM16 LE payload
 */

export const AUDIO_ENVELOPE_MAGIC = new Uint8Array([0x53, 0x41, 0x41, 0x54]);
export const AUDIO_FRAME_PROTOCOL_V1 = 1 as const;
export const HEADER_SIZE = 26 as const;
export const MAX_META_JSON_BYTES = 512 as const;

export const AudioFormatCode = {
  PCM_24K_MONO_S16LE: 1,
  PCM_16K_MONO_S16LE: 2,
} as const;
export type AudioFormatCode = (typeof AudioFormatCode)[keyof typeof AudioFormatCode];

export const NarrationCategoryCode = {
  INITIAL_ACKNOWLEDGMENT: 1,
  ACTION_PROGRESS: 2,
  ACTION_RESULT: 3,
  GUIDE_INSTRUCTION: 4,
  CLARIFICATION: 5,
  ERROR_RECOVERY: 6,
  SAFETY_WARNING: 7,
  TASK_COMPLETION: 8,
  USER_REQUESTED_REPEAT: 9,
} as const;
export type NarrationCategoryCode =
  (typeof NarrationCategoryCode)[keyof typeof NarrationCategoryCode];

export const ExpiryPolicyCode = {
  ON_ACTION_COMPLETE: 1,
  ON_SCREEN_CHANGE: 2,
  ON_GOAL_CHANGE: 3,
  ON_MODE_CHANGE: 4,
  NEVER: 5,
} as const;
export type ExpiryPolicyCode = (typeof ExpiryPolicyCode)[keyof typeof ExpiryPolicyCode];

export interface AudioEnvelope {
  protocolVersion: number;
  sessionId: string;
  turnId: string;
  narrationId: string;
  actionId: string;
  goalRevision: number;
  sourceScreenVersion: number;
  playbackGeneration: number;
  sequenceNumber: number;
  narrationCategory: NarrationCategoryCode;
  audioFormat: AudioFormatCode;
  expiryPolicy: ExpiryPolicyCode;
  pcm: Uint8Array;
  isLegacyRaw: boolean;
}

export interface AudioEnvelopeInput {
  protocolVersion?: number;
  sessionId?: string;
  turnId?: string;
  narrationId?: string;
  actionId?: string;
  goalRevision?: number;
  sourceScreenVersion?: number;
  playbackGeneration: number;
  sequenceNumber?: number;
  narrationCategory?: NarrationCategoryCode;
  audioFormat?: AudioFormatCode;
  expiryPolicy?: ExpiryPolicyCode;
  pcm: Uint8Array | ArrayBuffer;
}

const VALID_AUDIO_FORMATS = new Set<number>(Object.values(AudioFormatCode));
const VALID_NARRATION_CATEGORIES = new Set<number>(Object.values(NarrationCategoryCode));
const VALID_EXPIRY_POLICIES = new Set<number>(Object.values(ExpiryPolicyCode));

const utf8Encoder = new TextEncoder();
const utf8Decoder = new TextDecoder("utf-8", { fatal: true });

function isU32(value: number): boolean {
  return Number.isInteger(value) && value >= 0 && value <= 0xffffffff;
}

function hasSaatMagic(bytes: Uint8Array): boolean {
  if (bytes.byteLength < 4) return false;
  return (
    bytes[0] === AUDIO_ENVELOPE_MAGIC[0] &&
    bytes[1] === AUDIO_ENVELOPE_MAGIC[1] &&
    bytes[2] === AUDIO_ENVELOPE_MAGIC[2] &&
    bytes[3] === AUDIO_ENVELOPE_MAGIC[3]
  );
}

/**
 * Computes duration in milliseconds for raw PCM bytes.
 * Example: 48000 bytes at 24 kHz mono PCM16 LE == 1000.0 ms.
 */
export function pcmDurationMs(
  byteLen: number,
  sampleRate = 24000,
  channels = 1,
  bytesPerSample = 2
): number {
  if (byteLen <= 0 || sampleRate <= 0 || channels <= 0 || bytesPerSample <= 0) {
    return 0;
  }
  return (byteLen / (sampleRate * channels * bytesPerSample)) * 1000;
}

/** Encodes an `AudioEnvelope` input into a `SAAT` v1 binary frame. */
export function encodeAudioEnvelope(input: AudioEnvelopeInput): Uint8Array {
  const protocolVersion = input.protocolVersion ?? AUDIO_FRAME_PROTOCOL_V1;
  if (protocolVersion !== AUDIO_FRAME_PROTOCOL_V1) {
    throw new Error(`Unsupported SAAT protocol version: ${protocolVersion}`);
  }

  const audioFormat = input.audioFormat ?? AudioFormatCode.PCM_24K_MONO_S16LE;
  const narrationCategory =
    input.narrationCategory ?? NarrationCategoryCode.GUIDE_INSTRUCTION;
  const expiryPolicy = input.expiryPolicy ?? ExpiryPolicyCode.ON_SCREEN_CHANGE;

  if (!VALID_AUDIO_FORMATS.has(audioFormat)) {
    throw new Error(`Invalid audioFormat code: ${audioFormat}`);
  }
  if (!VALID_NARRATION_CATEGORIES.has(narrationCategory)) {
    throw new Error(`Invalid narrationCategory code: ${narrationCategory}`);
  }
  if (!VALID_EXPIRY_POLICIES.has(expiryPolicy)) {
    throw new Error(`Invalid expiryPolicy code: ${expiryPolicy}`);
  }

  const playbackGeneration = input.playbackGeneration;
  const sequenceNumber = input.sequenceNumber ?? 0;
  const goalRevision = input.goalRevision ?? 0;
  const sourceScreenVersion = input.sourceScreenVersion ?? 0;

  if (!isU32(playbackGeneration)) {
    throw new Error("playbackGeneration must be an unsigned 32-bit integer");
  }
  if (!isU32(sequenceNumber)) {
    throw new Error("sequenceNumber must be an unsigned 32-bit integer");
  }
  if (!isU32(goalRevision)) {
    throw new Error("goalRevision must be an unsigned 32-bit integer");
  }
  if (!isU32(sourceScreenVersion)) {
    throw new Error("sourceScreenVersion must be an unsigned 32-bit integer");
  }

  // Build compact JSON with fixed key order (s, t, n, a), omitting empty strings.
  const meta: Record<string, string> = {};
  if (input.sessionId) meta.s = input.sessionId;
  if (input.turnId) meta.t = input.turnId;
  if (input.narrationId) meta.n = input.narrationId;
  if (input.actionId) meta.a = input.actionId;

  const metaBytes = utf8Encoder.encode(JSON.stringify(meta));
  if (metaBytes.byteLength > MAX_META_JSON_BYTES) {
    throw new Error(
      `metadata JSON exceeds maximum size (${metaBytes.byteLength} > ${MAX_META_JSON_BYTES})`
    );
  }

  const pcmBytes =
    input.pcm instanceof Uint8Array ? input.pcm : new Uint8Array(input.pcm);

  const out = new Uint8Array(HEADER_SIZE + metaBytes.byteLength + pcmBytes.byteLength);
  const view = new DataView(out.buffer, out.byteOffset, out.byteLength);

  out.set(AUDIO_ENVELOPE_MAGIC, 0);
  view.setUint8(4, AUDIO_FRAME_PROTOCOL_V1);
  view.setUint8(5, audioFormat);
  view.setUint8(6, narrationCategory);
  view.setUint8(7, expiryPolicy);
  view.setUint32(8, playbackGeneration, false);
  view.setUint32(12, sequenceNumber, false);
  view.setUint32(16, goalRevision, false);
  view.setUint32(20, sourceScreenVersion, false);
  view.setUint16(24, metaBytes.byteLength, false);

  out.set(metaBytes, HEADER_SIZE);
  out.set(pcmBytes, HEADER_SIZE + metaBytes.byteLength);
  return out;
}

/**
 * Decodes a `SAAT` v1 binary frame or legacy raw PCM frame.
 * Frames without the `SAAT` magic decode as `isLegacyRaw: true` (`protocolVersion: 0`).
 * Malformed `SAAT` frames return `null`. Never substitutes a receiver playbackGeneration.
 */
export function decodeAudioEnvelope(frame: ArrayBuffer | Uint8Array): AudioEnvelope | null {
  const bytes = frame instanceof Uint8Array ? frame : new Uint8Array(frame);

  if (!hasSaatMagic(bytes)) {
    return {
      protocolVersion: 0,
      sessionId: "",
      turnId: "",
      narrationId: "",
      actionId: "",
      goalRevision: 0,
      sourceScreenVersion: 0,
      playbackGeneration: 0,
      sequenceNumber: 0,
      narrationCategory: NarrationCategoryCode.GUIDE_INSTRUCTION,
      audioFormat: AudioFormatCode.PCM_24K_MONO_S16LE,
      expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
      pcm: bytes,
      isLegacyRaw: true,
    };
  }

  if (bytes.byteLength < HEADER_SIZE) {
    return null;
  }

  const view = new DataView(bytes.buffer, bytes.byteOffset, bytes.byteLength);
  const protocolVersion = view.getUint8(4);
  if (protocolVersion !== AUDIO_FRAME_PROTOCOL_V1) {
    return null;
  }

  const rawFormat = view.getUint8(5);
  const rawCategory = view.getUint8(6);
  const rawExpiry = view.getUint8(7);

  if (!VALID_AUDIO_FORMATS.has(rawFormat)) return null;
  if (!VALID_NARRATION_CATEGORIES.has(rawCategory)) return null;
  if (!VALID_EXPIRY_POLICIES.has(rawExpiry)) return null;

  const playbackGeneration = view.getUint32(8, false);
  const sequenceNumber = view.getUint32(12, false);
  const goalRevision = view.getUint32(16, false);
  const sourceScreenVersion = view.getUint32(20, false);
  const metaJsonLen = view.getUint16(24, false);

  if (metaJsonLen > MAX_META_JSON_BYTES) {
    return null;
  }
  const metaEnd = HEADER_SIZE + metaJsonLen;
  if (metaEnd > bytes.byteLength) {
    return null;
  }

  let parsed: unknown;
  try {
    const metaStr = utf8Decoder.decode(bytes.subarray(HEADER_SIZE, metaEnd));
    parsed = JSON.parse(metaStr);
  } catch {
    return null;
  }

  if (typeof parsed !== "object" || parsed === null || Array.isArray(parsed)) {
    return null;
  }
  const obj = parsed as Record<string, unknown>;

  const readStringField = (key: string): string | null => {
    if (!(key in obj) || obj[key] === null || obj[key] === undefined) {
      return "";
    }
    return typeof obj[key] === "string" ? (obj[key] as string) : null;
  };

  const sessionId = readStringField("s");
  const turnId = readStringField("t");
  const narrationId = readStringField("n");
  const actionId = readStringField("a");
  if (sessionId === null || turnId === null || narrationId === null || actionId === null) {
    return null;
  }

  return {
    protocolVersion,
    sessionId,
    turnId,
    narrationId,
    actionId,
    goalRevision,
    sourceScreenVersion,
    playbackGeneration,
    sequenceNumber,
    narrationCategory: rawCategory as NarrationCategoryCode,
    audioFormat: rawFormat as AudioFormatCode,
    expiryPolicy: rawExpiry as ExpiryPolicyCode,
    pcm: bytes.subarray(metaEnd),
    isLegacyRaw: false,
  };
}
