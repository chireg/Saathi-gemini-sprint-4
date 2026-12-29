import { describe, expect, it } from "vitest";
import { VadSilenceGate, computePcm16Rms } from "../audio/audioPipeline";

function makePcm16Chunk(sampleCount: number, amplitude: number): ArrayBuffer {
  const buf = new ArrayBuffer(sampleCount * 2);
  const view = new DataView(buf);
  const clamped = Math.max(-1, Math.min(1, amplitude));
  const int16 = clamped < 0 ? Math.round(clamped * 32768) : Math.round(clamped * 32767);
  for (let i = 0; i < sampleCount; i++) {
    view.setInt16(i * 2, int16, true);
  }
  return buf;
}

describe("VadSilenceGate", () => {
  // 1600 samples at 16 kHz = 100 ms per chunk
  const CHUNK_100MS = 1600;

  it("drops pure silence and sub-threshold noise with soft-speech defaults", () => {
    const gate = new VadSilenceGate();
    expect(gate.rmsThreshold).toBe(0.006);
    expect(gate.hangoverMs).toBe(800);

    const silence = makePcm16Chunk(CHUNK_100MS, 0);
    const faintNoise = makePcm16Chunk(CHUNK_100MS, 0.003);

    expect(computePcm16Rms(silence)).toBe(0);
    expect(gate.shouldTransmit(silence)).toBe(false);
    expect(gate.shouldTransmit(faintNoise)).toBe(false);
    expect(gate.isOpen).toBe(false);
  });

  it("passes soft natural speech immediately on onset", () => {
    const gate = new VadSilenceGate();
    const silence = makePcm16Chunk(CHUNK_100MS, 0);
    const softSpeech = makePcm16Chunk(CHUNK_100MS, 0.008);

    expect(gate.shouldTransmit(silence)).toBe(false);
    expect(gate.shouldTransmit(softSpeech)).toBe(true);
    expect(gate.isOpen).toBe(true);
    expect(gate.shouldTransmit(softSpeech)).toBe(true);
  });

  it("keeps hangover tail open for hangoverMs (800 ms) then resumes dropping silence", () => {
    const gate = new VadSilenceGate({ rmsThreshold: 0.006, hangoverMs: 800, sampleRate: 16000 });
    const speech = makePcm16Chunk(CHUNK_100MS, 0.08);
    const silence = makePcm16Chunk(CHUNK_100MS, 0);

    // Speech onset opens the gate
    expect(gate.shouldTransmit(speech)).toBe(true);

    // Eight consecutive 100 ms silence frames (800 ms total hangover tail) must pass through
    for (let i = 0; i < 8; i++) {
      expect(gate.shouldTransmit(silence)).toBe(true);
    }

    // Ninth 100 ms silence frame (beyond 800 ms) is dropped again
    expect(gate.shouldTransmit(silence)).toBe(false);
    expect(gate.isOpen).toBe(false);
  });

  it("clears gate state cleanly on reset()", () => {
    const gate = new VadSilenceGate({ hangoverMs: 800 });
    const speech = makePcm16Chunk(CHUNK_100MS, 0.1);
    const silence = makePcm16Chunk(CHUNK_100MS, 0);

    expect(gate.shouldTransmit(speech)).toBe(true);
    expect(gate.isOpen).toBe(true);

    gate.reset();
    expect(gate.isOpen).toBe(false);
    expect(gate.shouldTransmit(silence)).toBe(false);
  });
});
