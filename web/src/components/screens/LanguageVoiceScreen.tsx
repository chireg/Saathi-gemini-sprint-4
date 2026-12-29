import React from "react";
import { Button, Card, Slider } from "../ui";
import { EXPERIMENTAL_LOCALES, PRIORITY_LOCALES } from "../../languages";
import { ArrowLeftIcon, GlobeIcon, SpeakerIcon } from "./Icons";

export interface VoicePreset {
  id: string;
  name: string;
  tone: string;
  isDefault?: boolean;
}

export const VOICE_PRESETS: readonly VoicePreset[] = [
  { id: "Fola", name: "Fola", tone: "Warm, steady, friendly", isDefault: true },
  { id: "Kavi", name: "Kavi", tone: "Calm and measured" },
  { id: "Meera", name: "Meera", tone: "Bright and clear" },
  { id: "Aarav", name: "Aarav", tone: "Deep and reassuring" },
] as const;

export const PACE_STEPS = [
  { id: "slow", label: "Slow", rate: 0.75 },
  { id: "normal", label: "Normal", rate: 1.0 },
  { id: "brisk", label: "Brisk", rate: 1.3 },
] as const;

export const PACE_DETENTS = PACE_STEPS.map((step) => ({
  value: step.rate,
  label: `${step.label} ${step.rate.toFixed(2)}×`,
}));

export function buildPaceDetents(prefix: string) {
  return PACE_STEPS.map((step) => ({
    value: step.rate,
    label: `${step.label} ${step.rate.toFixed(2)}×`,
    testId: `${prefix}-${step.id}`,
  }));
}

interface LanguageVoiceScreenProps {
  locale: string;
  voiceId: string;
  speechRate: number;
  onLocaleChange: (locale: string) => void;
  onVoiceChange: (voiceId: string) => void;
  onSpeechRateChange: (rate: number) => void;
  onPreviewVoice: (voiceId: string, rate: number) => void;
  onBack: () => void;
}

export const LanguageVoiceScreen: React.FC<LanguageVoiceScreenProps> = ({
  locale,
  voiceId,
  speechRate,
  onLocaleChange,
  onVoiceChange,
  onSpeechRateChange,
  onPreviewVoice,
  onBack,
}) => (
  <Card
    as="section"
    variant="default"
    radius="xl"
    padding="lg"
    className="modal-card"
    aria-labelledby="lang-voice-heading"
    data-testid="language-voice-screen"
  >
    <div className="screen-head">
      <button type="button" className="btn-icon" onClick={onBack} aria-label="Back">
        <ArrowLeftIcon size={20} />
      </button>
      <div className="screen-title-group">
        <h2 id="lang-voice-heading" className="screen-title">
          Language & voice
        </h2>
        <p className="screen-subtitle">
          Choose how Saathi speaks to you across 15 supported languages.
        </p>
      </div>
    </div>

    <div className="settings-section">
      <div className="settings-section-head">
        <SpeakerIcon size={18} />
        <h3>Voice preset</h3>
      </div>
      <div className="voice-row-list">
        {VOICE_PRESETS.map((voice) => (
          <div
            key={voice.id}
            className={`voice-option ${voiceId === voice.id ? "is-selected" : ""}`}
          >
            <button
              type="button"
              className="voice-select-btn"
              aria-pressed={voiceId === voice.id}
              onClick={() => onVoiceChange(voice.id)}
              data-testid={`voice-preset-${voice.id.toLowerCase()}`}
            >
              <span className="voice-name">
                {voice.name}
                {voice.isDefault && <span className="subtle-tag">Default</span>}
              </span>
              <span className="voice-desc">{voice.tone}</span>
            </button>
            <Button
              variant="secondary"
              size="sm"
              onClick={() => onPreviewVoice(voice.id, speechRate)}
              data-testid={`voice-preview-${voice.id.toLowerCase()}`}
            >
              Preview
            </Button>
          </div>
        ))}
      </div>
    </div>

    <div className="settings-section">
      <Slider
        id="lang-voice-rate-slider"
        testId="lang-voice-rate-slider"
        label="Speaking pace"
        ariaLabel="Adjust speaking speed"
        min={0.65}
        max={1.5}
        step={0.05}
        value={speechRate}
        onChange={onSpeechRateChange}
        detents={buildPaceDetents("pace-step")}
        showDetentLabels
        formatValue={(v) => `${v.toFixed(2)}×`}
        helperText="0.65× Slow · 1.00× Normal · 1.50× Brisk"
      />
    </div>

    <div className="settings-section">
      <div className="settings-section-head">
        <GlobeIcon size={18} />
        <h3>Primary languages</h3>
      </div>
      <div className="choice-pill-grid">
        {PRIORITY_LOCALES.map((entry) => (
          <button
            key={entry.locale}
            type="button"
            className={`choice-pill ${locale === entry.locale ? "is-selected" : ""}`}
            aria-pressed={locale === entry.locale}
            onClick={() => onLocaleChange(entry.locale)}
          >
            <span>{entry.nativeName}</span>
            <small>{entry.englishName}</small>
          </button>
        ))}
      </div>
    </div>

    <div className="settings-section">
      <div className="settings-section-head">
        <GlobeIcon size={18} />
        <h3>Additional voice languages</h3>
      </div>
      <div className="choice-pill-grid is-compact-grid">
        {EXPERIMENTAL_LOCALES.map((entry) => (
          <button
            key={entry.locale}
            type="button"
            className={`choice-pill ${locale === entry.locale ? "is-selected" : ""}`}
            aria-pressed={locale === entry.locale}
            onClick={() => onLocaleChange(entry.locale)}
          >
            <span>{entry.nativeName}</span>
            <small>{entry.englishName}</small>
          </button>
        ))}
      </div>
    </div>

    <div className="screen-actions">
      <Button variant="primary" size="lg" fullWidth onClick={onBack}>
        Done
      </Button>
    </div>
  </Card>
);
