import { afterEach, describe, expect, it, vi } from "vitest";
import { SaathiAudioPipeline } from "../audio/audioPipeline";
import {
  AUDIO_INTERRUPTING_CLEAR_REASONS,
  TranscriptStreamMerger,
  shouldInterruptAudioForClearReason,
} from "../transcriptMerger";

describe("TranscriptStreamMerger", () => {
  it("merges cumulative prefix updates without duplication", () => {
    const merger = new TranscriptStreamMerger();

    expect(merger.ingest("Tap")).toEqual({ text: "Tap", changed: true });
    expect(merger.ingest("Tap the")).toEqual({ text: "Tap the", changed: true });
    expect(merger.ingest("Tap the button")).toEqual({
      text: "Tap the button",
      changed: true,
    });
    expect(merger.currentText()).toBe("Tap the button");
  });

  it("ignores identical duplicate updates", () => {
    const merger = new TranscriptStreamMerger();

    expect(merger.ingest("Tap the button")).toEqual({
      text: "Tap the button",
      changed: true,
    });
    expect(merger.ingest("Tap the button")).toEqual({
      text: "Tap the button",
      changed: false,
    });
    expect(merger.ingest("  Tap   the  button  ")).toEqual({
      text: "Tap the button",
      changed: false,
    });
  });

  it("merges overlapping chunk boundaries cleanly", () => {
    const merger = new TranscriptStreamMerger();

    expect(merger.ingest("Tap the")).toEqual({ text: "Tap the", changed: true });
    expect(merger.ingest("the button")).toEqual({
      text: "Tap the button",
      changed: true,
    });
    expect(merger.ingest("the button")).toEqual({
      text: "Tap the button",
      changed: false,
    });

    merger.reset();
    expect(merger.ingest("Open the Settings app")).toEqual({
      text: "Open the Settings app",
      changed: true,
    });
    expect(merger.ingest("Settings app now")).toEqual({
      text: "Open the Settings app now",
      changed: true,
    });
  });

  it("appends incremental fragments and preserves intentional repetition", () => {
    const merger = new TranscriptStreamMerger();

    expect(merger.ingest("Tap")).toEqual({ text: "Tap", changed: true });
    expect(merger.ingest("the")).toEqual({ text: "Tap the", changed: true });
    expect(merger.ingest("button")).toEqual({
      text: "Tap the button",
      changed: true,
    });

    merger.reset();
    expect(merger.ingest("no,")).toEqual({ text: "no,", changed: true });
    expect(merger.ingest("no")).toEqual({ text: "no, no", changed: true });

    merger.reset();
    expect(merger.ingest("Say")).toEqual({ text: "Say", changed: true });
    expect(merger.ingest("no,")).toEqual({ text: "Say no,", changed: true });
    expect(merger.ingest("no")).toEqual({ text: "Say no, no", changed: true });

    merger.reset();
    expect(merger.ingest("no")).toEqual({ text: "no", changed: true });
    expect(merger.ingest(", no")).toEqual({ text: "no, no", changed: true });
  });

  it("drops stale shorter cumulative prefixes arriving out of order", () => {
    const merger = new TranscriptStreamMerger();

    expect(merger.ingest("Tap the button")).toEqual({
      text: "Tap the button",
      changed: true,
    });
    expect(merger.ingest("Tap the")).toEqual({
      text: "Tap the button",
      changed: false,
    });
    expect(merger.currentText()).toBe("Tap the button");
  });

  it("resets internal buffer after isFinal is true so next turn starts fresh", () => {
    const merger = new TranscriptStreamMerger();

    expect(merger.ingest("Tap the", false)).toEqual({
      text: "Tap the",
      changed: true,
    });
    expect(merger.ingest("Tap the button", true)).toEqual({
      text: "Tap the button",
      changed: true,
    });
    expect(merger.currentText()).toBe("");
    expect(merger.ingest("Open Settings", false)).toEqual({
      text: "Open Settings",
      changed: true,
    });

    expect(merger.ingest("", true)).toEqual({
      text: "Open Settings",
      changed: false,
    });
    expect(merger.currentText()).toBe("");
  });
});

