import type { ExportResult, FavoriteView, OpenedProject, ProjectView, SendResult, WaveView } from "./types";

/** Keeps a burst of calls (one waveform per sample) from waking every thread at once. */
const slots: { active: number; waiting: (() => void)[] } = { active: 0, waiting: [] };

export function withLimit<T>(work: () => Promise<T>, max = 4): Promise<T> {
  return new Promise<T>((resolve, reject) => {
    const run = () => {
      slots.active += 1;
      work()
        .then(resolve, reject)
        .finally(() => {
          slots.active -= 1;
          const next = slots.waiting.shift();
          if (next) next();
        });
    };
    if (slots.active < max) run();
    else slots.waiting.push(run);
  });
}

export interface LogEntry {
  time: string;
  category: string;
  level: "info" | "warn" | "error";
  text: string;
  session: string;
  action: string;
}
export interface LogSnapshot {
  rows: LogEntry[];
  version: string;
  folder: string;
  session: string;
  volatile: boolean;
}

export interface UpdateProgress {
  phase: "idle" | "checking" | "downloading" | "installing";
  received?: number;
  total?: number;
}

export interface Bridge {
  logs(): Promise<LogSnapshot>;
  export_logs(text: string): Promise<SendResult>;
  open_log_folder(): Promise<{ ok: boolean; error?: string }>;
  log_ui_error(message: string): Promise<void>;
  projects(): Promise<ProjectView[]>;
  appearance?(theme?: number): Promise<number>;
  sidebar_compact?(enabled?: boolean): Promise<boolean>;
  favorites(): Promise<FavoriteView[]>;
  current(): Promise<OpenedProject>;
  open(path: string): Promise<OpenedProject>;
  wave(sample: string): Promise<WaveView | null>;
  star(key: string, sourcePath?: string): Promise<boolean>;
  unstar(path: string, key: string): Promise<boolean>;
  open_favorite(path: string, key: string): Promise<OpenedProject | { ok: false; error?: string }>;
  drag_favorite(path: string, key: string): Promise<SendResult>;
  drag_asset(path: string, key: string, targetPath: string, alternate: boolean, saved: boolean): Promise<SendResult>;
  link_target(clear: boolean): Promise<SendResult & { name?: string }>;
  route_status(): Promise<{ installed: boolean; connected: boolean; stage?: string; port?: string; error?: string }>;
  install_route_driver(): Promise<SendResult>;
  install_route_helper(): Promise<SendResult>;
  drag_routes(path: string, key: string, saved: boolean): Promise<SendResult>;
  use_routes(path: string, key: string, saved: boolean, merge: boolean): Promise<SendResult & { count?: number; first?: number }>;
  target(): Promise<{ patternPath?: string; linked?: boolean; needsSave?: boolean; running: boolean; needPath?: string; error?: string; target: null | { name: string; channels: number; nextChannel: number; nextPattern: number; pid: number } }>;
  send(keys: string[], midiOnly?: boolean, saveFirst?: boolean): Promise<SendResult>;
  merge(keys: string[], midiOnly?: boolean): Promise<SendResult>;
  drag_begin(key: string, sourcePath: string, token: string): Promise<SendResult>;
  drag_automation(key: string, sourcePath: string): Promise<SendResult>;
  drag_insert(number: number, sourcePath: string): Promise<SendResult>;
  export_inserts(): Promise<ExportResult>;
  reveal(path: string): Promise<{ ok: boolean; error?: string }>;
  reveal_insert(number: number): Promise<{ ok: boolean; name?: string; path?: string; error?: string }>;
  pick_project(): Promise<{ ok: boolean; path?: string; name?: string; error?: string }>;
  open_file(): Promise<OpenedProject | { ok: false; error?: string }>;
  drag_cancel(token: string): Promise<void>;
  check_update(): Promise<{ current: string; available?: string; error?: string; installed?: "ok" | "failed" }>;
  install_update(tag: string): Promise<{ ok: boolean; cancelled?: boolean; error?: string }>;
  update_progress(): Promise<UpdateProgress>;
  cancel_update(): Promise<boolean>;
  open_release(tag: string): Promise<boolean>;
  window_topmost(enabled?: boolean): Promise<boolean>;
  window_minimize(): Promise<void>;
  window_toggle_maximize(): Promise<string>;
  window_close(): Promise<void>;
}

declare global {
  interface Window {
    pywebview?: { api: Bridge };
  }
}

