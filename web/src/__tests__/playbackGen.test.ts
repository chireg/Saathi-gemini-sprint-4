import { describe, expect, it, vi } from "vitest";
import {
  PlaybackGuard,
  float32ToPcm16Le,
  pcm16LeToFloat32,
} from "../audio/audioPipeline";

describe("PlaybackGuard cancellation & PCM conversion", () => {
  it("increments playbackGen and triggers cancel listeners on interrupt", () => {
    const guard = new PlaybackGuard();
    const cancelSpy = vi.fn();
    const unsub = guard.onCancel(cancelSpy);

    const gen0 = guard.generation;
    expect(guard.isCurrent(gen0)).toBe(true);

    const gen1 = guard.interrupt();
    expect(gen1).toBe(gen0 + 1);
    expect(guard.isCurrent(gen0)).toBe(false);
    expect(guard.isCurrent(gen1)).toBe(true);
    expect(cancelSpy).toHaveBeenCalledTimes(1);

    unsub();
    guard.interrupt();
    expect(cancelSpy).toHaveBeenCalledTimes(1);
  });

  it("syncServerGen never rolls backwards to stale generation", () => {
    const guard = new PlaybackGuard();
    guard.syncServerGen(5);
    expect(guard.generation).toBe(5);
    guard.syncServerGen(3);
    expect(guard.generation).toBe(5);
    expect(guard.isCurrent(3)).toBe(false);
    expect(guard.isCurrent(5)).toBe(true);
  });

  it("resamples Float32 to 16 kHz s16le PCM and decodes cleanly", () => {
    const input48k = new Float32Array(4800);
    for (let i = 0; i < input48k.length; i++) {
      input48k[i] = 0.5;
    }
    const pcm16k = float32ToPcm16Le(input48k, 48000, 16000);
    // 4800 samples at 48 kHz -> 1600 samples at 16 kHz -> 3200 bytes
    expect(pcm16k.byteLength).toBe(3200);

    const decoded = pcm16LeToFloat32(pcm16k);
    expect(decoded.length).toBe(1600);
    expect(decoded[0]).toBeCloseTo(0.5, 2);
  });
});
