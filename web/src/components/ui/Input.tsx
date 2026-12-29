import { useId } from "react";
import type { InputHTMLAttributes, ReactNode, Ref } from "react";

export interface InputProps extends InputHTMLAttributes<HTMLInputElement> {
  label?: ReactNode;
  helperText?: ReactNode;
  error?: string;
  search?: boolean;
  leftIcon?: ReactNode;
  rightSlot?: ReactNode;
  clearable?: boolean;
  onClear?: () => void;
  clearLabel?: string;
  inputClassName?: string;
  ref?: Ref<HTMLInputElement>;
}

export function Input({
  label,
  helperText,
  error,
  search = false,
  leftIcon,
  rightSlot,
  clearable = false,
  onClear,
  clearLabel = "Clear input",
  id,
  className = "",
  inputClassName = "",
  value,
  disabled,
  readOnly,
  ref,
  ...rest
}: InputProps) {
  const autoId = useId();
  const inputId = id ?? `s-input-${autoId}`;
  const helperId = `${inputId}-helper`;
  const errorId = `${inputId}-error`;

  const resolvedLeft = leftIcon ?? (
    search ? (
      <svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">
        <circle cx="11" cy="11" r="7" stroke="currentColor" strokeWidth="2" />
        <path d="M20 20L16.5 16.5" stroke="currentColor" strokeWidth="2" strokeLinecap="round" />
      </svg>
    ) : null
  );

  const hasValue = value !== undefined && value !== null && String(value).length > 0;
  const showClear = clearable && hasValue && !disabled && !readOnly && Boolean(onClear);
  const hasRight = showClear || Boolean(rightSlot);

  const describedBy = [
    error ? errorId : null,
    helperText ? helperId : null,
    rest["aria-describedby"] ?? null,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <div className={`s-field${className ? ` ${className}` : ""}`}>
      {label && (
        <label htmlFor={inputId} className="s-field__label">
          {label}
        </label>
      )}
      <div className="s-input-wrap">
        {resolvedLeft && <span className="s-input__icon-left">{resolvedLeft}</span>}
        <input
          ref={ref}
          id={inputId}
          value={value}
          disabled={disabled}
          readOnly={readOnly}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy || undefined}
          className={[
            "s-input",
            resolvedLeft ? "s-input--has-left" : "",
            hasRight ? "s-input--has-right" : "",
            error ? "s-input--error" : "",
            inputClassName,
          ]
            .filter(Boolean)
            .join(" ")}
          {...rest}
        />
        {hasRight && (
          <span className="s-input__right">
            {showClear && (
              <button
                type="button"
                className="s-input__clear"
                aria-label={clearLabel}
                onClick={onClear}
              >
                <svg width="16" height="16" viewBox="0 0 24 24" fill="none" aria-hidden="true">
                  <path
                    d="M18 6L6 18M6 6L18 18"
                    stroke="currentColor"
                    strokeWidth="2.2"
                    strokeLinecap="round"
                  />
                </svg>
              </button>
            )}
            {rightSlot}
          </span>
        )}
      </div>
      {error && (
        <div id={errorId} className="s-field__error" role="alert">
          {error}
        </div>
      )}
      {helperText && (
        <div id={helperId} className="s-field__helper">
          {helperText}
        </div>
      )}
    </div>
  );
}
