import type { ButtonHTMLAttributes, ReactNode, Ref } from "react";

export type ButtonVariant = "primary" | "secondary" | "tertiary" | "tonal" | "destructive";
export type ButtonSize = "sm" | "md" | "lg";

export interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: ButtonVariant;
  size?: ButtonSize;
  loading?: boolean;
  leftIcon?: ReactNode;
  rightIcon?: ReactNode;
  fullWidth?: boolean;
  ref?: Ref<HTMLButtonElement>;
}

export function Button({
  variant = "primary",
  size = "md",
  loading = false,
  leftIcon,
  rightIcon,
  fullWidth = false,
  disabled = false,
  type = "button",
  className = "",
  children,
  ref,
  ...rest
}: ButtonProps) {
  const isDisabled = disabled || loading;
  const classes = [
    "s-btn",
    `s-btn--${variant}`,
    `s-btn--${size}`,
    fullWidth ? "s-btn--full" : "",
    loading ? "s-btn--loading" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <button
      ref={ref}
      type={type}
      className={classes}
      disabled={isDisabled}
      aria-busy={loading || undefined}
      {...rest}
    >
      {loading ? (
        <span className="s-btn__spinner" aria-hidden="true" />
      ) : (
        leftIcon && (
          <span className="s-btn__icon" aria-hidden="true">
            {leftIcon}
          </span>
        )
      )}
      <span className="s-btn__label">{children}</span>
      {!loading && rightIcon && (
        <span className="s-btn__icon" aria-hidden="true">
          {rightIcon}
        </span>
      )}
    </button>
  );
}
