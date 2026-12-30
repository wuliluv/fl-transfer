import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import { bridge } from "./api";
import { useAudition } from "./useAudition";
import LogViewer from "./LogViewer";
import type { Bridge } from "./api";
import { ClipCard, FavoriteRow, InsertCard, RouteCard } from "./Cards";
import type { Preview } from "./Cards";
import Icon, { Brand } from "./Icon";
import { Glass } from "./liquid/Glass";
import { Wallpaper } from "./liquid/Wallpaper";
import type { Symbol } from "./Icon";
import type { ClipView, FavoriteView, OpenedProject, ProjectView, SendResult } from "./types";

const mac = /^Mac/.test(navigator.platform);
const modifier = mac ? "⌘" : "Ctrl";
const dragRegion = mac ? "" : " pywebview-drag-region";

const favoriteKinds = [["all", "全部"], ["mixer", "混音台"], ["routes", "路由组合"], ["pattern", "Pattern"], ["channel", "通道"]] as const;
const nav = [
  ["projects", "工程库", "library"], ["favorites", "我的收藏", "star"],
  ["all", "全部素材", "all"], ["notes", "带音符", "notes"], ["plain", "不带音符", "wave"],
  ["automation", "自动化", "automation"], ["mixer", "混音台", "mixer"],
] as const;
type Page = typeof nav[number][0];
type Target = Awaited<ReturnType<Bridge["target"]>>;
type Notice = { text: string; kind: "info" | "ok" | "warn" };
const hasNotes = (c: ClipView) => c.kind === "pattern" && c.notes.length > 0;
const plain = (c: ClipView) => !c.automation && !hasNotes(c);
const matches = (q: string, ...words: (number | string | undefined)[]) => !q || words.join(" ").toLowerCase().includes(q);
const size = (n: number) => n >= 1048576 ? (n / 1048576).toFixed(1) + " MB" : Math.ceil(n / 1024) + " KB";
const date = new Intl.DateTimeFormat("zh-CN", { year: "numeric", month: "2-digit", day: "2-digit", hour: "2-digit", minute: "2-digit", hour12: false });

function ReleaseButton({ api, say }: { api: Bridge; say: (s: string, kind?: Notice["kind"]) => void }) {
  const [release, setRelease] = useState<Awaited<ReturnType<Bridge["check_update"]>>>();
  const [checking, setChecking] = useState(false);
  const pending = useRef(false);
  const check = useCallback(async (manual: boolean) => {
    if (pending.current) return;
    pending.current = true;
    setChecking(true);
    try {
      const next = await api.check_update();
      setRelease(prev => next.error && prev?.available ? prev : next);
      if (manual && !next.available) {
        say(next.error || "当前已是最新版本 · v" + next.current, next.error ? "warn" : "ok");
      }
    } catch {
      if (manual) say("暂时无法检查更新，请稍后重试。", "warn");
    } finally {
      pending.current = false;
      setChecking(false);
    }
  }, [api, say]);
  useEffect(() => {
    const start = window.setTimeout(() => void check(false), 1200);
    const timer = window.setInterval(() => void check(false), 6 * 60 * 60 * 1000);
    return () => { window.clearTimeout(start); window.clearInterval(timer); };
  }, [check]);
  const tag = release?.available;
  const label = tag ? "发现新版本 " + tag + "，在 GitHub 查看" : checking ? "正在检查更新" : "检查更新";
  return <button className={"release-btn" + (tag ? " available" : "")} title={label}
    aria-label={label} disabled={checking && !tag} onClick={async () => {
      if (!tag) return check(true);
      if (!await api.open_release(tag).catch(() => false)) say("无法打开 GitHub 发布页。", "warn");
    }}>
    {tag ? <><Icon name="export" size={14}/>更新 {tag}</> :
      release ? "v" + release.current : <Icon name="refresh" size={14}/>}
  </button>;
}

function WindowButtons({ api, warn }: { api: Bridge | null; warn: (e: unknown) => void }) {
  const [maxed, setMaxed] = useState(false);
  const [pinned, setPinned] = useState<boolean>();
  const [changing, setChanging] = useState(false);
  useEffect(() => {
    if (api?.window_topmost) void api.window_topmost().then(setPinned).catch(warn);
  }, [api, warn]);
  return <div className="window-buttons">
    <button className="pin-toggle" title={pinned ? "取消置顶" : "窗口置顶"} aria-pressed={!!pinned}
      disabled={pinned === undefined || changing} onClick={async () => {
        if (!api) return;
        setChanging(true);
        try { setPinned(await api.window_topmost(!pinned)); }
        catch (e) { warn(e); }
        finally { setChanging(false); }
      }}><Icon name="pin" size={17} filled={pinned}/></button>
    <button title="最小化" onClick={() => api?.window_minimize()}><Icon name="minimize" size={15}/></button>
    <button title={maxed ? "还原" : "最大化"} onClick={() => api?.window_toggle_maximize().then(v => setMaxed(v === "maximized"))}>
      <Icon name={maxed ? "restore" : "maximize"} size={15}/></button>
    <button title="关闭" onClick={() => api?.window_close()}><Icon name="close" size={16}/></button>
  </div>;
}

