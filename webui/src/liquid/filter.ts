/**
 * Builds the SVG filter that turns a displacement map into real refraction.
 *
 * Three `feDisplacementMap` passes run at slightly different scales — one per
 * colour channel — and recombine with `screen` blends. The per-channel scale
 * spread is what produces chromatic aberration: a faint rainbow fringe along
 * the rim, exactly like light dispersing through the edge of real glass.
 */

export type FilterOptions = {
  /** Unique filter id. Mint a fresh one whenever the map changes (Safari cache). */
  id: string;
  /** Displacement-map data URL from `generateDisplacementMap`. */
  mapUrl: string;
  /** Glass width in px. */
  width: number;
  /** Glass height in px. */
  height: number;
  /** Base displacement strength in px. */
  scale: number;
  /** Per-channel scale spread (chromatic aberration) in px. */
  aberration: number;
  /** Frosting blur applied after refraction, in px. */
  frost: number;
};

/** Returns the inner `<filter>…</filter>` markup (no wrapping <svg>). */
export function buildFilterMarkup(opts: FilterOptions): string {
  const { id, mapUrl, width, height, scale, aberration, frost } = opts;
  // Red bends most, blue least — the visible red-outer / blue-inner fringe.
  const sR = scale + aberration;
  const sG = scale;
  const sB = scale - aberration;

  // Pad the filter region by the max displacement so edge pixels aren't clipped.
  const pad = Math.ceil(sR + 4);
  const px = ((pad / Math.max(1, width)) * 100).toFixed(3);
  const py = ((pad / Math.max(1, height)) * 100).toFixed(3);
  const w = (100 + 2 * Number(px)).toFixed(3);
  const h = (100 + 2 * Number(py)).toFixed(3);

  return `<filter id="${id}" color-interpolation-filters="sRGB" x="-${px}%" y="-${py}%" width="${w}%" height="${h}%">
  <feImage href="${mapUrl}" x="0" y="0" width="${width}" height="${height}" result="map" preserveAspectRatio="none"/>
  <feDisplacementMap in="SourceGraphic" in2="map" scale="${sR}" xChannelSelector="R" yChannelSelector="G" result="dispR"/>
  <feColorMatrix in="dispR" type="matrix" values="1 0 0 0 0  0 0 0 0 0  0 0 0 0 0  0 0 0 1 0" result="red"/>
  <feDisplacementMap in="SourceGraphic" in2="map" scale="${sG}" xChannelSelector="R" yChannelSelector="G" result="dispG"/>
  <feColorMatrix in="dispG" type="matrix" values="0 0 0 0 0  0 1 0 0 0  0 0 0 0 0  0 0 0 1 0" result="green"/>
  <feDisplacementMap in="SourceGraphic" in2="map" scale="${sB}" xChannelSelector="R" yChannelSelector="G" result="dispB"/>
  <feColorMatrix in="dispB" type="matrix" values="0 0 0 0 0  0 0 0 0 0  0 0 1 0 0  0 0 0 1 0" result="blue"/>
  <feBlend in="red" in2="green" mode="screen" result="rg"/>
  <feBlend in="rg" in2="blue" mode="screen" result="rgb"/>
  <feGaussianBlur in="rgb" stdDeviation="${frost}"/>
</filter>`;
}

/** Full standalone `<svg>` wrapper for injecting the filter into the document. */
export function buildFilterSvg(opts: FilterOptions): string {
  return `<svg width="0" height="0" aria-hidden="true" style="position:absolute;width:0;height:0;overflow:hidden">${buildFilterMarkup(
    opts,
  )}</svg>`;
}
