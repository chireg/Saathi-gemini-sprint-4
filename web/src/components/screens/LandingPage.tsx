import React from "react";
import { Button } from "../ui";
import {
  AlarmIcon,
  BagIcon,
  BluetoothIcon,
  GlobeIcon,
  ImageIcon,
  MicIcon,
  ShieldIcon,
  TextSizeIcon,
} from "./Icons";
import { EVERYDAY_EXAMPLES, type ExamplePrompt } from "./HomeScreen";
import {
  SAATHI_DEMO_YOUTUBE_URL,
  extractYouTubeEmbedUrl,
} from "../../config/demoVideo";

export const SAATHI_APK_DOWNLOAD_PATH = "/downloads/saathi-android.apk";
export const SAATHI_APK_FILENAME = "Saathi-Android-v0.1.5.apk";

interface LandingPageProps {
  videoUrl?: string | null;
  onLaunchDemo: () => void;
  onTryExample?: (example: ExamplePrompt) => void;
}

function renderExampleIcon(kind: ExamplePrompt["icon"]) {
  switch (kind) {
    case "bluetooth":
      return <BluetoothIcon size={17} />;
    case "text":
      return <TextSizeIcon size={17} />;
    case "alarm":
      return <AlarmIcon size={17} />;
    case "photo":
      return <ImageIcon size={17} />;
    case "shopping":
      return <BagIcon size={17} />;
  }
}

function DownloadIcon({ size = 18 }: { size?: number }) {
  return (
    <svg
      width={size}
      height={size}
      viewBox="0 0 24 24"
      fill="none"
      stroke="currentColor"
      strokeWidth="2.2"
      strokeLinecap="round"
      strokeLinejoin="round"
      aria-hidden="true"
    >
      <path d="M12 3v12" />
      <path d="M7 10l5 5 5-5" />
      <path d="M5 21h14" />
    </svg>
  );
}

