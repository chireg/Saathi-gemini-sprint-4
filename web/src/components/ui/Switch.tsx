import { useId } from "react";
import type { ReactNode } from "react";

export interface SwitchProps {
  checked: boolean;
  onChange: (checked: boolean) => void;
  label?: ReactNode;
  description?: ReactNode;
  ariaLabel?: string;
  disabled?: boolean;
  id?: string;
  className?: string;
}

export function Switch({
  checked,
  onChange,
  label,
  description,
  ariaLabel,
  disabled = false,
  id,
  className = "",
}: SwitchProps) {
  const autoId = useId();
  const switchId = id ?? `s-switch-${autoId}`;
  const labelId = `${switchId}-label`;
  const descId = `${switchId}-desc`;

  const toggle = () => {
    if (disabled) return;
    onChange(!checked);
  };

  const control = (
    <button
      id={switchId}
      type="button"
      role="switch"
      aria-checked={checked}
      aria-label={ariaLabel ?? (label ? undefined : "Toggle")}
      aria-labelledby={!ariaLabel && label ? labelId : undefined}
      aria-describedby={description ? descId : undefined}
      disabled={disabled}
      className="s-switch"
      onClick={(e) => {
        e.stopPropagation();
        toggle();
      }}
    >
      <span className="s-switch__thumb" aria-hidden="true" />
    </button>
  );

  if (!label && !description) {
    return control;
  }

  return (
    <div
      className={`s-switch-row${disabled ? " s-switch-row--disabled" : ""}${className ? ` ${className}` : ""}`}
      onClick={toggle}
    >
      <div className="s-switch-row__text">
        {label && (
          <span id={labelId} className="s-switch-row__label">
            {label}
          </span>
        )}
        {description && (
          <span id={descId} className="s-switch-row__desc">
            {description}
          </span>
        )}
      </div>
      {control}
    </div>
  );
}
