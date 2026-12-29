import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import {
  SaathiAudioPipeline,
  VOICE_PROFILES,
  computeEffectiveSpeechRate,
  selectSpeechVoice,
} from "../audio/audioPipeline";

interface RecordedUtterance {
  text: string;
  lang: string;
  rate: number;
  pitch: number;
  voice: SpeechSynthesisVoice | null;
}

describe("Voice & speech rate settings", () => {
  const spoken: RecordedUtterance[] = [];
  const cancelSpy = vi.fn();
  let mockVoices: SpeechSynthesisVoice[] = [];

  class MockUtterance {
    text: string;
    lang = "";
    rate = 1;
    pitch = 1;
    voice: SpeechSynthesisVoice | null = null;
    constructor(text: string) {
      this.text = text;
    }
  }

  beforeEach(() => {
    spoken.length = 0;
    cancelSpy.mockReset();
    mockVoices = [
      { name: "Veena Female", lang: "en-IN" } as SpeechSynthesisVoice,
      { name: "Rishi Male", lang: "en-IN" } as SpeechSynthesisVoice,
      { name: "Priya Female", lang: "en-IN" } as SpeechSynthesisVoice,
      { name: "Prabhat Male", lang: "en-IN" } as SpeechSynthesisVoice,
      { name: "Swara Female", lang: "hi-IN" } as SpeechSynthesisVoice,
      { name: "Madhur Male", lang: "hi-IN" } as SpeechSynthesisVoice,
      { name: "Samantha", lang: "en-US" } as SpeechSynthesisVoice,
    ];

    vi.stubGlobal("SpeechSynthesisUtterance", MockUtterance);
    vi.stubGlobal("speechSynthesis", {
      cancel: cancelSpy,
      getVoices: () => mockVoices,
      speak: (u: RecordedUtterance) => {
        spoken.push({
          text: u.text,
          lang: u.lang,
          rate: u.rate,
          pitch: u.pitch,
          voice: u.voice,
        });
      },
    });
  });

  afterEach(() => {
    vi.unstubAllGlobals();
  });

  function createPipeline(): SaathiAudioPipeline {
    return new SaathiAudioPipeline({
      onPcmChunk: () => undefined,
      onTranscriptInput: () => undefined,
      onBargeIn: () => undefined,
      onMicStatusChange: () => undefined,
      onError: () => undefined,
    });
  }

  it("defines distinct pitch and rateMult for all 4 voice profiles", () => {
    expect(VOICE_PROFILES.Fola).toMatchObject({ pitch: 1.0, rateMult: 1.0 });
    expect(VOICE_PROFILES.Kavi).toMatchObject({ pitch: 0.9, rateMult: 0.92 });
    expect(VOICE_PROFILES.Meera).toMatchObject({ pitch: 1.12, rateMult: 1.04 });
    expect(VOICE_PROFILES.Aarav).toMatchObject({ pitch: 0.84, rateMult: 0.96 });

    const pitches = new Set(Object.values(VOICE_PROFILES).map((p) => p.pitch));
    expect(pitches.size).toBe(4);
  });

  it("applies custom speechRate in speakHint() instead of hardcoded 0.96", () => {
    const pipeline = createPipeline();

    pipeline.setVoiceConfig("Fola", 0.75);
    pipeline.speakHint("Tap Bluetooth.", "en-IN", 1);
    expect(spoken[0].rate).toBeCloseTo(0.75, 4);
    expect(spoken[0].rate).not.toBe(0.96);

    pipeline.setVoiceConfig("Fola", 1.3);
    pipeline.speakHint("Now turn it on.", "en-IN", 2);
    expect(spoken[1].rate).toBeCloseTo(1.3, 4);
    expect(spoken[1].rate).not.toBe(0.96);

    pipeline.setVoiceConfig("Meera", 1.3);
    pipeline.speakHint("Great job.", "en-IN", 3);
    expect(spoken[2].rate).toBeCloseTo(1.3 * 1.04, 4);
    expect(spoken[2].pitch).toBeCloseTo(1.12, 4);

    pipeline.setVoiceConfig("Aarav", 0.75);
    pipeline.speakHint("Take your time.", "en-IN", 4);
    expect(spoken[3].rate).toBeCloseTo(0.75 * 0.96, 4);
    expect(spoken[3].pitch).toBeCloseTo(0.84, 4);

    pipeline.dispose();
  });

  it("clamps extreme speech rates into [0.6, 1.6] and handles NaN safely", () => {
    expect(computeEffectiveSpeechRate(0.2, "Kavi")).toBe(0.6);
    expect(computeEffectiveSpeechRate(2.5, "Meera")).toBe(1.6);
    expect(computeEffectiveSpeechRate(Number.NaN, "Fola")).toBe(1.0);
  });

  it("uses distinct pitch and matched voice in both speakHint() and previewVoice()", () => {
    const pipeline = createPipeline();

    pipeline.setVoiceConfig("Kavi", 1.0);
    pipeline.speakHint("Step one.", "hi-IN", 1);
    pipeline.previewVoice("Meera", 1.0, "hi-IN");

    expect(spoken[0].pitch).toBeCloseTo(0.9, 4);
    expect(spoken[0].voice?.name).toBe("Madhur Male");

    expect(spoken[1].pitch).toBeCloseTo(1.12, 4);
    expect(spoken[1].voice?.name).toBe("Swara Female");

    pipeline.dispose();
  });

  it("selectSpeechVoice matches exact locale, language prefix, gender, and returns null when empty", () => {
    expect(selectSpeechVoice([], "en-IN", "Fola")).toBeNull();
    expect(selectSpeechVoice(mockVoices, "te-IN", "Fola")).toBeNull();

    // Exact locale + gender differentiation across all 4 presets (4 distinct voices!)
    expect(selectSpeechVoice(mockVoices, "en-IN", "Fola")?.name).toBe("Veena Female");
    expect(selectSpeechVoice(mockVoices, "en-IN", "Meera")?.name).toBe("Priya Female");
    expect(selectSpeechVoice(mockVoices, "en-IN", "Kavi")?.name).toBe("Rishi Male");
    expect(selectSpeechVoice(mockVoices, "en-IN", "Aarav")?.name).toBe("Prabhat Male");

    // Verify prefix fallback when exact region isn't present (picks first female 'en-*' voice)
    expect(selectSpeechVoice(mockVoices, "en-GB", "Fola")?.name).toBe("Veena Female");
    // Exact match wins over prefix match
    expect(selectSpeechVoice(mockVoices, "en-US", "Fola")?.name).toBe("Samantha");
  });
});
