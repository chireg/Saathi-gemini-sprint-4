import React, { useCallback, useEffect, useLayoutEffect, useRef, useState } from "react";
import { type HighlightMessage, type HighlightResultMessage } from "../protocol";
import type { RectBox } from "./floatingPosition";

interface HighlightOverlayProps {
  highlight: HighlightMessage | null;
  activeAppId: string;
  currentScreenRev: number;
  currentGoalRev: number;
  currentGuidanceRev: number;
  onResult: (result: HighlightResultMessage) => void;
  onClearLocal: () => void;
  onBoxChange?: (rect: RectBox | null) => void;
}

interface OverlayBox {
  top: number;
  left: number;
  width: number;
  height: number;
  badgeAbove: boolean;
  cueLabel: string;
  controlId: string;
  requestId: string;
}

function isElementEnabled(el: HTMLElement): boolean {
  if ((el as HTMLButtonElement).disabled === true) return false;
  if (el.getAttribute("aria-disabled") === "true") return false;
  const nestedInput = el.querySelector("input, button, select, textarea") as
    | HTMLInputElement
    | null;
  if (nestedInput && nestedInput.disabled) return false;
  return true;
}

function isElementCssVisible(el: HTMLElement, rect: DOMRect): boolean {
  if (rect.width <= 0 || rect.height <= 0) return false;
  const style = window.getComputedStyle(el);
  if (style.display === "none" || style.visibility === "hidden" || style.opacity === "0") {
    return false;
  }
  return true;
}

function isElementInViewport(rect: DOMRect): boolean {
  const vw = window.innerWidth || document.documentElement.clientWidth;
  const vh = window.innerHeight || document.documentElement.clientHeight;
  return !(rect.bottom < 0 || rect.right < 0 || rect.top > vh || rect.left > vw);
}

function isElementVisible(el: HTMLElement, rect: DOMRect): boolean {
  return isElementCssVisible(el, rect) && isElementInViewport(rect);
}

