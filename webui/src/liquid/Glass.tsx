import {
  forwardRef,
  useImperativeHandle,
  type ButtonHTMLAttributes,
  type CSSProperties,
  type HTMLAttributes,
  type ReactNode,
  type JSX,
} from "react";
import { useGlass } from "./useGlass";
import { useSize } from "./useSize";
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

/**
 * The foundational glass surface. It measures itself, generates a refraction
 * map matched to its size, and applies the displacement filter to whatever sits
 * behind it via `backdrop-filter`. Everything else in the kit is built on this.
 */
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
  const { ref, width, height } = useSize<HTMLDivElement>();
  useImperativeHandle(forwardedRef, () => ref.current as HTMLElement, [ref]);

  const { filterId, svg } = useGlass({
    width,
    height,
    radius,
    bevelDepth: bevelDepth ?? radius,
    scale,
    aberration,
    frost,
  });

  const Element = Tag as "div";
  const cssVars = {
    "--glass-radius": `${radius}px`,
    "--glass-tint": String(tint),
    backdropFilter: svg ? `saturate(1.2) url(#${filterId})` : undefined,
    WebkitBackdropFilter: svg ? `saturate(1.2) url(#${filterId})` : undefined,
  } as CSSProperties;

  return (
    <Element
      ref={ref as never}
      className={`glass ${className}`}
      style={{ ...cssVars, ...style }}
      {...rest}
    >
      {/* key forces a real DOM swap so Safari drops the cached filter render. */}
      {svg && <span className="glass-defs" key={filterId} aria-hidden dangerouslySetInnerHTML={{ __html: svg }} />}
      <span className="glass-tint" aria-hidden />
      <span className="glass-specular" aria-hidden />
      <span className="glass-content">{children}</span>
    </Element>
  );
});