describe("shouldInterruptAudioForClearReason", () => {
  it("returns true for all audio-interrupting clear reasons", () => {
    const expected = [
      "barge_in",
      "user_stop",
      "user_pause",
      "language_change",
      "privacy_blocked",
      "goal_change",
      "permission_revoked",
      "screen_locked",
      "session_closed",
      "narration_cancelled",
      "handoff_to_guide",
      "mode_switch",
      "action_completed_obsolete_audio",
      "auto_loop_stopped",
    ];
    expect(AUDIO_INTERRUPTING_CLEAR_REASONS.size).toBe(expected.length);
    for (const reason of expected) {
      expect(shouldInterruptAudioForClearReason(reason)).toBe(true);
    }
  });

  it("returns false for non-interrupting clear reasons", () => {
    expect(shouldInterruptAudioForClearReason("screen_change")).toBe(false);
    expect(shouldInterruptAudioForClearReason("no_target")).toBe(false);
    expect(shouldInterruptAudioForClearReason("task_completed")).toBe(false);
    expect(shouldInterruptAudioForClearReason("highlight_timeout")).toBe(false);
    expect(shouldInterruptAudioForClearReason("")).toBe(false);
  });
});

describe("SaathiAudioPipeline interrupt & reconnect flush", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("immediately stops active PCM sources, cancels speechSynthesis, and drops stale chunks", () => {
    const createdSources: Array<{
      stop: ReturnType<typeof vi.fn>;
      disconnect: ReturnType<typeof vi.fn>;
      start: ReturnType<typeof vi.fn>;
      connect: ReturnType<typeof vi.fn>;
      onended: (() => void) | null;
      buffer: unknown;
    }> = [];

    class FakeAudioContext {
      currentTime = 1;
      state = "running";
      destination = {};
      resume = vi.fn().mockResolvedValue(undefined);
      close = vi.fn().mockResolvedValue(undefined);
      createBuffer = vi.fn(() => ({
        duration: 0.25,
        copyToChannel: vi.fn(),
      }));
      createBufferSource = vi.fn(() => {
        const node = {
          stop: vi.fn(),
          disconnect: vi.fn(),
          start: vi.fn(),
          connect: vi.fn(),
          onended: null as (() => void) | null,
          buffer: null,
        };
        createdSources.push(node);
        return node;
      });
    }

    const cancelSpeech = vi.fn();
    vi.stubGlobal("AudioContext", FakeAudioContext);
    Object.defineProperty(window, "speechSynthesis", {
      configurable: true,
      value: {
        cancel: cancelSpeech,
        speak: vi.fn(),
        getVoices: vi.fn(() => []),
      },
    });

    const pipeline = new SaathiAudioPipeline({
      onPcmChunk: vi.fn(),
      onTranscriptInput: vi.fn(),
      onBargeIn: vi.fn(),
      onMicStatusChange: vi.fn(),
      onError: vi.fn(),
    });

    const pcm = new Int16Array(240).buffer;
    const preGen = pipeline.guard.generation;
    pipeline.enqueuePcm24k(pcm, preGen);
    expect(createdSources).toHaveLength(1);
    expect(createdSources[0].start).toHaveBeenCalledTimes(1);

    const newGen = pipeline.guard.interrupt();
    expect(newGen).toBe(preGen + 1);
    expect(createdSources[0].onended).toBeNull();
    expect(createdSources[0].stop).toHaveBeenCalledTimes(1);
    expect(createdSources[0].disconnect).toHaveBeenCalledTimes(1);
    expect(cancelSpeech).toHaveBeenCalledTimes(1);

    // Buffered chunk carrying pre-interrupt/pre-reconnect generation is dropped.
    pipeline.enqueuePcm24k(pcm, preGen);
    expect(createdSources).toHaveLength(1);

    // Fresh chunk with current generation schedules immediately.
    pipeline.enqueuePcm24k(pcm, newGen);
    expect(createdSources).toHaveLength(2);
    expect(createdSources[1].start).toHaveBeenCalledTimes(1);

    pipeline.dispose();
  });
});
