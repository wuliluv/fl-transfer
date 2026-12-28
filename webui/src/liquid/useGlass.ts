import { useId, useMemo } from "react";
import { generateDisplacementMap } from "./displacement";
import { buildFilterSvg, type FilterOptions } from "./filter";

export type GlassParams = {
  width: number;
  height: number;
  radius: number;
  /** Bevel band that bends light. Default = radius. */
  bevelDepth?: number;
  /** Displacement strength in px. Default 60. */
  scale?: number;
  /** Chromatic aberration spread in px. Default 5. */
  aberration?: number;
  /** Frosting blur in px. Default 0. */
  frost?: number;
};

/** Tiny stable hash so the filter id changes only when its inputs change. */
function hash(s: string): string {
  let h = 0;
  for (let i = 0; i < s.length; i++) h = (Math.imul(31, h) + s.charCodeAt(i)) | 0;
  return (h >>> 0).toString(36);
}

// Cards in a row have identical geometry. Reuse the costly bitmap across
// them and retain a bounded set of sizes while resizing the window.
const maps = new Map<string, string>();
const canRender = typeof document !== "undefined";

/**
 * Generates the displacement map + SVG filter for a glass element and returns
 * a fresh `filterId` (and the SVG markup to inject) whenever any input changes.
 *
 * The fresh id is deliberate: Safari caches SVG filter output by id and will
 * keep serving a stale render if you mutate the map in place. A new id forces
 * a real rebuild.
 */
export function useGlass(params: GlassParams): { filterId: string; svg: string } {
  const base = useId().replace(/:/g, "");
  const {
    width,
    height,
    radius,
    bevelDepth = radius,
    scale = 60,
    aberration = 5,
    frost = 0,
  } = params;

  const mapUrl = useMemo(() => {
    if (!canRender || width <= 0 || height <= 0) return "";
    const dpr = Math.min(window.devicePixelRatio || 1, 1.5);
    const key = [width, height, radius, bevelDepth, dpr].join("/");
    const cached = maps.get(key);
    if (cached) return cached;
    const map = generateDisplacementMap({width, height, radius, bevelDepth, dpr});
    if (maps.size >= 32) maps.delete(maps.keys().next().value!);
    maps.set(key, map);
    return map;
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [width, height, radius, bevelDepth]);

  const filterId = useMemo(
    () => `glass-${base}-${hash(mapUrl)}-${scale}-${aberration}-${frost}`,
    [base, mapUrl, scale, aberration, frost],
  );

  const svg = useMemo(() => {
    if (!mapUrl) return "";
    const opts: FilterOptions = { id: filterId, mapUrl, width, height, scale, aberration, frost };
    return buildFilterSvg(opts);
  }, [filterId, mapUrl, width, height, scale, aberration, frost]);

  return { filterId, svg };
}