function shouldPlaceBadgeAbove(el: HTMLElement, rect: DOMRect): boolean {
  if (rect.top < 72) return false;
  // Avoid overlapping the Alarm | Timer tablist sitting above "+ Add alarm" inside the same app
  const appScope = el.closest("[data-saathi-app]") ?? document;
  const tablist = appScope.querySelector('[role="tablist"]');
  if (tablist && el.closest('[role="tablist"]') !== tablist) {
    const tabRect = tablist.getBoundingClientRect();
    const cueTop = rect.top - 52;
    const cueBottom = rect.top - 4;
    const overlapsVertically = cueTop < tabRect.bottom + 6 && cueBottom > tabRect.top - 4;
    const overlapsHorizontally = rect.left < tabRect.right && rect.right > tabRect.left;
    if (overlapsVertically && overlapsHorizontally) {
      return false;
    }
  }
  return true;
}
function findTargetElement(controlId: string): HTMLElement | null {
  const escaped =
    typeof CSS !== "undefined" && typeof CSS.escape === "function"
      ? CSS.escape(controlId)
      : controlId.replace(/["\\]/g, "\\$&");
  return document.querySelector(`[data-saathi-id="${escaped}"]`);
}

export const HighlightOverlay: React.FC<HighlightOverlayProps> = ({
  highlight,
  activeAppId,
  currentScreenRev,
  currentGoalRev,
  currentGuidanceRev,
  onResult,
  onClearLocal,
  onBoxChange,
}) => {
  const [box, setBox] = useState<OverlayBox | null>(null);
  const reportedIdsRef = useRef<Set<string>>(new Set());

  const emitOnce = useCallback(
    (msg: HighlightMessage, rendered: boolean, reason: string | null) => {
      if (reportedIdsRef.current.has(msg.requestId)) return;
      reportedIdsRef.current.add(msg.requestId);
      onResult({
        type: "highlight_result",
        requestId: msg.requestId,
        controlId: msg.controlId,
        screenRev: msg.screenRev,
        goalRev: msg.goalRev,
        guidanceRev: msg.guidanceRev,
        rendered,
        reason,
      });
    },
    [onResult]
  );

  useLayoutEffect(() => {
    if (!highlight) {
      setBox(null);
      return;
    }

    // Re-check active appId and exact revisions before drawing anything.
    if (!activeAppId) {
      setBox(null);
      emitOnce(highlight, false, "wrong_app");
      return;
    }
    if (highlight.screenRev !== currentScreenRev) {
      setBox(null);
      emitOnce(highlight, false, "stale_screen_rev");
      return;
    }
    if (currentGoalRev > 0 && highlight.goalRev !== currentGoalRev) {
      setBox(null);
      emitOnce(highlight, false, "stale_goal_rev");
      return;
    }
    if (
      currentGuidanceRev > 0 &&
      highlight.guidanceRev > 0 &&
      highlight.guidanceRev < currentGuidanceRev
    ) {
      setBox(null);
      emitOnce(highlight, false, "stale_guidance_rev");
      return;
    }

    const el = findTargetElement(highlight.controlId);
    if (!el) {
      setBox(null);
      emitOnce(highlight, false, "control_not_found");
      return;
    }

    const hostApp = el.closest("[data-saathi-app]")?.getAttribute("data-saathi-app");
    if (hostApp !== activeAppId) {
      setBox(null);
      emitOnce(highlight, false, "wrong_app_container");
      return;
    }

    if (!isElementEnabled(el)) {
      setBox(null);
      emitOnce(highlight, false, "control_disabled");
      return;
    }

    let rect = el.getBoundingClientRect();
    if (!isElementCssVisible(el, rect)) {
      setBox(null);
      emitOnce(highlight, false, "control_not_visible");
      return;
    }

    if (!isElementInViewport(rect) && typeof el.scrollIntoView === "function") {
      el.scrollIntoView({ block: "nearest", inline: "nearest" });
      rect = el.getBoundingClientRect();
    }

    if (!isElementVisible(el, rect)) {
      setBox(null);
      emitOnce(highlight, false, "control_not_visible");
      return;
    }

    const pad = 6;
    const badgeAbove = shouldPlaceBadgeAbove(el, rect);
    setBox({
      top: Math.max(4, rect.top - pad),
      left: Math.max(4, rect.left - pad),
      width: rect.width + pad * 2,
      height: rect.height + pad * 2,
      badgeAbove,
      cueLabel: highlight.cueLabel,
      controlId: highlight.controlId,
      requestId: highlight.requestId,
    });
  }, [highlight, activeAppId, currentScreenRev, currentGoalRev, currentGuidanceRev, emitOnce]);

  // Emit rendered: true only AFTER React has painted the overlay box.
  useEffect(() => {
    if (!onBoxChange) return;
    if (!box) {
      onBoxChange(null);
      return;
    }
    onBoxChange({
      left: box.left,
      top: box.top,
      width: box.width,
      height: box.height,
    });
  }, [box, onBoxChange]);

  useEffect(() => {
    if (!highlight || !box || box.requestId !== highlight.requestId) return;
    let done = false;
    const report = () => {
      if (done) return;
      done = true;
      emitOnce(highlight, true, null);
    };
    const raf = window.requestAnimationFrame(report);
    const timer = window.setTimeout(report, 60);
    return () => {
      done = true;
      window.cancelAnimationFrame(raf);
      window.clearTimeout(timer);
    };
  }, [highlight, box, emitOnce]);

  // Reposition on resize/scroll or clear if target vanishes.
  useEffect(() => {
    if (!highlight) return;
    const handleReflow = () => {
      const el = findTargetElement(highlight.controlId);
      if (!el) {
        setBox(null);
        onClearLocal();
        return;
      }
      const rect = el.getBoundingClientRect();
      if (!isElementVisible(el, rect)) {
        setBox(null);
        onClearLocal();
        return;
      }
      const pad = 6;
      const badgeAbove = shouldPlaceBadgeAbove(el, rect);
      setBox((prev) =>
        prev
          ? {
              ...prev,
              top: Math.max(4, rect.top - pad),
              left: Math.max(4, rect.left - pad),
              width: rect.width + pad * 2,
              height: rect.height + pad * 2,
              badgeAbove,
            }
          : null
      );
    };
    window.addEventListener("resize", handleReflow);
    window.addEventListener("scroll", handleReflow, true);
    return () => {
      window.removeEventListener("resize", handleReflow);
      window.removeEventListener("scroll", handleReflow, true);
    };
  }, [highlight, onClearLocal]);

  if (!box) return null;

  return (
    <div
      className="highlight-overlay-layer"
      aria-hidden="true"
      data-testid="highlight-overlay"
      data-control-id={box.controlId}
    >
      <div
        className="highlight-ring"
        style={{
          top: `${box.top}px`,
          left: `${box.left}px`,
          width: `${box.width}px`,
          height: `${box.height}px`,
        }}
      >
        <div
          className={`highlight-cue-badge ${box.badgeAbove ? "is-above" : "is-below"}`}
        >
          <svg
            width="16"
            height="16"
            viewBox="0 0 24 24"
            fill="none"
            stroke="currentColor"
            strokeWidth="2.8"
            strokeLinecap="round"
            strokeLinejoin="round"
            aria-hidden="true"
          >
            {box.badgeAbove ? (
              <path d="M12 5v14M5 12l7 7 7-7" />
            ) : (
              <path d="M12 19V5M5 12l7-7 7 7" />
            )}
          </svg>
          <span>{box.cueLabel}</span>
        </div>
      </div>
    </div>
  );
};
