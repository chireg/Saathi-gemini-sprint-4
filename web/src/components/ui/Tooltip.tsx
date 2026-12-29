import { cloneElement, useEffect, useId, useRef, useState } from "react";
import type { FocusEvent, KeyboardEvent, MouseEvent, ReactElement, ReactNode } from "react";

export interface TooltipProps {
  content: ReactNode;
  placement?: "top" | "bottom";
  delayMs?: number;
  className?: string;
  children: ReactElement<{
    "aria-describedby"?: string;
    onMouseEnter?: (e: MouseEvent) => void;
    onMouseLeave?: (e: MouseEvent) => void;
    onFocus?: (e: FocusEvent) => void;
    onBlur?: (e: FocusEvent) => void;
    onKeyDown?: (e: KeyboardEvent) => void;
  }>;
}

export function Tooltip({
  content,
  placement = "top",
  delayMs = 120,
  className = "",
  children,
}: TooltipProps) {
  const autoId = useId();
  const tooltipId = `s-tooltip-${autoId}`;
  const [open, setOpen] = useState(false);
  const timerRef = useRef<number | null>(null);

  const clearTimer = () => {
    if (timerRef.current !== null) {
      window.clearTimeout(timerRef.current);
      timerRef.current = null;
    }
  };

  useEffect(() => () => clearTimer(), []);

  const show = (immediate = false) => {
    clearTimer();
    if (immediate || delayMs <= 0) {
      setOpen(true);
      return;
    }
    timerRef.current = window.setTimeout(() => setOpen(true), delayMs);
  };

  const hide = () => {
    clearTimer();
    setOpen(false);
  };

  const existingDescribedBy = children.props["aria-describedby"];
  const describedBy = open
    ? [existingDescribedBy, tooltipId].filter(Boolean).join(" ")
    : existingDescribedBy;

  const trigger = cloneElement(children, {
    "aria-describedby": describedBy || undefined,
    onMouseEnter: (e: MouseEvent) => {
      children.props.onMouseEnter?.(e);
      show(false);
    },
    onMouseLeave: (e: MouseEvent) => {
      children.props.onMouseLeave?.(e);
      hide();
    },
    onFocus: (e: FocusEvent) => {
      children.props.onFocus?.(e);
      show(true);
    },
    onBlur: (e: FocusEvent) => {
      children.props.onBlur?.(e);
      hide();
    },
    onKeyDown: (e: KeyboardEvent) => {
      children.props.onKeyDown?.(e);
      if (e.key === "Escape") {
        hide();
      }
    },
  });

  return (
    <span className={`s-tooltip-anchor${className ? ` ${className}` : ""}`}>
      {trigger}
      {open && (
        <span id={tooltipId} role="tooltip" className={`s-tooltip s-tooltip--${placement}`}>
          {content}
        </span>
      )}
    </span>
  );
}
