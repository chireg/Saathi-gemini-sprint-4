import { describe, expect, it, vi } from "vitest";
import {
  AUDIO_ENVELOPE_MAGIC,
  AUDIO_FRAME_PROTOCOL_V1,
  AudioFormatCode,
  ExpiryPolicyCode,
  HEADER_SIZE,
  MAX_META_JSON_BYTES,
  NarrationCategoryCode,
  decodeAudioEnvelope,
  encodeAudioEnvelope,
  pcmDurationMs,
} from "../audio/audioEnvelope";
import { SaathiAudioPipeline } from "../audio/audioPipeline";

function toArrayBuffer(bytes: Uint8Array): ArrayBuffer {
  const copy = new ArrayBuffer(bytes.byteLength);
  new Uint8Array(copy).set(bytes);
  return copy;
}

function makePipeline(): SaathiAudioPipeline {
  return new SaathiAudioPipeline({
    onPcmChunk: vi.fn(),
    onTranscriptInput: vi.fn(),
    onBargeIn: vi.fn(),
    onMicStatusChange: vi.fn(),
    onError: vi.fn(),
  });
}

describe("SAAT v1 audio envelope binary parity", () => {
  it("computes exact PCM duration in ms", () => {
    expect(pcmDurationMs(48000)).toBe(1000);
    expect(pcmDurationMs(48000, 24000, 1, 2)).toBe(1000);
    expect(pcmDurationMs(32000, 16000, 1, 2)).toBe(1000);
    expect(pcmDurationMs(2400)).toBe(50);
    expect(pcmDurationMs(0)).toBe(0);
    expect(pcmDurationMs(-100)).toBe(0);
  });

  it("encodes and decodes SAAT v1 header offsets, big-endian integers, and compact JSON metadata", () => {
    const pcm = new Uint8Array([0x01, 0x02, 0x7f, 0x80, 0xff, 0x00]);
    const encoded = encodeAudioEnvelope({
      sessionId: "sess-1",
      turnId: "turn-2",
      narrationId: "nar-3",
      actionId: "act-4",
      goalRevision: 0x01020304,
      sourceScreenVersion: 0x05060708,
      playbackGeneration: 0x11223344,
      sequenceNumber: 0x55667788,
      narrationCategory: NarrationCategoryCode.TASK_COMPLETION,
      audioFormat: AudioFormatCode.PCM_24K_MONO_S16LE,
      expiryPolicy: ExpiryPolicyCode.ON_GOAL_CHANGE,
      pcm,
    });

    // Exact magic bytes: 'S' 'A' 'A' 'T'
    expect(Array.from(encoded.subarray(0, 4))).toEqual([0x53, 0x41, 0x41, 0x54]);
    expect(Array.from(encoded.subarray(0, 4))).toEqual(Array.from(AUDIO_ENVELOPE_MAGIC));

    const view = new DataView(encoded.buffer, encoded.byteOffset, encoded.byteLength);
    expect(view.getUint8(4)).toBe(AUDIO_FRAME_PROTOCOL_V1);
    expect(view.getUint8(5)).toBe(AudioFormatCode.PCM_24K_MONO_S16LE);
    expect(view.getUint8(6)).toBe(NarrationCategoryCode.TASK_COMPLETION);
    expect(view.getUint8(7)).toBe(ExpiryPolicyCode.ON_GOAL_CHANGE);
    expect(view.getUint32(8, false)).toBe(0x11223344);
    expect(view.getUint32(12, false)).toBe(0x55667788);
    expect(view.getUint32(16, false)).toBe(0x01020304);
    expect(view.getUint32(20, false)).toBe(0x05060708);

    const expectedMeta = '{"s":"sess-1","t":"turn-2","n":"nar-3","a":"act-4"}';
    const expectedMetaBytes = new TextEncoder().encode(expectedMeta);
    expect(view.getUint16(24, false)).toBe(expectedMetaBytes.byteLength);
    expect(Array.from(encoded.subarray(HEADER_SIZE, HEADER_SIZE + expectedMetaBytes.byteLength))).toEqual(
      Array.from(expectedMetaBytes)
    );
    expect(Array.from(encoded.subarray(HEADER_SIZE + expectedMetaBytes.byteLength))).toEqual(Array.from(pcm));

    const decoded = decodeAudioEnvelope(encoded);
    expect(decoded).not.toBeNull();
    expect(decoded?.isLegacyRaw).toBe(false);
    expect(decoded?.protocolVersion).toBe(1);
    expect(decoded?.sessionId).toBe("sess-1");
    expect(decoded?.turnId).toBe("turn-2");
    expect(decoded?.narrationId).toBe("nar-3");
    expect(decoded?.actionId).toBe("act-4");
    expect(decoded?.goalRevision).toBe(0x01020304);
    expect(decoded?.sourceScreenVersion).toBe(0x05060708);
    expect(decoded?.playbackGeneration).toBe(0x11223344);
    expect(decoded?.sequenceNumber).toBe(0x55667788);
    expect(decoded?.narrationCategory).toBe(NarrationCategoryCode.TASK_COMPLETION);
    expect(decoded?.audioFormat).toBe(AudioFormatCode.PCM_24K_MONO_S16LE);
    expect(decoded?.expiryPolicy).toBe(ExpiryPolicyCode.ON_GOAL_CHANGE);
    expect(Array.from(decoded?.pcm ?? [])).toEqual(Array.from(pcm));
  });

  it("omits empty metadata strings so empty JSON encodes as {}", () => {
    const encoded = encodeAudioEnvelope({
      playbackGeneration: 7,
      pcm: new Uint8Array([1, 2]),
    });
    const view = new DataView(encoded.buffer, encoded.byteOffset, encoded.byteLength);
    expect(view.getUint16(24, false)).toBe(2);
    expect(new TextDecoder().decode(encoded.subarray(HEADER_SIZE, HEADER_SIZE + 2))).toBe("{}");
  });

  it("treats frames without SAAT magic as legacy raw PCM", () => {
    const raw = new Uint8Array([0x10, 0x20, 0x30, 0x40, 0x50]);
    const decoded = decodeAudioEnvelope(raw);
    expect(decoded).not.toBeNull();
    expect(decoded?.isLegacyRaw).toBe(true);
    expect(decoded?.protocolVersion).toBe(0);
    expect(decoded?.playbackGeneration).toBe(0);
    expect(Array.from(decoded?.pcm ?? [])).toEqual(Array.from(raw));
  });

  it("rejects malformed SAAT frames cleanly without crashing", () => {
    // Truncated header
    expect(decodeAudioEnvelope(new Uint8Array([0x53, 0x41, 0x41, 0x54, 1]))).toBeNull();

    // Unsupported version
    const badVer = encodeAudioEnvelope({ playbackGeneration: 1, pcm: new Uint8Array([1, 2]) });
    badVer[4] = 99;
    expect(decodeAudioEnvelope(badVer)).toBeNull();

    // Invalid format / category / expiry
    const badFormat = encodeAudioEnvelope({ playbackGeneration: 1, pcm: new Uint8Array([1, 2]) });
    badFormat[5] = 0;
    expect(decodeAudioEnvelope(badFormat)).toBeNull();

    const badCategory = encodeAudioEnvelope({ playbackGeneration: 1, pcm: new Uint8Array([1, 2]) });
    badCategory[6] = 42;
    expect(decodeAudioEnvelope(badCategory)).toBeNull();

    const badExpiry = encodeAudioEnvelope({ playbackGeneration: 1, pcm: new Uint8Array([1, 2]) });
    badExpiry[7] = 9;
    expect(decodeAudioEnvelope(badExpiry)).toBeNull();

    // metaJsonLen > MAX_META_JSON_BYTES
    const oversizedMeta = new Uint8Array(HEADER_SIZE + MAX_META_JSON_BYTES + 2);
    oversizedMeta.set(AUDIO_ENVELOPE_MAGIC, 0);
    oversizedMeta[4] = 1;
    oversizedMeta[5] = AudioFormatCode.PCM_24K_MONO_S16LE;
    oversizedMeta[6] = NarrationCategoryCode.GUIDE_INSTRUCTION;
    oversizedMeta[7] = ExpiryPolicyCode.ON_SCREEN_CHANGE;
    new DataView(oversizedMeta.buffer).setUint16(24, MAX_META_JSON_BYTES + 1, false);
    expect(decodeAudioEnvelope(oversizedMeta)).toBeNull();

    // Truncated metadata JSON
    const truncatedMeta = new Uint8Array(HEADER_SIZE + 2);
    truncatedMeta.set(AUDIO_ENVELOPE_MAGIC, 0);
    truncatedMeta[4] = 1;
    truncatedMeta[5] = AudioFormatCode.PCM_24K_MONO_S16LE;
    truncatedMeta[6] = NarrationCategoryCode.GUIDE_INSTRUCTION;
    truncatedMeta[7] = ExpiryPolicyCode.ON_SCREEN_CHANGE;
    new DataView(truncatedMeta.buffer).setUint16(24, 10, false);
    expect(decodeAudioEnvelope(truncatedMeta)).toBeNull();

    // Invalid UTF-8 in metadata
    const invalidUtf8 = new Uint8Array(HEADER_SIZE + 2);
    invalidUtf8.set(AUDIO_ENVELOPE_MAGIC, 0);
    invalidUtf8[4] = 1;
    invalidUtf8[5] = AudioFormatCode.PCM_24K_MONO_S16LE;
    invalidUtf8[6] = NarrationCategoryCode.GUIDE_INSTRUCTION;
    invalidUtf8[7] = ExpiryPolicyCode.ON_SCREEN_CHANGE;
    new DataView(invalidUtf8.buffer).setUint16(24, 2, false);
    invalidUtf8[HEADER_SIZE] = 0xff;
    invalidUtf8[HEADER_SIZE + 1] = 0xfe;
    expect(decodeAudioEnvelope(invalidUtf8)).toBeNull();

    // Invalid JSON / non-string field value
    const badJson = encodeAudioEnvelope({
      playbackGeneration: 1,
      pcm: new Uint8Array([1, 2]),
    });
    const replaced = new Uint8Array(HEADER_SIZE + 7 + 2);
    replaced.set(badJson.subarray(0, HEADER_SIZE), 0);
    new DataView(replaced.buffer).setUint16(24, 7, false);
    replaced.set(new TextEncoder().encode('{"s":1}'), HEADER_SIZE);
    expect(decodeAudioEnvelope(replaced)).toBeNull();
  });

  it("rejects encoding metadata JSON larger than 512 bytes", () => {
    expect(() =>
      encodeAudioEnvelope({
        sessionId: "x".repeat(MAX_META_JSON_BYTES),
        playbackGeneration: 1,
        pcm: new Uint8Array([1, 2]),
      })
    ).toThrow(/512/);
  });
});

