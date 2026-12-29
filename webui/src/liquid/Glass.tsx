import {
  forwardRef,
  type ButtonHTMLAttributes,
  type CSSProperties,
  type HTMLAttributes,
  type ReactNode,
  type JSX,
} from "react";
import "./styles.css";

export type GlassProps = {
  children?: ReactNode;
  className?: string;
  style?: CSSProperties;
  /** Corner radius in px. Default 28. */
  radius?: number;
  /** Bevel band that bends light. Default = radius. */
  bevelDepth?: number;
  /** Displacement strength in px. Default 60. */
  scale?: number;
  /** Chromatic aberration spread in px. Default 5. */
  aberration?: number;
  /** Frosting blur in px. Default 0. */
  frost?: number;
  /** White tint alpha 0–1. Default 0.1. */
  tint?: number;
  /** Render as a different element. Default "div". */
  as?: keyof JSX.IntrinsicElements;
} & Omit<HTMLAttributes<HTMLElement>, "style"> &
  Pick<ButtonHTMLAttributes<HTMLButtonElement>, "disabled" | "type">;

/** Shared backdrop draws the rim. WebView composites the native frost and DOM content. */
export const Glass = forwardRef<HTMLElement, GlassProps>(function Glass(
  {
    children,
    className = "",
    style,
    radius = 28,
    bevelDepth,
    scale = 60,
    aberration = 5,
    frost = 0,
    tint = 0.1,
    as: Tag = "div",
    ...rest
  },
  forwardedRef,
) {
  const Element = Tag as "div";
  const cssVars = {
    "--glass-radius": `${radius}px`,
    "--glass-tint": String(tint),
    "--glass-frost": `${frost}px`,
  } as CSSProperties;

  return (
    <Element
      ref={forwardedRef as React.Ref<HTMLDivElement>}
      data-lens={[radius, bevelDepth ?? radius, scale, aberration].join(" ")}
      className={`glass ${className}`}
      style={{ ...cssVars, ...style }}
      {...rest}
    >
      <span className="glass-tint" aria-hidden />
      <span className="glass-specular" aria-hidden />
      <span className="glass-content">{children}</span>
    </Element>
  );
});
