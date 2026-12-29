import React from "react";
import { Button, Card, ProgressBar } from "../ui";
import { WifiOffIcon } from "./Icons";

interface ConnectivityScreenProps {
  attempt: number;
  maxAttempts: number;
  onRetry: () => void;
  onUseLocalVoice: () => void;
}

export const ConnectivityScreen: React.FC<ConnectivityScreenProps> = ({
  attempt,
  maxAttempts,
  onRetry,
  onUseLocalVoice,
}) => (
  <Card
    as="section"
    variant="default"
    radius="xl"
    padding="lg"
    className="status-screen status-screen-amber"
    role="status"
    data-testid="connectivity-screen"
  >
    <div className="status-icon-circle is-amber" aria-hidden="true">
      <WifiOffIcon size={32} />
    </div>
    <h2 className="status-screen-title">Your connection dropped. I&apos;m reconnecting.</h2>
    <p className="status-screen-body">
      Your current progress is saved safely.
      {attempt > 0 ? ` Trying again (${attempt} of ${maxAttempts}).` : ""}
    </p>
    <div className="status-screen-progress">
      <ProgressBar
        indeterminate
        size="sm"
        tone="warning"
        label="Reconnecting"
        showValue={false}
      />
    </div>
    <div className="status-screen-actions">
      <Button variant="primary" size="lg" onClick={onRetry}>
        Retry now
      </Button>
      <Button variant="secondary" size="lg" onClick={onUseLocalVoice}>
        Continue offline
      </Button>
    </div>
  </Card>
);
