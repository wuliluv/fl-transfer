import { memo, useEffect, useRef, useState } from "react";
import type { CSSProperties, PointerEvent as ReactPointerEvent } from "react";
import type { Bridge } from "./api";
import Icon from "./Icon";
import { Glass } from "./liquid/Glass";
import NoteStrip from "./NoteStrip";
import WaveStrip from "./WaveStrip";
import type { ClipView, InsertView, SendResult } from "./types";

const palette = ["#c6ed8c", "#91c8ff", "#c0a0f8", "#ffb780", "#80dfc9", "#f6a0bf", "#ebd078"];
const tint = (c: ClipView["color"] | undefined, index: number) => {
  if (!c || Math.max(...c) - Math.min(...c) < 22) return palette[index % palette.length];
  const high = Math.max(...c);
  return "rgb(" + c.map(v => Math.round(84 + 161 * v / high)).join(" ") + ")";
};
const style = (color: string) => ({ "--tint": color } as CSSProperties);
const two = (v: number) => String(v).padStart(2, "0");
const failed = (error: unknown): SendResult => ({ ok: false, error: String(error) });
export type Preview = { x: number; y: number; color: string; name: string };
type Drop = (result: SendResult) => void;

/** Start exactly once, after real travel. A mouse click never creates a preset. */
export const InsertCard = memo(function InsertCard({ item, api, source, disabled, report, reveal }: {
  item: InsertView; api: Bridge; source: string; disabled: boolean; report: Drop; reveal: (number: number) => void;
}) {
  const press = useRef<{ x: number; y: number; id: number } | null>(null);
  const [pulling, setPulling] = useState(false);
  const number = item.number;
  const color = number === 0 ? "#eaca88" : tint(item.color, number);
  const active = new Set(item.slots.map(s => s.index));
  const move = (event: ReactPointerEvent<HTMLDivElement>) => {
    const start = press.current;
    if (!start || start.id !== event.pointerId || !(event.buttons & 1)) return;
    if (Math.hypot(event.clientX - start.x, event.clientY - start.y) < 5) return;
    press.current = null;
    event.currentTarget.releasePointerCapture(start.id);
    setPulling(true);
    api.drag_insert(number, source).catch(failed).then(report).finally(() => setPulling(false));
  };
  return <Glass as="article" radius={23} scale={37} bevelDepth={14} aberration={3} frost={2.7} tint={0.055}
      data-insert={number} className={"insert" + (pulling ? " pulling" : "")} style={style(color)}>
    <div className="preset" onPointerDown={e => {
      if (disabled || pulling || e.button !== 0 || !e.isPrimary || e.pointerType === "touch") return;
      e.currentTarget.setPointerCapture(e.pointerId);
      press.current = { x: e.clientX, y: e.clientY, id: e.pointerId };
    }} onPointerMove={move} onLostPointerCapture={() => { press.current = null; }}
      title={"按住拖到 FL 混音台的目标轨道 · " + item.label}>
      <div className="insert-head">
        <span className="track-number">{number === 0 ? "M" : two(number)}</span>
        <strong className="ellipsis">{item.label}</strong>
        <Icon name="drag" size={19}/>
      </div>
      <div className="slots">
        {item.slots.length ? item.slots.map((s, i) =>
          <div className="slot" key={i} title={s.label + (s.plugin && s.plugin !== s.label ? " · " + s.plugin : "")}>
            <small>{two(s.index + 1)}</small>
            <span className="ellipsis">{s.label}</span>
            {s.plugin && s.label !== s.plugin && <span className="plugin-name ellipsis">{s.plugin}</span>}
          </div>) : <span className="no-fx">无效果器</span>}
      </div>
      <div className="insert-foot">
        <div className="occupancy" title="效果槽占用情况">
          {Array.from({ length: 10 }, (_, i) => <i key={i} className={active.has(i) ? "used" : ""}/>)}
        </div>
        <span>{item.channels} 个通道</span>
      </div>
    </div>
    <button className="icon-btn locate" disabled={disabled || pulling} onClick={() => reveal(number)}
      title="在文件夹中定位 .fst" aria-label={"定位 " + item.label + " 的预设文件"}><Icon name="folder" size={16}/></button>
  </Glass>;
});

