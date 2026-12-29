import { useId, useRef } from "react";
import type { KeyboardEvent, ReactNode } from "react";

export interface TabItem {
  id: string;
  label: ReactNode;
  icon?: ReactNode;
  badge?: ReactNode;
  disabled?: boolean;
  panel?: ReactNode;
}

export interface TabsProps {
  items: TabItem[];
  value: string;
  onChange: (id: string) => void;
  ariaLabel: string;
  variant?: "underline" | "pill";
  className?: string;
}

export function Tabs({
  items,
  value,
  onChange,
  ariaLabel,
  variant = "underline",
  className = "",
}: TabsProps) {
  const autoId = useId();
  const baseId = `s-tabs-${autoId}`;
  const tabRefs = useRef<Array<HTMLButtonElement | null>>([]);

  const handleKeyDown = (e: KeyboardEvent<HTMLDivElement>) => {
    const enabledIndices = items
      .map((item, idx) => (!item.disabled ? idx : -1))
      .filter((idx) => idx >= 0);
    if (enabledIndices.length === 0) return;

    const currentIdx = items.findIndex((i) => i.id === value);
    const pos = enabledIndices.indexOf(currentIdx);
    let targetIdx: number | null = null;

    if (e.key === "ArrowRight") {
      targetIdx = enabledIndices[(pos + 1) % enabledIndices.length];
    } else if (e.key === "ArrowLeft") {
      targetIdx = enabledIndices[(pos - 1 + enabledIndices.length) % enabledIndices.length];
    } else if (e.key === "Home") {
      targetIdx = enabledIndices[0];
    } else if (e.key === "End") {
      targetIdx = enabledIndices[enabledIndices.length - 1];
    }

    if (targetIdx === null) return;
    e.preventDefault();
    const targetItem = items[targetIdx];
    onChange(targetItem.id);
    tabRefs.current[targetIdx]?.focus();
  };

  const activeItem = items.find((i) => i.id === value);

  return (
    <div className={`s-tabs${className ? ` ${className}` : ""}`}>
      <div
        role="tablist"
        aria-label={ariaLabel}
        className={`s-tabs__list s-tabs__list--${variant}`}
        onKeyDown={handleKeyDown}
      >
        {items.map((item, idx) => {
          const isSelected = item.id === value;
          const tabId = `${baseId}-tab-${item.id}`;
          const panelId = `${baseId}-panel-${item.id}`;
          return (
            <button
              key={item.id}
              ref={(el) => {
                tabRefs.current[idx] = el;
              }}
              id={tabId}
              type="button"
              role="tab"
              aria-selected={isSelected}
              aria-controls={item.panel !== undefined ? panelId : undefined}
              tabIndex={isSelected ? 0 : -1}
              disabled={item.disabled}
              className="s-tabs__tab"
              onClick={() => {
                if (!item.disabled) {
                  onChange(item.id);
                }
              }}
            >
              {item.icon && (
                <span className="s-btn__icon" aria-hidden="true">
                  {item.icon}
                </span>
              )}
              <span>{item.label}</span>
              {item.badge !== undefined && (
                <span className="s-tabs__badge tabular-nums">{item.badge}</span>
              )}
            </button>
          );
        })}
      </div>

      {activeItem && activeItem.panel !== undefined && (
        <div
          id={`${baseId}-panel-${activeItem.id}`}
          role="tabpanel"
          aria-labelledby={`${baseId}-tab-${activeItem.id}`}
          tabIndex={0}
        >
          {activeItem.panel}
        </div>
      )}
    </div>
  );
}
