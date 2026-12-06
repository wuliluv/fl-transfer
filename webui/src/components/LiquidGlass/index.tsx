import { memo, useEffect, useMemo, useState } from "react";
import type { CSSProperties } from "react";
import "./index.css";

interface LiquidGlassProps {
  width: number;
  height: number;
  /** Corner radius in CSS pixels. */
  radius?: number;
  /** How far the rim bends the backdrop, in CSS pixels. */
  bend?: number;
  /** Frosting on top of the bend. 0 = clear glass, 8 = frosted. */
  blur?: number;
  className?: string;
  style?: CSSProperties;
}

const clamp = (v: number, lo: number, hi: number) => Math.min(hi, Math.max(lo, v));

/** Signed distance to a rounded rectangle: negative inside, zero on the border. */
function sdf(px: number, py: number, hw: number, hh: number, r: number): number {
  const qx = Math.abs(px) - hw + r;
  const qy = Math.abs(py) - hh + r;
  return Math.min(Math.max(qx, qy), 0) + Math.hypot(Math.max(qx, 0), Math.max(qy, 0)) - r;
}

interface Made {
  url: string;
  scale: number;
  rim: string;
}

const made = new Map<string, Made>();

/** Chromium ignores `url(#filter)` inside backdrop-filter; Safari honours it. */
const bendsBackdrop = (() => {
  if (typeof CSS === "undefined" || !CSS.supports) return false;
  return CSS.supports("backdrop-filter", "url(#a)") || CSS.supports("-webkit-backdrop-filter", "url(#a)");
})();

/**
 * Two maps, sized in device pixels of the CSS box:
 *  - displacement (R = x shift, G = y shift, 0.5 = still) for the SVG filter;
 *  - rim (white highlights, warm/cool fringes and an inner shadow) drawn on top, so the
 *    card still reads as glass where backdrop-filter cannot bend anything.
 */
function build(width: number, height: number, radius: number, bend: number): Made | null {
  const w = Math.max(2, Math.round(width));
  const h = Math.max(2, Math.round(height));
  const r = clamp(radius, 0, Math.floor(Math.min(w, h) / 2));
  const key = `${w}x${h}r${r}b${bend}`;
  const seen = made.get(key);
  if (seen) return seen;

  const hw = w / 2;
  const hh = h / 2;
  const shift = Math.max(1, bend);
  const band = Math.max(1.5, Math.min(shift * 1.8, Math.min(w, h) * 0.32));

  const disp = new Uint8ClampedArray(w * h * 4);
  const rim = new Uint8ClampedArray(w * h * 4);
  const dxs = new Float32Array(w * h);
  const dys = new Float32Array(w * h);
  let maxShift = 0;

  for (let y = 0; y < h; y++) {
    for (let x = 0; x < w; x++) {
      const px = x + 0.5 - hw;
      const py = y + 0.5 - hh;
      const d = sdf(px, py, hw, hh, r);
      const len = Math.hypot(px, py) || 1;
      const nx = px / len;
      const ny = py / len;

      // bend: strongest at the border, gone a full band inside
      const t = clamp(d / band, 0, 1);
      const ease = 1 - t * t * (3 - 2 * t);
      const i = y * w + x;
      const push = ease * ease * shift;
      dxs[i] = -nx * push;
      dys[i] = -ny * push;
      maxShift = Math.max(maxShift, Math.abs(dxs[i]), Math.abs(dys[i]));

      // rim: a bright hairline on the border, a dark lip just inside it
      if (d > 1.8) continue;
      const edge = Math.exp(-Math.pow(d / 1.1, 2));
      const lip = Math.exp(-Math.pow((d + 3.4) / 2.6, 2));
      const chroma = Math.exp(-Math.pow((d + 1.1) / 2.2, 2));
      // warm on the right and bottom, cool on the left and top
      const warm = clamp(nx * 0.75 + ny * 0.45 + 0.5, 0, 1);
      const warmC = [255, 196, 132];
      const coolC = [150, 205, 255];
      let a = edge * 0.72 + lip * 0.22;
      let cr = 255;
      let cg = 255;
      let cb = 255;
      if (chroma > 0.02) {
        const k = chroma * 0.26;
        cr = 255 * (1 - k) + (warmC[0] * warm + coolC[0] * (1 - warm)) * k;
        cg = 255 * (1 - k) + (warmC[1] * warm + coolC[1] * (1 - warm)) * k;
        cb = 255 * (1 - k) + (warmC[2] * warm + coolC[2] * (1 - warm)) * k;
        a = Math.max(a, k * 0.9);
      }
      rim[i * 4] = Math.round(clamp(cr, 0, 255));
      rim[i * 4 + 1] = Math.round(clamp(cg, 0, 255));
      rim[i * 4 + 2] = Math.round(clamp(cb, 0, 255));
      rim[i * 4 + 3] = Math.round(clamp(a, 0, 1) * 255);
    }
  }

  const norm = Math.max(1, maxShift);
  for (let i = 0; i < w * h; i++) {
    disp[i * 4] = Math.round(clamp(dxs[i] / norm + 0.5, 0, 1) * 255);
    disp[i * 4 + 1] = Math.round(clamp(dys[i] / norm + 0.5, 0, 1) * 255);
    disp[i * 4 + 3] = 255;
  }

  const paint = (data: Uint8ClampedArray) => {
    const canvas = document.createElement("canvas");
    canvas.width = w;
    canvas.height = h;
    const ctx = canvas.getContext("2d");
    if (!ctx) return "";
    ctx.putImageData(new ImageData(data, w, h), 0, 0);
    return canvas.toDataURL();
  };

  const out: Made = { url: paint(disp), scale: norm, rim: paint(rim) };
  if (made.size > 96) made.clear();
  made.set(key, out);
  return out;
}

