import React from "react";
import { Button, Card } from "../ui";
import { LockIcon, ShieldIcon } from "./Icons";

interface PrivacyModeScreenProps {
  reason?: string;
  onResumeSafely: () => void;
  onLeaveSensitiveApp?: () => void;
}

export const PrivacyModeScreen: React.FC<PrivacyModeScreenProps> = ({
  reason = "A payment, banking, or sign-in screen is open.",
  onResumeSafely,
  onLeaveSensitiveApp,
}) => (
  <Card
    as="section"
    variant="privacy"
    radius="xl"
    padding="lg"
    className="privacy-shield-card"
    role="alert"
    aria-labelledby="privacy-mode-heading"
    data-testid="privacy-mode-screen"
  >
    <div className="privacy-shield-emblem" aria-hidden="true">
      <ShieldIcon size={38} />
    </div>
    <span className="privacy-pill">
      <LockIcon size={14} /> Privacy Mode active
    </span>
    <h2 id="privacy-mode-heading" className="privacy-shield-title">
      Guidance is paused to protect you
    </h2>
    <p className="privacy-shield-body">{reason}</p>
    <ul className="privacy-checklist">
      <li>Screen reading and highlights are paused</li>
      <li>Microphone listening is muted</li>
      <li>Nothing from this screen is saved or sent</li>
    </ul>
    <div className="privacy-shield-actions">
      <Button
        variant="primary"
        size="lg"
        fullWidth
        onClick={onResumeSafely}
        data-testid="privacy-resume-btn"
      >
        Resume safely
      </Button>
      {onLeaveSensitiveApp && (
        <Button variant="secondary" size="md" fullWidth onClick={onLeaveSensitiveApp}>
          Switch back to a safe screen
        </Button>
      )}
    </div>
  </Card>
);
