import React from "react";
import { Button, Card } from "../ui";
import { ArrowLeftIcon, MicIcon, ShieldIcon, SpeakerIcon } from "./Icons";

interface PermissionScreenProps {
  onAllow: () => void;
  onUseTextInstead: () => void;
  onBack: () => void;
}

export const PermissionScreen: React.FC<PermissionScreenProps> = ({
  onAllow,
  onUseTextInstead,
  onBack,
}) => (
  <Card
    as="section"
    variant="default"
    radius="xl"
    padding="lg"
    className="modal-card"
    aria-labelledby="perm-heading"
    data-testid="permission-screen"
  >
    <div className="screen-head">
      <button type="button" className="btn-icon" onClick={onBack} aria-label="Back">
        <ArrowLeftIcon size={20} />
      </button>
      <h2 id="perm-heading" className="screen-title">
        Simple permissions, full control
      </h2>
    </div>

    <p className="screen-lead">
      Saathi only asks for what it needs to guide you calmly—and you can pause anytime.
    </p>

    <div className="info-card-list">
      <div className="info-card">
        <span className="info-icon-badge" aria-hidden="true">
          <MicIcon size={20} />
        </span>
        <div>
          <h3>Microphone</h3>
          <p>
            Lets you speak naturally instead of typing. You can mute or switch to typing anytime.
          </p>
        </div>
      </div>

      <div className="info-card">
        <span className="info-icon-badge" aria-hidden="true">
          <SpeakerIcon size={20} />
        </span>
        <div>
          <h3>Screen Assistance</h3>
          <p>
            Reads button labels on the active screen so Saathi can highlight the exact next tap.
          </p>
        </div>
      </div>

      <div className="info-card info-card-privacy">
        <span className="info-icon-badge is-privacy" aria-hidden="true">
          <ShieldIcon size={20} />
        </span>
        <div>
          <h3>Private by design</h3>
          <p>
            Saathi automatically pauses on banking, payment, OTP, and password screens.
          </p>
        </div>
      </div>
    </div>

    <div className="screen-actions">
      <Button variant="primary" size="lg" fullWidth onClick={onAllow}>
        Allow & start assistance
      </Button>
      <Button variant="secondary" size="md" fullWidth onClick={onUseTextInstead}>
        Continue with typing instead
      </Button>
    </div>
  </Card>
);
