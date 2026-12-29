import type { CSSProperties } from "react";

export type ProgressTone = "primary" | "success" | "warning" | "danger";
export type ProgressSize = "sm" | "md" | "lg";

export interface ProgressBarProps {
  value?: number;
  max?: number;
  label?: string;
  showValue?: boolean;
  size?: ProgressSize;
  tone?: ProgressTone;
  indeterminate?: boolean;
  formatValue?: (value: number, max: number) => string;
  className?: string;
}

export function ProgressBar({
  value = 0,
  max = 100,
  label,
  showValue = true,
  size = "md",
  tone = "primary",
  indeterminate = false,
  formatValue = (v, m) => `${Math.round(m > 0 ? (v / m) * 100 : 0)}%`,
  className = "",
}: ProgressBarProps) {
  const safeMax = max > 0 ? max : 100;
  const clamped = Math.min(safeMax, Math.max(0, value));
  const pct = (clamped / safeMax) * 100;

  return (
    <div
      className={`s-progress s-progress--${size} s-progress--${tone}${className ? ` ${className}` : ""}`}
    >
      {(label || (!indeterminate && showValue)) && (
        <div className="s-progress__header">
          <span className="s-progress__label">{label ?? ""}</span>
          {!indeterminate && showValue && (
            <span className="s-progress__value tabular-nums">
              {formatValue(clamped, safeMax)}
            </span>
          )}
        </div>
      )}
      <div
        role="progressbar"
        aria-label={label ?? "Progress"}
        aria-valuemin={0}
        aria-valuemax={safeMax}
        aria-valuenow={indeterminate ? undefined : clamped}
        className="s-progress__track"
      >
        <div
          className={`s-progress__bar${indeterminate ? " s-progress__bar--indeterminate" : ""}`}
          style={indeterminate ? undefined : { width: `${pct}%` }}
        />
      </div>
    </div>
  );
}

export interface SpinnerProps {
  size?: "sm" | "md" | "lg";
  label?: string;
  className?: string;
}

export function Spinner({ size = "md", label = "Loading", className = "" }: SpinnerProps) {
  return (
    <span
      role="status"
      aria-label={label}
      className={`s-spinner s-spinner--${size}${className ? ` ${className}` : ""}`}
    />
  );
}

export interface SkeletonProps {
  variant?: "bar" | "pill" | "circle";
  width?: number | string;
  height?: number | string;
  className?: string;
}

export function Skeleton({ variant = "bar", width, height, className = "" }: SkeletonProps) {
  const style: CSSProperties = {};
  if (width !== undefined) style.width = typeof width === "number" ? `${width}px` : width;
  if (height !== undefined) style.height = typeof height === "number" ? `${height}px` : height;

  return (
    <span
      aria-hidden="true"
      className={`s-skeleton s-skeleton--${variant}${className ? ` ${className}` : ""}`}
      style={style}
    />
  );
}