function Blank({ icon, text, reset }: { icon: Symbol; text: string; reset?: () => void }) {
  return <div className="blank"><Icon name={icon} size={31}/><strong>{text}</strong>
    {reset && <button className="link" onClick={reset}>清除搜索</button>}</div>;
}

function RouteHelper({ api, running }: { api: Bridge; running: boolean }) {
  const [state, setState] = useState<Awaited<ReturnType<Bridge["route_status"]>>>();
  const [checking, setChecking] = useState(false);
  const check = useCallback(async (install = false) => {
    setChecking(true);
    try {
      if (install) {
        const result = await api.install_route_helper();
        if (!result.ok) { setState({ installed: false, connected: false, error: result.error }); return; }
      }
      setState(await api.route_status());
    } catch (e) {
      setState({ installed: false, connected: false, error: String(e) });
    } finally { setChecking(false); }
  }, [api]);
  useEffect(() => { void check(); }, [check]);
  const upgrade = state?.upgrade;
  const waiting = state?.installed && !running && !upgrade;
  const connected = running && state?.connected;
  return <div className="route-helper">
    <div>
      <span className={"route-led" + (connected ? " ready" : "")}/>
      <strong>{checking ? "正在检查路由助手…" : upgrade ? "路由助手有更新" : waiting ? "等待 FL Studio 启动" : connected ? "路由助手已连接" :
        state?.installed ? "等待 FL 启用助手" : "首次拖放需要路由助手"}</strong>
      <span>从落点起会替换连续轨道，请拖到第一条空轨，避开 Master。</span>
      {!connected && !waiting && <button disabled={checking} className="secondary" onClick={() => void check(!!upgrade || !state?.installed)}>
        {upgrade ? "更新路由助手" : state?.installed ? "重新检测" : "安装路由助手"}</button>}
    </div>
    {state && !waiting && !connected && <p>{state.error && state.error + " "}
      {upgrade ? "新版会等插件加载完成再接线。更新后请保存工程并重启 FL Studio。" :
        state.installed ? "在 FL 中按 F10，重新扫描 MIDI 设备。选一个空闲输入，打开 Enable，控制器类型选 FL Transfer Routes。没有空闲输入时，可用 loopMIDI 新建 FL Transfer 端口。" :
        "助手使用 FL 自带的 MIDI 脚本功能，无需 MCP。安装不会改动其他控制器。"}</p>}
  </div>;
}

