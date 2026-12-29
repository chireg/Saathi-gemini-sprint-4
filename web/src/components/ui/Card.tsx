import type { HTMLAttributes, ReactNode, Ref } from "react";

export type CardVariant = "default" | "elevated" | "glass" | "privacy" | "subtle";
export type CardPadding = "none" | "sm" | "md" | "lg";
export type CardRadius = "lg" | "xl";

export interface CardProps extends HTMLAttributes<HTMLElement> {
  variant?: CardVariant;
  padding?: CardPadding;
  radius?: CardRadius;
  interactive?: boolean;
  as?: "div" | "section" | "article" | "aside";
  children?: ReactNode;
  ref?: Ref<HTMLDivElement>;
}

export function Card({
  variant = "default",
  padding = "md",
  radius = "lg",
  interactive = false,
  as: Tag = "div",
  className = "",
  children,
  ref,
  ...rest
}: CardProps) {
  const classes = [
    "s-card",
    `s-card--${variant}`,
    `s-card--pad-${padding}`,
    `s-card--radius-${radius}`,
    interactive ? "s-card--interactive" : "",
    className,
  ]
    .filter(Boolean)
    .join(" ");

  return (
    <Tag ref={ref as Ref<never>} className={classes} {...rest}>
      {children}
    </Tag>
  );
}
