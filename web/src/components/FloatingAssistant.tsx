import React, { useEffect, useMemo, useRef, useState } from "react";
import { Button } from "./ui";
import type { SessionStatus } from "../protocol";
import type { UiStrings } from "../languages";
import {
  resolveFloatingPosition,
  snapEdgeSide,
  type EdgeSide,
  type RectBox,
  type ViewportSize,
} from "./floatingPosition";
import {
  MicIcon,
  PauseIcon,
  RepeatIcon,
  ShieldIcon,
  StopIcon,
} from "./screens/Icons";

const ORB_SIZE = 58;
const MOBILE_BREAKPOINT = 768;
const DRAG_THRESHOLD_PX = 8;
const SAFE_MARGIN_PX = 16;
const TARGET_CLEARANCE_PX = 16;

interface FloatingAssistantProps {
  sessionActive: boolean;
  status: SessionStatus;
  strings: UiStrings;
  targetRect: RectBox | null;
  privacyActive?: boolean;
  onStart: () => void;
  onPause: () => void;
  onResume: () => void;
  onRepeat: () => void;
  onTogglePrivacy?: () => void;
  onStop: () => void;
}

function getViewportSize(): ViewportSize {
  if (typeof window === "undefined") {
    return { width: 1280, height: 720 };
  }
  return {
    width: window.innerWidth || document.documentElement.clientWidth || 1280,
    height: window.innerHeight || document.documentElement.clientHeight || 720,
  };
}

