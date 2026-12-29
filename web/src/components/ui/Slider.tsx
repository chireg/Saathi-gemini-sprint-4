import { useId, useRef, useState } from "react";
import type { CSSProperties, KeyboardEvent, PointerEvent } from "react";

export interface SliderDetent {
  value: number;
  label?: string;
  testId?: string;
}

export interface SliderProps {
  value: number;
  onChange: (value: number) => void;
  onChangeEnd?: (value: number) => void;
  min?: number;
  max?: number;
  step?: number;
  detents?: SliderDetent[];
  showDetentLabels?: boolean;
  label?: string;
  ariaLabel?: string;
  ariaValueText?: string;
  formatValue?: (value: number) => string;
  valueDisplay?: "inline" | "floating" | "both" | "none";
  helperText?: string;
  disabled?: boolean;
  id?: string;
  testId?: string;
  className?: string;
}

function getDecimalPlaces(num: number): number {
  const s = String(num);
  if (s.includes("e-")) {
    const [mantissa, exp] = s.split("e-");
    const mantissaDecimals = mantissa.split(".")[1]?.length ?? 0;
    return mantissaDecimals + Number(exp);
  }
  return s.split(".")[1]?.length ?? 0;
}

export function clampSliderValue(value: number, min: number, max: number, step: number): number {
  const safeMin = Math.min(min, max);
  const safeMax = Math.max(min, max);
  const clamped = Math.min(safeMax, Math.max(safeMin, value));
  if (step <= 0 || !Number.isFinite(step)) {
    return clamped;
  }
  const steps = Math.round((clamped - safeMin) / step);
  const snapped = safeMin + steps * step;
  const decimals = Math.max(getDecimalPlaces(step), getDecimalPlaces(safeMin));
  const rounded = Number(snapped.toFixed(decimals));
  return Math.min(safeMax, Math.max(safeMin, rounded));
}

function valueToPercent(value: number, min: number, max: number): number {
  if (max <= min) return 0;
  return Math.min(100, Math.max(0, ((value - min) / (max - min)) * 100));
}

