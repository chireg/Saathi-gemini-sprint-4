import React from "react";
import { Card, SegmentedControl, Slider, Switch } from "../ui";
import {
  ArrowLeftIcon,
  HeartHandshakeIcon,
  MoonIcon,
  ShieldIcon,
  SpeakerIcon,
  SunIcon,
  TextSizeIcon,
} from "./Icons";
import { buildPaceDetents } from "./LanguageVoiceScreen";

export type ThemeMode = "system" | "light" | "dark";
export type FontScaleMode = "100" | "150" | "200";

interface SettingsScreenProps {
  theme: ThemeMode;
  fontScale: FontScaleMode;
  reducedMotion: boolean;
  voiceId: string;
  speechRate: number;
  onThemeChange: (theme: ThemeMode) => void;
  onFontScaleChange: (scale: FontScaleMode) => void;
  onReducedMotionChange: (reduced: boolean) => void;
  onSpeechRateChange: (rate: number) => void;
  onOpenCaregiver: () => void;
  onOpenLanguageVoice: () => void;
  onOpenPrivacyPreview: () => void;
  onOpenPermissions: () => void;
  onBack: () => void;
}

export const SettingsScreen: React.FC<SettingsScreenProps> = ({
  theme,
  fontScale,
  reducedMotion,
  voiceId,
  speechRate,
  onThemeChange,
  onFontScaleChange,
  onReducedMotionChange,
  onSpeechRateChange,
  onOpenCaregiver,
  onOpenLanguageVoice,
  onOpenPrivacyPreview,
  onOpenPermissions,
  onBack,
}) => (
  <Card
    as="section"
    variant="default"
    radius="xl"
    padding="lg"
    className="modal-card"
    aria-labelledby="settings-heading"
    data-testid="settings-screen"
  >
    <div className="screen-head">
      <button type="button" className="btn-icon" onClick={onBack} aria-label="Back">
        <ArrowLeftIcon size={20} />
      </button>
      <div className="screen-title-group">
        <h2 id="settings-heading" className="screen-title">
          Settings
        </h2>
        <p className="screen-subtitle">
          Adjust readability, appearance, voice pace, and family setup.
        </p>
      </div>
    </div>

    <div className="settings-section">
      <div className="settings-section-head">
        {theme === "dark" ? <MoonIcon size={18} /> : <SunIcon size={18} />}
        <h3>Appearance</h3>
      </div>
      <SegmentedControl<ThemeMode>
        ariaLabel="Theme mode"
        size="md"
        fullWidth
        value={theme}
        onChange={onThemeChange}
        options={[
          {
            value: "light",
            label: <span data-testid="theme-btn-light">Light</span>,
          },
          {
            value: "dark",
            label: <span data-testid="theme-btn-dark">Dark</span>,
          },
          {
            value: "system",
            label: <span data-testid="theme-btn-system">System</span>,
          },
        ]}
      />
    </div>

    <div className="settings-section">
      <div className="settings-section-head">
        <SpeakerIcon size={18} />
        <h3>Speaking pace</h3>
      </div>
      <Slider
        id="settings-rate-slider"
        testId="settings-rate-slider"
        label={`Voice: ${voiceId}`}
        ariaLabel="Adjust speaking speed"
        min={0.65}
        max={1.5}
        step={0.05}
        value={speechRate}
        onChange={onSpeechRateChange}
        detents={buildPaceDetents("settings-pace")}
        showDetentLabels
        formatValue={(v) => `${v.toFixed(2)}×`}
        helperText="0.65× Slow · 1.00× Normal · 1.50× Brisk"
      />
    </div>

    <div className="settings-section">
      <div className="settings-section-head">
        <TextSizeIcon size={18} />
        <h3>Text size preview</h3>
      </div>
      <SegmentedControl<FontScaleMode>
        ariaLabel="Font scale"
        size="md"
        fullWidth
        value={fontScale}
        onChange={onFontScaleChange}
        options={[
          {
            value: "100",
            label: (
              <span className="tabular-nums" data-testid="font-scale-100">
                100%
              </span>
            ),
          },
          {
            value: "150",
            label: (
              <span className="tabular-nums" data-testid="font-scale-150">
                150%
              </span>
            ),
          },
          {
            value: "200",
            label: (
              <span className="tabular-nums" data-testid="font-scale-200">
                200%
              </span>
            ),
          },
        ]}
      />
      <p className="font-preview-sample">
        Example: Tap the green button to continue calmly.
      </p>
    </div>

    <div className="settings-section" data-testid="reduced-motion-switch">
      <Switch
        checked={reducedMotion}
        onChange={onReducedMotionChange}
        label="Reduce motion"
        description="Keeps highlights and transitions completely still."
        ariaLabel="Reduce motion"
      />
    </div>

    <div className="settings-nav-list">
      <button type="button" className="nav-row-btn" onClick={onOpenLanguageVoice}>
        <span>Language & voice presets</span>
        <span className="nav-row-hint tabular-nums">
          15 languages · {voiceId} · {speechRate.toFixed(2)}×
        </span>
      </button>
      <button type="button" className="nav-row-btn" onClick={onOpenCaregiver}>
        <span className="inline-icon-label">
          <HeartHandshakeIcon size={18} /> Caregiver setup
        </span>
        <span className="nav-row-hint">Defaults & lock</span>
      </button>
      <button type="button" className="nav-row-btn" onClick={onOpenPermissions}>
        <span>Microphone & screen assistance</span>
        <span className="nav-row-hint">How permissions work</span>
      </button>
      <button type="button" className="nav-row-btn" onClick={onOpenPrivacyPreview}>
        <span className="inline-icon-label">
          <ShieldIcon size={18} /> Privacy protection overview
        </span>
        <span className="nav-row-hint">Auto-pause on banking</span>
      </button>
    </div>
  </Card>
);
