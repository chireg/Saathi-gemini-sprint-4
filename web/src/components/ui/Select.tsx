import { useId } from "react";
import type { ReactNode, Ref, SelectHTMLAttributes } from "react";

export interface SelectOption {
  value: string;
  label: string;
  disabled?: boolean;
}

export interface SelectProps extends SelectHTMLAttributes<HTMLSelectElement> {
  label?: ReactNode;
  helperText?: ReactNode;
  error?: string;
  options?: SelectOption[];
  selectClassName?: string;
  ref?: Ref<HTMLSelectElement>;
}

export function Select({
  label,
  helperText,
  error,
  options,
  id,
  className = "",
  selectClassName = "",
  children,
  ref,
  ...rest
}: SelectProps) {
  const autoId = useId();
  const selectId = id ?? `s-select-${autoId}`;
  const helperId = `${selectId}-helper`;
  const errorId = `${selectId}-error`;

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
        <label htmlFor={selectId} className="s-field__label">
          {label}
        </label>
      )}
      <div className="s-select-wrap">
        <select
          ref={ref}
          id={selectId}
          aria-invalid={error ? true : undefined}
          aria-describedby={describedBy || undefined}
          className={[
            "s-select",
            error ? "s-select--error" : "",
            selectClassName,
          ]
            .filter(Boolean)
            .join(" ")}
          {...rest}
        >
          {options
            ? options.map((opt) => (
                <option key={opt.value} value={opt.value} disabled={opt.disabled}>
                  {opt.label}
                </option>
              ))
            : children}
        </select>
        <span className="s-select__chevron" aria-hidden="true">
          <svg width="18" height="18" viewBox="0 0 24 24" fill="none">
            <path
              d="M6 9L12 15L18 9"
              stroke="currentColor"
              strokeWidth="2.2"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </span>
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