export function Slider({
  value,
  onChange,
  onChangeEnd,
  min = 0,
  max = 100,
  step = 1,
  detents,
  showDetentLabels,
  label,
  ariaLabel,
  ariaValueText,
  formatValue = (v) => String(v),
  valueDisplay = "inline",
  helperText,
  disabled = false,
  id,
  testId,
  className = "",
}: SliderProps) {
  const autoId = useId();
  const sliderId = id ?? `s-slider-${autoId}`;
  const labelId = `${sliderId}-label`;
  const helperId = `${sliderId}-helper`;

  const trackRef = useRef<HTMLDivElement | null>(null);
  const [dragging, setDragging] = useState(false);

  const clampedValue = clampSliderValue(value, min, max, step);
  const pct = valueToPercent(clampedValue, min, max);
  const formatted = formatValue(clampedValue);
  const resolvedAriaValueText = ariaValueText ?? formatted;

  const hasLabeledDetents = Boolean(detents?.some((d) => d.label !== undefined));
  const renderDetentLabels = showDetentLabels ?? hasLabeledDetents;

  const showInlinePill = valueDisplay === "inline" || valueDisplay === "both";
  const showFloatingBubble = valueDisplay === "floating" || valueDisplay === "both";

  const computeValueFromClientX = (clientX: number): number => {
    const el = trackRef.current;
    if (!el) return clampedValue;
    const rect = el.getBoundingClientRect();
    if (rect.width <= 0) return clampedValue;
    const ratio = Math.min(1, Math.max(0, (clientX - rect.left) / rect.width));
    return clampSliderValue(min + ratio * (max - min), min, max, step);
  };

  const handlePointerDown = (e: PointerEvent<HTMLDivElement>) => {
    if (disabled) return;
    if (e.button !== 0 && e.pointerType === "mouse") return;
    e.currentTarget.focus();
    setDragging(true);
    try {
      e.currentTarget.setPointerCapture?.(e.pointerId);
    } catch {
      // Safe fallback in synthetic/test environments without pointer capture
    }
    const next = computeValueFromClientX(e.clientX);
    if (next !== clampedValue) {
      onChange(next);
    }
  };

  const handlePointerMove = (e: PointerEvent<HTMLDivElement>) => {
    if (disabled || !dragging) return;
    const next = computeValueFromClientX(e.clientX);
    if (next !== clampedValue) {
      onChange(next);
    }
  };

  const handlePointerUpOrCancel = (e: PointerEvent<HTMLDivElement>) => {
    if (!dragging) return;
    setDragging(false);
    try {
      e.currentTarget.releasePointerCapture?.(e.pointerId);
    } catch {
      // Ignore if pointer capture wasn't active
    }
    const next = computeValueFromClientX(e.clientX);
    onChangeEnd?.(next);
  };

  const handleKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    if (disabled) return;
    let next: number | null = null;
    switch (e.key) {
      case "ArrowRight":
      case "ArrowUp":
        next = clampSliderValue(clampedValue + step, min, max, step);
        break;
      case "ArrowLeft":
      case "ArrowDown":
        next = clampSliderValue(clampedValue - step, min, max, step);
        break;
      case "PageUp":
        next = clampSliderValue(clampedValue + step * 5, min, max, step);
        break;
      case "PageDown":
        next = clampSliderValue(clampedValue - step * 5, min, max, step);
        break;
      case "Home":
        next = clampSliderValue(min, min, max, step);
        break;
      case "End":
        next = clampSliderValue(max, min, max, step);
        break;
      default:
        return;
    }
    e.preventDefault();
    if (next !== clampedValue) {
      onChange(next);
    }
    onChangeEnd?.(next);
  };

  const handleDetentClick = (detentValue: number) => {
    if (disabled) return;
    const safeMin = Math.min(min, max);
    const safeMax = Math.max(min, max);
    const clampedDetent = Math.min(safeMax, Math.max(safeMin, detentValue));
    onChange(clampedDetent);
    onChangeEnd?.(clampedDetent);
  };

  const pctStyle = { "--pct": `${pct}%` } as CSSProperties;

  return (
    <div className={`s-slider${disabled ? " s-slider--disabled" : ""}${className ? ` ${className}` : ""}`}>
      {(label || showInlinePill) && (
        <div className="s-slider__header">
          {label ? (
            <label id={labelId} htmlFor={sliderId} className="s-slider__label">
              {label}
            </label>
          ) : (
            <span />
          )}
          {showInlinePill && (
            <span className="s-slider__pill tabular-nums" aria-hidden="true">
              {formatted}
            </span>
          )}
        </div>
      )}

      <div
        id={sliderId}
        data-testid={testId}
        role="slider"
        tabIndex={disabled ? -1 : 0}
        className="s-slider__control"
        style={pctStyle}
        data-dragging={dragging ? "true" : undefined}
        aria-orientation="horizontal"
        aria-valuemin={min}
        aria-valuemax={max}
        aria-valuenow={clampedValue}
        aria-valuetext={resolvedAriaValueText}
        aria-label={ariaLabel ?? (label ? undefined : "Slider")}
        aria-labelledby={!ariaLabel && label ? labelId : undefined}
        aria-describedby={helperText ? helperId : undefined}
        aria-disabled={disabled || undefined}
        onPointerDown={handlePointerDown}
        onPointerMove={handlePointerMove}
        onPointerUp={handlePointerUpOrCancel}
        onPointerCancel={handlePointerUpOrCancel}
        onKeyDown={handleKeyDown}
      >
        <div ref={trackRef} className="s-slider__track">
          <div className="s-slider__fill" />
          {detents && detents.length > 0 && (
            <div className="s-slider__ticks" aria-hidden="true">
              {detents.map((d) => {
                const tickPct = valueToPercent(d.value, min, max);
                const active = d.value <= clampedValue + 1e-6;
                return (
                  <span
                    key={`${d.value}-${d.label ?? ""}`}
                    className={`s-slider__tick${active ? " s-slider__tick--active" : ""}`}
                    style={{ "--tick-pct": `${tickPct}%` } as CSSProperties}
                  />
                );
              })}
            </div>
          )}
          <div className="s-slider__thumb">
            {(showFloatingBubble || dragging) && (
              <span
                className="s-slider__bubble s-slider__bubble--always"
                aria-hidden="true"
              >
                {formatted}
              </span>
            )}
          </div>
        </div>
      </div>

      {detents && renderDetentLabels && hasLabeledDetents && (
        <div className="s-slider__detents">
          {detents
            .filter((d) => d.label !== undefined)
            .map((d) => {
              const isSelected = Math.abs(d.value - clampedValue) < Math.max(step * 0.25, 0.001);
              return (
                <button
                  key={`btn-${d.value}-${d.label}`}
                  type="button"
                  data-testid={d.testId}
                  disabled={disabled}
                  aria-pressed={isSelected}
                  className={`s-slider__detent-btn${isSelected ? " s-slider__detent-btn--active" : ""}`}
                  onClick={() => handleDetentClick(d.value)}
                >
                  {d.label}
                </button>
              );
            })}
        </div>
      )}

      {helperText && (
        <div id={helperId} className="s-slider__helper">
          {helperText}
        </div>
      )}
    </div>
  );
}
