import React, { useState } from "react";
import { Button, Card, Input } from "./ui";
import type { UiStrings } from "../languages";
import type { GoalMessage, SessionStatus } from "../protocol";
import { formatTime12 } from "../clock/clockReducer";
import type { MicStatus } from "../audio/audioPipeline";
import { SkyLiveVisualizer, type SkyLiveState } from "./SkyLiveVisualizer";
import { MicIcon, PauseIcon, RepeatIcon, StopIcon } from "./screens/Icons";

interface GuidanceBarProps {
  strings: UiStrings;
  sessionActive: boolean;
  status: SessionStatus;
  micStatus: MicStatus;
  captionText: string;
  captionStatus: "idle" | "active" | "completed" | "clarify" | "stuck";
  goal: GoalMessage | null;
  errorText: string | null;
  reconnecting: { active: boolean; attempt: number; maxAttempts: number };
  privacyActive?: boolean;
  showVisualizer?: boolean;
  showClockGoalBox?: boolean;
  quickPhrases?: ReadonlyArray<{ label: string; text: string }>;
  onStart: () => void;
  onPause: () => void;
  onStop: () => void;
  onResume: () => void;
  onRepeat: () => void;
  onResetDemo: () => void;
  onSendText: (text: string) => void;
}

function mapToSkyLiveState(
  sessionActive: boolean,
  status: SessionStatus,
  captionStatus: GuidanceBarProps["captionStatus"],
  reconnectingActive: boolean,
  privacyActive: boolean
): SkyLiveState {
  if (privacyActive) return "privacy_mode";
  if (reconnectingActive) return "reconnecting";
  if (captionStatus === "completed") return "completed";
  if (!sessionActive) return "idle";
  if (status === "listening") return "listening";
  if (status === "thinking") return "understanding";
  if (status === "speaking") return "speaking";
  if (status === "paused") return "waiting_for_user";
  return "idle";
}