export default function App() {
  const [api, setApi] = useState<Bridge | null>(null);
  const [opened, setOpened] = useState<OpenedProject | null>(null);
  const [projects, setProjects] = useState<ProjectView[]>([]);
  const [stars, setStars] = useState<FavoriteView[]>([]);
  const [target, setTarget] = useState<Target | null>(null);
  const [page, setPage] = useState<Page>("projects");
  const [showLogs, setShowLogs] = useState(false);
  const [compact, setCompact] = useState(false);
  const [filter, setFilter] = useState("");
  const [fxOnly, setFxOnly] = useState(true);
  const [showRoutes, setShowRoutes] = useState(false);
  const [favoriteKind, setFavoriteKind] = useState("all");
  const [resultFolder, setResultFolder] = useState("");
  const [routeRoot, setRouteRoot] = useState(0);
  const focusRoute = useCallback((_key: string, n: number) => {
    setRouteRoot(n);
    setShowRoutes(true);
    setFilter("");
    setNotice(null);
    scroller.current?.scrollTo(0, 0);
  }, []);
  const [selected, setSelected] = useState<string[]>([]);
  const [notice, setNotice] = useState<Notice | null>(null);
  const [busy, setBusy] = useState("");
  const preview = useRef<HTMLDivElement>(null);
  // Move only the small floating label. Pointer events must not rerender the grid.
  const movePreview = useCallback((drag: Preview | null) => {
    const label = preview.current;
    if (!label) return;
    label.hidden = !drag;
    if (!drag) return;
    const text = label.lastElementChild!;
    if (text.textContent !== drag.name) text.textContent = drag.name;
    label.style.borderColor = drag.color;
    label.style.transform = `translate3d(${drag.x + 16}px,${drag.y + 14}px,0)`;
  }, []);
  const [dropping, setDropping] = useState(false);
  const [ready, setReady] = useState(false);
  const [theme, setTheme] = useState(0);
  const search = useRef<HTMLInputElement>(null);
  const scroller = useRef<HTMLDivElement>(null);
  const locked = useRef(false);
  const jumping = useRef("");
  const mixer = page === "mixer";
  const library = page === "projects" || page === "favorites";
  const starting = ready && !opened && !projects.length && !stars.length;
  const blocked = !!busy || !api || !ready;

  const say = useCallback((text: string, kind: Notice["kind"] = "info") => setNotice({ text, kind }), []);
  const warn = useCallback((e: unknown) => say(e instanceof Error ? e.message : String(e), "warn"), [say]);
  const run = useCallback(async (message: string, action: () => Promise<void>) => {
    if (locked.current) return;
    locked.current = true;
    setBusy(message);
    setResultFolder("");
    setNotice(null);
    try { await action(); }
    catch (error) { warn(error); }
    finally { locked.current = false; setBusy(""); }
  }, [warn]);

  const refresh = useCallback(async (backend: Bridge) => {
    const [recent, favorites] = await Promise.all([backend.projects(), backend.favorites()]);
    setProjects(recent);
    setStars(favorites);
  }, []);
  const change = useCallback((next: Page) => {
    setPage(next);
    setSelected([]);
    setFilter("");
    setNotice(null);
    scroller.current?.scrollTo(0, 0);
  }, []);

  useEffect(() => {
    let active = true;
    bridge().then(async backend => {
      if (!active) return;
      setApi(backend);
      const [current, , savedTheme, savedSidebar] = await Promise.all([
        backend.current(), refresh(backend), backend.appearance?.().catch(() => 0),
        backend.sidebar_compact?.().catch(() => false),
      ]);
      if (!active) return;
      setTheme(savedTheme ?? 0);
      setCompact(savedSidebar ?? false);
      if (current.ok) { setOpened(current); setPage("all"); }
      else if (current.error) say(current.error, "warn");
      setReady(true);
    }).catch(e => { if (active) warn(e); });
    return () => { active = false; };
  }, [refresh, say, warn]);

  useEffect(() => {
    if (!api) return;
    let active = true;
    let timer = 0;
    const check = async () => {
      const t = await api.target().catch(() => null);
      if (!active) return;
      setTarget(t);
      timer = window.setTimeout(check, 3500);
    };
    void check();
    return () => { active = false; window.clearTimeout(timer); };
  }, [api]);

  const open = useCallback((path?: string, favorite?: FavoriteView, reload = false) => {
    if (!api) return;
    void run(path ? "正在读取工程…" : "正在选择工程…", async () => {
      const result = favorite ? await api.open_favorite(favorite.path, favorite.key) : path ? await api.open(path) : await api.open_file();
      if (!result.ok) {
        if (result.error) say(result.error, "warn");
        return;
      }
      setOpened(result);
      if (!reload) { change("all"); setFxOnly(true); setShowRoutes(false); setRouteRoot(0); }
      else { setSelected([]); say("工程已重新载入", "ok"); }
      if (favorite) {
        const found = result.clips.find(c => c.key === (result.focusKey || favorite.key));
        if (found) {
          if (found.enabled) setSelected([found.key]);
          jumping.current = found.key;
        } else say("这个工程中已找不到该收藏。", "warn");
      }
      await refresh(api);
    });
  }, [api, change, refresh, run, say]);

  useEffect(() => {
    if (jumping.current) {
      scroller.current?.querySelector('[data-key="' + CSS.escape(jumping.current) + '"]')?.scrollIntoView({ block: "center" });
      jumping.current = "";
    }
  }, [opened, page]);

  useEffect(() => {
    const handle = (e: Event) => { setDropping(false); if (!blocked) open((e as CustomEvent<string>).detail); };
    window.addEventListener("project-drop", handle);
    return () => window.removeEventListener("project-drop", handle);
  }, [blocked, open]);

  const linkTarget = (clear = false) => api && run(clear ? "正在取消关联…" : "选择刚在 FL 保存的目标工程…", async () => {
    const result = await api.link_target(clear);
    if (result.cancelled) return;
    if (!result.ok) { say(result.error || "请重新选择目标工程。", "warn"); return; }
    setTarget(await api.target());
    say(clear ? "已取消手动关联" : "已关联 " + result.name + " · 在 FL 中修改通道后请按 ⌘S 再拖动", "ok");
  });
  const pickTarget = () => api && run("请选择 FL 正在使用的工程…", async () => {
    const result = await api.pick_project();
    if (result.ok) { setTarget(await api.target()); say("已关联 " + result.name, "ok"); }
    else if (result.error) say(result.error, "warn");
  });
  const reload = () => {
    if (!api) return;
    if (library) void run("正在刷新…", () => refresh(api));
    else if (opened && !opened.fromFavorite) open(opened.path, undefined, true);
  };
  const mark = useCallback((key: string, starred: boolean) => {
    setOpened(prev => prev && { ...prev,
      clips: prev.clips.map(c => c.key === key ? { ...c, starred } : c),
      mixer: prev.mixer.map(t => "i" + t.number === key ? { ...t, starred } : t),
      routes: prev.routes?.map(r => r.key === key ? { ...r, starred } : r),
      savedBranches: key.startsWith("b") ? [...(prev.savedBranches || []).filter(k => k !== key), ...(starred ? [key] : [])] : prev.savedBranches,
    });
  }, []);
  const star = useCallback((key: string) => api && run("正在更新收藏…", async () => {
    const starred = await api.star(key, opened?.path);
    mark(key, starred);
    await refresh(api);
    say(starred ? "已保存到本地收藏库" : "已取消收藏", "ok");
  }), [api, run, refresh, say, mark, opened?.path]);
  const unstar = (f: FavoriteView) => api && run("正在取消收藏…", async () => {
    await api.unstar(f.path, f.key);
    if (opened?.path === f.path) mark(f.key, false);
    await refresh(api);
    say("已取消收藏", "ok");
  });
  const useGroup = useCallback((path: string, key: string, saved: boolean, merge: boolean) =>
    api && run(merge ? "选择要加入路由的目标工程…" : "选择新工程的保存位置…", async () => {
      const result = await api.use_routes(path, key, saved, merge);
      if (result.cancelled) return;
      if (!result.ok || !result.path) { say(result.error || "这组路由未能保存。", "warn"); return; }
      setResultFolder(result.path.replace(/[\\/][^\\/]+$/, ""));
      say((mac ? "打开新文件查看 · " : "") + "已接好 " + result.count + " 条轨道 · 从轨道 " +
        result.first + " 开始 · " + result.path, "ok");
    }), [api, run, say]);
  const report = useCallback((result: SendResult) => {
    movePreview(null);
    setResultFolder("");
    if (result.cancelled) {
      if (result.route) say("未放入路由组合，请按住卡片拖到 FL 混音台的连续空轨上。");
      else if (mixer && !showRoutes) say("未放入预设，可重试或点卡片右下角的文件夹图标定位 .fst");
      else if (!mac && result.native) say("未放入自动化。请拖到 FL 的通道机架，或选中后点「发送到 FL」。");
      else setNotice(null);
      return;
    }
    if (!result.ok) {
      say(result.error || "本次操作没有完成。", "warn");
      if (result.needPath && api) void api.target().then(setTarget).catch(warn);
    } else if (result.route) {
      say("已从轨道 " + result.first + " 起接好 " + result.count + " 轨 · " + result.links +
        " 条跨轨连线" + (result.sidechains ? " · " + result.sidechains + " 条侧链" : ""), "ok");
    } else if (result.native) {
      say("已拖出 " + result.files?.join("、") + (result.notesOnly ? " · 仅音符，带音源请先关联目标工程" : ""), "ok");
      if (api) void api.target().then(setTarget).catch(() => {});
    } else if (result.path) {
      setResultFolder(result.path.replace(/[\\/][^\\/]+$/, ""));
      const missing = result.missing?.length || 0;
      say("已另存为 " + result.path + (missing ? " · 缺少 " + missing + " 个采样" : ""), missing ? "warn" : "ok");
    } else {
      say((mixer || page === "favorites" ? "已拖出 " : mac ? "已交给 FL " : "已发送 ") + (result.files?.join("、") || "所选素材"), "ok");
    }
  }, [api, mixer, showRoutes, page, movePreview, say, warn]);
  const send = (merge: boolean) => api && selected.length && run(merge ? "正在合并到新工程…" :
    selected.some(k => k.startsWith("p")) ? "正在保存 FL 当前工程并发送 Pattern…" : "正在发送到 FL…",
    async () => report(await (merge ? api.merge(selected) : api.send(selected))));
  const reveal = useCallback((number: number) => api && run("正在定位预设…", async () => {
    const r = await api.reveal_insert(number);
    say(r.ok ? "已定位 " + r.name : r.error || "找不到预设文件。", r.ok ? "ok" : "warn");
  }), [api, run, say]);
  const exportAll = () => api && run("正在导出混音台预设…", async () => {
    const r = await api.export_inserts();
    if (!r.ok) { say(r.error || "导出失败。", "warn"); return; }
    const shown = await api.reveal(r.folder);
    const failed = r.failures?.length;
    say((r.reused ? "已复用 " : "已导出 ") + r.count + " 个预设 · " + r.folder +
      (failed ? " · " + failed + " 条失败" : "") + (shown.ok ? "" : " · 文件夹未打开"),
      failed || !shown.ok ? "warn" : "ok");
  });

  const q = filter.trim().toLowerCase();
  const counts = useMemo(() => {
    const all = opened?.clips ?? [];
    return { projects: projects.length, favorites: stars.length, all: all.length, notes: all.filter(hasNotes).length,
      plain: all.filter(plain).length, automation: all.filter(c => c.automation).length, mixer: opened?.mixer.length || 0 };
  }, [opened, projects, stars]);
  const items = useMemo(() => (opened?.clips ?? []).filter(c =>
    (page === "all" || (page === "notes" && hasNotes(c)) || (page === "plain" && plain(c)) ||
      (page === "automation" && c.automation)) && matches(q, c.name, c.detail, c.sampleName)), [opened, page, q]);
  const { playing, toggle, stop } = useAudition(items, page === "all", warn);
  const selectedKeys = useMemo(() => new Set(selected), [selected]);
  const select = useCallback((key: string, multiple: boolean) => {
    setSelected(was => multiple ?
      was.includes(key) ? was.filter(k => k !== key) : [...was, key] :
      was.length === 1 && was[0] === key ? [] : [key]);
  }, []);
  const withFx = useMemo(() => opened?.mixer.filter(t => t.slots.length || t.routeKey).length || 0, [opened?.mixer]);
  const filteringFx = fxOnly && withFx > 0;
  const inserts = useMemo(() => (opened?.mixer || []).filter(t => (!filteringFx || t.slots.length > 0 || t.routeKey) &&
    matches(q, t.number, String(t.number).padStart(2, "0"), t.label, ...t.slots.flatMap(s => [s.label, s.plugin]))),
    [opened?.mixer, filteringFx, q]);
  const entries = projects.filter(p => matches(q, p.name, p.folder));
  const bookmarks = stars.filter(f => (favoriteKind === "all" || f.kind === favoriteKind) && matches(q, f.name, f.project));
  const routes = useMemo(() => (opened?.routes || [])
    .filter(group => !routeRoot || group.numbers.includes(routeRoot)).map(group => {
    const branch = group.branches?.[routeRoot];
    if (!branch) return group;
    const included = new Set(branch), key = "b" + routeRoot;
    return { ...group, key, name: opened!.mixer[routeRoot].label, numbers: branch,
      tracks: branch.map(n => opened!.mixer[n].label), links: group.links.filter(([n]) => included.has(n)),
      starred: opened!.savedBranches?.includes(key) ?? false };
  }).filter(group => matches(q, group.name, ...group.tracks, ...group.numbers)), [opened, routeRoot, q]);
  const resultCount = page === "projects" ? entries.length : page === "favorites" ? bookmarks.length : mixer ? (showRoutes ? routes.length : inserts.length) : items.length;
  const input = (text: string) => { setFilter(text); setSelected([]); scroller.current?.scrollTo(0, 0); };
  useEffect(() => {
    const key = (e: KeyboardEvent) => {
      const ctrl = e.ctrlKey || e.metaKey;
      if (!mac && ctrl && e.key.toLowerCase() === "l" && api) {
        e.preventDefault(); setShowLogs(v => !v); return;
      }
      if (showLogs) return;
      if (ctrl && e.key.toLowerCase() === "o") { e.preventDefault(); if (!blocked) open(); }
      if (ctrl && e.key.toLowerCase() === "f") { e.preventDefault(); search.current?.select(); }
      if (e.key === "Escape") {
        stop();
        if (filter) input("");
        else { setSelected([]); setNotice(null); search.current?.blur(); }
      }
      if (ctrl && e.key.toLowerCase() === "a" && !library && !mixer && document.activeElement !== search.current) {
        e.preventDefault(); setSelected(items.filter(c => c.enabled).map(c => c.key));
      }
    };
    window.addEventListener("keydown", key);
    return () => window.removeEventListener("keydown", key);
  }, [api, showLogs, blocked, filter, items, library, mixer, open, stop]);

  const navItem = ([id, title, icon]: typeof nav[number]) =>
    <button key={id} className="nav-item" aria-current={id === page ? "page" : undefined}
      title={title} onClick={() => change(id)} disabled={blocked}>
      <Icon name={icon}/><span>{title}</span><small>{counts[id]}</small>
    </button>;
  const hint = library ? "可直接拖入 .flp 或 .zip 工程" : mixer ?
    (showRoutes ? "按连线自动分组，保留发送量和侧链，沿用目标工程的 Master" : "拖动单轨预设到 FL，点「路由」复用整组连线") : selected.length ?
      "已选择 " + selected.length + " 项 · 按 Esc 清空" : mac ?
        target?.needsSave ? "请在 FL 按 ⌘S 保存目标工程，再拖入带音源的 Pattern" :
        target?.patternPath ? "拖动 Pattern 会带上音源 · 按住 ⌥ 只拖音符或原始采样" :
        "拖动 Pattern 可导入音符 · 要带上音源，请先在 FL 保存并点「关联目标」" :
        page === "automation" ? "拖到 FL 的通道机架即可导入自动化曲线，也可以选中后发送" :
        `按住卡片拖到 FL，按 ${modifier} 或 Shift 点击可多选`;
  const location = nav.find(n => n[0] === page)![1];

  return <div className={"app" + (compact ? " compact" : "")} data-theme={theme}
    onPointerMove={event => {
      if (event.buttons || event.pointerType !== "mouse") return;
      const card = (event.target as Element).closest<HTMLElement>(".clip,.insert,.welcome-card");
      if (!card) return;
      const rect = card.getBoundingClientRect();
      card.style.setProperty("--shine-x", event.clientX - rect.left + "px");
      card.style.setProperty("--shine-y", event.clientY - rect.top + "px");
    }}
    onDragOver={e => {
      e.preventDefault();
      if (document.querySelector(".insert.pulling,.native-pulling") || blocked) { e.dataTransfer.dropEffect = "none"; return; }
      if (e.dataTransfer.types.includes("Files")) { e.dataTransfer.dropEffect = "copy"; setDropping(true); }
    }}
    onDragLeave={e => { if (!e.relatedTarget) setDropping(false); }}
    onDrop={e => {
      e.preventDefault(); setDropping(false);
      if (document.querySelector(".insert.pulling,.native-pulling")) return;
      const files = e.dataTransfer.files;
      if (files.length !== 1 || !/\.(flp|zip)$/i.test(files[0].name)) say("请一次拖入一个 .flp 或 .zip 工程。", "warn");
    }}>
    <Wallpaper/>
    <header className="titlebar">
      <div className={"brand" + dragRegion}><Brand/>FL Transfer</div>
      {!starting && ready && <button className="icon-btn panel-toggle" title={compact ? "展开侧栏" : "收起侧栏"}
        onClick={() => {
          const next = !compact;
          if (api?.sidebar_compact) void api.sidebar_compact(next).then(setCompact).catch(warn);
          else setCompact(next);
        }}><Icon name="panel" size={17}/></button>}
      <div className={"title-space" + dragRegion}>
        {opened && <span className="title-project ellipsis" title={opened.path}>{opened.name}</span>}
      </div>
      {!mac && api && <ReleaseButton api={api} say={say}/>}
      {!mac && api && <button className="log-toggle" title="操作日志 (Ctrl+L)" onClick={() => setShowLogs(true)}>
        <Icon name="journal" size={16}/>日志
      </button>}
      <button className="appearance icon-btn" aria-label="切换玻璃配色" disabled={!ready}
        title={"当前配色 · " + ["潮汐", "暮紫", "烟晶"][theme] + "，点击切换"} onClick={() => {
          const next = (theme + 1) % 3;
          if (api?.appearance) void api.appearance(next).then(setTheme).catch(warn);
          else setTheme(next);
        }}><span/></button>
      {mac && ready && opened && !library && !mixer && <div className="target-link">
        <button className="link" disabled={blocked} onClick={() => linkTarget()}
          title={target?.patternPath || "在 FL 按 ⌘S，再选择刚保存的目标工程，拖动 Pattern 时带上音源"}>
          <Icon name="link" size={14}/><span className="ellipsis">{target?.patternPath ?
            (target.needsSave ? "请先 ⌘S · " : "目标 · ") + target.patternPath.split("/").pop() : "关联目标"}</span>
        </button>
        {target?.linked && <button className="icon-btn" disabled={blocked} onClick={() => linkTarget(true)}
          title="取消手动关联"><Icon name="close" size={13}/></button>}
      </div>}
      <span className={"connection" + (target?.running ? " online" : "")} title={target?.target?.name || target?.error}>
        <i/><span className="ellipsis">{!target ? "正在检测 FL" : !target.running ? "FL Studio 未打开" :
          !mac && target.target ? "已连接 · " + target.target.name :
          !mac && target.needPath ? "待定位 · " + target.needPath : "FL Studio 已打开"}</span>
      </span>
      {!mac && <WindowButtons api={api} warn={warn}/>}
    </header>

    {!ready ? <div className="loading">{notice?.text || "正在连接桌面窗口…"}</div> :
      starting ? <main className="welcome">
        <Glass className="welcome-card" radius={40} scale={62} bevelDepth={22} aberration={6} frost={3.5} tint={0.06}>
          <div className="emblem"><Brand/></div>
          <h1>打开 FL Studio 工程</h1>
          <p>拖入 .flp 或 .zip，浏览素材与混音台预设</p>
          <button className="primary" disabled={blocked} onClick={() => open()}><Icon name="open"/>选择工程文件</button>
          <small>{modifier} + O</small>
        </Glass>
      </main> :
      <div className="workspace">
        <Glass as="aside" radius={28} scale={54} bevelDepth={19} aberration={4} frost={4} tint={0.055}>
          <button className="primary open-btn" disabled={blocked} onClick={() => open()} title={`打开工程 (${modifier} + O)`}>
            <Icon name="plus" size={19}/><span>打开工程</span><kbd>{modifier} O</kbd>
          </button>
          <nav aria-label="资料库">{nav.slice(0, 2).map(navItem)}</nav>
          {opened && <>
            <div className="rule"/>
            <div className="section-label">当前工程</div>
            <nav aria-label="工程内容">{nav.slice(2).map(navItem)}</nav>
            <div className="source" title={opened.path}>
              <div><Icon name="file" size={16}/><strong className="ellipsis">{opened.name}</strong></div>
              <p>{opened.summary.split(" · ")[0]}</p>
              <p>{opened.channelCount} 通道 · {opened.patternCount} Pattern</p>
            </div>
          </>}
        </Glass>
        <main className="content">
          <div className="content-head">
            <h1>{location}</h1>
            <button className="icon-btn refresh" hidden={!!opened?.fromFavorite && !library} title={library ? "刷新列表" : "从磁盘重新读取工程"} disabled={blocked} onClick={reload}>
              <Icon name="refresh" size={16}/></button>
            <div className="spacer"/>
            {mixer ? <Glass as="button" className="secondary" radius={21} scale={21} frost={1.7} bevelDepth={8} disabled={blocked || !counts.mixer} onClick={exportAll}>
                <Icon name="export" size={16}/>导出全部 .fst</Glass> :
              !library ? <>
                {selected.length > 0 && <button className="clear" title="清空选择" onClick={() => setSelected([])}>
                  已选 {selected.length}<Icon name="close" size={14}/></button>}
                <button className="secondary" disabled={blocked || !selected.length} onClick={() => send(true)}
                  title="选择另一个 .flp，合并后另存为新工程"><Icon name="merge" size={16}/>合并到工程</button>
                <button className="primary send" disabled={blocked || !selected.length} onClick={() => send(false)}
                  title="发送 Pattern 前会先保存目标工程"><Icon name="send" size={15}/>发送到 FL</button>
              </> : null}
          </div>
          <div className="tools">
            <Glass as="label" className="search" radius={21} scale={24} bevelDepth={9} frost={2} tint={0.02}>
              <Icon name="search" size={17}/>
              <input ref={search} placeholder={mixer ? (showRoutes ? "搜索组合内的轨道" : "搜索轨道或效果器") : library ? "搜索" + (page === "favorites" ? "收藏或工程" : "工程名称或路径") : "搜索素材或插件"}
                value={filter} onChange={e => input(e.target.value)}/>
              {filter ? <button className="icon-btn" onClick={() => input("")} title="清除搜索"><Icon name="close" size={15}/></button> : <kbd>{modifier} F</kbd>}
            </Glass>
            {mixer && <Glass className="segments" radius={21} scale={24} bevelDepth={9} frost={2} tint={0.04}>
              <button aria-pressed={!showRoutes && filteringFx} disabled={!withFx} onClick={() => { setShowRoutes(false); setFxOnly(true); scroller.current?.scrollTo(0, 0); }}>效果或路由 <b>{withFx}</b></button>
              <button aria-pressed={!showRoutes && !filteringFx} onClick={() => { setShowRoutes(false); setFxOnly(false); scroller.current?.scrollTo(0, 0); }}>全部轨道 <b>{counts.mixer}</b></button>
              <button aria-pressed={showRoutes} onClick={() => focusRoute("", 0)}>路由组合 <b>{opened?.routes?.length || 0}</b></button>
            </Glass>}
            {page === "favorites" && <Glass className="segments fav-filters" radius={21} scale={22} frost={2}>
              {favoriteKinds.map(([id, label]) => <button key={id} aria-pressed={favoriteKind === id}
                onClick={() => { setFavoriteKind(id); scroller.current?.scrollTo(0, 0); }}>{label}
                <b>{id === "all" ? stars.length : stars.filter(f => f.kind === id).length}</b></button>)}
            </Glass>}
            <div className="spacer"/>
            <small className="result-count">{q ? "匹配 " : "共 "}{resultCount} {mixer ? "条" : "项"}</small>
          </div>
          <div key={mixer ? (showRoutes ? "routes" + routeRoot : "inserts") : page} ref={scroller} className="scroller">
            {/* Recheck when FL starts, exits or changes process. A normal target poll must not interrupt a drag. */}
            {!mac && api && target && ((mixer && showRoutes && !!routes.length) ||
              (page === "favorites" && bookmarks.some(f => f.kind === "routes"))) &&
              <RouteHelper key={target.running ? target.target?.pid ?? "running" : "offline"}
                api={api} running={target.running}/>}
            {mixer && opened?.routingWarning && <p className="route-warning" role="alert">{opened.routingWarning}</p>}
            {mixer && showRoutes && !!routeRoot && <div className="route-focus">
              <span className="ellipsis">轨道 {routeRoot} · {opened?.mixer[routeRoot]?.label}</span>
              <button className="link" onClick={() => focusRoute("", 0)}>查看全部组合</button></div>}
            {!resultCount ? <Blank icon={q ? "search" : page === "favorites" ? "star" : mixer ? "mixer" : "all"}
              text={q ? "没有匹配的结果" : page === "favorites" ? "点素材卡片上的星标，把它收藏到这里" :
                mixer ? (showRoutes ? (opened?.routingWarning ? "路由读取未完成，请检查上方提示" :
                  "没有检测到轨道间的发送或侧链。只连到 Master 的轨道不会组成路由。") : "当前工程中没有可读取的混音台轨道") : "此分类下没有素材"} reset={q ? () => input("") : undefined}/> :
              page === "projects" ? <Glass radius={25} scale={45} bevelDepth={18} frost={4} className="library-list">
                {entries.map(p => <button className="file-row" key={p.path} title={p.path} disabled={p.missing || blocked} onClick={() => open(p.path)}>
                  <span className={"file-type" + (/\.zip$/i.test(p.name) ? " zip" : "")}>{p.name.slice(-3).toUpperCase()}</span>
                  <span className="file-body"><strong className="ellipsis">{p.name}</strong><span className="ellipsis">{p.missing ? "文件已移动或删除" : p.folder}</span></span>
                  {p.open && <span className="tag">已打开</span>}
                  {p.stars > 0 && <span className="fav-count"><Icon name="star" size={13} filled/>{p.stars}</span>}
                  <span className="file-size">{!p.missing && size(p.size)}</span>
                  <span className="file-date">{!p.missing && date.format(p.mtime * 1000)}</span><Icon name="next" size={14}/>
                </button>)}
              </Glass> : page === "favorites" ? <Glass radius={25} scale={45} bevelDepth={18} frost={4} className="library-list">
                {bookmarks.map(f => <FavoriteRow key={f.path + "|" + f.key} item={f} api={api!} disabled={blocked}
                  mac={mac} report={report} useGroup={useGroup} remove={unstar} open={item => open(item.path, item)}/>)}
              </Glass> : mixer && showRoutes ? <div className="grid route-grid">
                {routes.map(group => <RouteCard key={group.key} group={group} source={opened!.path}
                  disabled={blocked} star={star} useGroup={useGroup} api={api!} mac={mac} report={report}
                  whole={group.key.startsWith("b") ? () => setRouteRoot(0) : undefined}/>)}
              </div> : mixer ? <div className="grid inserts">
                {inserts.map(item => <InsertCard key={item.number} item={item} api={api!} source={opened!.path}
                  disabled={blocked} report={report} reveal={reveal} star={star} routes={focusRoute}/>)}
              </div> : <div className="grid clips">
                {items.map(c => <ClipCard key={c.key} clip={c} api={api!} disabled={blocked} report={report} preview={movePreview}
                  source={opened!.path} macTarget={mac ? target?.patternPath || "" : undefined}
                  audition={page === "all" && c.kind === "audio" && c.sample ? toggle : undefined}
                  playing={playing?.url === c.sample ? playing.audio : undefined}
                  selected={selectedKeys.has(c.key)} star={star} select={select}/>)}
              </div>}
          </div>
        </main>
      </div>}
    {ready && (!starting || notice || busy || target?.needPath) && <footer>
      <span className={"status " + (busy ? "info" : notice?.kind || "")} role="status" title={busy || notice?.text || hint}>
        <Icon name={busy ? "refresh" : notice?.kind === "warn" ? "warning" : notice?.kind === "ok" ? "check" : mixer ? "pointer" : "open"} size={15}/>
        <span className="ellipsis">{busy || notice?.text || hint}</span>
      </span>
      {resultFolder && notice && !busy && <button className="link" onClick={() => api?.reveal(resultFolder)}>打开文件夹</button>}
      {!mac && api && !busy && notice?.kind === "warn" && <button className="link" onClick={() => setShowLogs(true)}>查看日志</button>}
      {notice && !busy && <button className="icon-btn" title="关闭提示" onClick={() => setNotice(null)}><Icon name="close" size={13}/></button>}
      <div className="spacer"/>
      {!mac && target?.needPath && <button className="pick ellipsis" onClick={pickTarget} title={target.needPath}>指定 FL 当前工程的位置</button>}
      {mixer && !showRoutes && <span className="foot-note">.fst &nbsp; · &nbsp; 拖放会替换目标轨道的效果链</span>}
    </footer>}
    {!mac && api && showLogs && <LogViewer api={api} close={() => setShowLogs(false)}/>}
    <div className="drag-preview" ref={preview} hidden>
      <Icon name="send" size={15}/><span className="ellipsis"/>
    </div>
    {dropping && <div className="drop-layer"><Icon name="open" size={35}/>松开以打开工程</div>}
  </div>;
}
