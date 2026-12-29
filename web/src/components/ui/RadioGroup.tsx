import { useId, useRef } from "react";
import type { KeyboardEvent, ReactNode } from "react";

export interface RadioOption {
  value: string;
  label: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
}

export interface RadioGroupProps {
  name?: string;
  value: string;
  onChange: (value: string) => void;
  options: RadioOption[];
  orientation?: "vertical" | "horizontal";
  label?: ReactNode;
  ariaLabel?: string;
  disabled?: boolean;
  className?: string;
}

export function RadioGroup({
  name,
  value,
  onChange,
  options,
  orientation = "vertical",
  label,
  ariaLabel,
  disabled = false,
  className = "",
}: RadioGroupProps) {
  const autoId = useId();
  const groupName = name ?? `s-radio-${autoId}`;
  const legendId = `${groupName}-legend`;
  const inputRefs = useRef<Array<HTMLInputElement | null>>([]);

  const handleKeyDown = (e: KeyboardEvent<HTMLFieldSetElement>) => {
    if (disabled) return;
    const isNext = e.key === "ArrowDown" || e.key === "ArrowRight";
    const isPrev = e.key === "ArrowUp" || e.key === "ArrowLeft";
    if (!isNext && !isPrev) return;

    const enabledIndices = options
      .map((opt, idx) => (!opt.disabled ? idx : -1))
      .filter((idx) => idx >= 0);
    if (enabledIndices.length === 0) return;

    e.preventDefault();
    const currentIdx = options.findIndex((o) => o.value === value);
    const pos = enabledIndices.indexOf(currentIdx);
    const nextPos = isNext
      ? (pos + 1) % enabledIndices.length
      : (pos - 1 + enabledIndices.length) % enabledIndices.length;
    const targetIdx = enabledIndices[nextPos];
    const targetOpt = options[targetIdx];
    onChange(targetOpt.value);
    inputRefs.current[targetIdx]?.focus();
  };

  return (
    <fieldset
      role="radiogroup"
      aria-label={ariaLabel ?? (label ? undefined : "Options")}
      aria-labelledby={!ariaLabel && label ? legendId : undefined}
      disabled={disabled}
      className={`s-radio-group${orientation === "horizontal" ? " s-radio-group--horizontal" : ""}${className ? ` ${className}` : ""}`}
      onKeyDown={handleKeyDown}
    >
      {label && (
        <legend id={legendId} className="s-radio-group__legend">
          {label}
        </legend>
      )}
      {options.map((opt, idx) => {
        const optionId = `${groupName}-${idx}`;
        const descId = `${optionId}-desc`;
        const isDisabled = disabled || Boolean(opt.disabled);
        const isChecked = opt.value === value;
        return (
          <label
            key={opt.value}
            htmlFor={optionId}
            className={`s-radio-row${isDisabled ? " s-radio-row--disabled" : ""}`}
          >
            <input
              ref={(el) => {
                inputRefs.current[idx] = el;
              }}
              id={optionId}
              type="radio"
              name={groupName}
              value={opt.value}
              checked={isChecked}
              disabled={isDisabled}
              aria-describedby={opt.description ? descId : undefined}
              className="s-radio-row__input"
              onChange={() => onChange(opt.value)}
            />
            <span className="s-radio-row__dot" aria-hidden="true" />
            <span className="s-choice__text">
              <span className="s-choice__label">{opt.label}</span>
              {opt.description && (
                <span id={descId} className="s-choice__desc">
                  {opt.description}
                </span>
              )}
            </span>
          </label>
        );
      })}
    </fieldset>
  );
}
