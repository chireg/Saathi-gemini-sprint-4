import { useEffect, useId, useRef } from "react";
import type { ReactNode } from "react";

export interface CheckboxProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  indeterminate?: boolean;
  label?: ReactNode;
  description?: ReactNode;
  disabled?: boolean;
  id?: string;
  name?: string;
  value?: string;
  ariaLabel?: string;
  className?: string;
}

export function Checkbox({
  checked,
  onChange,
  indeterminate = false,
  label,
  description,
  disabled = false,
  id,
  name,
  value,
  ariaLabel,
  className = "",
}: CheckboxProps) {
  const autoId = useId();
  const inputId = id ?? `s-checkbox-${autoId}`;
  const descId = `${inputId}-desc`;
  const inputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    if (inputRef.current) {
      inputRef.current.indeterminate = indeterminate;
    }
  }, [indeterminate]);

  return (
    <label
      htmlFor={inputId}
      className={`s-check-row${disabled ? " s-check-row--disabled" : ""}${className ? ` ${className}` : ""}`}
    >
      <input
        ref={inputRef}
        id={inputId}
        type="checkbox"
        name={name}
        value={value}
        className="s-check-row__input"
        checked={checked}
        disabled={disabled}
        aria-label={ariaLabel}
        aria-describedby={description ? descId : undefined}
        onChange={(e) => onChange(e.target.checked)}
      />
      <span className="s-check-row__box" aria-hidden="true">
        {indeterminate ? (
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path d="M3 7H11" stroke="currentColor" strokeWidth="2.2" strokeLinecap="round" />
          </svg>
        ) : checked ? (
          <svg width="14" height="14" viewBox="0 0 14 14" fill="none">
            <path
              d="M2.8 7.3L5.6 10.1L11.2 4.2"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        ) : null}
      </span>
      {(label || description) && (
        <span className="s-choice__text">
          {label && <span className="s-choice__label">{label}</span>}
          {description && (
            <span id={descId} className="s-choice__desc">
              {description}
            </span>
          )}
        </span>
      )}
    </label>
  );
}