export const GuidanceBar: React.FC<GuidanceBarProps> = ({
  strings,
  sessionActive,
  status,
  micStatus,
  captionText,
  captionStatus,
  goal,
  errorText,
  reconnecting,
  privacyActive = false,
  showVisualizer = true,
  showClockGoalBox = true,
  quickPhrases,
  onStart,
  onPause,
  onStop,
  onResume,
  onRepeat,
  onResetDemo,
  onSendText,
}) => {
  const [draftText, setDraftText] = useState("");

  const micLabelText =
    micStatus === "active"
      ? strings.micActive
      : micStatus === "denied"
        ? strings.micDenied
        : micStatus === "unavailable"
          ? strings.micUnavailable
          : strings.micReady;

  const handleSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const trimmed = draftText.trim();
    if (!trimmed) return;
    onSendText(trimmed);
    setDraftText("");
  };

  const skyState = mapToSkyLiveState(
    sessionActive,
    status,
    captionStatus,
    reconnecting.active,
    privacyActive
  );

  return (
    <Card
      as="aside"
      variant="default"
      radius="xl"
      padding="md"
      className="guidance-panel"
      aria-label="Saathi guidance controls"
    >
      <div className="status-strip" role="status" aria-live="polite">
        <span className={`state-pill state-${status}`} data-testid="state-pill">
          <span className="state-dot" aria-hidden="true" />
          {strings.states[status]}
        </span>
        <span
          className={`meta-pill mic-pill mic-${micStatus}`}
          data-testid="mic-status"
        >
          {strings.micLabel}: {micLabelText}
        </span>
      </div>

      {/* Live Voice Presence Visualizer (reflects real runtime state only) */}
      {showVisualizer && <SkyLiveVisualizer state={skyState} compact />}

      {/* Calm Teal-Tinted Hero Spoken Caption */}
      <div
        className={`caption-box caption-hero caption-${captionStatus}`}
        aria-live="assertive"
      >
        <div className="caption-header-row">
          <span className="caption-label">{strings.captionLabel}</span>
        </div>
        <p className="caption-text" data-testid="guidance-caption">
          {privacyActive
            ? "Listening and screen guidance are paused for your safety."
            : captionText || strings.captionIdle}
        </p>
      </div>

      {/* Confirmed Goal Chip (Clock v1 only) */}
      {showClockGoalBox && (
        <div className="goal-box">
          <span className="goal-label">{strings.goalLabel}</span>
          <div className="goal-value" data-testid="confirmed-goal">
            {goal ? (
              <div className="goal-pill-row">
                <span className="goal-time-pill tabular-nums">
                  {formatTime12(goal.hour24, goal.minute)}
                </span>
                <span className="goal-days-pills">
                  {goal.days.map((d) => (
                    <span key={d} className="goal-day-pill">
                      {strings.dayShort[d]}
                    </span>
                  ))}
                </span>
                <span className={`goal-state-tag ${goal.enabled ? "is-on" : "is-off"}`}>
                  {goal.enabled ? "On" : "Off"}
                </span>
              </div>
            ) : (
              <span className="goal-empty">{strings.noGoalYet}</span>
            )}
          </div>
        </div>
      )}

      {reconnecting.active && (
        <div
          className="notice-banner notice-reconnecting"
          role="status"
          data-testid="reconnecting-banner"
        >
          {strings.reconnectingBanner} ({reconnecting.attempt}/{reconnecting.maxAttempts})
        </div>
      )}

      {errorText && !privacyActive && (
        <div className="error-banner" role="alert" data-testid="error-banner">
          {errorText}
        </div>
      )}

      {/* Primary CTA row */}
      <div className="primary-cta-row">
        {!sessionActive ? (
          <Button
            variant="primary"
            size="lg"
            fullWidth
            leftIcon={<MicIcon size={18} />}
            onClick={onStart}
            data-testid="start-btn"
          >
            {strings.startGuidance}
          </Button>
        ) : status === "paused" ? (
          <Button
            variant="primary"
            size="lg"
            fullWidth
            leftIcon={<MicIcon size={18} />}
            onClick={onResume}
            data-testid="resume-btn"
          >
            {strings.resumeGuidance}
          </Button>
        ) : (
          <Button
            variant="secondary"
            size="lg"
            fullWidth
            leftIcon={<PauseIcon size={18} />}
            onClick={onPause}
            data-testid="pause-btn"
          >
            {strings.pauseGuidance}
          </Button>
        )}
      </div>

      {/* Secondary row: Repeat, Stop, Reset */}
      <div className="secondary-cta-row">
        <Button
          variant="secondary"
          size="md"
          leftIcon={<RepeatIcon size={16} />}
          onClick={onRepeat}
          disabled={!sessionActive}
          data-testid="repeat-btn"
        >
          {strings.repeatHint}
        </Button>

        <Button
          variant="destructive"
          size="md"
          leftIcon={<StopIcon size={14} />}
          onClick={onStop}
          disabled={!sessionActive}
          data-testid="stop-btn"
        >
          {strings.stopGuidance}
        </Button>

        <Button
          variant="tertiary"
          size="md"
          onClick={onResetDemo}
          data-testid="reset-demo-btn"
        >
          {strings.resetDemo}
        </Button>
      </div>

      {/* Compact Type or Quick Phrases */}
      <div className="text-fallback-panel">
        <p className="fallback-note">{strings.micHintFallback}</p>
        <form onSubmit={handleSubmit} className="text-form">
          <label htmlFor="saathi-text-input" className="sr-only">
            {strings.textInputLabel}
          </label>
          <Input
            id="saathi-text-input"
            type="text"
            placeholder={strings.textInputPlaceholder}
            value={draftText}
            onChange={(e) => setDraftText(e.target.value)}
            clearable
            onClear={() => setDraftText("")}
            clearLabel="Clear message"
            data-testid="text-fallback-input"
          />
          <Button type="submit" variant="primary" size="md" data-testid="text-send-btn">
            {strings.sendButton}
          </Button>
        </form>

        <div className="quick-phrases" role="group" aria-label={strings.quickPhrasesLabel}>
          {(quickPhrases ?? strings.quickPhrases).map((phrase) => (
            <button
              key={phrase.label}
              type="button"
              className="chip-btn"
              onClick={() => onSendText(phrase.text)}
            >
              {phrase.label}
            </button>
          ))}
        </div>
      </div>

      {/* Collapsible Privacy & Data Disclosure */}
      <details className="privacy-details">
        <summary className="privacy-summary">{strings.privacyTitle}</summary>
        <p className="privacy-body">{strings.privacyBody}</p>
      </details>
    </Card>
  );
};
