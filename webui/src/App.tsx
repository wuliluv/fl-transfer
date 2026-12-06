import { useCallback, useEffect, useMemo, useRef, useState } from "react";
import type { MouseEvent } from "react";
import { bridge } from "./api";
import type { Bridge } from "./api";
import GlassCard from "./GlassCard";
import NoteStrip from "./NoteStrip";
import WaveStrip from "./WaveStrip";
import type { ClipView, FavoriteView, InsertView, OpenedProject, ProjectView, SendResult } from "./types";

type Tone = "info" | "ok" | "warn";

/** 拖到 FL 时跟着指针走的小卡片。 */
type DragPreview = { x: number; y: number; name: string; color: string };

const ICON: Record<string, string> = { pattern: "◫", audio: "∿", plugin: "◈", other: "•" };

type Category = "all" | "notes" | "plain" | "automation" | "mixer";

const CATEGORIES: [Category, string][] = [
  ["all", "全部"],
  ["notes", "带音符的"],
  ["plain", "不带音符的"],
  ["automation", "自动化"],
  ["mixer", "混音台"],
];

/** 自动化单独一类，剩下的按「这张卡上有没有音符」分。 */
function belongs(clip: ClipView, category: Category): boolean {
  if (category === "all") return true;
  if (category === "automation") return clip.automation;
  if (category === "mixer") return false;
  const notes = clip.kind === "pattern" && clip.notes.length > 0;
  return category === "notes" ? notes : !clip.automation && !notes;
}

const rgb = (c: [number, number, number] | null) =>
  c ? `rgb(${c[0]} ${c[1]} ${c[2]})` : "rgb(120 138 148)";

function sizeText(size: number): string {
  if (size >= 1_048_576) return `${(size / 1_048_576).toFixed(1)} MB`;
  if (size >= 1024) return `${Math.round(size / 1024)} KB`;
  return `${size} B`;
}

