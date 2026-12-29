import React from "react";
import { Skeleton } from "../ui";
import { AlarmIcon, BluetoothIcon, ImageIcon, MicIcon, TextSizeIcon } from "./Icons";
import type { SimulatedAppId } from "../../simulator/multiAppSimulator";
import { SkyLiveVisualizer, type SkyLiveState } from "../SkyLiveVisualizer";

export interface ExamplePrompt {
  id: string;
  label: string;
  prompt: string;
  app: SimulatedAppId;
  icon: "bluetooth" | "text" | "alarm" | "photo";
}

export const EVERYDAY_EXAMPLES: readonly ExamplePrompt[] = [
  {
    id: "ex_bluetooth",
    label: "Turn on Bluetooth",
    prompt: "Turn on Bluetooth",
    app: "settings",
    icon: "bluetooth",
  },
  {
    id: "ex_text_size",
    label: "Increase text size",
    prompt: "Increase text size",
    app: "settings",
    icon: "text",
  },
  {
    id: "ex_alarm",
    label: "Set a morning alarm",
    prompt: "6:30 AM daily",
    app: "clock",
    icon: "alarm",
  },
  {
    id: "ex_photo",
    label: "Find a photo",
    prompt: "Find a photo in Family album",
    app: "gallery",
    icon: "photo",
  },
] as const;

interface HomeScreenProps {
  sessionActive: boolean;
  startLabel: string;
  statusLabel: string;
  skyState?: SkyLiveState;
  loading?: boolean;
  onStartAssistance: () => void;
  onPickExample: (example: ExamplePrompt) => void;
}

export const HomeScreen: React.FC<HomeScreenProps> = ({
  sessionActive,
  startLabel,
  statusLabel,
  skyState = "idle",
  loading = false,
  onStartAssistance,
  onPickExample,
}) => {
  const renderIcon = (kind: ExamplePrompt["icon"]) => {
    switch (kind) {
      case "bluetooth":
        return <BluetoothIcon size={18} />;
      case "text":
        return <TextSizeIcon size={18} />;
      case "alarm":
        return <AlarmIcon size={18} />;
      case "photo":
        return <ImageIcon size={18} />;
    }
  };

  return (
    <section
      className={`home-hero-card glass-panel ${loading ? "is-skeleton" : ""}`}
      aria-labelledby="home-hero-title"
      data-testid="home-hero"
    >
      <div className="home-hero-stage">
        <SkyLiveVisualizer
          state={skyState}
          hero
          loading={loading}
          onPrimaryAction={onStartAssistance}
          primaryActionLabel={startLabel}
          ariaLabel={startLabel}
        />

        <div className="home-hero-copy">
          {loading ? (
            <div className="skeleton-stack" aria-hidden="true">
              <Skeleton variant="pill" width={120} height={26} />
              <Skeleton variant="pill" width={280} height={30} />
              <Skeleton variant="bar" width={240} height={14} />
            </div>
          ) : (
            <>
              <span className="status-indicator-subtle">
                <span
                  className={`status-indicator-dot ${sessionActive ? "is-live" : ""}`}
                  aria-hidden="true"
                />
                {statusLabel}
              </span>
              <h2 id="home-hero-title" className="home-hero-title">
                How can I help you today?
              </h2>
              <p className="home-hero-subtitle">
                Tap the glass circle or pick an everyday task below. I&apos;ll guide you one calm step at a time.
              </p>
            </>
          )}
        </div>
      </div>

      <div className="home-hero-sheet">
        <button
          type="button"
          className="hero-mic-cta"
          onClick={onStartAssistance}
          data-testid="home-hero-cta"
        >
          <span className="hero-mic-icon" aria-hidden="true">
            <MicIcon size={22} />
          </span>
          <span>{startLabel}</span>
        </button>

        <div className="example-chips-grid" role="group" aria-label="Everyday tasks">
          {EVERYDAY_EXAMPLES.map((example) => (
            <button
              key={example.id}
              type="button"
              className="example-chip"
              onClick={() => onPickExample(example)}
              data-testid={`example-chip-${example.id}`}
            >
              <span className="example-chip-icon" aria-hidden="true">
                {renderIcon(example.icon)}
              </span>
              <span>{example.label}</span>
            </button>
          ))}
        </div>
      </div>
    </section>
  );
};