const fakeProject: OpenedProject = {
  ok: true,
  path: "C:/fake/demo.flp",
  name: "demo.flp",
  summary: "FL 26.1.0 · 24 个通道 · 6 个 Pattern",
  channelCount: 24,
  patternCount: 6,
  clips: [
    ...["Intro Lead", "Keys Lead", "Piano Lead", "Vox Lead", "Square Lead", "Soul Lead"].map((name, i) => ({
      key: `p${i + 1}`, kind: "pattern" as const, name, detail: `${12 + i * 17} 个音符 · Lead`,
      color: [150, 62, 62] as [number, number, number], enabled: true, whyNot: "",
      notes: Array.from({ length: 40 }, (_, n) => [n * 96, 48, 48 + ((n * 7) % 22)]).flat(),
      length: 384, automation: false, sample: "", sampleName: "", starred: i === 1,
    })),
    ...["Kick", "808 Bass", "Pluck"].map((name, i) => ({
      key: `c${i}`, kind: "audio" as const, name, detail: "1.8 秒",
      color: [70, 92, 150] as [number, number, number], enabled: true, whyNot: "",
      notes: [], length: 0, automation: false, sample: `C:/fake/${name}.wav`, sampleName: `${name}.wav`,
      starred: false,
    })),
  ],
  mixer: [
    { number: 0, name: "Master", label: "Master", channels: 12, detail: "2 个效果器 · Fruity Soft Clipper → Fruity Limiter",
      slots: [{ index: 0, label: "Fruity Soft Clipper" }, { index: 1, label: "Fruity Limiter" }] },
    { number: 1, name: "Drums", label: "Drums", channels: 4, detail: "1 个效果器 · Fruity Parametric EQ 2",
      slots: [{ index: 0, label: "Fruity Parametric EQ 2" }] },
    { number: 2, name: "", label: "Insert 2", channels: 0, detail: "没有效果器", slots: [] },
  ],
};

const fakeBridge: Bridge = {
  async projects() {
    return Array.from({ length: 8 }, (_, i) => ({
      path: `C:/fake/project${i}.flp`, name: `project${i}.flp`, folder: "C:/fake",
      size: 400_000 + i * 91_000, mtime: Date.now() / 1000 - i * 172_800,
      missing: false, stars: i === 2 ? 1 : 0, open: i === 0,
    }));
  },
  async favorites() {
    return [{ path: "C:/fake/project2.flp", key: "p2", name: "Keys Lead", kind: "pattern",
              project: "project2.flp", isPattern: true, label: "Pattern · Keys Lead", exists: true }];
  },
  async open() { return fakeProject; },
  async current() { return fakeProject; },
  async wave() {
    return { columns: Array.from({ length: 320 }, (_, i) => [Math.sin(i / 9) * 0.6, Math.cos(i / 7) * 0.8]).flat(), seconds: 1.8 };
  },
  async star() { return true; },
  async unstar() { return true; },
  async open_favorite() { return fakeProject; },
  async drag_asset() { return { ok: false, cancelled: true }; },
  async link_target() { return { ok: false, cancelled: true }; },
  async drag_favorite() { return { ok: false, cancelled: true }; },
  async route_status() { return { installed: true, connected: true }; },
  async install_route_helper() { return { ok: true }; },
  async install_route_driver() { return { ok: true }; },
  async drag_routes() { return { ok: false, cancelled: true, route: true }; },
  async use_routes() { return { ok: false, cancelled: true }; },
  async target() { return { running: true, target: { name: "demo.flp", channels: 27, nextChannel: 27, nextPattern: 12, pid: 1 } }; },
  async send(keys) { return { ok: true, files: keys.map((k) => `${k}.fst`) }; },
  async merge() { return { ok: true, path: "C:/fake/out.flp", channels: 3, patterns: 2, missing: [] }; },
  async drag_begin(key) { return { ok: true, files: [`${key}.fst`] }; },
  async drag_insert() { return { ok: false, error: "请在 FL Transfer 桌面窗口中拖出预设。" }; },
  async export_inserts() { return { ok: true, folder: "/tmp/mixer", count: 3, failures: [] }; },
  async reveal() { return { ok: true }; },
  async reveal_insert(number: number) { return { ok: true, name: `insert-${number}.fst` }; },
  async pick_project() { return { ok: false }; },
  async open_file() { return { ok: false, error: "示例数据不能打开文件" }; },
  async drag_cancel() { return undefined; },
  async drag_automation() { return { ok: false, cancelled: true }; },
  async logs() { return { version: "dev", rows: [], session: "", folder: "", volatile: false }; },
  async open_log_folder() { return { ok: false, error: "请在桌面窗口中打开日志。" }; },
  async log_ui_error() {},
  async export_logs() { return { ok: false, cancelled: true }; },
  async check_update() { return { current: "dev" }; },
  async install_update() { return { ok: false, error: "请在 Windows 桌面版中更新。" }; },
  async update_progress() { return { phase: "idle" }; },
  async cancel_update() { return false; },
  async open_release() { return false; },
  async window_topmost(enabled) { return !!enabled; },
  async window_minimize() {},
  async window_toggle_maximize() { return "maximized"; },
  async window_close() {},
};

/**
 * pywebview fills `window.pywebview.api` asynchronously and announces it with a
 * `pywebviewready` event; the object can exist before its methods do. In a plain browser
 * only use sample data when running the Vite dev server.
 */
export function bridge(): Promise<Bridge> {
  return new Promise((resolve, reject) => {
    const started = Date.now();
    let settled = false;
    const finish = (api: Bridge) => {
      if (settled) return;
      settled = true;
      window.removeEventListener("pywebviewready", check);
      resolve(api);
    };
    const check = () => {
      if (settled) return;
      const api = window.pywebview?.api;
      if (api && typeof (api as Bridge).projects === "function") finish(api);
      else if (import.meta.env.DEV && !("pywebview" in window) && Date.now() - started > 800) finish(fakeBridge);
      else if (Date.now() - started > 12000) {
        settled = true;
        window.removeEventListener("pywebviewready", check);
        reject(new Error("没有连接到桌面窗口。请退出后重新打开 FL Transfer。"));
      }
      else setTimeout(check, 40);
    };
    window.addEventListener("pywebviewready", check);
    check();
  });
}
