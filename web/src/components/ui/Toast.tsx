import type { ReactNode } from "react";

export type ToastTone = "info" | "success" | "warning" | "error";

export interface ToastAction {
  label: string;
  onClick: () => void;
}

export interface ToastProps {
  tone?: ToastTone;
  title?: ReactNode;
  message: ReactNode;
  action?: ToastAction;
  onDismiss?: () => void;
  dismissLabel?: string;
  ariaLive?: "polite" | "assertive";
  className?: string;
}

export function Toast({
  tone = "info",
  title,
  message,
  action,
  onDismiss,
  dismissLabel = "Dismiss notification",
  ariaLive = "polite",
  className = "",
}: ToastProps) {
  return (
    <div
      role={tone === "error" ? "alert" : "status"}
      aria-live={ariaLive}
      className={`s-toast s-toast--${tone}${className ? ` ${className}` : ""}`}
    >
      <div className="s-toast__content">
        {title && <div className="s-toast__title">{title}</div>}
        <div className="s-toast__message">{message}</div>
      </div>
      {(action || onDismiss) && (
        <div className="s-toast__actions">
          {action && (
            <button type="button" className="s-toast__action" onClick={action.onClick}>
              {action.label}
            </button>
          )}
          {onDismiss && (
            <button
              type="button"
              className="s-toast__dismiss"
              aria-label={dismissLabel}
              onClick={onDismiss}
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
        </div>
      )}
    </div>
  );
}