/** Channel and Pattern drags still use the receiving project's channel count. */
function useClipDrag(api: Bridge, clip: ClipView, color: string, report: Drop, preview: (p: Preview | null) => void) {
  const cleanup = useRef<(() => void) | null>(null);
  const moved = useRef(false);
  useEffect(() => () => cleanup.current?.(), []);
  return {
    moved,
    down(e: ReactPointerEvent<HTMLButtonElement>) {
      if (e.button !== 0 || !e.isPrimary || !clip.enabled || e.pointerType === "touch") return;
      cleanup.current?.();
      const x = e.clientX, y = e.clientY, id = e.pointerId, element = e.currentTarget;
      element.setPointerCapture(id);
      moved.current = false;
      let stopped = false;
      let timer = 0;
      const start = api.drag_begin(clip.key);
      function move(event: PointerEvent) {
        if (event.pointerId !== id || !(event.buttons & 1)) return;
        if (Math.hypot(event.clientX - x, event.clientY - y) > 7) moved.current = true;
        if (moved.current) preview({ x: event.clientX, y: event.clientY, color, name: clip.name });
      }
      function stop(cancel = true) {
        if (stopped) return;
        stopped = true;
        cleanup.current = null;
        window.clearTimeout(timer);
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", release);
        window.removeEventListener("pointercancel", cancelGesture);
        window.removeEventListener("keydown", escape);
        window.removeEventListener("blur", hide);
        preview(null);
        if (cancel) void start.then(() => api.drag_cancel()).catch(() => {});
      }
      function hide() { preview(null); }
      function cancelGesture() { stop(); }
      function escape(event: KeyboardEvent) { if (event.key === "Escape") stop(); }
      function release(event: PointerEvent) {
        if (event.pointerId !== id) return;
        hide();
        if (!moved.current || (event.clientX >= 0 && event.clientY >= 0 &&
          event.clientX < window.innerWidth && event.clientY < window.innerHeight)) stop();
      }
      const poll = async () => {
        if (stopped) return;
        const result = await api.drag_result().catch(failed);
        if (stopped) return;
        if (typeof result.ok === "boolean") { stop(false); report(result); }
        else timer = window.setTimeout(poll, 125);
      };
      cleanup.current = cancelGesture;
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", release);
      window.addEventListener("pointercancel", cancelGesture);
      window.addEventListener("keydown", escape);
      window.addEventListener("blur", hide);
      start.catch(failed).then(result => {
        if (stopped) return;
        if (!result.ok) { stop(false); report(result); }
        else timer = window.setTimeout(poll, 130);
      });
    },
  };
}

// Only request waveforms and allocate thumbnail canvases near the viewport.
// Once a preview has loaded, keep it ready when scrolling back.
const waiting = new WeakMap<Element, () => void>();
const nearby = new IntersectionObserver(entries => {
  for (const entry of entries) if (entry.isIntersecting) {
    nearby.unobserve(entry.target);
    waiting.get(entry.target)?.();
    waiting.delete(entry.target);
  }
}, { rootMargin: "340px 0px" });

const Figure = memo(function Figure({ clip, api, color }: { clip: ClipView; api: Bridge; color: string }) {
  const ref = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const audio = clip.kind === "audio";
  const preview = !!clip.notes.length || (audio && !!clip.sample);
  useEffect(() => {
    if (!preview || ready) return;
    const element = ref.current!;
    waiting.set(element, () => setReady(true));
    nearby.observe(element);
    return () => { nearby.unobserve(element); waiting.delete(element); };
  }, [preview, ready]);
  return <div className="figure" ref={ref}>
    {!preview ? <span className="placeholder ellipsis">{audio ? "未找到采样" : clip.detail}</span> :
      ready && (clip.notes.length ?
        <NoteStrip clip={clip} ink={color}/> :
        <WaveStrip api={api} sample={clip.sample} ink={color}/>)}
  </div>;
});

export const ClipCard = memo(function ClipCard({ clip, api, disabled, selected, select, star, report, preview }: {
  clip: ClipView; api: Bridge; selected: boolean; disabled: boolean;
  select: (key: string, multiple: boolean) => void; star: (key: string) => void; report: Drop; preview: (p: Preview | null) => void;
}) {
  const isPattern = clip.kind === "pattern";
  const isAudio = clip.kind === "audio";
  const color = tint(clip.color, isPattern ? parseInt(clip.key.slice(1)) || 0 : isAudio ? 4 : clip.automation ? 3 : 2);
  const drag = useClipDrag(api, clip, color, report, preview);
  const icon = isPattern ? "notes" : isAudio ? "wave" : clip.automation ? "automation" : "plugin";
  const detail = clip.sampleName || clip.detail;
  const label = isPattern ? "Pattern" : isAudio ? clip.detail : clip.automation ? "自动化" : "通道";
  return <Glass as="article" radius={23} scale={36} bevelDepth={13} aberration={3} frost={3} tint={0.055}
      className={"clip" + (selected ? " selected" : "") + (!clip.enabled ? " muted" : "")}
      data-key={clip.key} style={style(color)}>
    <button className="clip-select" aria-pressed={selected} disabled={disabled || !clip.enabled}
      title={clip.enabled ? clip.name + " · " + detail : clip.whyNot}
      onPointerDown={drag.down} onClick={e => { if (!e.detail || !drag.moved.current) select(clip.key, e.ctrlKey || e.shiftKey || e.metaKey); }}>
      <div className="clip-head">
        <Icon name={icon} size={16}/><span className="ellipsis">{clip.name}</span>
      </div>
      <Figure clip={clip} api={api} color={color}/>
      <div className="clip-foot">
        <span>{label}</span>
        <span className="ellipsis">{isPattern || isAudio ? detail : clip.key.slice(1).padStart(2, "0")}</span>
      </div>
    </button>
    <button className={"icon-btn star" + (clip.starred ? " starred" : "")} disabled={disabled}
      title={clip.starred ? "取消收藏" : "收藏"} onClick={() => star(clip.key)}><Icon name="star" filled={clip.starred} size={16}/></button>
  </Glass>;
});