export const FloatingAssistant: React.FC<FloatingAssistantProps> = ({
  sessionActive,
  status,
  strings,
  targetRect,
  privacyActive = false,
  onStart,
  onPause,
  onResume,
  onRepeat,
  onTogglePrivacy,
  onStop,
}) => {
  const [viewport, setViewport] = useState<ViewportSize>(() => getViewportSize());
  const isMobile = viewport.width < MOBILE_BREAKPOINT;

  const [preferredSide, setPreferredSide] = useState<EdgeSide>("right");
  const [preferredY, setPreferredY] = useState<number>(() =>
    Math.max(SAFE_MARGIN_PX, getViewportSize().height - ORB_SIZE - 24)
  );
  const [expanded, setExpanded] = useState(false);

  // Dragging state
  const [dragCoords, setDragCoords] = useState<{ x: number; y: number } | null>(null);
  const dragRef = useRef<{
    pointerId: number;
    startClientX: number;
    startClientY: number;
    originX: number;
    originY: number;
    moved: boolean;
  } | null>(null);

  useEffect(() => {
    const onResize = () => {
      const next = getViewportSize();
      setViewport(next);
      setPreferredY((prev) =>
        Math.max(SAFE_MARGIN_PX, Math.min(next.height - ORB_SIZE - 20, prev))
      );
    };
    window.addEventListener("resize", onResize);
    return () => window.removeEventListener("resize", onResize);
  }, []);

  // Collapse drawer automatically if session becomes inactive
  useEffect(() => {
    if (!sessionActive) {
      setExpanded(false);
    }
  }, [sessionActive]);

  const resolved = useMemo(
    () =>
      resolveFloatingPosition({
        buttonRect: { width: ORB_SIZE, height: ORB_SIZE },
        viewport,
        targetRect,
        preferredSide: isMobile ? "right" : preferredSide,
        preferredY: isMobile ? viewport.height - ORB_SIZE - 20 : preferredY,
        margin: SAFE_MARGIN_PX,
        clearance: TARGET_CLEARANCE_PX,
      }),
    [viewport, targetRect, isMobile, preferredSide, preferredY]
  );

  const displayX = dragCoords ? dragCoords.x : resolved.x;
  const displayY = dragCoords ? dragCoords.y : resolved.y;

  const handlePointerDown = (e: React.PointerEvent<HTMLButtonElement>) => {
    if (e.button !== 0 && e.pointerType === "mouse") return;
    e.currentTarget.setPointerCapture?.(e.pointerId);
    dragRef.current = {
      pointerId: e.pointerId,
      startClientX: e.clientX,
      startClientY: e.clientY,
      originX: resolved.x,
      originY: resolved.y,
      moved: false,
    };
  };

  const handlePointerMove = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    const dx = e.clientX - d.startClientX;
    const dy = e.clientY - d.startClientY;
    if (!d.moved && Math.hypot(dx, dy) < DRAG_THRESHOLD_PX) {
      return;
    }
    d.moved = true;
    const nextX = Math.max(
      SAFE_MARGIN_PX,
      Math.min(viewport.width - ORB_SIZE - SAFE_MARGIN_PX, d.originX + dx)
    );
    const nextY = Math.max(
      SAFE_MARGIN_PX,
      Math.min(viewport.height - ORB_SIZE - SAFE_MARGIN_PX, d.originY + dy)
    );
    setDragCoords({ x: nextX, y: nextY });
  };

  const handlePointerUp = (e: React.PointerEvent<HTMLButtonElement>) => {
    const d = dragRef.current;
    if (!d || d.pointerId !== e.pointerId) return;
    dragRef.current = null;

    if (d.moved && dragCoords) {
      const side = snapEdgeSide(dragCoords.x + ORB_SIZE / 2, viewport.width);
      setPreferredSide(side);
      setPreferredY(dragCoords.y);
      setDragCoords(null);
      return;
    }

    setDragCoords(null);
    if (!sessionActive) {
      onStart();
    } else {
      setExpanded((prev) => !prev);
    }
  };

  const handleKeyDown = (e: React.KeyboardEvent<HTMLButtonElement>) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      if (!sessionActive) {
        onStart();
      } else {
        setExpanded((prev) => !prev);
      }
    } else if (e.key === "Escape" && expanded) {
      setExpanded(false);
    }
  };

  const visualState = privacyActive
    ? "privacy"
    : sessionActive
      ? status
      : "disconnected";

  // On mobile viewports without an active highlight target, dock cleanly in flow at the bottom
  // so it never overlaps the 7:15 AM alarm card (including in fullPage screenshots).
  const dockInMobileFlow = isMobile && !targetRect && !dragCoords;
  // On desktop without an active highlight target or drag, anchor consistently at bottom-right.
  const anchorDesktopCorner = !isMobile && !targetRect && !dragCoords;

  return (
    <div
      className={`fab-root fab-side-${resolved.side} ${dragCoords ? "is-dragging" : ""} ${
        dockInMobileFlow ? "is-mobile-docked" : ""
      } ${anchorDesktopCorner ? "is-desktop-anchored" : ""}`}
      style={
        dockInMobileFlow || anchorDesktopCorner
          ? undefined
          : {
              left: `${displayX}px`,
              top: `${displayY}px`,
            }
      }
      data-testid="floating-assistant"
      data-side={resolved.side}
      data-repositioned={String(resolved.repositioned)}
      data-mobile-docked={String(dockInMobileFlow)}
    >
      {expanded && sessionActive && (
        <div
          className={`fab-drawer fab-drawer-${resolved.side}`}
          role="toolbar"
          aria-label={strings.floatingOrbLabel}
          data-testid="floating-assistant-drawer"
        >
          {status === "paused" ? (
            <Button
              variant="primary"
              size="md"
              className="fab-action-btn"
              leftIcon={<MicIcon size={16} />}
              onClick={() => {
                onResume();
                setExpanded(false);
              }}
              data-testid="fab-resume-btn"
            >
              {strings.resumeGuidance}
            </Button>
          ) : (
            <Button
              variant="secondary"
              size="md"
              className="fab-action-btn"
              leftIcon={<PauseIcon size={16} />}
              onClick={onPause}
              data-testid="fab-pause-btn"
            >
              {strings.pauseGuidance}
            </Button>
          )}

          <Button
            variant="secondary"
            size="md"
            className="fab-action-btn"
            leftIcon={<RepeatIcon size={16} />}
            onClick={onRepeat}
            data-testid="fab-repeat-btn"
          >
            {strings.repeatHint}
          </Button>

          {onTogglePrivacy && (
            <Button
              variant={privacyActive ? "primary" : "secondary"}
              size="md"
              className="fab-action-btn"
              leftIcon={<ShieldIcon size={16} />}
              onClick={() => {
                onTogglePrivacy();
                setExpanded(false);
              }}
              data-testid="fab-privacy-btn"
            >
              {privacyActive ? "Resume safely" : "Privacy Mode"}
            </Button>
          )}

          <Button
            variant="destructive"
            size="md"
            className="fab-action-btn"
            leftIcon={<StopIcon size={14} />}
            onClick={() => {
              setExpanded(false);
              onStop();
            }}
            data-testid="fab-stop-btn"
          >
            {strings.stopGuidance}
          </Button>
        </div>
      )}

      <button
        type="button"
        className={`fab-orb fab-state-${visualState}`}
        aria-label={`${strings.floatingOrbLabel} — ${
          privacyActive ? "Privacy Mode" : strings.states[status]
        }`}
        aria-expanded={expanded}
        data-testid="floating-assistant-orb"
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUp}
        onPointerCancel={() => {
          dragRef.current = null;
          setDragCoords(null);
        }}
        onKeyDown={handleKeyDown}
      >
        <span className="fab-anim-layer" aria-hidden="true">
          {visualState === "listening" && <span className="fab-breath-ring" />}
          {visualState === "thinking" && <span className="fab-think-arc" />}
          {visualState === "speaking" && (
            <>
              <span className="fab-wave fab-wave-1" />
              <span className="fab-wave fab-wave-2" />
            </>
          )}
        </span>
        <span className="fab-glyph" aria-hidden="true">
          {privacyActive ? (
            <ShieldIcon size={24} />
          ) : visualState === "paused" ? (
            <PauseIcon size={24} />
          ) : (
            <MicIcon size={24} />
          )}
        </span>
      </button>
    </div>
  );
};
