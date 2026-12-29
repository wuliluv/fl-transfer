import { useEffect, useRef } from "react";
import { makeLens, type Pane } from "./lens";

/** Measure after layout changes. Scroll frames only read scrollTop and reuse the boxes. */
function attach(canvas: HTMLCanvasElement, root: HTMLElement, image: HTMLImageElement) {
  const lens = makeLens(canvas, image);
  if (!lens) return;
  let panes: Pane[] = [];
  let scroller: HTMLElement | null = null;
  let width = 0, height = 0, top = 0, bottom = 0;
  let dirty = true, frame = 0;
  const measure = () => {
    dirty = false;
    width = canvas.clientWidth;
    height = canvas.clientHeight;
    scroller = root.querySelector(".scroller");
    const clip = scroller?.getBoundingClientRect();
    top = clip?.top ?? 0;
    bottom = clip?.bottom ?? height;
    const offset = scroller?.scrollTop ?? 0;
    const fixed: Pane[] = [], scrolling: Pane[] = [];
    for (const el of root.querySelectorAll<HTMLElement>("[data-lens]")) {
      const rect = el.getBoundingClientRect();
      if (!rect.width || !rect.height) continue;
      const moving = !!scroller?.contains(el);
      (moving ? scrolling : fixed).push({
        x: rect.left, y: rect.top + (moving ? offset : 0), w: rect.width, h: rect.height,
        shape: el.dataset.lens!.split(" ").map(Number), moving,
      });
    }
    panes = fixed.concat(scrolling);
    // Observe layout containers, never individual cards.
    const next = new Set(root.querySelectorAll(".scroller,.grid,.tools,.library-list,.welcome-card,aside"));
    for (const node of observed) if (!next.has(node)) resize.unobserve(node);
    for (const node of next) if (!observed.has(node)) resize.observe(node);
    observed = next;
  };
  const paint = () => {
    frame = 0;
    if (dirty) measure();
    lens.paint(panes, width, height, scroller?.scrollTop ?? 0, top, bottom);
  };
  const request = () => { if (!frame) frame = requestAnimationFrame(paint); };
  const invalidate = () => { dirty = true; request(); };
  let observed = new Set<Element>();
  const resize = new ResizeObserver(invalidate);
  resize.observe(root);
  const mutations = new MutationObserver(records => {
    if (records.some(record => record.target instanceof Element &&
      record.target.matches(".app,.workspace,.scroller,.grid,.content,.tools,.content-head"))) invalidate();
  });
  mutations.observe(root, { childList: true, subtree: true });
  root.addEventListener("scroll", request, { capture: true, passive: true });
  window.addEventListener("resize", invalidate);
  request();
  return () => {
    cancelAnimationFrame(frame);
    mutations.disconnect();
    resize.disconnect();
    root.removeEventListener("scroll", request, true);
    window.removeEventListener("resize", invalidate);
    lens.dispose();
  };
}

export function Wallpaper() {
  const ref = useRef<HTMLCanvasElement>(null);
  useEffect(() => {
    const canvas = ref.current!;
    const root = canvas.closest<HTMLElement>(".app")!;
    const reduced = matchMedia("(prefers-reduced-transparency: reduce)");
    const image = new Image();
    let dispose: (() => void) | undefined;
    const start = () => {
      dispose?.();
      dispose = undefined;
      canvas.hidden = true;
      if (reduced.matches || !image.naturalWidth) return;
      dispose = attach(canvas, root, image);
      canvas.hidden = !dispose;
    };
    const lost = (event: Event) => {
      event.preventDefault();
      dispose?.();
      dispose = undefined;
      canvas.hidden = true;
    };
    canvas.addEventListener("webglcontextlost", lost);
    canvas.addEventListener("webglcontextrestored", start);
    reduced.addEventListener("change", start);
    image.onload = start;
    image.src = import.meta.env.BASE_URL + "tide.png";
    return () => {
      image.onload = null;
      reduced.removeEventListener("change", start);
      canvas.removeEventListener("webglcontextlost", lost);
      canvas.removeEventListener("webglcontextrestored", start);
      dispose?.();
    };
  }, []);
  return <div className="wallpaper" aria-hidden><canvas ref={ref}/></div>;
}
