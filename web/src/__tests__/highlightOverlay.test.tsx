import { describe, expect, it, vi } from "vitest";
import { render, waitFor } from "@testing-library/react";
import { HighlightOverlay } from "../components/HighlightOverlay";
import { WEB_SIM_APP_ID, type HighlightMessage } from "../protocol";

function mockVisibleTarget(controlId: string) {
  const container = document.createElement("div");
  container.setAttribute("data-saathi-app", WEB_SIM_APP_ID);
  const btn = document.createElement("button");
  btn.setAttribute("data-saathi-id", controlId);
  btn.getBoundingClientRect = () =>
    ({
      top: 100,
      left: 100,
      right: 220,
      bottom: 148,
      width: 120,
      height: 48,
      x: 100,
      y: 100,
      toJSON: () => ({}),
    }) as DOMRect;
  container.appendChild(btn);
  document.body.appendChild(container);
  return () => {
    document.body.removeChild(container);
  };
}

describe("HighlightOverlay rendered-first guidanceRev handshake", () => {
  it("renders a newer highlight (guidanceRev N) arriving BEFORE hint (guidanceRev N)", async () => {
    const cleanup = mockVisibleTarget("r2_tab_alarm");
    const onResult = vi.fn();
    const highlight: HighlightMessage = {
      type: "highlight",
      requestId: "req_new_1",
      controlId: "r2_tab_alarm",
      screenRev: 2,
      goalRev: 1,
      guidanceRev: 1,
      cueLabel: "Tap Alarm",
    };

    try {
      const { getByTestId } = render(
        <HighlightOverlay
          highlight={highlight}
          activeAppId={WEB_SIM_APP_ID}
          currentScreenRev={2}
          currentGoalRev={1}
          currentGuidanceRev={0}
          onResult={onResult}
          onClearLocal={vi.fn()}
        />
      );

      expect(getByTestId("highlight-overlay")).toBeInTheDocument();
      await waitFor(() => {
        expect(onResult).toHaveBeenCalledWith({
          type: "highlight_result",
          requestId: "req_new_1",
          controlId: "r2_tab_alarm",
          screenRev: 2,
          goalRev: 1,
          guidanceRev: 1,
          rendered: true,
          reason: null,
        });
      });
    } finally {
      cleanup();
    }
  });

  it("rejects an older highlight (guidanceRev < currentGuidanceRev) as stale_guidance_rev", async () => {
    const cleanup = mockVisibleTarget("r2_tab_alarm");
    const onResult = vi.fn();
    const staleHighlight: HighlightMessage = {
      type: "highlight",
      requestId: "req_stale_guid",
      controlId: "r2_tab_alarm",
      screenRev: 2,
      goalRev: 1,
      guidanceRev: 2,
      cueLabel: "Old",
    };

    try {
      const { queryByTestId } = render(
        <HighlightOverlay
          highlight={staleHighlight}
          activeAppId={WEB_SIM_APP_ID}
          currentScreenRev={2}
          currentGoalRev={1}
          currentGuidanceRev={3}
          onResult={onResult}
          onClearLocal={vi.fn()}
        />
      );

      expect(queryByTestId("highlight-overlay")).toBeNull();
      expect(onResult).toHaveBeenCalledWith({
        type: "highlight_result",
        requestId: "req_stale_guid",
        controlId: "r2_tab_alarm",
        screenRev: 2,
        goalRev: 1,
        guidanceRev: 2,
        rendered: false,
        reason: "stale_guidance_rev",
      });
    } finally {
      cleanup();
    }
  });

  it("scrolls an off-viewport visible control into view before measuring", async () => {
    const container = document.createElement("div");
    container.setAttribute("data-saathi-app", WEB_SIM_APP_ID);
    const btn = document.createElement("button");
    btn.setAttribute("data-saathi-id", "r5_save");
    let scrolled = false;
    btn.scrollIntoView = vi.fn(() => {
      scrolled = true;
    });
    btn.getBoundingClientRect = () =>
      (scrolled
        ? { top: 500, left: 100, right: 220, bottom: 548, width: 120, height: 48, x: 100, y: 500 }
        : { top: 900, left: 100, right: 220, bottom: 948, width: 120, height: 48, x: 100, y: 900 }) as DOMRect;
    container.appendChild(btn);
    document.body.appendChild(container);

    const onResult = vi.fn();
    try {
      const { getByTestId } = render(
        <HighlightOverlay
          highlight={{
            type: "highlight",
            requestId: "req_scroll_save",
            controlId: "r5_save",
            screenRev: 5,
            goalRev: 2,
            guidanceRev: 4,
            cueLabel: "Save",
          }}
          activeAppId={WEB_SIM_APP_ID}
          currentScreenRev={5}
          currentGoalRev={2}
          currentGuidanceRev={3}
          onResult={onResult}
          onClearLocal={vi.fn()}
        />
      );
      expect(btn.scrollIntoView).toHaveBeenCalledTimes(1);
      expect(getByTestId("highlight-overlay")).toBeInTheDocument();
      await waitFor(() => {
        expect(onResult).toHaveBeenCalledWith(
          expect.objectContaining({
            requestId: "req_scroll_save",
            rendered: true,
            reason: null,
          })
        );
      });
    } finally {
      document.body.removeChild(container);
    }
  });

  it("rejects genuinely hidden controls with control_not_visible", () => {
    const container = document.createElement("div");
    container.setAttribute("data-saathi-app", WEB_SIM_APP_ID);
    const btn = document.createElement("button");
    btn.setAttribute("data-saathi-id", "r5_hidden");
    btn.style.display = "none";
    btn.getBoundingClientRect = () =>
      ({ top: 0, left: 0, right: 0, bottom: 0, width: 0, height: 0, x: 0, y: 0 }) as DOMRect;
    container.appendChild(btn);
    document.body.appendChild(container);

    const onResult = vi.fn();
    try {
      const { queryByTestId } = render(
        <HighlightOverlay
          highlight={{
            type: "highlight",
            requestId: "req_hidden",
            controlId: "r5_hidden",
            screenRev: 5,
            goalRev: 2,
            guidanceRev: 4,
            cueLabel: "Hidden",
          }}
          activeAppId={WEB_SIM_APP_ID}
          currentScreenRev={5}
          currentGoalRev={2}
          currentGuidanceRev={3}
          onResult={onResult}
          onClearLocal={vi.fn()}
        />
      );
      expect(queryByTestId("highlight-overlay")).toBeNull();
      expect(onResult).toHaveBeenCalledWith(
        expect.objectContaining({
          requestId: "req_hidden",
          rendered: false,
          reason: "control_not_visible",
        })
      );
    } finally {
      document.body.removeChild(container);
    }
  });
});