let seq = 0;

const LiquidGlass = memo(function LiquidGlass({
  width,
  height,
  radius = 14,
  bend = 9,
  blur = 5,
  className,
  style,
}: LiquidGlassProps) {
  const id = useMemo(() => `lg${++seq}`, []);
  const [map, setMap] = useState<Made | null>(null);

  useEffect(() => {
    setMap(width >= 2 && height >= 2 ? build(width, height, radius, bend) : null);
  }, [width, height, radius, bend]);

  const filterId = `${id}-bend`;
  const mapId = `${id}-map`;
  const bendable = bendsBackdrop && map;

  return (
    <>
      {bendable ? (
        <svg width="0" height="0" className="liquid-glass-defs" aria-hidden="true">
          <defs>
            <filter id={filterId} filterUnits="userSpaceOnUse" x="0" y="0" width={width} height={height} colorInterpolationFilters="sRGB">
              <feImage href={map.url} x="0" y="0" width={width} height={height} result={mapId} preserveAspectRatio="none" />
              <feDisplacementMap in="SourceGraphic" in2={mapId} scale={map.scale} xChannelSelector="R" yChannelSelector="G" />
            </filter>
          </defs>
        </svg>
      ) : null}
      <div
        className={`liquid-glass${className ? ` ${className}` : ""}`}
        style={{
          borderRadius: radius,
          backdropFilter: bendable
            ? `url(#${filterId}) blur(${blur * 0.15}px) saturate(1.3) brightness(1.06)`
            : `blur(${blur}px) saturate(1.35) brightness(1.08) contrast(1.04)`,
          WebkitBackdropFilter: bendable ? `url(#${filterId})` : `blur(${blur}px) saturate(1.35)`,
          ...style,
        }}
      />
      {map ? (
        <img className="liquid-glass-rim" src={map.rim} alt="" draggable={false} style={{ borderRadius: radius }} />
      ) : null}
    </>
  );
});

export default LiquidGlass;
