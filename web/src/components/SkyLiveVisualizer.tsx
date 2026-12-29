import React from "react";
import {
  CheckCircleIcon,
  MicIcon,
  PauseIcon,
  ShieldIcon,
} from "./screens/Icons";

export type SkyLiveState =
  | "idle"
  | "listening"
  | "understanding"
  | "speaking"
  | "waiting_for_user"
  | "reconnecting"
  | "privacy_mode"
  | "completed";

interface SkyLiveVisualizerProps {
  state: SkyLiveState;
  caption?: string;
  compact?: boolean;
  hero?: boolean;
  loading?: boolean;
  onPrimaryAction?: () => void;
  primaryActionLabel?: string;
  ariaLabel?: string;
}

const STATE_COPY: Record<SkyLiveState, { label: string; helper: string }> = {
  idle: {
    label: "Ready to help",
    helper: "Tap when you want step-by-step guidance.",
  },
  listening: {
    label: "Listening...",
    helper: "Tell me what you would like to do.",
  },
  understanding: {
    label: "Understanding your request",
    helper: "Checking the screen carefully.",
  },
  speaking: {
    label: "Speaking guidance",
    helper: "You can interrupt anytime.",
  },
  waiting_for_user: {
    label: "Your turn",
    helper: "Tap the highlighted button on the phone.",
  },
  reconnecting: {
    label: "Reconnecting...",
    helper: "Holding your place while the connection returns.",
  },
  privacy_mode: {
    label: "Privacy Mode active",
    helper: "Listening and screen guidance are paused for safety.",
  },
  completed: {
    label: "All done",
    helper: "That step is verified on screen.",
  },
};

export const SkyLiveVisualizer: React.FC<SkyLiveVisualizerProps> = ({
  state,
  caption,
  compact = false,
  hero = false,
  loading = false,
  onPrimaryAction,
  primaryActionLabel,
  ariaLabel,
}) => {
  const copy = STATE_COPY[state];
  const isDottedHalo = loading || state === "reconnecting";
  const showWaveform = !isDottedHalo && (state === "listening" || state === "speaking");
  const iconSize = hero ? 44 : compact ? 22 : 34;

  const renderGlyph = () => {
    if (showWaveform) {
      return (
        <span className="halo-waves" aria-hidden="true">
          <span />
          <span />
          <span />
          <span />
          <span />
        </span>
      );
    }
    switch (state) {
      case "privacy_mode":
        return <ShieldIcon size={iconSize} />;
      case "completed":
        return <CheckCircleIcon size={iconSize} />;
      case "waiting_for_user":
        return <PauseIcon size={iconSize} />;
      default:
        return <MicIcon size={iconSize} />;
    }
  };

  const orbVisual = (
    <div
      className={`liquid-orb ${hero ? "is-hero" : compact ? "is-compact" : ""} ${
        isDottedHalo ? "is-loading" : ""
      }`}
      data-orb-state={state}
      aria-hidden="true"
    >
      <span className="halo-aura" />
      <span className="halo-ripple" />
      <span className="halo-ripple r2" />
      <span className="halo-ring" />
      <span className="halo-outer" />
      <span className="halo-core">
        <span className="halo-inner-glint" />
      </span>
      <span className="halo-skeleton-ring" />
      <span className="halo-center">{renderGlyph()}</span>
    </div>
  );

  // Hero stage mode used directly inside HomeScreen
  if (hero) {
    if (onPrimaryAction) {
      return (
        <button
          type="button"
          className={`hero-orb-button skylive-${state} ${isDottedHalo ? "is-loading" : ""}`}
          onClick={onPrimaryAction}
          aria-label={ariaLabel || primaryActionLabel || copy.label}
          data-testid="hero-glass-orb"
          data-skylive-state={state}
        >
          {orbVisual}
        </button>
      );
    }
    return (
      <div
        className={`hero-orb-wrap skylive-${state} ${isDottedHalo ? "is-loading" : ""}`}
        aria-live="polite"
        data-testid="hero-glass-orb"
        data-skylive-state={state}
      >
        {orbVisual}
      </div>
    );
  }

  return (
    <section
      className={`skylive-card skylive-${state} ${compact ? "is-compact" : ""} ${
        isDottedHalo ? "is-loading" : ""
      }`}
      aria-live="polite"
      data-testid="skylive-visualizer"
      data-skylive-state={state}
    >
      <div className="skylive-orb-stage">{orbVisual}</div>

      <div className="skylive-copy">
        {loading ? (
          <>
            <span className="skeleton-pill" style={{ width: 132, height: 16 }} />
            <span className="skeleton-bar" style={{ width: 186, height: 12, marginTop: 6 }} />
          </>
        ) : (
          <>
            <p className="skylive-state-label">{copy.label}</p>
            <p className="skylive-state-helper">{caption || copy.helper}</p>
          </>
        )}
        {onPrimaryAction && primaryActionLabel && (
          <button
            type="button"
            className="btn btn-primary skylive-action-btn"
            onClick={onPrimaryAction}
          >
            {primaryActionLabel}
          </button>
        )}
      </div>
    </section>
  );
};
