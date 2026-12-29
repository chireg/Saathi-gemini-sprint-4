import { describe, expect, it, vi } from "vitest";
import { fireEvent, render, screen } from "@testing-library/react";
import { LandingPage } from "../components/screens/LandingPage";
import { extractYouTubeEmbedUrl, extractYouTubeVideoId } from "../config/demoVideo";

describe("demoVideo YouTube URL parsing", () => {
  it("extracts valid 11-char IDs across watch, youtu.be, shorts, and embed formats", () => {
    const id = "dQw4w9WgXcQ";
    expect(extractYouTubeVideoId(`https://www.youtube.com/watch?v=${id}`)).toBe(id);
    expect(extractYouTubeVideoId(`https://youtu.be/${id}?t=12`)).toBe(id);
    expect(extractYouTubeVideoId(`https://youtube.com/shorts/${id}`)).toBe(id);
    expect(extractYouTubeVideoId(`https://www.youtube.com/embed/${id}`)).toBe(id);

    expect(extractYouTubeEmbedUrl(`https://youtu.be/${id}`)).toBe(
      `https://www.youtube-nocookie.com/embed/${id}?rel=0`
    );
  });

  it("rejects null, empty, non-YouTube, javascript:, and malformed IDs", () => {
    expect(extractYouTubeEmbedUrl(null)).toBeNull();
    expect(extractYouTubeEmbedUrl("")).toBeNull();
    expect(extractYouTubeEmbedUrl("https://evil.example.com/watch?v=dQw4w9WgXcQ")).toBeNull();
    expect(extractYouTubeEmbedUrl("javascript:alert(1)")).toBeNull();
    expect(extractYouTubeEmbedUrl("https://youtu.be/too-short")).toBeNull();
  });
});

describe("LandingPage", () => {
  it("renders product brief, video placeholder when unset, Android-reuse note, and launches demo", () => {
    const onLaunchDemo = vi.fn();
    render(<LandingPage videoUrl={null} onLaunchDemo={onLaunchDemo} />);

    expect(screen.getByTestId("landing-page")).toBeInTheDocument();
    expect(screen.getByTestId("landing-demo-disclaimer")).toHaveTextContent(
      /reuses screen-guidance code built for our native Android app/i
    );
    expect(screen.getByTestId("landing-video-player")).toHaveTextContent(
      /YouTube link coming shortly/i
    );

    fireEvent.click(screen.getByTestId("landing-try-demo-btn"));
    expect(onLaunchDemo).toHaveBeenCalledTimes(1);
  });

  it("renders a privacy-enhanced YouTube iframe when a valid videoUrl is provided", () => {
    render(
      <LandingPage
        videoUrl="https://www.youtube.com/watch?v=dQw4w9WgXcQ"
        onLaunchDemo={vi.fn()}
      />
    );

    const iframe = screen.getByTitle("Saathi Demo Video");
    expect(iframe.tagName).toBe("IFRAME");
    expect(iframe).toHaveAttribute(
      "src",
      "https://www.youtube-nocookie.com/embed/dQw4w9WgXcQ?rel=0"
    );
  });
});
