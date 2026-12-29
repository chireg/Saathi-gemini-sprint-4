import React, { useEffect, useState } from "react";
import {
  PRIORITY_LOCALES,
  getLanguageEntry,
} from "../languages";

interface OnboardingWizardProps {
  locale: string;
  onLocaleChange: (locale: string) => void;
  onStartGuidance: () => void;
  onDismiss: () => void;
}

export const OnboardingWizard: React.FC<OnboardingWizardProps> = ({
  locale,
  onLocaleChange,
  onStartGuidance,
  onDismiss,
}) => {
  const [step, setStep] = useState<1 | 2 | 3>(1);
  const [speaking, setSpeaking] = useState(false);

  const entry = getLanguageEntry(locale);
  const { strings, onboarding } = entry;

  const stopReading = () => {
    if (typeof window !== "undefined" && "speechSynthesis" in window) {
      try {
        window.speechSynthesis.cancel();
      } catch {
        // Ignore TTS cancel issues in headless/sandboxed environments.
      }
    }
    setSpeaking(false);
  };

  useEffect(() => {
    stopReading();
    return () => {
      stopReading();
    };
  }, [locale]);

  const handleToggleListen = () => {
    if (speaking) {
      stopReading();
      return;
    }
    if (typeof window === "undefined" || !("speechSynthesis" in window)) {
      setSpeaking(true);
      return;
    }
    try {
      window.speechSynthesis.cancel();
      const utterance = new SpeechSynthesisUtterance(onboarding.spokenScript);
      utterance.lang = entry.locale;
      utterance.rate = 0.92;
      utterance.onend = () => setSpeaking(false);
      utterance.onerror = () => setSpeaking(false);
      setSpeaking(true);
      window.speechSynthesis.speak(utterance);
    } catch {
      setSpeaking(false);
    }
  };

  return (
    <section
      className="onboarding-card"
      aria-labelledby="onboarding-heading"
      data-testid="onboarding-wizard"
    >
      <div className="onboarding-top">
        <div className="onboarding-intro">
          <h2 id="onboarding-heading" className="onboarding-title">
            {strings.onboardingTitle}
          </h2>
          <p className="onboarding-subtitle">{strings.onboardingBody}</p>
        </div>
        <div className="onboarding-top-actions">
          <button
            type="button"
            className={`btn btn-secondary onboarding-listen-btn ${speaking ? "is-speaking" : ""}`}
            onClick={handleToggleListen}
            aria-pressed={speaking}
            data-testid="onboarding-listen-btn"
          >
            <svg
              width="20"
              height="20"
              viewBox="0 0 24 24"
              fill="none"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
              aria-hidden="true"
            >
              {speaking ? (
                <rect x="6" y="6" width="12" height="12" rx="2" fill="currentColor" />
              ) : (
                <>
                  <polygon points="11 5 6 9 2 9 2 15 6 15 11 19 11 5" fill="currentColor" fillOpacity="0.16" />
                  <path d="M15.5 8.5a5 5 0 0 1 0 7" />
                  <path d="M19 5a10 10 0 0 1 0 14" />
                </>
              )}
            </svg>
            <span>{speaking ? strings.stopReading : strings.listenAloud}</span>
          </button>
          <button
            type="button"
            className="btn btn-ghost"
            onClick={() => {
              stopReading();
              onDismiss();
            }}
            data-testid="onboarding-dismiss-btn"
          >
            {strings.dismissOnboarding}
          </button>
        </div>
      </div>

      <nav className="onboarding-steps" aria-label="Onboarding steps">
        <button
          type="button"
          className={`step-pill ${step === 1 ? "is-current" : ""}`}
          onClick={() => setStep(1)}
          aria-current={step === 1 ? "step" : undefined}
          data-testid="onboarding-step-1"
        >
          <span className="step-num">1</span>
          <span>{onboarding.step1Title}</span>
        </button>
        <button
          type="button"
          className={`step-pill ${step === 2 ? "is-current" : ""}`}
          onClick={() => setStep(2)}
          aria-current={step === 2 ? "step" : undefined}
          data-testid="onboarding-step-2"
        >
          <span className="step-num">2</span>
          <span>{onboarding.step2Title}</span>
        </button>
        <button
          type="button"
          className={`step-pill ${step === 3 ? "is-current" : ""}`}
          onClick={() => setStep(3)}
          aria-current={step === 3 ? "step" : undefined}
          data-testid="onboarding-step-3"
        >
          <span className="step-num">3</span>
          <span>{onboarding.step3Title}</span>
        </button>
      </nav>

      <div className="onboarding-body">
        {step === 1 && (
          <div className="onboarding-step-panel">
            <div className="priority-lang-grid" role="group" aria-label={strings.languageLabel}>
              {PRIORITY_LOCALES.map((item) => (
                <button
                  key={item.locale}
                  type="button"
                  className={`lang-tile ${item.locale === locale ? "is-selected" : ""}`}
                  aria-pressed={item.locale === locale}
                  onClick={() => onLocaleChange(item.locale)}
                >
                  <span className="lang-tile-native">{item.nativeName}</span>
                  <span className="lang-tile-en">{item.englishName}</span>
                </button>
              ))}
            </div>
          </div>
        )}

        {step === 2 && (
          <div className="onboarding-step-panel">
            <ul className="permission-list">
              <li>
                <strong>{strings.micLabel}:</strong> {onboarding.micExplain}
              </li>
              <li>
                <strong>{strings.privacyTitle}:</strong> {onboarding.privacyExplain}
              </li>
              <li>
                <strong>{strings.tabAlarm}:</strong> {onboarding.clockScopeExplain}
              </li>
            </ul>
          </div>
        )}

        {step === 3 && (
          <div className="onboarding-step-panel onboarding-step-start">
            <p className="onboarding-ready-text">{onboarding.spokenScript}</p>
            <button
              type="button"
              className="btn btn-primary btn-lg"
              onClick={() => {
                stopReading();
                onStartGuidance();
                onDismiss();
              }}
              data-testid="onboarding-start-btn"
            >
              {strings.startGuidance}
            </button>
          </div>
        )}
      </div>

      <div className="onboarding-footer">
        <button
          type="button"
          className="btn btn-ghost"
          disabled={step === 1}
          onClick={() => setStep((s) => (s === 3 ? 2 : 1))}
        >
          {strings.prevStep}
        </button>
        {step < 3 ? (
          <button
            type="button"
            className="btn btn-primary"
            onClick={() => setStep((s) => (s === 1 ? 2 : 3))}
            data-testid="onboarding-next-btn"
          >
            {strings.nextStep}
          </button>
        ) : null}
      </div>
    </section>
  );
};
