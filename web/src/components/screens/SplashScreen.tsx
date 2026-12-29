import React from "react";
import { Button } from "../ui";
import { SaathiMark } from "./Icons";

interface SplashScreenProps {
  onReady?: () => void;
}

export const SplashScreen: React.FC<SplashScreenProps> = ({ onReady }) => (
  <div
    className="splash-screen"
    role="status"
    aria-label="Starting Saathi"
    data-testid="splash-screen"
  >
    <div className="splash-mark-wrap">
      <div className="splash-mark">
        <SaathiMark size={84} />
      </div>
      <h1 className="splash-title">Saathi</h1>
      <p className="splash-subtitle">Warm, calm, step-by-step guidance</p>
      {onReady && (
        <Button variant="tertiary" size="md" onClick={onReady}>
          Continue
        </Button>
      )}
    </div>
  </div>
);
