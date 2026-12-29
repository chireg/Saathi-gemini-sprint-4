import React, { useState } from "react";
import { Button, Card, Slider } from "../ui";
import { PRIORITY_LOCALES } from "../../languages";
import { ArrowLeftIcon, HeartHandshakeIcon, LockIcon, SpeakerIcon } from "./Icons";
import { buildPaceDetents, VOICE_PRESETS } from "./LanguageVoiceScreen";

interface CaregiverSetupScreenProps {
  locale: string;
  voiceId: string;
  speechRate: number;
  onLocaleChange: (locale: string) => void;
  onVoiceChange: (voiceId: string) => void;
  onSpeechRateChange: (rate: number) => void;
  onPreviewVoice: (voiceId: string, rate: number) => void;
  onBack: () => void;
}

export const CaregiverSetupScreen: React.FC<CaregiverSetupScreenProps> = ({
  locale,
  voiceId,
  speechRate,
  onLocaleChange,
  onVoiceChange,
  onSpeechRateChange,
  onPreviewVoice,
  onBack,
}) => {
  const [advancedUnlocked, setAdvancedUnlocked] = useState(false);

  return (
    <Card
      as="section"
      variant="default"
      radius="xl"
      padding="lg"
      className="modal-card"
      aria-labelledby="caregiver-heading"
      data-testid="caregiver-screen"
    >
      <div className="screen-head">
        <button type="button" className="btn-icon" onClick={onBack} aria-label="Back">
          <ArrowLeftIcon size={20} />
        </button>
        <div className="screen-title-group">
          <h2 id="caregiver-heading" className="screen-title">
            Caregiver setup
          </h2>
          <p className="screen-subtitle">
            Set comfortable defaults once so everyday use stays effortless.
          </p>
        </div>
      </div>

      <div className="settings-section">
        <div className="settings-section-head">
          <HeartHandshakeIcon size={18} />
          <h3>Default language</h3>
        </div>
        <div className="choice-pill-grid">
          {PRIORITY_LOCALES.map((item) => (
            <button
              key={item.locale}
              type="button"
              className={`choice-pill ${locale === item.locale ? "is-selected" : ""}`}
              aria-pressed={locale === item.locale}
              onClick={() => onLocaleChange(item.locale)}
            >
              <span>{item.nativeName}</span>
              <small>{item.englishName}</small>
            </button>
          ))}
        </div>
      </div>

      <div className="settings-section">
        <div className="settings-section-head">
          <SpeakerIcon size={18} />
          <h3>Assistant voice</h3>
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
              >
                <span className="voice-name">
                  {voice.name}
                  {voice.isDefault && <span className="subtle-tag">Default</span>}
                </span>
                <span className="voice-desc">{voice.tone}</span>
              </button>
              <Button
                variant="tertiary"
                size="sm"
                onClick={() => onPreviewVoice(voice.id, speechRate)}
              >
                Preview
              </Button>
            </div>
          ))}
        </div>
      </div>

      <div className="settings-section">
        <Slider
          id="caregiver-rate-slider"
          testId="caregiver-rate-slider"
          label="Speaking speed"
          ariaLabel="Adjust speaking speed"
          min={0.65}
          max={1.5}
          step={0.05}
          value={speechRate}
          onChange={onSpeechRateChange}
          detents={buildPaceDetents("caregiver-pace")}
          showDetentLabels
          formatValue={(v) => `${v.toFixed(2)}×`}
          helperText="0.65× Slow · 1.00× Normal · 1.50× Brisk"
        />
      </div>

      <div className="protected-box">
        <div className="protected-box-head">
          <LockIcon size={18} />
          <div className="protected-box-copy">
            <h3>Protected advanced settings</h3>
            <p>Locked by default to prevent accidental changes.</p>
          </div>
          <Button
            variant="secondary"
            size="sm"
            onClick={() => setAdvancedUnlocked((prev) => !prev)}
            data-testid="caregiver-unlock-btn"
          >
            {advancedUnlocked ? "Lock" : "Unlock"}
          </Button>
        </div>
        {advancedUnlocked && (
          <div className="protected-box-body">
            <p className="muted-note">
              Privacy shield automatically pauses guidance on sensitive payment or sign-in screens.
              All audio stays session-scoped and personal labels remain on this device.
            </p>
          </div>
        )}
      </div>

      <div className="screen-actions">
        <Button variant="primary" size="lg" fullWidth onClick={onBack}>
          Save preferences
        </Button>
      </div>
    </Card>
  );
};
