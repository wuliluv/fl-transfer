import { useEffect, useRef, useState } from "react";

/** Measures an element with ResizeObserver. Returns the ref and live size. */
export function useSize<T extends HTMLElement>() {
  const ref = useRef<T>(null);
  const [size, setSize] = useState({ width: 0, height: 0 });

  useEffect(() => {
    const el = ref.current;
    if (!el) return;
    // Do not attach expensive SVG filters to hundreds of offscreen inserts.
    // The displacement map is sized to the border box, including card padding.
    let timer = 0;
    let active = false;
    const read = () => {
      if (!active) return;
      let width = el.offsetWidth, height = el.offsetHeight;
      // A long library can be many screens high. Use the CSS frost fallback.
      if (width * height > 1_200_000 || height > 2400) width = height = 0;
      setSize(old => old.width === width && old.height === height ? old : { width, height });
    };
    const ro = new ResizeObserver(() => {
      window.clearTimeout(timer);
      timer = window.setTimeout(read, 85);
    });
    const io = new IntersectionObserver(([entry]) => {
      active = entry.isIntersecting;
      if (active) { read(); ro.observe(el); }
      else { ro.disconnect(); setSize({ width: 0, height: 0 }); }
    }, { rootMargin: "120px 0px" });
    io.observe(el);
    return () => { window.clearTimeout(timer); ro.disconnect(); io.disconnect(); };
  }, []);

  return { ref, ...size };
}