function stamp(mtime: number): string {
  const d = new Date(mtime * 1000);
  const pad = (n: number) => String(n).padStart(2, "0");
  return `${pad(d.getMonth() + 1)}-${pad(d.getDate())} ${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

export default function App() {
  const [api, setApi] = useState<Bridge | null>(null);
  const [view, setView] = useState<"projects" | "clips">("projects");
  const [projects, setProjects] = useState<ProjectView[]>([]);
  const [favorites, setFavorites] = useState<FavoriteView[]>([]);
  const [opened, setOpened] = useState<OpenedProject | null>(null);
  const [selected, setSelected] = useState<string[]>([]);
  const [filter, setFilter] = useState("");
  const [category, setCategory] = useState<Category>("all");
  const [status, setStatus] = useState("选一张工程卡片，或者点「打开工程…」挑一个文件。");
  const [tone, setTone] = useState<Tone>("info");
  const [busy, setBusy] = useState(false);
  const [target, setTarget] = useState<{
    running: boolean;
    target: null | { name: string; channels: number; nextChannel: number };
    error?: string;
    needPath?: string;
  } | null>(null);

  const say = useCallback((text: string, kind: Tone = "info") => {
    setStatus(text);
    setTone(kind);
  }, []);

  useEffect(() => {
    bridge().then(setApi);
  }, []);

  useEffect(() => {
    if (!api) return;
    // `fltransfer web some.flp` opens the project before the page exists.
    api.current().then((result) => {
      if (!result.ok) return;
      setOpened(result);
      setView("clips");
    });
  }, [api]);

  const refresh = useCallback(async () => {
    if (!api) return;
    const [list, favs] = await Promise.all([api.projects(), api.favorites()]);
    setProjects(list);
    setFavorites(favs);
  }, [api]);

  useEffect(() => {
    refresh();
  }, [refresh]);

  const openFile = useCallback(async () => {
    if (!api) return;
    setBusy(true);
    say("选一个工程文件…");
    const result = await api.open_file();
    setBusy(false);
    if (!result.ok) {
      const problem = "error" in result ? result.error : undefined;
      if (problem) say(problem, "warn");
      else say(status);
      return;
    }
    setOpened(result);
    setSelected([]);
    setView("clips");
    setFilter("");
    say(result.summary);
    refresh();
  }, [api, refresh, say, status]);



  const refreshTarget = useCallback(() => {
    if (!api) return;
    api.target().then(setTarget);
  }, [api]);

  /** FL 里开着的工程我们没在磁盘上见过：让用户指一次位置，之后就能正常拖。 */
  const askForProject = useCallback(
    async (name: string) => {
      if (!api) return;
      say(`FL 里开着 ${name}，选一下它的文件位置，之后就认得它了。`);
      const chosen = await api.pick_project();
      if (chosen.ok) {
        say(`记住了 ${chosen.name ?? name} 的位置，现在可以拖过去了。`, "ok");
        refreshTarget();
      } else if (chosen.error) {
        say(chosen.error, "warn");
      } else {
        say(`没有指定 ${name} 的位置，这次没有发送。`);
      }
    },
    [api, refreshTarget, say],
  );

  useEffect(() => {
    if (!api) return;
    let alive = true;
    const look = () => api.target().then((t) => alive && setTarget(t));
    look();
    const timer = setInterval(look, 3000);
    return () => {
      alive = false;
      clearInterval(timer);
    };
  }, [api]);

  const openProject = useCallback(
    async (path: string) => {
      if (!api) return null;
      setBusy(true);
      say("正在读工程…");
      const result = await api.open(path);
      setBusy(false);
      if (!result.ok) {
        say(result.error || "读不了这个工程。", "warn");
        return null;
      }
      setOpened(result);
      setSelected([]);
      setView("clips");
      setFilter("");
      say(result.summary);
      refresh();
      return result;
    },
    [api, refresh, say],
  );

  const toggleStar = useCallback(
    async (key: string) => {
      if (!api) return;
      const on = await api.star(key);
      setOpened((was) =>
        was ? { ...was, clips: was.clips.map((c) => (c.key === key ? { ...c, starred: on } : c)) } : was,
      );
      const name = opened?.clips.find((c) => c.key === key)?.name ?? key;
      say(on ? `已收藏「${name}」，在「工程列表」里点它就能直接回到这里。` : `已取消收藏「${name}」。`, "ok");
      refresh();
    },
    [api, opened, refresh, say],
  );

  const toggle = useCallback((key: string, event: MouseEvent) => {
    const wide = event.ctrlKey || event.metaKey || event.shiftKey;
    setSelected((was) => {
      if (wide) return was.includes(key) ? was.filter((k) => k !== key) : [...was, key];
      return was.length === 1 && was[0] === key ? [] : [key];
    });
  }, []);

  const [drag, setDrag] = useState<DragPreview | null>(null);
  const [insertsNote, setInsertsNote] = useState("");

  const saveInserts = useCallback(
    async (target: Bridge | null, name: string) => {
      if (!target) return;
      setInsertsNote("正在生成…");
      const result = await target.export_inserts();
      if (!result.ok) {
        setInsertsNote("");
        say(result.error || "这些轨道没能生成预设。", "warn");
        return;
      }
      const failed = result.failures?.length ? `，${result.failures.length} 条没成功` : "";
      const kept = result.reused ? "已经有了，直接打开：" : "";
      setInsertsNote(`${kept}${result.count} 个 .fst · ${result.folder}${failed}`);
      say(result.reused
        ? `这个工程已经存过 ${result.count} 个 .fst，直接打开文件夹`
        : `${result.count} 个混音台预设已存到 ${result.folder}`, "ok");
      void target.reveal(result.folder);
      void name;
    },
    [say],
  );

  const reportDrop = useCallback(
    (result: SendResult) => {
      setDrag(null);
      if (!result.ok) {
        say(result.error || "这次拖放没有发送。", "warn");
        if (result.needPath) void askForProject(result.needPath);
        return;
      }
      const names = (result.files ?? []).map((f) => f.split(/[\\/]/).pop()).join("、");
      say(`拖进 FL 了：${names || "1 个文件"}`, "ok");
      refreshTarget();
    },
    [askForProject, say, refreshTarget],
  );

  /** 混音台卡片点一下：把这条轨道导出的 .fst 在资源管理器里选中，用户直接拖进 FL。 */
  const revealInsert = useCallback(
    async (target: Bridge | null, number: number) => {
      if (!target) return;
      const result = await target.reveal_insert(number);
      if (!result.ok) {
        say(result.error || "没找到这条轨道的预设文件。", "warn");
        return;
      }
      say(`已在文件夹里选中 ${result.name ?? "这条轨道的预设"}，拖进 FL 就是这条轨道。`, "ok");
    },
    [say],
  );

  const send = useCallback(
    async (keys: string[]) => {
      if (!api || !keys.length) {
        say("还没选东西。先点一张卡片。", "warn");
        return;
      }
      setBusy(true);
      say("正在准备交给 FL…（Pattern 会先存一次 FL 工程，这样才知道新通道的编号）");
      const result = await api.send(keys);
      setBusy(false);
      if (!result.ok) {
        say(result.error || "发送没有完成。", "warn");
        if (result.needPath) await askForProject(result.needPath);
        return;
      }
      say(`已发送 ${result.files?.length ?? keys.length} 个文件：${(result.files ?? []).map((f) => f.split(/[\\/]/).pop()).join("、")}`, "ok");
      refreshTarget();
    },
    [api, say, refreshTarget],
  );

  const merge = useCallback(
    async (keys: string[]) => {
      if (!api || !keys.length) {
        say("还没选东西。先点一张卡片。", "warn");
        return;
      }
      setBusy(true);
      say("正在合并…");
      const result = await api.merge(keys);
      setBusy(false);
      say(result.ok ? `已合并到 ${result.path}（+${result.channels} 通道，+${result.patterns} Pattern）` : result.error || "合并没有完成。", result.ok ? "ok" : "warn");
    },
    [api, say],
  );

  const openFavorite = useCallback(
    async (fav: FavoriteView) => {
      let live = opened;
      if (!live || live.path !== fav.path) live = await openProject(fav.path);
      if (!live) return;
      setSelected([fav.key]);
      say(`已跳到「${fav.label}」。`);
      requestAnimationFrame(() => {
        document.querySelector(`[data-key="${fav.key}"]`)?.scrollIntoView({ block: "center", behavior: "smooth" });
      });
    },
    [opened, openProject, say],
  );

  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      if (event.key === "Escape") setSelected([]);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  useEffect(() => {
    // A press that ends outside the page (or after the window loses focus) would leave the
    // floating chip on screen forever, so drop it whenever the window stops being the target.
    const clear = () => setDrag(null);
    window.addEventListener("blur", clear);
    window.addEventListener("pointercancel", clear);
    return () => {
      window.removeEventListener("blur", clear);
      window.removeEventListener("pointercancel", clear);
    };
  }, []);

  const clips = useMemo(() => {
    const all = opened?.clips ?? [];
    const needle = filter.trim().toLowerCase();
    return all.filter(
      (c) =>
        belongs(c, category) && (!needle || `${c.name} ${c.detail}`.toLowerCase().includes(needle)),
    );
  }, [opened, filter, category]);

  const counts = useMemo(() => {
    const all = opened?.clips ?? [];
    return {
      all: all.length,
      notes: all.filter((c) => belongs(c, "notes")).length,
      plain: all.filter((c) => belongs(c, "plain")).length,
      automation: all.filter((c) => belongs(c, "automation")).length,
      mixer: opened?.mixer?.length ?? 0,
    };
  }, [opened]);

  /** 换分类时把旧的一页留在下面，让它顺着方向滑走（iOS 分段控件那套逻辑）。 */
  const [switching, setSwitching] = useState<{ clips: ClipView[]; dir: 1 | -1 } | null>(null);

  const pick = useCallback(
    (next: Category) => {
      if (next === category) return;
      const order = CATEGORIES.map(([id]) => id);
      const dir: 1 | -1 = order.indexOf(next) > order.indexOf(category) ? 1 : -1;
      setSwitching(clips.length ? { clips, dir } : null);
      setEnter({ dir });
      setCategory(next);
    },
    [category, clips],
  );

  /** 哪一页正在进场、从哪边来；进场动画和分类切换共用它。 */
  const [enter, setEnter] = useState<{ dir: 1 | -1 } | null>(null);

  useEffect(() => {
    if (!switching) return;
    const timer = window.setTimeout(() => setSwitching(null), 360);
    return () => window.clearTimeout(timer);
  }, [switching]);

  useEffect(() => {
    if (!enter) return;
    const timer = window.setTimeout(() => setEnter(null), 380);
    return () => window.clearTimeout(timer);
  }, [enter]);

  /** 工程列表和 Pattern 列表互为来回：在哪儿点就回另一边。 */
  const toggleView = useCallback(() => {
    if (view === "projects") {
      if (!opened) return;
      setEnter({ dir: -1 });
      setView("clips");
      return;
    }
    setSwitching(clips.length ? { clips, dir: 1 } : null);
    setEnter({ dir: 1 });
    setView("projects");
  }, [clips, opened, view]);

  return (
    <div className={`app${drag ? " dragging" : ""}`}>
      <div className="sky" aria-hidden="true" />
      <div className="grain" aria-hidden="true" />
      {drag && (
        <div className="drag-chip" style={{ left: drag.x + 16, top: drag.y + 12 }}>
          <span className="drag-chip-bar" style={{ background: drag.color }} />
          <span className="drag-chip-name">{drag.name}</span>
          <span className="drag-chip-hint">松手放进 FL</span>
        </div>
      )}

      <header className="topbar">
        <div className="brand pywebview-drag-region">
          <span className="mark">◧</span>
          <span className="name">FL Transfer</span>
        </div>
        <div className="where pywebview-drag-region">
          {opened ? (
            <>
              <span className="path">{opened.path}</span>
              <span className="meta">{opened.summary}</span>
            </>
          ) : (
            <span className="meta">还没有打开工程</span>
          )}
        </div>
        <div className="acting">
          <button className="ghost" onClick={openFile} disabled={busy} title="挑一个 .flp 或 .zip">
            打开工程…
          </button>
          <button
            className="ghost"
            onClick={toggleView}
            disabled={busy || (view === "projects" && !opened)}
            title={view === "projects" ? "回到这张工程的 Pattern" : "看别的工程"}
          >
            {view === "projects" ? "回到 Pattern" : "工程列表"}
          </button>
          <button className="ghost" onClick={refresh} disabled={busy}>
            刷新
          </button>
          <button className="primary" onClick={() => send(selected)} disabled={busy || view !== "clips"}>
            发送到 FL
          </button>
          <button className="ghost" onClick={() => merge(selected)} disabled={busy || view !== "clips"}>
            合并到工程文件
          </button>
        </div>
        <WindowKeys api={api} />
      </header>

      <main className="stage">
        {view === "projects" ? (
          <div className={`page${enter ? (enter.dir > 0 ? " in-right" : " in-left") : ""}`}>
            {favorites.length > 0 && (
              <section className="band">
                <h2>
                  收藏 <em>{favorites.length}</em>
                </h2>
                <div className="favorites">
                  {favorites.map((fav) => (
                    <GlassCard
                      key={`${fav.path}|${fav.key}`}
                      radius={12}
                      className="favorite"
                      onClick={() => openFavorite(fav)}
                      title={fav.path}
                      dim={!fav.exists}
                    >
                      <span className="star on">★</span>
                      <span className="fav-name">{fav.name}</span>
                      <span className="fav-meta">
                        {KIND(fav)} · {fav.project}
                      </span>
                    </GlassCard>
                  ))}
                </div>
              </section>
            )}
            <section className="band">
              <h2>
                工程 <em>{projects.length}</em>
              </h2>
              <div className="projects">
                {projects.length === 0 && (
                  <p className="empty-note">
                    这里只放你打开过的工程。点上面的「打开工程…」挑一个 .flp 或 .zip，
                    之后它就会留在这儿。
                  </p>
                )}
                {projects.map((entry) => (
                  <GlassCard
                    key={entry.path}
                    radius={14}
                    className="project"
                    selected={entry.open}
                    dim={entry.missing}
                    onDoubleClick={() => openProject(entry.path)}
                    onClick={() => openProject(entry.path)}
                    title={entry.path}
                  >
                    <div className="p-name">{entry.name}</div>
                    <div className="p-folder">{entry.folder}</div>
                    <div className="p-meta">
                      <span>
                        {sizeText(entry.size)} · {stamp(entry.mtime)}
                      </span>
                      <span className="p-tag">
                        {entry.stars > 0 && <b>★ {entry.stars}</b>}
                        {entry.open && <i>正在看</i>}
                      </span>
                    </div>
                  </GlassCard>
                ))}
              </div>
            </section>
          </div>
        ) : (
          <>
            <div className="toolbar">
              <input
                className="search"
                placeholder="按名字找 Pattern 或通道"
                value={filter}
                onChange={(event) => setFilter(event.target.value)}
              />
              <span className="count">
                {clips.length} / {opened?.clips.length ?? 0}
              </span>
              <button className="link" onClick={() => setSelected([])} disabled={!selected.length}>
                清空选择
              </button>
            </div>
            <nav className="chips" aria-label="分类">
              {CATEGORIES.map(([id, label]) => (
                <button
                  key={id}
                  className={`chip${category === id ? " on" : ""}`}
                  onClick={() => pick(id)}
                  aria-pressed={category === id}
                >
                  {label}
                  {id !== "all" && <em>{counts[id as "notes" | "plain" | "automation" | "mixer"]}</em>}
                </button>
              ))}
            </nav>
            <div className="clips-viewport">
              {switching && (
                <div
                  className={`clips leaving ${switching.dir > 0 ? "out-left" : "out-right"}`}
                  aria-hidden="true"
                >
                  {switching.clips.map((clip) => (
                    <div
                      key={clip.key}
                      className="ghost-card"
                      style={{ "--rail": rgb(clip.color) } as React.CSSProperties}
                    >
                      <span>{clip.name}</span>
                    </div>
                  ))}
                </div>
              )}
              <div
                className={`clips entering${enter ? (enter.dir > 0 ? " in-right" : " in-left") : ""}`}
              >
                {category === "mixer" ? (
                  (opened?.mixer ?? []).length === 0 ? (
                    <p className="empty-note">这个工程里读不到混音台。</p>
                  ) : (
                    <>
                      <div className="mixer-tools">
                        <button
                          type="button"
                          className="tool-pill"
                          disabled={!api}
                          onClick={() => void saveInserts(api, opened?.name ?? "")}
                        >
                          全部存成 .fst
                        </button>
                        <span className="mixer-hint">
                          {insertsNote || "存好后从文件夹拖进 FL，落点就是那条轨道"}
                        </span>
                      </div>
                      {(opened?.mixer ?? []).map((insert) => (
                        <InsertCard
                          key={insert.number}
                          insert={insert}
                          onReveal={() => revealInsert(api, insert.number)}
                        />
                      ))}
                    </>
                  )
                ) : (
                  clips.map((clip) => (
                    <ClipCard
                      key={clip.key}
                      api={api}
                      clip={clip}
                      selected={selected.includes(clip.key)}
                      onSelect={(event) => toggle(clip.key, event)}
                      onStar={() => toggleStar(clip.key)}
                      onDropped={(result) => reportDrop(result)}
                      onPull={setDrag}          
                    />
                  ))
                )}
              </div>
            </div>
          </>
        )}
      </main>

      <footer className={`statusbar tone-${tone}`}>
        <span className="status">{status}</span>
        <span className={`target ${target?.running ? "ok" : "off"}`}>
          {!target ? "正在找 FL…" : target.running ? "FL 已打开" : "FL 没打开"}
        </span>
        <span className="hint">
          {target?.needPath ? (
            <button className="pick" onClick={() => askForProject(target.needPath ?? "")}>
              FL 里开着 {target.needPath}，点这里指定它的位置
            </button>
          ) : category === "mixer" && view === "clips" ? (
            "点卡片 → 在文件夹里选中这条轨道的 .fst，拖进 FL 就进对应插入"
          ) : (
            "拖到 FL 就发送；点卡片选中，Ctrl / Shift 点可多选；Esc 清空"
          )}
        </span>
      </footer>
    </div>
  );
}

function KIND(fav: FavoriteView): string {
  return fav.isPattern ? "Pattern" : "通道";
}

/**
 * The window has no system frame, so these three buttons stand in for it.  The drag strip is the
 * `.pywebview-drag-region` brand / path area inside the top bar — pywebview moves the window when
 * a drag starts on an element (or inside one) carrying that class.
 */
function WindowKeys({ api }: { api: Bridge | null }) {
  return (
    <div className="winkeys">
      <button className="winkey" title="最小化" onClick={() => api?.window_minimize()}>
        ─
      </button>
      <button className="winkey" disabled title="这个窗口不放大">
        ▢
      </button>
      <button className="winkey winkey-close" title="关闭" onClick={() => api?.window_close()}>
        ✕
      </button>
    </div>
  );
}

/** 一个混音台 insert：名字、路由来的通道数、挂着的效果器链。点一下在文件夹里选中它的 .fst。 */
function InsertCard({
  insert,
  onReveal,
}: {
  insert: InsertView;
  onReveal: () => void;
}) {
  const head = insert.number === 0 ? "rgb(240 162 74)" : "rgb(146 170 182)";
  return (
    <GlassCard
      className="clip insert-card reveal-card"
      onClick={onReveal}
      title="点一下，在文件夹里选中这条轨道的 .fst，直接拖进 FL 对应轨道"
      style={{ "--rail": head } as React.CSSProperties}
    >
      <div className="clip-head">
        <span className="chip" style={{ color: head }}>
          ⇥
        </span>
        <span className="clip-name">{insert.label}</span>
        <span className="clip-detail">
          {insert.channels ? `${insert.channels} 个通道` : "没有通道"}
        </span>
      </div>
      <div className="insert-body">
        {insert.slots.length === 0 ? (
          <span className="empty">没有效果器</span>
        ) : (
          insert.slots.map((slot) => (
            <span key={slot.index} className="insert-slot">
              <em>{slot.index + 1}</em>
              {slot.label}
            </span>
          ))
        )}
      </div>
    </GlassCard>
  );
}

/**
 * Pull a card towards FL Studio: a browser cannot start a real OS drag, so the press is reported
 * to the window instead and it watches the pointer — letting go over FL is the drop.  The window
 * drops plain clicks by itself (the pointer has to travel before it counts).
 */
function usePullToDrop({
  api,
  key,
  label,
  color,
  enabled,
  onDropped,
  onPull,
}: {
  api: Bridge | null;
  key: string;
  label: string;
  color: string;
  enabled: boolean;
  onDropped: (result: SendResult) => void;
  onPull: (preview: DragPreview | null) => void;
}) {
  const [pulling, setPulling] = useState(false);
  const watch = useRef(0);

  function armPull(event: React.PointerEvent) {
    if (!api || !enabled || event.button !== 0) return;
    api.drag_begin(key).then((started) => {
      if (!started.ok) onDropped(started);
    });
    const lift = () => {
      setPulling(true);
      onPull({ x: event.clientX, y: event.clientY, name: label, color });
    };
    const follow = (move: PointerEvent) => {
      if (move.buttons === 0) return;
      onPull({ x: move.clientX, y: move.clientY, name: label, color });
    };
    const show = window.setTimeout(lift, 120);                     // a quick click never lifts
    window.addEventListener("pointermove", follow);
    let until = 0;                                                 // 0 = wait for the drop
    const stop = () => {
      window.clearInterval(watch.current);
      window.clearTimeout(show);
      window.removeEventListener("pointermove", follow);
      setPulling(false);
      onPull(null);
    };
    window.clearInterval(watch.current);
    watch.current = window.setInterval(async () => {
      const result = (await api.drag_result()) as SendResult | Record<string, never>;
      if (result && Object.keys(result).length) {
        stop();
        onDropped(result as SendResult);
      } else if (until && Date.now() > until) {
        stop();                                                 // cancelled inside the window
      }
    }, 200);

    const release = () => {
      window.removeEventListener("pointerup", release);
      api?.drag_cancel();                                       // let go inside the window
      until = Date.now() + 1500;                                // one last look, then give up
    };
    window.addEventListener("pointerup", release);
  }

  useEffect(() => () => window.clearInterval(watch.current), []);
  return { pulling, armPull };
}

function ClipCard({
  api,
  clip,
  selected,
  onSelect,
  onStar,
  onDropped,
  onPull,
}: {
  api: Bridge | null;
  clip: ClipView;
  selected: boolean;
  onSelect: (event: MouseEvent) => void;
  onStar: () => void;
  onDropped: (result: SendResult) => void;
  onPull: (preview: DragPreview | null) => void;
}) {
  const head = rgb(clip.color);
  const { pulling, armPull } = usePullToDrop({
    api,
    key: clip.key,
    label: clip.name,
    color: head,
    enabled: clip.enabled,
    onDropped,
    onPull,
  });

  return (
    <GlassCard
      radius={13}
      className={`clip${pulling ? " pulling" : ""}`}
      selected={selected}
      dim={!clip.enabled}
      onClick={onSelect}
      onPointerDown={armPull}
      title={clip.enabled ? `${clip.name}（拖到 FL 窗口里直接发送）` : clip.whyNot}
      style={{ "--rail": head } as React.CSSProperties}
    >
      <div className="clip-head">
        <span className="chip" style={{ color: head }}>
          {clip.automation ? "⤳" : (ICON[clip.kind] ?? "•")}
        </span>
        <span className="clip-name">{clip.name}</span>
        <span className="clip-detail">{clip.detail}</span>
        <button
          className={`star${clip.starred ? " on" : ""}`}
          onPointerDown={(event) => event.stopPropagation()}
          onClick={(event) => {
            event.stopPropagation();
            onStar();
          }}
          title={clip.starred ? "取消收藏" : "收藏"}
        >
          ★
        </button>
      </div>
      <div className="clip-figure">
        {clip.kind === "audio" && clip.sample && api ? (
          <WaveStrip api={api} sample={clip.sample} ink="rgba(190,220,235,0.72)" />
        ) : clip.notes.length ? (
          <NoteStrip clip={clip} ink="rgba(236,242,246,0.82)" />
        ) : (
          <span className="empty">
            {clip.automation
              ? "自动化曲线 · 随通道一起走"
              : clip.kind === "plugin"
                ? "插件 · 只传通道状态"
                : "没有可画的音符"}
          </span>
        )}
      </div>
    </GlassCard>
  );
}
