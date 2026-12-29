import React from "react";
import { OnboardingWizard } from "../OnboardingWizard";

interface OnboardingScreenProps {
  locale: string;
  onLocaleChange: (locale: string) => void;
  onStartGuidance: () => void;
  onDismiss: () => void;
}

export const OnboardingScreen: React.FC<OnboardingScreenProps> = (props) => (
  <div className="onboarding-container" data-testid="onboarding-screen">
    <OnboardingWizard {...props} />
  </div>
);
