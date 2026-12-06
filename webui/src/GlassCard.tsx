import { useEffect, useRef, useState } from "react";
import type { CSSProperties, ReactNode } from "react";
import LiquidGlass from "./components/LiquidGlass";

interface GlassCardProps {
  children: ReactNode;
  radius?: number;
  selected?: boolean;
  dim?: boolean;
  onClick?: (event: React.MouseEvent) => void;
  onDoubleClick?: () => void;
  onPointerDown?: (event: React.PointerEvent) => void;
  draggable?: boolean;
  onDragStart?: (event: React.DragEvent) => void;
  title?: string;
  style?: CSSProperties;
  className?: string;
}

/**
 * A pane of glass with the card content laid on top of it.
 *
 * The glass maps cost about a millisecond each to draw, so a project with 140 cards would block
 * the window for a moment if every card built one. Cards build theirs only when they come near
 * the viewport, and keep it afterwards.
 */
export default function GlassCard({
  children,
  radius = 14,
  selected,
  dim,
  onClick,
  onDoubleClick,
  onPointerDown,
  draggable,
  onDragStart,
  title,
  style,
  className,
}: GlassCardProps) {
  const ref = useRef<HTMLDivElement | null>(null);
  const [box, setBox] = useState({ w: 0, h: 0 });
  const [near, setNear] = useState(false);

  useEffect(() => {
    const node = ref.current;
    if (!node) return;
    let timer = 0;
    const judge = () => {
      const rect = node.getBoundingClientRect();
      setBox((was) =>
        Math.abs(was.w - rect.width) < 1 && Math.abs(was.h - rect.height) < 1
          ? was
          : { w: Math.round(rect.width), h: Math.round(rect.height) },
      );
    };
    const observer = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(judge, 120);
    });
    observer.observe(node);
    const near2 = new IntersectionObserver(
      (entries) => entries.forEach((entry) => entry.isIntersecting && setNear(true)),
      { rootMargin: "320px 0px" },
    );
    near2.observe(node);
    judge();
    return () => {
      window.clearTimeout(timer);
      observer.disconnect();
      near2.disconnect();
    };
  }, []);

  return (
    <div
      ref={ref}
      className={`card${selected ? " is-selected" : ""}${dim ? " is-dim" : ""}${className ? ` ${className}` : ""}`}
      style={{ borderRadius: radius, ...style }}
      onClick={onClick}
      onDoubleClick={onDoubleClick}
      onPointerDown={onPointerDown}
      draggable={draggable}
      onDragStart={onDragStart}
      title={title}
    >
      {near ? <LiquidGlass width={box.w} height={box.h} radius={radius} /> : null}
      <div className="card-body">{children}</div>
    </div>
  );
}
