import { memo, useEffect, useRef, useState } from "react";
import { createPortal } from "react-dom";
import type { CSSProperties, PointerEvent as ReactPointerEvent } from "react";
import type { Bridge } from "./api";
import Icon from "./Icon";
import { Glass } from "./liquid/Glass";
import AutomationStrip from "./AutomationStrip";
import NoteStrip from "./NoteStrip";
import WaveStrip from "./WaveStrip";
import type { ClipView, FavoriteView, InsertView, RouteGroup, SendResult } from "./types";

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
export const InsertCard = memo(function InsertCard({ item, api, source, disabled, report, reveal, star, routes }: {
  star: (key: string) => void; routes: (key: string, n: number) => void;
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
        <span className="star-space"/>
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
    <button className={"icon-btn star" + (item.starred ? " starred" : "")} disabled={disabled || pulling}
      title={item.starred ? "取消收藏单轨" : "收藏单轨预设"} aria-pressed={!!item.starred}
      onClick={() => star("i" + number)}><Icon name="star" filled={item.starred} size={16}/></button>
    {item.routeKey && <button className="route-chip" disabled={disabled || pulling}
      title="查看自动提取的路由组合" onClick={() => routes(item.routeKey!, number)}><Icon name="link" size={14}/>路由</button>}
    <button className="icon-btn locate" disabled={disabled || pulling} onClick={() => reveal(number)}
      title="在文件夹中定位 .fst" aria-label={"定位 " + item.label + " 的预设文件"}><Icon name="folder" size={16}/></button>
  </Glass>;
});

// Start AppKit or OLE while the original press is still held.
function useNativeDrag(drag: (alternate: boolean) => Promise<SendResult>, report: Drop) {
  const press = useRef<{ id: number; x: number; y: number; alternate: boolean } | null>(null);
  const moved = useRef(false);
  const busy = useRef(false);
  return {
    moved,
    bind: {
      onPointerDown(e: ReactPointerEvent<HTMLElement>) {
        if (e.button !== 0 || !e.isPrimary || e.pointerType === "touch" || busy.current) return;
        moved.current = false;
        e.currentTarget.setPointerCapture(e.pointerId);
        press.current = { id: e.pointerId, x: e.clientX, y: e.clientY, alternate: e.altKey };
      },
      onPointerMove(e: ReactPointerEvent<HTMLElement>) {
        const first = press.current;
        if (!first || first.id !== e.pointerId || !(e.buttons & 1)) return;
        if (Math.hypot(e.clientX - first.x, e.clientY - first.y) < 5) return;
        moved.current = busy.current = true;
        press.current = null;
        e.currentTarget.releasePointerCapture(first.id);
        const element = e.currentTarget;
        element.classList.add("native-pulling");
        drag(first.alternate).catch(failed).then(report).finally(() => {
          element.classList.remove("native-pulling");
          busy.current = false;
        });
      },
      onLostPointerCapture() { press.current = null; },
    },
  };
}

let gesture = 0;

// The Windows host watches the physical mouse release, including outside WebView2.
// Each gesture owns one request, so a late result cannot complete the next gesture.
function useClipDrag(api: Bridge, source: string, clip: ClipView, color: string, report: Drop,
                     preview: (p: Preview | null) => void) {
  const cleanup = useRef<(() => void) | null>(null);
  const moved = useRef(false);
  useEffect(() => () => cleanup.current?.(), [source]);
  return {
    moved,
    down(e: ReactPointerEvent<HTMLButtonElement>) {
      if (e.button !== 0 || !e.isPrimary || !clip.enabled || e.pointerType === "touch") return;
      cleanup.current?.();
      const x = e.clientX, y = e.clientY, id = e.pointerId, token = String(++gesture);
      e.currentTarget.setPointerCapture(id);
      moved.current = false;
      let done = false;
      function move(event: PointerEvent) {
        if (event.pointerId !== id || !(event.buttons & 1)) return;
        if (!moved.current) {
          if (Math.hypot(event.clientX - x, event.clientY - y) < 7) return;
          moved.current = true;
          api.drag_begin(clip.key, source, token).catch(failed).then(result => {
            if (!done) { finish(false); report(result); }
          });
        }
        preview({ x: event.clientX, y: event.clientY, color, name: clip.name });
      }
      function finish(cancel: boolean) {
        if (done) return;
        done = true;
        cleanup.current = null;
        window.removeEventListener("pointermove", move);
        window.removeEventListener("pointerup", release);
        window.removeEventListener("pointercancel", cancelPointer);
        window.removeEventListener("keydown", escape);
        window.removeEventListener("blur", hide);
        hide();
        if (cancel && moved.current) void api.drag_cancel(token).catch(() => {});
      }
      function hide() { preview(null); }
      function cancelPointer(event: PointerEvent) { if (event.pointerId === id) finish(true); }
      function escape(event: KeyboardEvent) { if (event.key === "Escape") finish(true); }
      function release(event: PointerEvent) {
        if (event.pointerId !== id) return;
        hide();
        // A different FL window can overlap this WebView. Let WindowFromPoint decide.
        if (!moved.current) finish(false);
      }
      cleanup.current = () => finish(true);
      window.addEventListener("pointermove", move);
      window.addEventListener("pointerup", release);
      window.addEventListener("pointercancel", cancelPointer);
      window.addEventListener("keydown", escape);
      window.addEventListener("blur", hide);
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

function MissingSample({ clip }: { clip: ClipView }) {
  const [anchor, setAnchor] = useState<DOMRect | null>(null);
  useEffect(() => {
    if (!anchor) return;
    const hide = () => setAnchor(null);
    window.addEventListener("scroll", hide, true);
    window.addEventListener("resize", hide);
    return () => {
      window.removeEventListener("scroll", hide, true);
      window.removeEventListener("resize", hide);
    };
  }, [anchor]);
  const above = anchor && anchor.bottom > window.innerHeight - 190;
  return <span className="missing-sample placeholder" title="" aria-description={clip.sampleReason}
      onPointerEnter={e => { if (!e.buttons) setAnchor(e.currentTarget.getBoundingClientRect()); }}
      onPointerLeave={() => setAnchor(null)} onPointerDown={() => setAnchor(null)}>
    未找到采样
    {anchor && clip.sampleReason && createPortal(
      <span className="sample-hint" role="tooltip" style={{
        left: Math.max(12, Math.min(anchor.left, window.innerWidth - 332)),
        ...(above ? { bottom: window.innerHeight - anchor.top + 10 } : { top: anchor.bottom + 10 })
      }}>
        <strong className="ellipsis">{clip.sampleName}</strong>
        <span>{clip.sampleReason}</span>
        {clip.sampleOriginal && clip.sampleOriginal !== clip.sampleName &&
          <small>{clip.sampleOriginal}</small>}
      </span>, document.body)}
  </span>;
}

function Playhead({ audio }: { audio: HTMLAudioElement }) {
  const head = useRef<HTMLSpanElement>(null);
  useEffect(() => {
    let frame: number;
    const draw = () => {
      if (head.current && audio.duration > 0) {
        head.current.style.transform = "translateX(" + 100 * audio.currentTime / audio.duration + "%)";
      }
      frame = requestAnimationFrame(draw);
    };
    draw();
    return () => cancelAnimationFrame(frame);
  }, [audio]);
  return <span className="playhead" ref={head}/>;
}

const Figure = memo(function Figure({ clip, api, color, playable, playing }: {
  clip: ClipView; api: Bridge; color: string; playable: boolean; playing?: HTMLAudioElement;
}) {
  const ref = useRef<HTMLDivElement>(null);
  const [ready, setReady] = useState(false);
  const audio = clip.kind === "audio";
  const preview = !!clip.notes.length || !!clip.curve?.length || (audio && !!clip.sample);
  useEffect(() => {
    if (!preview || ready) return;
    const element = ref.current!;
    waiting.set(element, () => setReady(true));
    nearby.observe(element);
    return () => { nearby.unobserve(element); waiting.delete(element); };
  }, [preview, ready]);
  return <div className={"figure" + (playable ? " playable" : "") + (playing ? " playing" : "")} ref={ref}
      title={playable ? (playing ? "停止试听" : "单击试听 · 按住拖动") : undefined}>
    {!preview ? (audio ? <MissingSample clip={clip}/> : <span className="placeholder ellipsis">{clip.automation ? "暂无曲线预览" : clip.layerChildren?.join(" · ") || clip.detail}</span>) :
      ready && (clip.notes.length ?
        <NoteStrip clip={clip} ink={color}/> : clip.curve?.length ?
        <AutomationStrip clip={clip} ink={color}/> :
        <WaveStrip api={api} sample={clip.sample} ink={color}/>)}
    {playing && <Playhead audio={playing}/>}
    {playable && <span className="play-icon" aria-hidden="true"><Icon name={playing ? "stop" : "play"} size={14} filled/></span>}
  </div>;
});

export const ClipCard = memo(function ClipCard({ clip, api, disabled, selected, select, star, report, preview, source, macTarget, audition, playing }: {
  audition?: (clip: ClipView) => void; playing?: HTMLAudioElement;
  source: string; macTarget?: string;
  clip: ClipView; api: Bridge; selected: boolean; disabled: boolean;
  select: (key: string, multiple: boolean) => void; star: (key: string) => void; report: Drop; preview: (p: Preview | null) => void;
}) {
  const wavePress = useRef(false);
  const isPattern = clip.kind === "pattern";
  const isAudio = clip.kind === "audio";
  const color = tint(clip.color, isPattern ? parseInt(clip.key.slice(1)) || 0 : isAudio ? 4 : clip.automation ? 3 : 2);
  const useMac = macTarget !== undefined;
  const useFile = useMac || clip.automation;
  const drag = useClipDrag(api, source, clip, color, report, preview);
  const native = useNativeDrag(alt => useMac
    ? api.drag_asset(source, clip.key, macTarget || "", alt && (isPattern || isAudio), false)
    : api.drag_automation(clip.key, source), report);
  const format = macTarget ? "带音源 .fst" : (clip.noteChannels || 0) > 1 ? "音符 .mid" : "音符 .fsc";
  const icon = isPattern ? "notes" : isAudio ? "wave" : clip.automation ? "automation" : "plugin";
  const detail = clip.sampleName || clip.detail;
  const label = isPattern ? (useMac ? format : "Pattern") : isAudio ? clip.detail : clip.automation ? "自动化" : clip.layerChildren ? "Layer" : "通道";
  const layerHint = clip.layerChildren && [clip.name + " · " + clip.detail, clip.layerChildren.join("、"),
    useMac ? "在 FL 按 ⌘S 并关联目标后，拖到通道机架的空白处" : "拖到 FL 窗口。会先保存目标工程，再一起导入子通道。"].join("\n");
  return <Glass as="article" radius={23} scale={36} bevelDepth={13} aberration={3} frost={3} tint={0.055}
      className={"clip" + (selected ? " selected" : "") + (!clip.enabled ? " muted" : "")}
      data-key={clip.key} style={style(color)}>
    <button className="clip-select" aria-pressed={selected} disabled={disabled || !clip.enabled}
      title={clip.sampleReason || layerHint || (clip.enabled ? clip.name + " · " + detail : clip.whyNot)}
      {...(useFile ? native.bind : { onPointerDown: drag.down })}
      onPointerDownCapture={e => {
        // Pointer capture retargets the click to this button, even on the canvas.
        wavePress.current = !!audition && e.button === 0 && !!(e.target as Element).closest(".playable");
      }}
      onClick={e => {
        if (e.detail && (useFile ? native : drag).moved.current) return;
        const multiple = e.ctrlKey || e.shiftKey || e.metaKey;
        const wave = e.currentTarget.querySelector(".playable");
        if (e.detail && audition && wavePress.current && !multiple && !e.altKey &&
            wave?.contains(document.elementFromPoint(e.clientX, e.clientY))) {
          audition(clip);
        } else select(clip.key, multiple);
      }}>
      <div className="clip-head">
        <Icon name={icon} size={16}/><span className="ellipsis">{clip.name}</span>
      </div>
      <Figure clip={clip} api={api} color={color} playable={!!audition} playing={playing}/>
      <div className="clip-foot">
        <span>{label}</span>
        <span className="ellipsis">{clip.layerChildren ? clip.layerChildren.length + " 个子通道" :
          isPattern || isAudio ? detail : clip.automation && clip.pointCount ? clip.pointCount + " 个控制点" : clip.key.slice(1).padStart(2, "0")}</span>
      </div>
    </button>
    <button className={"icon-btn star" + (clip.starred ? " starred" : "")} disabled={disabled}
      title={clip.starred ? "取消收藏" : "收藏"} onClick={() => star(clip.key)}><Icon name="star" filled={clip.starred} size={16}/></button>
  </Glass>;
});

export type UseGroup = (path: string, key: string, saved: boolean, merge: boolean) => void;
const kindLabel: Record<string, string> = { mixer: "混音台", routes: "路由组合", pattern: "Pattern", channel: "通道" };

export function RouteCard({ group, source, disabled, star, useGroup, whole, api, mac, report }: {
  api: Bridge; mac: boolean; report: Drop;
  whole?: () => void; group: RouteGroup; source: string; disabled: boolean; star: (key: string) => void; useGroup: UseGroup;
}) {
  const [expanded, setExpanded] = useState(false);
  const native = useNativeDrag(() => mac ? api.drag_asset(source, group.key, "", false, false) :
    api.drag_routes(source, group.key, false), report);
  const mixerDrag = useNativeDrag(() => api.drag_routes(source, group.key, false), report);
  const labels = new Map(group.numbers.map((n, i) => [n, group.tracks[i]]));
  const links = group.links.filter(([, dest]) => dest !== 0);
  const sidechains = links.filter(([, , level]) => level === 0).length;
  return <Glass as="article" radius={23} scale={37} frost={2.5} className={"route-card" + (!mac && !disabled ? " live-route" : "")} data-route={group.key}
    {...(!mac && !disabled ? { ...native.bind, onPointerDown: (e: ReactPointerEvent<HTMLElement>) => {
      if (!(e.target as Element).closest("button:not(.route-drop)")) native.bind.onPointerDown(e);
    } } : {})}>
    <header>
      <span className="route-mark"><Icon name="routes" size={20}/></span>
      <div><strong className="ellipsis">{group.name}</strong>
        <small>{group.tracks.length} 条轨道 · {links.length} 条跨轨连线{sidechains ? " · " + sidechains + " 条侧链" : ""}</small>
      </div>
      <button className={"icon-btn star" + (group.starred ? " starred" : "")} disabled={disabled}
        aria-pressed={group.starred} title={group.starred ? "取消收藏组合" : "收藏整个路由组合"}
        onClick={() => star(group.key)}><Icon name="star" filled={group.starred} size={17}/></button>
    </header>
    {whole && <button className="route-all" onClick={whole} title="连同其他输入这条总线的轨道一起查看">
      当前轨道及下游发送 <span>查看整组 <Icon name="next" size={13}/></span></button>}
    <div className="route-lines">
      {(expanded ? links : links.slice(0, 4)).map(([from, to, value]) => <div key={from + "-" + to} className="route-line">
        <span className="ellipsis" title={labels.get(from)}><small>{two(from)}</small>{labels.get(from)}</span>
        <Icon name="arrow" size={15}/>
        <span className="ellipsis" title={labels.get(to)}><small>{two(to)}</small>{labels.get(to)}</span>
        {value === 0 && <em>侧链</em>}
      </div>)}
      {links.length > 4 && <button className="link" onClick={() => setExpanded(v => !v)}>
        {expanded ? "收起连线" : "查看其余 " + (links.length - 4) + " 条连线"}</button>}
    </div>
    {mac ? <><button className="route-drop primary mac-route-drop" disabled={disabled} {...mixerDrag.bind}
      title="助手连接后，按住拖到 FL 混音台的连续空轨，避开 Master">
      <Icon name="drag" size={17}/>拖入 FL 混音台 · {group.tracks.length} 轨</button>
    <button className="route-file" disabled={disabled} {...native.bind}
      title="按住拖到 Finder，生成独立工程。要加入现有工程，请用下方的合并按钮。"
      onClick={e => { if (!e.detail || !native.moved.current) useGroup(source, group.key, false, false); }}>
      <Icon name="export" size={15}/>拖到 Finder 保存为 .flp</button>
    <div className="route-actions">
      <button className="secondary" disabled={disabled} title="保存只包含这组路由的 .flp"
        onClick={() => useGroup(source, group.key, false, false)}><Icon name="plus" size={16}/>新建工程</button>
      <button className="primary" disabled={disabled} title="选取目标 .flp，在副本中追加已接线的轨道"
        onClick={() => useGroup(source, group.key, false, true)}><Icon name="merge" size={16}/>合并到工程</button>
    </div></> : <button className="route-drop primary" disabled={disabled}
      title={"从落点起替换连续 " + group.tracks.length + " 条轨道，请避开 Master"}>
      <Icon name="drag" size={17}/>拖入 FL 混音台 · {group.tracks.length} 轨</button>}
  </Glass>;
}

export function FavoriteRow({ item, api, disabled, useGroup, remove, open, report, mac }: {
  mac: boolean;
  item: FavoriteView; api: Bridge; disabled: boolean; useGroup: UseGroup; report: Drop;
  remove: (f: FavoriteView) => void; open: (f: FavoriteView) => void;
}) {
  const start = useRef<{ x: number; y: number; id: number } | null>(null);
  const [pulling, setPulling] = useState(false);
  const single = item.kind === "mixer", group = item.kind === "routes";
  const mixerDrag = useNativeDrag(() => api.drag_routes(item.path, item.key, true), report);
  const draggable = single || group;
  const moved = useRef(false);
  const locked = disabled || !item.exists || pulling;
  const icon = single ? "mixer" : group ? "routes" : item.isPattern ? "notes" : "wave";
  return <div className={"file-row favorite-row" + (pulling ? " pulling" : "")}>
    <button className={"fav-body" + (draggable ? " draggable" : "")} disabled={locked}
      title={single ? "按住拖到 FL 混音台的目标轨道" : group ? mac ? "拖到 Finder 保存为独立工程，或点击选择保存位置" : "拖到 FL 混音台的连续空轨上" : "打开收藏"}
      onClick={e => { if (group) { if (mac && (!e.detail || !moved.current)) useGroup(item.path, item.key, true, false); } else if (!single) open(item); }}
      onPointerDown={e => {
        if (!draggable || locked || e.button !== 0 || !e.isPrimary || e.pointerType === "touch") return;
        moved.current = false;
        e.currentTarget.setPointerCapture(e.pointerId);
        start.current = { x: e.clientX, y: e.clientY, id: e.pointerId };
      }} onLostPointerCapture={() => { start.current = null; }}
      onPointerMove={e => {
        const p = start.current;
        if (!p || p.id !== e.pointerId || !(e.buttons & 1) || Math.hypot(e.clientX - p.x, e.clientY - p.y) < 5) return;
        start.current = null;
        e.currentTarget.releasePointerCapture(p.id);
        setPulling(true);
        moved.current = true;
        const sent = single ? api.drag_favorite(item.path, item.key) : mac ?
          api.drag_asset(item.path, item.key, "", false, true) : api.drag_routes(item.path, item.key, true);
        sent.catch(failed).then(report).finally(() => setPulling(false));
      }}>
      <span className="file-type favorite"><Icon name={icon} size={20}/></span>
      <span className="file-body"><strong className="ellipsis">{item.name}</strong>
        <span className="ellipsis">{item.exists ? item.project : "收藏文件已移动或丢失"}</span></span>
      <span className={"fav-kind" + (group && !mac ? " route-size" : "")}>{kindLabel[item.kind] || item.kind}{group && item.routeCount ? " · " + item.routeCount + " 轨" : ""}</span>
      {(single || (group && !mac)) && <><span>拖到 FL</span><Icon name="drag" size={17}/></>}
      {!single && !group && <Icon name="next" size={14}/>}
    </button>
    {group && mac && <div className="fav-actions">
      <button className="secondary mac-route-drop" disabled={locked} {...mixerDrag.bind}
        title="拖到 FL 混音台的连续空轨"><Icon name="drag" size={15}/>拖到 FL</button>
      <button className="secondary" disabled={locked} onClick={() => useGroup(item.path, item.key, true, false)}>新建工程</button>
      <button className="primary" disabled={locked} onClick={() => useGroup(item.path, item.key, true, true)}>合并到工程</button>
    </div>}
    <button className="icon-btn starred" title="取消收藏" disabled={disabled || pulling} onClick={() => remove(item)}>
      <Icon name="star" size={16} filled/></button>
  </div>;
}