describe("SaathiAudioPipeline.enqueueAudioFrame() gating & bounded buffer", () => {
  it("rejects stale playbackGeneration, goalRevision, and sourceScreenVersion while updating diagnostics", () => {
    const pipeline = makePipeline();
    pipeline.guard.syncServerGen(5);

    const pcm50ms = new Uint8Array(2400);

    // Stale playbackGeneration
    const staleGenFrame = encodeAudioEnvelope({
      playbackGeneration: 4,
      goalRevision: 2,
      sourceScreenVersion: 10,
      narrationId: "n-old-gen",
      narrationCategory: NarrationCategoryCode.ACTION_PROGRESS,
      expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(staleGenFrame), { goalRev: 2, screenRev: 10 })
    ).toBe(false);

    // Stale goalRevision
    const staleGoalFrame = encodeAudioEnvelope({
      playbackGeneration: 5,
      goalRevision: 1,
      sourceScreenVersion: 10,
      narrationId: "n-old-goal",
      narrationCategory: NarrationCategoryCode.TASK_COMPLETION,
      expiryPolicy: ExpiryPolicyCode.ON_GOAL_CHANGE,
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(staleGoalFrame), { goalRev: 2, screenRev: 10 })
    ).toBe(false);

    // Stale sourceScreenVersion for ACTION_PROGRESS
    const staleScreenFrame = encodeAudioEnvelope({
      playbackGeneration: 5,
      goalRevision: 2,
      sourceScreenVersion: 9,
      narrationId: "n-old-screen",
      narrationCategory: NarrationCategoryCode.ACTION_PROGRESS,
      expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(staleScreenFrame), { goalRev: 2, screenRev: 10 })
    ).toBe(false);

    // Malformed SAAT packet
    expect(
      pipeline.enqueueAudioFrame(
        toArrayBuffer(new Uint8Array([0x53, 0x41, 0x41, 0x54, 99])),
        { goalRev: 2, screenRev: 10 }
      )
    ).toBe(false);

    const diag = pipeline.getAudioDiagnostics();
    expect(diag.chunksReceived).toBe(4);
    expect(diag.chunksPlayed).toBe(0);
    expect(diag.stalePacketsRejected).toBe(4);
    expect(diag.bufferedMs).toBe(0);
    pipeline.dispose();
  });

  it("allows SAFETY_WARNING, CLARIFICATION, and TASK_COMPLETION to survive screen changes", () => {
    const pipeline = makePipeline();
    pipeline.guard.syncServerGen(3);
    const pcm50ms = new Uint8Array(2400);

    for (const [idx, category] of [
      NarrationCategoryCode.SAFETY_WARNING,
      NarrationCategoryCode.CLARIFICATION,
      NarrationCategoryCode.TASK_COMPLETION,
    ].entries()) {
      const frame = encodeAudioEnvelope({
        playbackGeneration: 3,
        goalRevision: 7,
        sourceScreenVersion: 1,
        sequenceNumber: idx,
        narrationId: `n-survive-${idx}`,
        narrationCategory: category,
        expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
        pcm: pcm50ms,
      });
      expect(
        pipeline.enqueueAudioFrame(toArrayBuffer(frame), { goalRev: 7, screenRev: 12 })
      ).toBe(true);
    }

    const diag = pipeline.getAudioDiagnostics();
    expect(diag.chunksPlayed).toBe(3);
    expect(diag.stalePacketsRejected).toBe(0);
    expect(diag.bufferedMs).toBeLessThanOrEqual(200);
    pipeline.dispose();
  });

  it("bounds bufferedMs <= 200 ms across bursts and cancels active utterances cleanly", () => {
    const pipeline = makePipeline();
    pipeline.guard.syncServerGen(1);
    const pcm100ms = new Uint8Array(4800);

    for (let seq = 0; seq < 10; seq++) {
      const frame = encodeAudioEnvelope({
        playbackGeneration: 1,
        goalRevision: 1,
        sourceScreenVersion: 1,
        sequenceNumber: seq,
        narrationId: "nar-burst",
        narrationCategory: NarrationCategoryCode.GUIDE_INSTRUCTION,
        expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
        pcm: pcm100ms,
      });
      expect(
        pipeline.enqueueAudioFrame(toArrayBuffer(frame), { goalRev: 1, screenRev: 1 })
      ).toBe(true);
      expect(pipeline.getAudioDiagnostics().bufferedMs).toBeLessThanOrEqual(200);
    }

    const beforeInterrupt = pipeline.getAudioDiagnostics();
    expect(beforeInterrupt.chunksReceived).toBe(10);
    expect(beforeInterrupt.chunksPlayed).toBe(10);
    expect(beforeInterrupt.bufferedMs).toBeGreaterThan(0);
    expect(beforeInterrupt.bufferedMs).toBeLessThanOrEqual(200);

    // Interrupt cancels active utterance and remembers cancelled narrationId
    pipeline.guard.interrupt();
    const afterInterrupt = pipeline.getAudioDiagnostics();
    expect(afterInterrupt.cancelledUtterances).toBe(1);
    expect(afterInterrupt.bufferedMs).toBe(0);

    // Replayed packet with old generation is rejected
    const replayed = encodeAudioEnvelope({
      playbackGeneration: 1,
      goalRevision: 1,
      sourceScreenVersion: 1,
      sequenceNumber: 11,
      narrationId: "nar-burst",
      pcm: pcm100ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(replayed), { goalRev: 1, screenRev: 1 })
    ).toBe(false);

    // Even if a packet arrives on the NEW generation with the cancelled narrationId, reject it
    const cancelledIdReused = encodeAudioEnvelope({
      playbackGeneration: 2,
      goalRevision: 1,
      sourceScreenVersion: 1,
      sequenceNumber: 0,
      narrationId: "nar-burst",
      pcm: pcm100ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(cancelledIdReused), { goalRev: 1, screenRev: 1 })
    ).toBe(false);

    const finalDiag = pipeline.getAudioDiagnostics();
    expect(finalDiag.stalePacketsRejected).toBe(2);
    pipeline.dispose();
  });

  it("still accepts legacy raw PCM frames without SAAT magic", () => {
    const pipeline = makePipeline();
    const rawPcm = new Uint8Array(2400);
    expect(pipeline.enqueueAudioFrame(toArrayBuffer(rawPcm))).toBe(true);
    expect(pipeline.getAudioDiagnostics().chunksPlayed).toBe(1);
    expect(pipeline.getAudioDiagnostics().bufferedMs).toBeGreaterThan(0);
    pipeline.dispose();
  });

  it("accepts newer server goalRevision frames while rejecting older goals", () => {
    const pipeline = makePipeline();
    pipeline.guard.syncServerGen(2);
    const pcm50ms = new Uint8Array(2400);

    // Server goal 1 arrives while web client goalRef is still 0 (voice task).
    const newerFromZero = encodeAudioEnvelope({
      playbackGeneration: 2,
      goalRevision: 1,
      sourceScreenVersion: 1,
      sequenceNumber: 0,
      narrationId: "nar-voice-g1",
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(newerFromZero), { goalRev: 0, screenRev: 1 })
    ).toBe(true);

    // Server goal 2 arrives while client still holds goalRev 1.
    const newerFromOne = encodeAudioEnvelope({
      playbackGeneration: 2,
      goalRevision: 2,
      sourceScreenVersion: 1,
      sequenceNumber: 0,
      narrationId: "nar-voice-g2",
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(newerFromOne), { goalRev: 1, screenRev: 1 })
    ).toBe(true);

    // Older goal 1 arriving when client is already on goalRev 2 MUST be rejected.
    const staleGoal = encodeAudioEnvelope({
      playbackGeneration: 2,
      goalRevision: 1,
      sourceScreenVersion: 1,
      sequenceNumber: 1,
      narrationId: "nar-voice-g1-late",
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(staleGoal), { goalRev: 2, screenRev: 1 })
    ).toBe(false);

    const diag = pipeline.getAudioDiagnostics();
    expect(diag.chunksPlayed).toBe(2);
    expect(diag.stalePacketsRejected).toBe(1);
    pipeline.dispose();
  });

  it("schedules consecutive 100 ms SAAT chunks sequentially without clamping overlap", () => {
    const scheduledStarts: number[] = [];
    class FakeAudioContext {
      currentTime = 1.0;
      state = "running";
      destination = {};
      resume() {
        return Promise.resolve();
      }
      close() {
        return Promise.resolve();
      }
      createBuffer(_channels: number, length: number, sampleRate: number) {
        return {
          duration: length / sampleRate,
          copyToChannel() {},
        };
      }
      createBufferSource() {
        return {
          buffer: null,
          onended: null as (() => void) | null,
          connect() {},
          disconnect() {},
          stop() {},
          start(when: number) {
            scheduledStarts.push(when);
          },
        };
      }
    }

    vi.stubGlobal("AudioContext", FakeAudioContext);
    try {
      const pipeline = makePipeline();
      pipeline.guard.syncServerGen(1);
      const pcm100ms = new Uint8Array(4800); // 100 ms @ 24 kHz mono PCM16

      for (let seq = 0; seq < 5; seq++) {
        const frame = encodeAudioEnvelope({
          playbackGeneration: 1,
          goalRevision: 1,
          sourceScreenVersion: 1,
          sequenceNumber: seq,
          narrationId: "nar-seq",
          pcm: pcm100ms,
        });
        expect(
          pipeline.enqueueAudioFrame(toArrayBuffer(frame), { goalRev: 1, screenRev: 1 })
        ).toBe(true);
      }

      expect(scheduledStarts).toHaveLength(5);
      for (let i = 1; i < scheduledStarts.length; i++) {
        expect(scheduledStarts[i] - scheduledStarts[i - 1]).toBeCloseTo(0.1, 4);
      }
      pipeline.dispose();
    } finally {
      vi.unstubAllGlobals();
    }
  });

  it("PlaybackGuard.reset(0) resets generation back to 0 and cancels listeners", () => {
    const pipeline = makePipeline();
    const cancelSpy = vi.fn();
    const unsub = pipeline.guard.onCancel(cancelSpy);

    expect(pipeline.guard.interrupt()).toBe(1);
    expect(pipeline.guard.generation).toBe(1);
    expect(cancelSpy).toHaveBeenCalledTimes(1);

    pipeline.guard.reset(0);
    expect(pipeline.guard.generation).toBe(0);
    expect(cancelSpy).toHaveBeenCalledTimes(2);

    unsub();
    pipeline.dispose();
  });

  it("accepts sourceScreenVersion=0 greeting frames when live screenRev >= 1", () => {
    const pipeline = makePipeline();
    pipeline.guard.reset(0);
    const pcm50ms = new Uint8Array(2400);

    const greetingFrame = encodeAudioEnvelope({
      playbackGeneration: 0,
      goalRevision: 0,
      sourceScreenVersion: 0,
      narrationId: "greeting-0",
      narrationCategory: NarrationCategoryCode.ACTION_PROGRESS,
      expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
      pcm: pcm50ms,
    });

    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(greetingFrame), { goalRev: 0, screenRev: 1 })
    ).toBe(true);
    expect(pipeline.getAudioDiagnostics().chunksPlayed).toBe(1);
    expect(pipeline.getAudioDiagnostics().stalePacketsRejected).toBe(0);
    pipeline.dispose();
  });

  it("syncs forward on newer server playbackGeneration while rejecting older generations", () => {
    const pipeline = makePipeline();
    pipeline.guard.reset(0);
    const pcm50ms = new Uint8Array(2400);

    const newerFrame = encodeAudioEnvelope({
      playbackGeneration: 3,
      goalRevision: 1,
      sourceScreenVersion: 1,
      narrationId: "nar-gen3",
      narrationCategory: NarrationCategoryCode.ACTION_PROGRESS,
      expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(newerFrame), { goalRev: 1, screenRev: 1 })
    ).toBe(true);
    expect(pipeline.guard.generation).toBe(3);

    const olderFrame = encodeAudioEnvelope({
      playbackGeneration: 2,
      goalRevision: 1,
      sourceScreenVersion: 1,
      narrationId: "nar-gen2",
      narrationCategory: NarrationCategoryCode.ACTION_PROGRESS,
      expiryPolicy: ExpiryPolicyCode.ON_SCREEN_CHANGE,
      pcm: pcm50ms,
    });
    expect(
      pipeline.enqueueAudioFrame(toArrayBuffer(olderFrame), { goalRev: 1, screenRev: 1 })
    ).toBe(false);
    expect(pipeline.guard.generation).toBe(3);
    expect(pipeline.getAudioDiagnostics().stalePacketsRejected).toBe(1);
    pipeline.dispose();
  });
});