export const LandingPage: React.FC<LandingPageProps> = ({
  videoUrl,
  onLaunchDemo,
  onTryExample,
}) => {
  const embedUrl = extractYouTubeEmbedUrl(
    videoUrl === undefined ? SAATHI_DEMO_YOUTUBE_URL : videoUrl
  );

  const handleScrollToVideo = () => {
    if (typeof document === "undefined") return;
    document
      .getElementById("saathi-video-section")
      ?.scrollIntoView({ behavior: "smooth", block: "start" });
  };

  return (
    <main className="landing-page" data-testid="landing-page">
      {/* 1. Hero Brief */}
      <section className="landing-hero glass-panel" aria-labelledby="landing-hero-title">
        <div className="landing-hero-copy">
          <span className="landing-pill">
            Voice-First Mobile Companion · Powered by Gemini Live
          </span>
          <h2 id="landing-hero-title" className="landing-hero-title">
            Calm, step-by-step phone guidance — spoken in your language.
          </h2>
          <p className="landing-hero-body">
            Saathi helps older adults and everyday smartphone users navigate real apps
            with natural voice guidance, clear amber highlight rings showing where to tap
            next, and automatic privacy pauses on banking, UPI, PIN, and OTP screens.
          </p>

          <div className="landing-hero-actions">
            <Button
              variant="primary"
              size="lg"
              leftIcon={<MicIcon size={18} />}
              onClick={onLaunchDemo}
              data-testid="landing-try-demo-btn"
            >
              Try Live Demo
            </Button>
            <a
              href={SAATHI_APK_DOWNLOAD_PATH}
              download={SAATHI_APK_FILENAME}
              className="s-btn s-btn--secondary s-btn--lg landing-apk-link"
              data-testid="landing-hero-apk-btn"
            >
              <span className="s-btn__icon" aria-hidden="true">
                <DownloadIcon size={18} />
              </span>
              <span className="s-btn__label">Download Android APK</span>
            </a>
            <Button
              variant="secondary"
              size="lg"
              onClick={handleScrollToVideo}
              data-testid="landing-watch-video-btn"
            >
              Watch Video
            </Button>
          </div>

          <p className="landing-demo-note" role="note" data-testid="landing-demo-disclaimer">
            <strong>Heads up:</strong> The interactive web demo is slightly buggy because
            it reuses screen-guidance code built for our native Android app. For the
            smoothest experience, watch the video walkthrough or try the Android APK.
          </p>
        </div>

        {/* Illustrative static preview card (NOT a duplicate session trigger) */}
        <div className="landing-preview-card" aria-hidden="true">
          <div className="landing-preview-bezel">
            <span className="landing-preview-badge">Settings · Live Preview</span>
            <div className="landing-preview-row">
              <div className="landing-preview-row-left">
                <span className="sim-row-icon">
                  <BluetoothIcon size={16} />
                </span>
                <div>
                  <div className="landing-preview-row-title">Bluetooth</div>
                  <div className="landing-preview-row-sub">Off</div>
                </div>
              </div>
              <div className="landing-preview-target">
                <span className="landing-preview-cue">Tap Bluetooth</span>
                <span className="landing-preview-toggle" />
              </div>
            </div>
            <div className="landing-preview-caption">
              <span className="landing-preview-dot" />
              <span>&ldquo;Tap the highlighted Bluetooth switch to turn it on.&rdquo;</span>
            </div>
          </div>
        </div>
      </section>

      {/* 2. Video Playback Section */}
      <section
        id="saathi-video-section"
        className="landing-video-section"
        aria-labelledby="landing-video-title"
        data-testid="landing-video-section"
      >
        <div className="landing-section-head">
          <h3 id="landing-video-title" className="landing-section-title">
            Watch Saathi in action
          </h3>
          <p className="landing-section-sub">
            See how live voice guidance, directional highlights, and privacy protection
            work together on everyday smartphone tasks.
          </p>
        </div>

        <div className="landing-video-card glass-panel">
          {embedUrl ? (
            <div className="landing-video-frame" data-testid="landing-video-player">
              <iframe
                src={embedUrl}
                title="Saathi Demo Video"
                loading="lazy"
                allow="accelerometer; autoplay; clipboard-write; encrypted-media; gyroscope; picture-in-picture; web-share"
                allowFullScreen
                referrerPolicy="strict-origin-when-cross-origin"
              />
            </div>
          ) : (
            <div
              className="landing-video-frame landing-video-placeholder"
              data-testid="landing-video-player"
              role="region"
              aria-label="Saathi demo video placeholder"
            >
              <div className="landing-video-placeholder-inner">
                <span className="landing-play-emblem" aria-hidden="true">
                  <svg
                    width="30"
                    height="30"
                    viewBox="0 0 24 24"
                    fill="currentColor"
                  >
                    <path d="M8 5.5v13l11-6.5L8 5.5z" />
                  </svg>
                </span>
                <h4 className="landing-video-placeholder-title">
                  Watch Saathi in action
                </h4>
                <p className="landing-video-placeholder-body">
                  Full walkthrough video — YouTube link coming shortly.
                </p>
                <Button
                  variant="secondary"
                  size="md"
                  onClick={onLaunchDemo}
                  data-testid="landing-video-fallback-btn"
                >
                  Try the Interactive Demo Instead
                </Button>
              </div>
            </div>
          )}
        </div>
      </section>

      {/* 2.5 Android APK Download Section */}
      <section
        id="saathi-android-download"
        className="landing-apk-section"
        aria-labelledby="landing-apk-title"
        data-testid="landing-apk-section"
      >
        <div className="landing-apk-card glass-panel">
          <div className="landing-apk-top">
            <div className="landing-apk-copy">
              <span className="landing-pill landing-apk-meta">
                Android 8.0+ · v0.1.5 · 7.2 MB · Pre-connected to Cloud
              </span>
              <h3 id="landing-apk-title" className="landing-section-title">
                Get Saathi for Android
              </h3>
              <p className="landing-section-sub">
                For the full experience, install the native Android app. It works across
                real installed apps — including Google Maps, Settings, Play Store, and
                WhatsApp — with both <strong>Guide Me</strong> and <strong>Auto Mode</strong>{" "}
                already wired to the live cloud server.
              </p>
            </div>

            <div className="landing-apk-cta">
              <a
                href={SAATHI_APK_DOWNLOAD_PATH}
                download={SAATHI_APK_FILENAME}
                className="s-btn s-btn--primary s-btn--lg landing-apk-link"
                data-testid="landing-download-apk-btn"
              >
                <span className="s-btn__icon" aria-hidden="true">
                  <DownloadIcon size={18} />
                </span>
                <span className="s-btn__label">Download Android APK (v0.1.5)</span>
              </a>
            </div>
          </div>

          <ol className="landing-apk-steps" aria-label="Android APK install steps">
            <li className="landing-apk-step">
              <span className="landing-step-num" aria-hidden="true">1</span>
              <span>Tap Download on your Android phone</span>
            </li>
            <li className="landing-apk-step">
              <span className="landing-step-num" aria-hidden="true">2</span>
              <span>Open the APK &amp; allow &ldquo;Install unknown apps&rdquo;</span>
            </li>
            <li className="landing-apk-step">
              <span className="landing-step-num" aria-hidden="true">3</span>
              <span>Grant Microphone &amp; Accessibility permissions</span>
            </li>
          </ol>
        </div>
      </section>

      {/* 3. What Saathi Does */}
      <section className="landing-features-section" aria-labelledby="landing-features-title">
        <div className="landing-section-head">
          <h3 id="landing-features-title" className="landing-section-title">
            Built to feel like a patient friend beside you
          </h3>
        </div>
        <div className="landing-features-grid">
          <article className="landing-feature-card glass-panel">
            <span className="landing-feature-icon" aria-hidden="true">
              <GlobeIcon size={22} />
            </span>
            <h4 className="landing-feature-title">Speaks Your Language</h4>
            <p className="landing-feature-body">
              Real-time Gemini Live conversation across 15 Indian and South Asian
              languages — natural, calm, and easy to follow.
            </p>
          </article>

          <article className="landing-feature-card glass-panel">
            <span className="landing-feature-icon is-amber" aria-hidden="true">
              <MicIcon size={22} />
            </span>
            <h4 className="landing-feature-title">Shows Exactly Where to Tap</h4>
            <p className="landing-feature-body">
              Screen-grounded amber highlight rings and short directional cues guide you
              one calm step at a time across real apps.
            </p>
          </article>

          <article className="landing-feature-card glass-panel">
            <span className="landing-feature-icon is-privacy" aria-hidden="true">
              <ShieldIcon size={22} />
            </span>
            <h4 className="landing-feature-title">Private by Design</h4>
            <p className="landing-feature-body">
              Automatically pauses the microphone and clears screen guidance whenever
              banking, UPI, PIN, or OTP screens appear.
            </p>
          </article>
        </div>
      </section>

      {/* 4. How It Works */}
      <section className="landing-steps-section" aria-labelledby="landing-steps-title">
        <div className="landing-section-head">
          <h3 id="landing-steps-title" className="landing-section-title">
            How it works
          </h3>
        </div>
        <div className="landing-steps-grid">
          <div className="landing-step-card glass-panel">
            <span className="landing-step-num">1</span>
            <h4 className="landing-step-title">Ask naturally</h4>
            <p className="landing-step-body">
              Say or type what you want to do, like turning on Bluetooth or setting a
              morning alarm.
            </p>
          </div>
          <div className="landing-step-card glass-panel">
            <span className="landing-step-num">2</span>
            <h4 className="landing-step-title">Follow the amber cue</h4>
            <p className="landing-step-body">
              Saathi speaks one clear step and highlights the exact control to tap on
              screen.
            </p>
          </div>
          <div className="landing-step-card glass-panel">
            <span className="landing-step-num">3</span>
            <h4 className="landing-step-title">Finish with confidence</h4>
            <p className="landing-step-body">
              Every step verifies against the updated screen so you never feel lost or
              rushed.
            </p>
          </div>
        </div>
      </section>

      {/* 5. Bottom CTA Band */}
      <section className="landing-cta-band glass-panel" aria-labelledby="landing-cta-title">
        <div className="landing-cta-copy">
          <h3 id="landing-cta-title" className="landing-section-title">
            Ready to try Saathi live?
          </h3>
          <p className="landing-section-sub">
            Open the interactive phone simulator or jump straight into a quick task.
            (Note: slightly buggy in browser since it reuses code meant for the Android app.)
          </p>
        </div>

        <Button
          variant="primary"
          size="lg"
          leftIcon={<MicIcon size={18} />}
          onClick={onLaunchDemo}
          data-testid="landing-bottom-demo-btn"
        >
          Open Interactive Demo
        </Button>

        {onTryExample && (
          <div className="landing-quick-chips" role="group" aria-label="Quick demo tasks">
            {EVERYDAY_EXAMPLES.map((ex) => (
              <button
                key={ex.id}
                type="button"
                className="example-chip"
                onClick={() => onTryExample(ex)}
                data-testid={`landing-example-${ex.id}`}
              >
                <span className="example-chip-icon" aria-hidden="true">
                  {renderExampleIcon(ex.icon)}
                </span>
                <span>{ex.label}</span>
              </button>
            ))}
          </div>
        )}
      </section>
    </main>
  );
};
