/**
 * Displacement-map generation for the glass refraction effect.
 *
 * The map is a PNG whose Red channel encodes horizontal displacement and
 * Green channel encodes vertical displacement. 128 (≈0.5) is neutral. An SVG
 * `feDisplacementMap` reads it and samples the source at:
 *
 *     dx = scale * (R/255 - 0.5)
 *     dy = scale * (G/255 - 0.5)
 *
 * To make the rim behave like a lens, the displacement near each edge must
 * point INWARD (toward the centre) so the filter pulls interior content out to
 * the rim — the characteristic edge magnification of curved glass. The flat
 * interior stays neutral, so text under the middle of the glass is untouched
 * and remains selectable.
 *
 * The shape is a rounded rectangle described by the canonical 2D signed
 * distance function (Inigo Quilez). For a true SDF the gradient is the unit
 * outward normal, so the inward normal is simply its negation.
 */

export type DisplacementOptions = {
  /** CSS width of the glass element, in px. */
  width: number;
  /** CSS height of the glass element, in px. */
  height: number;
  /** Corner radius, in px. */
  radius: number;
  /** Width of the bevel band (inside the edge) that bends light, in px. */
  bevelDepth: number;
  /** Device pixel ratio for crispness. Default 1. */
  dpr?: number;
};

/** Signed distance to a rounded box centred at the origin. <0 inside. */
function sdRoundedBox(px: number, py: number, halfW: number, halfH: number, r: number): number {
  const qx = Math.abs(px) - halfW + r;
  const qy = Math.abs(py) - halfH + r;
  const outside = Math.hypot(Math.max(qx, 0), Math.max(qy, 0));
  const inside = Math.min(Math.max(qx, qy), 0);
  return inside + outside - r;
}

/** Ken Perlin's smootherstep: 6t⁵ − 15t⁴ + 10t³. */
function smootherstep(edge0: number, edge1: number, x: number): number {
  const t = Math.min(1, Math.max(0, (x - edge0) / (edge1 - edge0)));
  return t * t * t * (t * (t * 6 - 15) + 10);
}

/**
 * Compute the raw RGBA bytes of the displacement map. Pure and DOM-free so it
 * can be unit-tested without a canvas.
 */
export function computeDisplacementData(opts: DisplacementOptions): {
  data: Uint8ClampedArray<ArrayBuffer>;
  width: number;
  height: number;
} {
  const dpr = opts.dpr ?? 1;
  const W = Math.max(1, Math.round(opts.width * dpr));
  const H = Math.max(1, Math.round(opts.height * dpr));
  const halfW = W / 2;
  const halfH = H / 2;
  const r = Math.min(opts.radius * dpr, halfW, halfH);
  const bevel = Math.max(1, opts.bevelDepth * dpr);

  const data = new Uint8ClampedArray(new ArrayBuffer(W * H * 4));
  const EPS = 1; // px — SDF is smooth, central differences are accurate

  for (let y = 0; y < H; y++) {
    const py = y - halfH + 0.5;
    for (let x = 0; x < W; x++) {
      const px = x - halfW + 0.5;
      const i = (y * W + x) << 2;

      const d = sdRoundedBox(px, py, halfW, halfH, r);
      let nx = 0;
      let ny = 0;

      // Bend only inside the bevel band: d ∈ [-bevel, 0].
      if (d <= 0 && d >= -bevel) {
        const mag = smootherstep(-bevel, 0, d); // 0 deep inside → 1 at the rim
        // Outward normal = gradient of the SDF (central differences).
        const gx =
          sdRoundedBox(px + EPS, py, halfW, halfH, r) -
          sdRoundedBox(px - EPS, py, halfW, halfH, r);
        const gy =
          sdRoundedBox(px, py + EPS, halfW, halfH, r) -
          sdRoundedBox(px, py - EPS, halfW, halfH, r);
        const len = Math.hypot(gx, gy) || 1;
        nx = (-gx / len) * mag; // inward x
        ny = (-gy / len) * mag; // inward y
      }

      data[i] = 128 + Math.max(-1, Math.min(1, nx)) * 127; // R = x displacement
      data[i + 1] = 128 + Math.max(-1, Math.min(1, ny)) * 127; // G = y displacement
      data[i + 2] = 128; // B unused, neutral
      data[i + 3] = 255; // opaque
    }
  }

  return { data, width: W, height: H };
}

/** Render the displacement map to a PNG data URL (requires a DOM/canvas). */
export function generateDisplacementMap(opts: DisplacementOptions): string {
  const { data, width, height } = computeDisplacementData(opts);
  const canvas = document.createElement("canvas");
  canvas.width = width;
  canvas.height = height;
  const ctx = canvas.getContext("2d")!;
  ctx.putImageData(new ImageData(data, width, height), 0, 0);
  return canvas.toDataURL("image/png");
}
