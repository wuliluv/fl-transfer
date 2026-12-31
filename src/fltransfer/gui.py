"""The window: one project's patterns and samples drawn like clips in FL's playlist.

Cards can be sent to the running FL Studio, dragged out, or merged into another project file.
"""
from __future__ import annotations

import os
import queue
import subprocess
import sys
import tempfile
import threading
import time
import tkinter as tk
import tkinter.font as tkfont
from concurrent.futures import ThreadPoolExecutor
from tkinter import filedialog, messagebox, simpledialog, ttk

from . import __version__, audition, favorites, glass as glassskin, live, macos, peaks
from .flp import FLPError
from .model import PRESET, SAMPLE, Clip, Source, recent_projects

try:  # optional: real drag and drop out of the window
    from tkinterdnd2 import COPY, DND_FILES, TkinterDnD
    HAVE_DND = True
except Exception:  # noqa: BLE001 - missing package or missing native library
    HAVE_DND = False

# ---- look -----------------------------------------------------------------------------------
BG = "#1b2227"            # playlist background
PANEL = "#242c32"         # top and bottom bars
FIELD = "#161c20"
LINE = "#313b42"
TEXT = "#d3dce1"
DIM = "#7f8c94"
ACCENT = "#f5a23c"        # FL's orange
BODY = "#0f181d"          # inside of a clip
GOOD = "#6fd28a"          # something arrived
BAD = "#ef6f6c"           # something did not
PATTERN_DEFAULT = (61, 71, 77)
AUDIO_DEFAULT = (93, 133, 81)
PLUGIN_DEFAULT = (89, 108, 143)

HEAD_H = 19
CARD_R = 7                 # corner radius of every card: the glass look needs a soft edge
PLAY_W = 20                # the play button at the left end of a sample card's header
CARD_H = {"pattern": 84, "audio": 84, "plugin": 46, "other": 46}


def pane_blobs():
    """Where the colour lives behind the cards: wide, soft lights for the glass to bend."""
    return [(0.06, 0.07, 0.42, (26, 74, 96), 0.85),
            (0.95, 0.04, 0.40, (86, 54, 22), 0.75),
            (0.52, 0.42, 0.46, (40, 34, 74), 0.60),
            (0.12, 0.78, 0.40, (74, 40, 30), 0.55),
            (0.92, 0.88, 0.42, (22, 60, 70), 0.60)]
CARD_MIN_W = 250
PROJECT_H = 78             # a .flp card in the picker
FAVORITE_H = 54            # a saved pattern/channel of some project
GAP = 10
PAD = 14
SECTIONS = (("pattern", "PATTERN"), ("audio", "采样"), ("plugin", "乐器通道"), ("other", "不支持的通道"))
WAVE_COLUMNS = 420
MAX_NOTES_DRAWN = 1500
MACOS = sys.platform == "darwin"
SELECT_KEY = "Command" if MACOS else "Control"
SELECT_LABEL = "⌘ / Shift" if MACOS else "Ctrl / Shift"
TOGGLE_MODIFIER = 0x0008 if MACOS else 0x0004
MULTI_MODIFIERS = TOGGLE_MODIFIER | 0x0001


def rgb(color) -> str:
    return "#%02x%02x%02x" % tuple(max(0, min(255, int(round(v)))) for v in color)


def hexrgb(text: str) -> tuple:
    return tuple(int(text[i:i + 2], 16) for i in (1, 3, 5))


def mix(a, b, t: float) -> tuple:
    """a moved towards b by t (0..1)."""
    return tuple(x + (y - x) * t for x, y in zip(a, b))


def round_rect(cv, x0, y0, x1, y1, r: int, **kw):
    """A rounded rectangle: Tk's smoothed polygon needs every corner point twice."""
    r = int(max(0, min(r, (x1 - x0) // 2, (y1 - y0) // 2)))
    if not r:
        return cv.create_rectangle(x0, y0, x1, y1, **kw)
    pts = (x0 + r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y1 - r, x1, y1,
           x1 - r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y0 + r, x0, y0)
    return cv.create_polygon(pts, smooth=True, **kw)


def clip_color(clip: Clip) -> tuple:
    """The colour stored in the project, or FL's usual one when it is unset or too dark to read."""
    default = {"pattern": PATTERN_DEFAULT, "audio": AUDIO_DEFAULT}.get(clip.kind, PLUGIN_DEFAULT)
    c = clip.color
    if not c or len(c) < 3:
        return default
    if min(c) >= 250 or max(c) < 64:
        return default
    return tuple(c[:3])


def sample_matches(clip: Clip, query: str) -> bool:
    """Match a search against the sample file name or its channel label."""
    query = query.strip().casefold()
    if not query:
        return True
    names = (clip.name, clip.sample_name, os.path.basename(clip.sample))
    return any(query in name.casefold() for name in names if name)


def seconds_text(seconds: float) -> str:
    if seconds < 10:
        return f"{seconds:.1f} 秒"
    return f"{int(seconds) // 60}:{int(seconds) % 60:02d}"


class FlatButton(tk.Label):
    """A flat, dark button; `primary` gives the orange one, `toggle` keeps an on/off state."""

    def __init__(self, parent, text, command, primary=False, toggle=None, font=None):
        super().__init__(parent, text=text, padx=14, pady=6, cursor="hand2", font=font, borderwidth=0)
        self.command, self.primary, self.toggle = command, primary, toggle
        self.hover = False
        self.down = False
        self.bind("<ButtonPress-1>", lambda e: self._set_down(True))
        self.bind("<Enter>", lambda e: self._set_hover(True))
        self.bind("<Leave>", lambda e: self._set_hover(False))
        self.bind("<ButtonRelease-1>", self._click)
        if toggle is not None:
            toggle.trace_add("write", lambda *a: self.paint())
        self.paint()

    def _set_hover(self, on: bool) -> None:
        self.hover = on
        self.paint()

    def _set_down(self, on: bool) -> None:
        self.down = on
        self.paint()

    def _click(self, event) -> None:
        self._set_down(False)
        if 0 <= event.x <= self.winfo_width() and 0 <= event.y <= self.winfo_height():
            if self.toggle is not None:
                self.toggle.set(not self.toggle.get())
            self.command()

    def paint(self) -> None:
        if self.primary:
            bg, fg = (mix(hexrgb(ACCENT), (255, 255, 255), 0.18) if self.hover else hexrgb(ACCENT)), (27, 20, 8)
        elif self.toggle is not None and self.toggle.get():
            bg, fg = mix(hexrgb(PANEL), hexrgb(ACCENT), 0.22 if not self.hover else 0.3), hexrgb(ACCENT)
        else:
            bg, fg = (mix(hexrgb(LINE), (255, 255, 255), 0.08) if self.hover else hexrgb(LINE)), hexrgb(TEXT)
        if self.down:                                   # pressed: clearly darker until the button is let go
            bg = mix(bg, (0, 0, 0), 0.32)
        self.configure(background=rgb(bg), foreground=rgb(fg))


class SaveTimeoutDialog(simpledialog.Dialog):
    def __init__(self, app: App, detail: str):
        self.app = app
        self.detail = detail
        super().__init__(app.root, title="未确认自动保存")

    def body(self, frame) -> None:
        self.configure(background=PANEL)
        self.resizable(False, False)
        frame.configure(background=PANEL)
        tk.Label(
            frame, text=f"{self.detail}\n\n"
                        "1. 切到 FL Studio，用「文件 → 保存」，等 FL 完成保存。\n"
                        "2. 回来点「已保存，继续导入」，选择 FL 当前打开的那份工程。",
            background=PANEL, foreground=TEXT, font=self.app.f_ui, wraplength=480,
            justify="left", anchor="w"
        ).pack(fill="x", padx=PAD, pady=(PAD, 6))
        self.feedback = tk.Label(frame, background=PANEL, foreground=GOOD, font=self.app.f_small, anchor="w")
        self.feedback.pack(fill="x", padx=PAD, pady=(0, 6))

    def buttonbox(self) -> None:
        bar = tk.Frame(self, background=PANEL)
        bar.pack(fill="x", padx=PAD + 5, pady=(0, PAD))
        copy = ttk.Button(bar, text="复制本次日志", style="Dark.TButton",
                          command=lambda: self.app.copy_save_log(self.show_copy_status))
        copy.pack(side="left")
        cancel = ttk.Button(bar, text="取消", style="Dark.TButton", command=self.cancel)
        cancel.pack(side="right")
        confirm = ttk.Button(bar, text="已保存，继续导入", style="Dark.TButton", command=self.ok)
        confirm.pack(side="right", padx=(8, 6))
        self.initial_focus = copy

        def activate(event):
            event.widget.invoke()
            return "break"

        for widget in (copy, confirm, cancel):
            widget.bind("<Return>", activate)
        self.bind("<Escape>", self.cancel)

    def show_copy_status(self, text: str, tone: str) -> None:
        self.feedback.configure(text=text, foreground=GOOD if tone == "ok" else BAD)

    def apply(self) -> None:
        self.result = True


class App:
    def __init__(self, root: tk.Tk, initial: str | None = None):
        self.root = root
        self.source: Source | None = None
        self.project_clips: list[Clip] = []
        self.clips: dict[str, Clip] = {}             # cards included by the current search
        self.boxes: dict[str, tuple] = {}            # key -> x0, y0, x1, y1 on the canvas
        self.selected: list[str] = []
        self.press = None            # (root x, root y, card) of the last button press
        self.pressed: str | None = None   # card under a held mouse button
        self.flash: dict[str, tuple] = {}   # card -> (colour, label) shown briefly after sending
        self._flash_jobs: list[str] = []    # pending "clear that flash" timers, so a send can cancel them
        self._pending: list[tuple[str, str]] = []   # status text queued by worker threads
        self._bell = False                          # a worker asked for a bell; the pump rings it
        self.sending = False
        self.ghost = None            # the chip that follows the pointer while a card is carried
        self.ghost_over = None
        self.carry: list[str] = []   # cards being dragged towards FL by this window itself
        self.hover: str | None = None
        self.waves: dict[str, object] = {}           # sample path -> peaks.Wave, None (unreadable) or "wait"
        self.wave_queue: queue.Queue = queue.Queue()
        # A handful of readers is enough for a whole project: hundreds of threads for hundreds of
        # samples would only make the window harder to close.
        self.wave_pool = ThreadPoolExecutor(max_workers=4, thread_name_prefix="fltransfer-wave")
        self.view = "projects"                       # "projects": pick a file, "clips": that file's cards
        self.projects: list[dict] = []               # what the picker shows, built by load_projects()
        self.stars: dict[str, tuple] = {}            # card key -> star box, clips view only
        self._favs: list[favorites.Favorite] = []    # favourites as last read: a redraw must not hit disk
        self.content_h = 0                           # drawn height, so a card can be scrolled into view
        self.redraw_job = None
        self.player = audition.Player()
        self.playing: str | None = None              # card whose sample is being auditioned
        self.play_hover: str | None = None           # card whose play button is under the pointer
        self.play_job = None
        self.play_told = False
        self.seek = None                             # (card, fraction) of a press on a waveform, played on release

        root.title(f"FL Transfer {__version__}")
        root.geometry("900x720")
        root.minsize(820 if MACOS else 520, 440)
        root.configure(background=BG)
        self._fonts()
        self._style()

        # ---- top bar
        top = tk.Frame(root, background=PANEL)
        top.pack(fill="x")
        row = tk.Frame(top, background=PANEL)
        row.pack(fill="x", padx=PAD, pady=(12, 4))
        tk.Label(row, text="来源工程", background=PANEL, foreground=DIM, font=self.f_ui).pack(side="left")
        self.path_var = tk.StringVar()
        self.combo = ttk.Combobox(row, textvariable=self.path_var, values=recent_projects(), font=self.f_ui,
                                  style="Dark.TCombobox")
        self.combo.pack(side="left", fill="x", expand=True, padx=10, ipady=3)
        self.combo.bind("<<ComboboxSelected>>", lambda e: self.open(self.path_var.get()))
        self.combo.bind("<Return>", lambda e: self.open(self.path_var.get()))
        FlatButton(row, "浏览…", self.browse, font=self.f_ui).pack(side="left")
        FlatButton(row, "刷新", self.reload, font=self.f_ui).pack(side="left", padx=(6, 0))
        FlatButton(row, "工程列表", self.show_projects, font=self.f_ui).pack(side="left", padx=(6, 0))
        search_row = tk.Frame(top, background=PANEL)
        search_row.pack(fill="x", padx=PAD, pady=(4, 6))
        tk.Label(search_row, text="采样搜索", background=PANEL, foreground=DIM, font=self.f_ui).pack(side="left")
        self.sample_search_var = tk.StringVar()
        self.sample_search_count = tk.StringVar(value="0 / 0")
        self.sample_search = ttk.Entry(search_row, textvariable=self.sample_search_var, font=self.f_ui, style="Dark.TEntry")
        self.sample_search.pack(side="left", fill="x", expand=True, padx=10, ipady=3)
        self.sample_search.bind("<Escape>", self.clear_sample_search)
        FlatButton(search_row, "清除", self.clear_sample_search, font=self.f_ui).pack(side="left")
        tk.Label(search_row, textvariable=self.sample_search_count, background=PANEL, foreground=DIM,
                 font=self.f_small, width=10, anchor="e").pack(side="right", padx=(10, 0))
        self.sample_search_var.trace_add("write", self.search_changed)
        self.status = tk.StringVar(value="选一个保存过的 .flp 工程，或者把它拖进这个窗口")
        project_row = tk.Frame(top, background=PANEL)
        project_row.pack(fill="x", padx=PAD, pady=(0, 8))
        self.midi_only = tk.BooleanVar(value=False)
        FlatButton(project_row, "Pattern 仅导入 MIDI", self.describe_pattern_mode,
                   toggle=self.midi_only, font=self.f_ui).pack(side="right", padx=(8, 0))
        tk.Label(project_row, textvariable=self.status, background=PANEL, foreground=DIM, font=self.f_small,
                 anchor="w").pack(side="left", fill="x", expand=True)
        tk.Frame(root, background="#11161a", height=1).pack(fill="x")

        # ---- bottom bar (packed before the canvas so the canvas takes what is left)
        bottom = tk.Frame(root, background=PANEL)
        bottom.pack(side="bottom", fill="x")
        tk.Frame(root, background="#11161a", height=1).pack(side="bottom", fill="x")
        bar = tk.Frame(bottom, background=PANEL)
        bar.pack(fill="x", padx=PAD, pady=(12, 6))
        FlatButton(bar, "发送到 FL", self.send, primary=True, font=self.f_bold).pack(side="left")
        FlatButton(bar, "合并到工程文件…", self.merge, font=self.f_ui).pack(side="left", padx=(8, 0))
        FlatButton(bar, "定位文件", self.reveal, font=self.f_ui).pack(side="left", padx=(8, 0))
        self.topmost = tk.BooleanVar(value=bool(live.setting("topmost", False)))
        FlatButton(bar, "置顶", self.apply_topmost, toggle=self.topmost, font=self.f_ui).pack(side="right")
        self.save_first = tk.BooleanVar(value=bool(live.setting("save_first", False)))
        FlatButton(bar, "发 Pattern 或 Layer 前自动保存", lambda: live.set_setting("save_first", bool(self.save_first.get())),
                   toggle=self.save_first, font=self.f_ui).pack(side="right", padx=(0, 8))
        self.raw_audio = tk.BooleanVar(value=False)
        FlatButton(bar, "采样拖出为音频文件", lambda: None, toggle=self.raw_audio,
                   font=self.f_ui).pack(side="right", padx=(0, 8))
        feedback = tk.Frame(bottom, background=PANEL)
        feedback.pack(fill="x", padx=PAD, pady=(0, 10))
        self.copy_log_button = ttk.Button(feedback, text="复制本次日志", style="Dark.TButton",
                                          command=self.copy_save_log)
        self.copy_log_button.pack(side="right", anchor="n", padx=(8, 0))
        self.log = tk.Label(feedback, text="", background=PANEL, foreground=DIM, font=self.f_small, anchor="nw",
                            justify="left", height=3)
        self.log.pack(side="left", fill="x", expand=True)
        self.log.bind("<Configure>", lambda e: self.log.configure(wraplength=max(200, e.width - 4)))

        # ---- clips
        mid = tk.Frame(root, background=BG)
        mid.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(mid, background=BG, highlightthickness=0, borderwidth=0)
        self.scroll = ttk.Scrollbar(mid, orient="vertical", command=self.canvas.yview, style="Dark.Vertical.TScrollbar")
        self.canvas.configure(yscrollcommand=self.on_scroll)
        self.scroll.pack(side="right", fill="y")
        self.canvas.pack(side="left", fill="both", expand=True)
        self.canvas.bind("<Configure>", lambda e: self.redraw_soon())
        self.canvas.bind("<Button-1>", self.click)
        self.canvas.bind("<Double-Button-1>", self.double_click)
        self.canvas.bind("<Motion>", self.motion)
        self.canvas.bind("<B1-Motion>", self.carry_move, add="+")
        self.canvas.bind("<ButtonRelease-1>", self.carry_drop, add="+")
        self.canvas.bind("<Leave>", self.leave)
        self.canvas.bind("<MouseWheel>", self.wheel)
        self.canvas.bind("<Button-4>", lambda e: self.wheel(e, -1))
        self.canvas.bind("<Button-5>", lambda e: self.wheel(e, 1))
        root.bind(f"<{SELECT_KEY}-a>", self.select_all)
        root.bind("<Escape>", lambda e: self.select([]))
        root.bind("<space>", self.space)

        if getattr(root, "TkdndVersion", None):
            self.canvas.drag_source_register(1, DND_FILES)
            self.canvas.dnd_bind("<<DragInitCmd>>", self.drag_init)
            self.canvas.dnd_bind("<<DragEndCmd>>", self.drag_end)
            root.drop_target_register(DND_FILES)
            root.dnd_bind("<<Drop>>", self.dropped)
        if MACOS:
            root.createcommand("::tk::mac::OpenDocument", self.open_documents)
        self.say("先点一张工程卡片，再点里面的 Pattern 或通道卡片。卡片右上角的 ☆ 把这一项收藏起来，"
                 "以后在「工程列表」里点一下就直接跳过去。\n"
                 "选中卡片后可发送到 FL 或合并到工程文件。双击卡片也可以发送（采样双击标题栏）。"
                 f"{SELECT_LABEL} 点击可多选。也可以把卡片直接拖进 FL。")
        self.load_projects()
        self.apply_topmost()
        if initial:
            self.open(initial)
        root.after(1000, self.watch)
        root.after(80, self.poll_waves)

    # ---- look ---------------------------------------------------------------------------
    def _fonts(self) -> None:
        families = set(tkfont.families(self.root))
        family = next((f for f in ("Microsoft YaHei UI", "Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC",
                                   "Segoe UI") if f in families), tkfont.nametofont("TkDefaultFont").actual("family"))
        self.f_ui = tkfont.Font(root=self.root, family=family, size=10)
        self.f_bold = tkfont.Font(root=self.root, family=family, size=10, weight="bold")
        self.f_small = tkfont.Font(root=self.root, family=family, size=9)
        self.f_clip = tkfont.Font(root=self.root, family=family, size=9)
        self.f_section = tkfont.Font(root=self.root, family=family, size=9, weight="bold")
        self.f_big = tkfont.Font(root=self.root, family=family, size=13)

    def _style(self) -> None:
        style = ttk.Style(self.root)
        try:
            style.theme_use("clam")
        except tk.TclError:
            pass
        style.configure("Dark.TCombobox", fieldbackground=FIELD, background=LINE, foreground=TEXT, arrowcolor=TEXT,
                        bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, insertcolor=TEXT, padding=4)
        style.map("Dark.TCombobox", fieldbackground=[("readonly", FIELD)], foreground=[("readonly", TEXT)],
                  bordercolor=[("focus", ACCENT)], selectbackground=[("!focus", FIELD)],
                  selectforeground=[("!focus", TEXT)])
        style.configure("Dark.TEntry", fieldbackground=FIELD, foreground=TEXT, insertcolor=TEXT,
                        bordercolor=LINE, lightcolor=FIELD, darkcolor=FIELD, padding=4)
        style.map("Dark.TEntry", fieldbackground=[("focus", FIELD)], foreground=[("disabled", DIM)],
                  bordercolor=[("focus", ACCENT)])
        style.configure("Dark.TButton", background=LINE, foreground=TEXT, bordercolor=LINE, lightcolor=LINE,
                        darkcolor=LINE, focuscolor=ACCENT, font=self.f_ui, padding=(10, 6))
        style.map("Dark.TButton", background=[("pressed", FIELD), ("active", "#46535c")],
                  bordercolor=[("focus", ACCENT)])
        style.configure("Dark.Vertical.TScrollbar", background=LINE, troughcolor=BG, bordercolor=BG, arrowcolor=DIM,
                        lightcolor=LINE, darkcolor=LINE, gripcount=0)
        style.map("Dark.Vertical.TScrollbar", background=[("active", "#46535c")])
        for key, value in (("background", FIELD), ("foreground", TEXT), ("selectBackground", ACCENT),
                           ("selectForeground", "#1b1408"), ("font", self.f_ui)):
            self.root.option_add(f"*TCombobox*Listbox.{key}", value)

    # ---- source -------------------------------------------------------------------------
    def say(self, text: str, tone: str = "") -> None:
        """Status text. tone "ok" / "bad" / "busy" colours it and lights the bar up for a moment."""
        if threading.current_thread() is not threading.main_thread():
            self._pending.append((text, tone))   # only the main thread may touch Tk; pump_ui() drains this
            return
        self.log_text = text
        ink = {"ok": GOOD, "bad": BAD, "busy": ACCENT}.get(tone, DIM)
        self.log.configure(text=text, foreground=ink)
        if tone in ("ok", "bad"):
            glow = rgb(mix(hexrgb(PANEL), hexrgb(ink), 0.28))
            self.log.configure(background=glow)
            self.root.after(450, lambda: self.log.configure(background=PANEL))
            self.root.after(6000, lambda: self.log_text == text and self.log.configure(foreground=TEXT))

    def apply_topmost(self) -> None:
        """Off unless asked for: FL must stay reachable while cards are carried onto it."""
        on = bool(self.topmost.get())
        self.root.attributes("-topmost", on)
        live.set_setting("topmost", on)

    def browse(self) -> None:
        if self.sending:
            return
        path = filedialog.askopenfilename(title="选择来源工程", filetypes=[("FL Studio 工程", "*.flp")])
        if path:
            self.open(path)

    # ---- the project picker ---------------------------------------------------------------
    @staticmethod
    def _same_file(a: str, b: str) -> bool:
        return os.path.normcase(os.path.abspath(a)) == os.path.normcase(os.path.abspath(b))

    def load_projects(self) -> None:
        """Recently opened files plus every project that has a favourite, newest first.

        Only stat() is used, so a picker with two dozen projects opens instantly; the version and
        the pattern count are what opening a card is for.
        """
        self._favs = [f for f in favorites.load() if f.kind in ("pattern", "channel")]
        paths = list(recent_projects())
        paths += [fav.path for fav in self._favs]
        if self.source:
            paths.append(self.source.path)
        seen: dict[str, dict] = {}
        for path in paths:
            full = os.path.abspath(path)
            tag = os.path.normcase(full)
            if tag in seen:
                continue
            entry = {"path": full, "name": os.path.basename(full), "folder": os.path.dirname(full),
                     "size": 0, "mtime": 0.0, "missing": True}
            try:
                info = os.stat(full)
            except OSError:
                pass
            else:
                entry.update(size=info.st_size, mtime=info.st_mtime, missing=False)
            seen[tag] = entry
        self.projects = sorted(seen.values(), key=lambda e: (-e["mtime"], e["name"].casefold()))

    def show_projects(self) -> None:
        if self.sending:
            return
        self.load_projects()
        self.view = "projects"
        self.canvas.yview_moveto(0)
        self.say("点一张工程卡片打开它。上面的「收藏」是各个工程里标过星的 Pattern 和通道，点一下直接跳过去。")
        self.redraw()

    def toggle_favorite(self, key: str) -> None:
        """Star or unstar one card of the open project."""
        clip = self.clips.get(key)
        if clip is None or self.source is None:
            return
        from . import presets
        try:
            on = presets.toggle(self.source, key)
        except (OSError, ValueError, FLPError) as exc:
            self.say(f"收藏没存上：{exc}", "bad")
            return
        self._favs = [f for f in favorites.load() if f.kind in ("pattern", "channel")]
        if on:
            self.say(f"已收藏「{clip.name}」。“工程列表”里点它就能直接回到这里。", "ok")
        else:
            self.say(f"已取消收藏「{clip.name}」。")
        self.redraw_soon()

    def open_favorite(self, spec: str) -> None:
        """A favourite is "path|key": open that project, then jump to the card."""
        path, _, key = spec.rpartition("|")
        if not path:
            return
        item = favorites.find(path, key)
        if item and item.saved and item.saved.is_file():
            path, key = str(item.saved), item.saved_key
        if not (self.source and self._same_file(self.source.path, path)):
            if not self.open(path):
                return
        self.reveal_key(key)

    def reveal_key(self, key: str) -> None:
        clip = self.clips.get(key)
        if clip is None:
            self.say("这个工程里已经没有那张卡片了，收藏可能过期了。", "bad")
            return
        if self.view != "clips":
            self.view = "clips"                          # the favourite is a card inside the project
        self.select([key])
        self.describe()
        self.redraw()
        box = self.boxes.get(key)
        if box and self.content_h:
            self.canvas.yview_moveto(max(0.0, (box[1] - PAD * 3) / self.content_h))

    def open(self, path: str) -> bool:
        if self.sending:
            self.path_var.set(self.source.path)
            return False
        path = os.path.abspath(path.strip().strip('"'))
        try:
            source = Source(path)
            clips = source.clips()
        except (FLPError, OSError) as exc:
            self.path_var.set(self.source.path if self.source else "")
            live.record_project_read_failure(path, str(exc))
            self.say(f"打不开 {path}\n{exc}", "bad")
            return False
        if self.source and os.path.normcase(os.path.abspath(self.source.path)) != os.path.normcase(path):
            self.selected.clear()
            self.flash.clear()
            self.hover = self.play_hover = None
            self.press = self.pressed = self.seek = None
            self.carry.clear()
            self.ghost_hide()
            self.canvas.configure(cursor="")
            if self.playing:
                self.stop_play()
        self.source = source
        self.path_var.set(source.path)
        if MACOS:
            recent = recent_projects()
            if not recent or recent[0] != path:
                recent = [path] + [item for item in recent if item != path][:24]
                live.set_setting("recent_projects", recent)
            self.combo.configure(values=recent)
        self.fill(clips)
        self.load_projects()                 # the picker now knows this file's size and time
        return True

    def open_documents(self, *paths) -> None:
        for path in paths:
            if path.casefold().endswith(".flp"):
                self.open(path)
                break

    def reload(self) -> None:
        if self.source:
            self.open(self.source.path)

    def watch(self) -> None:
        if not self.sending and not self.press and not self.carry and self.source and self.source.changed_on_disk():
            if self.open(self.source.path):
                self.say("来源工程已重新保存，内容已刷新。")
        live.reap()
        self.root.after(1000, self.watch)

    def fill(self, clips: list[Clip] | None = None) -> None:
        self.view = "clips"
        self.project_clips = self.source.clips() if clips is None else clips
        self.status.set(f"{os.path.basename(self.source.path)}  ·  {self.source.summary()}")
        wanted = {clip.sample for clip in self.project_clips if clip.sample}
        for path in [p for p in self.waves if p not in wanted]:
            del self.waves[path]           # opened another project: its samples are not coming back
        for clip in self.project_clips:
            if clip.sample and clip.sample not in self.waves:
                self.waves[clip.sample] = "wait"
                self.wave_pool.submit(self._load_wave, clip.sample)
        self.canvas.yview_moveto(0)
        self.search_changed()

    @property
    def rows(self) -> dict:                 # kept for scripts that list what the window shows
        return self.clips

    def _load_wave(self, path: str) -> None:
        try:
            wave = peaks.read(path, WAVE_COLUMNS)
        except Exception:  # noqa: BLE001 - a broken file must not take the window down
            wave = None
        self.wave_queue.put((path, wave))

    def clear_sample_search(self, event=None):
        self.sample_search_var.set("")
        return "break"

    def search_changed(self, *_args) -> None:
        query = self.sample_search_var.get().strip()
        self.clips = {}
        total_samples = 0
        matched_samples = 0
        for clip in self.project_clips:
            if clip.kind == "audio":
                total_samples += 1
                if not sample_matches(clip, query):
                    continue
                matched_samples += 1
            self.clips[clip.key] = clip
        self.sample_search_count.set(f"{matched_samples} / {total_samples}")
        previous = self.selected
        self.selected = [key for key in previous if key in self.clips and self.clips[key].enabled]
        if self.selected != previous:
            if self.selected:
                self.describe()
            else:
                self.say("当前没有选中卡片。")
        if self.playing and (self.playing not in self.clips or self.clips[self.playing].sample != self.player.path):
            self.stop_play()
        self.redraw(scroll_to_samples=bool(query))

    def poll_waves(self) -> None:
        got = False
        try:
            while True:
                path, wave = self.wave_queue.get_nowait()
                self.waves[path] = wave
                got = True
        except queue.Empty:
            pass
        if got:
            self.redraw_soon()
        self.root.after(120, self.poll_waves)

    # ---- drawing ------------------------------------------------------------------------
    def redraw_soon(self) -> None:
        if self.redraw_job is None:
            self.redraw_job = self.root.after(30, self.redraw)

    # ---- the glass pane ------------------------------------------------------------------
    def on_scroll(self, first, last) -> None:
        """Every path that scrolls ends here, so the scrollbar always follows the canvas."""
        self.scroll.set(first, last)

    def wheel(self, event, step: int = 0) -> None:
        self.canvas.yview_scroll(step if step else (-1 if event.delta > 0 else 1), "units")

    def backdrop(self, cv, width: int, height: int) -> None:
        """One image at the bottom of the stack; the cards above are cut out of exactly this."""
        item = cv.create_image(0, 0, image=self.pane_image(int(width), int(height)), anchor="nw",
                               tags="glass")
        cv.tag_lower("glass")

    def pane_array(self, width: int, height: int):
        """The pane as pixels. Cards sample it, so it has to line up with the canvas."""
        if not glassskin.available():
            return None
        key = (int(width), int(height))
        if getattr(self, "_pane_arr", None) is None or getattr(self, "_pane_key", None) != key:
            self._pane_arr = glassskin.pane(int(width), int(height), pane_blobs())
            self._pane_key = key
            self._card_cache = {}                        # every card was cut from the old pane
        return self._pane_arr

    def pane_image(self, width: int, height: int):
        key = (int(width), int(height))
        if getattr(self, "_pane_img_key", None) != key or getattr(self, "_pane_img", None) is None:
            arr = self.pane_array(width, height)
            self._pane_img = (tk.PhotoImage(data=glassskin.base64_of_rgb(arr)) if arr is not None
                              else self._paint_pane(int(width), int(height)))
            self._pane_img_key = key
        return self._pane_img

    def glass_card(self, x0: int, y0: int, x1: int, y1: int, head):
        """A card cut out of the pane: refracted backdrop, chromatic rim, Fresnel highlight."""
        arr = getattr(self, "_pane_arr", None)
        w, h = int(x1 - x0), int(y1 - y0)
        if arr is None or w < 12 or h < 12 or int(y0) + h > arr.shape[0] or int(x0) + w > arr.shape[1]:
            return None
        key = (int(x0), int(y0), w, h, head)
        cache = getattr(self, "_card_cache", None)
        if cache is None:
            cache = self._card_cache = {}
        img = cache.get(key)
        if img is None:
            img = tk.PhotoImage(data=glassskin.as_base64(
                glassskin.card(arr, int(x0), int(y0), w, h, CARD_R, tint=head, header=HEAD_H)))
            cache[key] = img
        return img

    @staticmethod
    def _paint_pane(width: int, height: int):
        """Painted at a tenth of the size and zoomed up: smooth light, no dithering, cheap."""
        step = 10
        sw, sh = max(-(-width // step), 1), max(-(-height // step), 1)
        top, bottom = hexrgb(BG), hexrgb("#0d1216")
        glows = [(0.10 * width, 0.96 * height, 0.42 * width, (44, 33, 18)),
                 (1.02 * width, 0.04 * height, 0.34 * width, (14, 34, 40)),
                 (0.60 * width, 1.06 * height, 0.44 * width, (26, 20, 42))]
        rows = []
        for y in range(sh):
            y8 = y * step
            base = mix(top, bottom, (y8 / max(height - 1, 1)) ** 0.9)
            row = []
            for x in range(sw):
                x8 = x * step
                colour = base
                for gx, gy, gr, tone in glows:
                    d2 = (x8 - gx) ** 2 + (y8 - gy) ** 2
                    if d2 < gr * gr:
                        i = 1 - (d2 ** 0.5) / gr
                        colour = mix(colour, tone, 0.6 * i * i)
                row.append(rgb(colour))
            rows.append("{" + " ".join(row) + "}")
        image = tk.PhotoImage(width=sw, height=sh)
        image.put(" ".join(rows))
        return image.zoom(step, step)

    def redraw(self, scroll_to_samples: bool = False) -> None:
        self.redraw_job = None
        cv = self.canvas
        cv.delete("all")
        self.boxes = {}
        self.stars = {}
        self._favs = [f for f in favorites.load() if f.kind in ("pattern", "channel")]
        width = max(cv.winfo_width(), 2 * PAD + CARD_MIN_W)
        if self.view == "projects":
            self.redraw_projects(cv, width)
            return
        if not self.project_clips:
            cv.create_text(width // 2, max(cv.winfo_height() // 2 - 12, 60), text="把 .flp 工程拖到这里",
                           fill=DIM, font=self.f_big)
            cv.create_text(width // 2, max(cv.winfo_height() // 2 + 16, 88),
                           text="或者在上面选择最近打开的工程", fill="#56626a", font=self.f_ui)
            cv.configure(scrollregion=(0, 0, width, cv.winfo_height()))
            self.backdrop(cv, width, cv.winfo_height())
            return
        inner = width - 2 * PAD
        cols = max(1, (inner + GAP) // (CARD_MIN_W + GAP))
        card_w = (inner - GAP * (cols - 1)) / cols
        y = PAD
        sample_top = 0
        query = self.sample_search_var.get().strip()
        for kind, title in SECTIONS:
            group = [c for c in self.clips.values() if c.kind == kind]
            if not group and not (kind == "audio" and query):
                continue
            if kind == "audio":
                sample_top = y - PAD
            y = self.section_head(cv, width, y, title, len(group))
            if not group:
                cv.create_text(PAD, y + 7, text="没有找到匹配的采样", anchor="w", fill=DIM, font=self.f_ui)
                y += 32
                continue
            h = CARD_H[kind]
            for i, clip in enumerate(group):
                x0 = PAD + (i % cols) * (card_w + GAP)
                y0 = y + (i // cols) * (h + GAP)
                box = (int(x0), int(y0), int(x0 + card_w), int(y0 + h))
                self.boxes[clip.key] = box
                self.draw_clip(clip, *box)
            y += -(-len(group) // cols) * (h + GAP) + 8
        height = max(y + PAD - 8, cv.winfo_height())
        self.content_h = height
        cv.configure(scrollregion=(0, 0, width, height))
        self.backdrop(cv, width, height)
        if scroll_to_samples:
            cv.yview_moveto(sample_top / height)
        self.draw_marks()

    def section_head(self, cv, width: int, y: int, title: str, count: int, mark: str = "") -> int:
        """A section label with its count and the rule that runs to the right edge."""
        label = f"{mark} {title}".strip()
        cv.create_text(PAD, y + 8, text=label, anchor="w", fill=DIM, font=self.f_section)
        tw = self.f_section.measure(label)
        text = str(count)
        cv.create_text(PAD + tw + 8, y + 8, text=text, anchor="w", fill="#56626a", font=self.f_small)
        cv.create_line(PAD + tw + self.f_small.measure(text) + 18, y + 8, width - PAD, y + 8, fill="#262f35")
        return y + 24

    def redraw_projects(self, cv, width: int) -> None:
        """The picker: favourites on top, then one card per project."""
        inner = width - 2 * PAD
        cols = max(1, (inner + GAP) // (CARD_MIN_W + GAP))
        card_w = (inner - GAP * (cols - 1)) / cols
        query = self.sample_search_var.get().strip().casefold()
        favs = [f for f in self._favs if not query or query in f"{f.name} {f.project}".casefold()]
        projs = [p for p in self.projects
                 if not query or query in p["name"].casefold() or query in p["folder"].casefold()]
        self.sample_search_count.set(f"{len(projs)} / {len(self.projects)}")
        y = PAD
        if favs:
            y = self.section_head(cv, width, y, "收藏", len(favs), "★")
            for i, fav in enumerate(favs):
                x0 = PAD + (i % cols) * (card_w + GAP)
                y0 = y + (i // cols) * (FAVORITE_H + GAP)
                box = (int(x0), int(y0), int(x0 + card_w), int(y0 + FAVORITE_H))
                self.boxes[f"fav:{fav.path}|{fav.key}"] = box
                self.draw_favorite(fav, *box)
            y += -(-len(favs) // cols) * (FAVORITE_H + GAP) + 8
        y = self.section_head(cv, width, y, "工程", len(projs))
        if not projs:
            cv.create_text(PAD, y + 7, text="没有找到工程。把 .flp 拖进窗口，或者用上面的「浏览…」打开一个。",
                           anchor="w", fill=DIM, font=self.f_ui)
            y += 32
        else:
            for i, entry in enumerate(projs):
                x0 = PAD + (i % cols) * (card_w + GAP)
                y0 = y + (i // cols) * (PROJECT_H + GAP)
                box = (int(x0), int(y0), int(x0 + card_w), int(y0 + PROJECT_H))
                self.boxes[f"proj:{entry['path']}"] = box
                self.draw_project(entry, *box)
            y += -(-len(projs) // cols) * (PROJECT_H + GAP) + 8
        height = max(y + PAD - 8, cv.winfo_height())
        self.content_h = height
        cv.configure(scrollregion=(0, 0, width, height))
        self.backdrop(cv, width, height)
        self.root.after_idle(self.draw_marks)

    def draw_project(self, entry: dict, x0: int, y0: int, x1: int, y1: int) -> None:
        cv = self.canvas
        open_now = bool(self.source) and self._same_file(self.source.path, entry["path"])
        edge = ACCENT if open_now else rgb(mix(hexrgb(PANEL), (255, 255, 255), 0.14))
        card = self.glass_card(x0, y0, x1, y1, hexrgb(FIELD))
        if card is not None:
            cv.create_image(x0, y0, image=card, anchor="nw")
            round_rect(cv, x0, y0, x1, y1, CARD_R, outline=edge, width=2 if open_now else 1)
        else:
            round_rect(cv, x0, y0, x1, y1, CARD_R, fill=PANEL, outline=edge, width=2 if open_now else 1)
            cv.create_rectangle(x0 + 5, y0 + 2, x1 - 2, y0 + 3, fill="#ffffff", outline="", stipple="gray12")
        cv.create_rectangle(x0, y0 + 9, x0 + 4, y1 - 9, fill=ACCENT if open_now else "#33424c", outline="")
        cv.create_text(x0 + 14, y0 + 17, text=self.fit(entry["name"], self.f_bold, x1 - x0 - 30),
                       anchor="w", fill=TEXT, font=self.f_bold)
        cv.create_text(x0 + 14, y0 + 38, text=self.fit(entry["folder"], self.f_small, x1 - x0 - 30),
                       anchor="w", fill=DIM, font=self.f_small)
        notes = [self.size_text(entry["size"]) if not entry["missing"] else "文件不在了",
                 time.strftime("%m-%d %H:%M", time.localtime(entry["mtime"])) if entry["mtime"] else ""]
        starred = sum(1 for fav in self._favs if self._same_file(fav.path, entry["path"]))
        if starred:
            notes.append(f"★ {starred}")
        if open_now:
            notes.append("正在看")
        cv.create_text(x0 + 14, y0 + 58, text=" · ".join(n for n in notes if n), anchor="w",
                       fill=BAD if entry["missing"] else "#56626a", font=self.f_small)

    def draw_favorite(self, fav: favorites.Favorite, x0: int, y0: int, x1: int, y1: int) -> None:
        cv = self.canvas
        card = self.glass_card(x0, y0, x1, y1, hexrgb(FIELD))
        if card is not None:
            cv.create_image(x0, y0, image=card, anchor="nw")
            round_rect(cv, x0, y0, x1, y1, CARD_R, outline=rgb(mix(hexrgb(FIELD), (255, 255, 255), 0.12)))
        else:
            round_rect(cv, x0, y0, x1, y1, CARD_R, fill=FIELD, outline=rgb(mix(hexrgb(FIELD), (255, 255, 255), 0.12)))
            cv.create_rectangle(x0 + 6, y0 + 2, x1 - 2, y0 + 3, fill="#ffffff", outline="", stipple="gray12")
        cv.create_text(x0 + 12, y0 + 16, text="★", fill=ACCENT, font=self.f_small)
        cv.create_text(x0 + 30, y0 + 16, text=self.fit(fav.name, self.f_ui, x1 - x0 - 46), anchor="w",
                       fill=TEXT, font=self.f_ui)
        kind = "Pattern" if fav.is_pattern else "通道"
        cv.create_text(x0 + 30, y0 + 36, text=self.fit(f"{kind} · {fav.project}", self.f_small, x1 - x0 - 46),
                       anchor="w", fill=DIM, font=self.f_small)

    @staticmethod
    def size_text(size: int) -> str:
        if size >= 1024 * 1024:
            return f"{size / 1024 / 1024:.1f} MB"
        return f"{max(1, round(size / 1024))} KB"

    def fit(self, text: str, font, width: float) -> str:
        if width <= 0:
            return ""
        if font.measure(text) <= width:
            return text
        while text and font.measure(text + "…") > width:
            text = text[:-1]
        return text + "…" if text else ""

    def draw_clip(self, clip: Clip, x0: int, y0: int, x1: int, y1: int, wash=None) -> None:
        """One card. wash = (colour, how much of it in the body, how much in the header) for a state look."""
        cv = self.canvas
        base = clip_color(clip)
        bg = hexrgb(BG)
        fade = 0.0 if clip.enabled else 0.62
        head = mix(base, bg, fade)
        body = mix(mix(base, hexrgb(BODY), 0.86), bg, fade)
        ink = mix(mix(base, (255, 255, 255), 0.62), bg, fade)          # notes and waveform
        name_ink = mix(mix(base, (255, 255, 255), 0.80), bg, fade)
        sub_ink = mix(mix(base, (255, 255, 255), 0.42), bg, fade)
        if wash:
            tone, in_body, in_head = wash
            body, head = mix(body, tone, in_body), mix(head, tone, in_head)
            ink = mix(ink, (255, 255, 255), 0.25)
            if in_head >= 0.6 and sum(tone) > 380:        # bright header: dark lettering
                name_ink, sub_ink = (22, 18, 10), mix((22, 18, 10), head, 0.35)
        card = self.glass_card(x0, y0, x1, y1, head)
        if card is not None:
            cv.create_image(x0, y0, image=card, anchor="nw")
        else:                                                     # no numpy: painted card
            round_rect(cv, x0, y0, x1, y1, CARD_R, fill=rgb(mix(body, (255, 255, 255), 0.10)), outline="")
            round_rect(cv, x0 + 1, y0 + 1, x1 - 1, y1 - 1, CARD_R - 1, fill=rgb(body), outline="")
            round_rect(cv, x0 + 1, y0 + 1, x1 - 1, y0 + HEAD_H, CARD_R - 1, fill=rgb(head), outline="")
            cv.create_rectangle(x0 + 1, y0 + HEAD_H - 8, x1 - 1, y0 + HEAD_H, fill=rgb(head), outline="")
            cv.create_rectangle(x0 + 1, y0 + 2, x1 - 1, y0 + 3,          # lit top edge
                                fill=rgb(mix(head, (255, 255, 255), 0.18)), outline="")
            cv.create_rectangle(x0 + 1, y1 - 6, x1 - 1, y1 - 1,          # shade at the foot
                                fill=rgb(mix(body, (0, 0, 0), 0.15)), outline="")
        if self.can_play(clip):                           # the icon of a sample that can be heard is a button
            round_rect(cv, x0 + 1, y0 + 3, x0 + PLAY_W - 1, y0 + HEAD_H - 1, 4, outline="",
                       fill=rgb(mix(head, (0, 0, 0), 0.30)))
        self.draw_icon(clip.kind, x0 + 6, y0 + HEAD_H // 2, rgb(name_ink))
        detail = clip.detail
        wave = self.waves.get(clip.sample) if clip.sample else None
        if clip.kind == "audio" and isinstance(wave, peaks.Wave) and wave.seconds:
            detail = seconds_text(wave.seconds)
        room = x1 - x0 - 40                                 # keep clear of the star at the right end
        shown = self.fit(clip.name, self.f_clip, room)
        cv.create_text(x0 + 20, y0 + HEAD_H // 2, text=shown, anchor="w", fill=rgb(name_ink), font=self.f_clip)
        left = room - self.f_clip.measure(shown) - 14
        if clip.kind in ("pattern", "audio") and left > 40:
            cv.create_text(x1 - 20, y0 + HEAD_H // 2, text=self.fit(detail, self.f_small, left), anchor="e",
                           fill=rgb(sub_ink), font=self.f_small)
        starred = self._starred(clip)
        sx = x1 - 10
        cv.create_text(sx, y0 + HEAD_H // 2, text="★" if starred else "☆",
                       fill=ACCENT if starred else rgb(mix(sub_ink, bg, 0.40)), font=self.f_small)
        self.stars[clip.key] = (sx - 9, y0, sx + 9, y0 + HEAD_H)
        bx0, by0, bx1, by1 = x0, y0 + HEAD_H, x1, y1
        if clip.kind == "pattern":
            self.draw_notes(clip, bx0, by0, bx1, by1, rgb(ink), rgb(mix(body, (255, 255, 255), 0.05)))
        elif clip.kind == "audio":
            self.draw_wave(clip, wave, bx0, by0, bx1, by1, rgb(ink), rgb(sub_ink), rgb(body))
        elif clip.curve:
            coords = [(bx0 + 5 + t * (bx1 - bx0 - 10), by1 - 5 - y * (by1 - by0 - 10), dot)
                      for t, y, dot in clip.curve]
            cv.create_line(*[v for x, y, _ in coords for v in (x, y)], fill=rgb(ink), width=2)
            if clip.point_count <= 24:
                for x, y, dot in coords:
                    if dot:
                        cv.create_oval(x-2, y-2, x+2, y+2, fill=rgb(body), outline=rgb(ink))
        else:
            cv.create_text(bx0 + 8, (by0 + by1) // 2, text=self.fit(clip.detail, self.f_small, x1 - x0 - 16),
                           anchor="w", fill=rgb(sub_ink), font=self.f_small)

    def _starred(self, clip: Clip) -> bool:
        if self.source is None:
            return False
        path = self.source.path
        return any(fav.key == clip.key and self._same_file(fav.path, path) for fav in self._favs)

    def draw_icon(self, kind: str, x: int, cy: int, color: str) -> None:
        cv = self.canvas
        if kind == "pattern":                      # three short rows, like FL's pattern clip mark
            for i, dy in enumerate((-3, 0, 3)):
                cv.create_line(x + (2 if i == 1 else 0), cy + dy, x + 8, cy + dy, fill=color)
        elif kind == "audio":                      # small play arrow
            cv.create_polygon(x + 1, cy - 4, x + 8, cy, x + 1, cy + 4, fill=color, outline="")
        else:                                      # plug
            cv.create_rectangle(x + 1, cy - 3, x + 7, cy + 3, outline=color)
            cv.create_line(x + 4, cy - 3, x + 4, cy + 4, fill=color)

    def draw_notes(self, clip: Clip, x0, y0, x1, y1, color: str, grid: str) -> None:
        cv = self.canvas
        w, h = x1 - x0, y1 - y0
        if not clip.notes or clip.length <= 0:
            return
        bar = self.source.project.ppq * 4 if self.source else clip.length
        bars = clip.length // max(1, bar)
        if 1 < bars <= 64:
            for i in range(1, bars):
                gx = x0 + w * i / bars
                cv.create_line(gx, y0, gx, y1, fill=grid)
        notes = clip.notes
        if len(notes) > MAX_NOTES_DRAWN:
            notes = notes[::len(notes) // MAX_NOTES_DRAWN + 1]
        keys = [n[2] for n in notes]
        low, high = min(keys), max(keys)
        span = high - low
        pad = 6
        room = h - 2 * pad
        thick = max(2.0, min(4.0, room / (span + 1)))
        for pos, length, key, _ in notes:
            nx0 = x0 + 1 + (w - 2) * pos / clip.length
            nx1 = x0 + 1 + (w - 2) * min(clip.length, pos + max(length, 1)) / clip.length
            nx1 = max(nx1 - 1, nx0 + 2)
            ny = (y0 + h / 2 - thick / 2) if span == 0 else y0 + pad + (room - thick) * (high - key) / span
            cv.create_rectangle(nx0, ny, nx1, ny + thick, fill=color, outline="")

    def draw_wave(self, clip: Clip, wave, x0, y0, x1, y1, color: str, quiet: str, body: str = BODY) -> None:
        cv = self.canvas
        mid = (y0 + y1) / 2
        w = x1 - x0
        if not isinstance(wave, peaks.Wave) or not wave.columns:
            cv.create_line(x0, mid, x1, mid, fill=quiet)
            if not clip.sample:
                note = "找不到采样文件 · " + clip.sample_name
            elif wave == "wait":
                note = "正在读取波形…"
            else:
                ext = os.path.splitext(clip.sample)[1].lstrip(".").lower() or "音频"
                note = f"{ext} 文件 · 没有波形预览"
            label = self.fit(note, self.f_small, w - 16)
            tw = self.f_small.measure(label)
            cv.create_rectangle(x0 + 6, mid - 9, x0 + 12 + tw, mid + 9, fill=body, outline="")
            cv.create_text(x0 + 9, mid, text=label, anchor="w", fill=quiet, font=self.f_small)
            return
        cols = wave.columns
        loud = max(max(abs(lo), abs(hi)) for lo, hi in cols)
        scale = (y1 - y0 - 8) / 2 / max(loud, 0.25)
        n = int(max(2, min(len(cols), w)))
        top, bottom = [], []
        for i in range(n):
            a = i * len(cols) // n
            b = max(a + 1, (i + 1) * len(cols) // n)
            lo = min(c[0] for c in cols[a:b])
            hi = max(c[1] for c in cols[a:b])
            x = x0 + (w * i / (n - 1) if n > 1 else 0)
            top.append((x, mid - max(hi, 0.0) * scale - 0.5))
            bottom.append((x, mid - min(lo, 0.0) * scale + 0.5))
        points = [v for p in top + bottom[::-1] for v in p]
        cv.create_polygon(points, fill=color, outline="")
        cv.create_line(x0, mid, x1, mid, fill=color)

    def draw_marks(self) -> None:
        """Hover, pressed, selected and just-sent looks, drawn over the plain cards."""
        if self.view != "clips":                        # the picker has no selection to mark
            return
        cv = self.canvas
        cv.delete("mark")
        last = max(cv.find_all() or (0,))

        def again(key, wash):                            # the same card once more, in its state colours
            cv_box = self.boxes[key]
            self.draw_clip(self.clips[key], *cv_box, wash=wash)
            return cv_box

        if self.hover in self.boxes and self.hover not in self.selected and self.hover != self.pressed:
            x0, y0, x1, y1 = again(self.hover, ((255, 255, 255), 0.07, 0.14))
            cv.create_rectangle(x0 - 1, y0 - 1, x1, y1, outline="#9aa8b1")
        for key in self.selected:
            if key in self.boxes and key not in self.flash and key != self.pressed:
                x0, y0, x1, y1 = again(key, (hexrgb(ACCENT), 0.16, 0.92))
                cv.create_rectangle(x0 - 2, y0 - 2, x1 + 2, y1 + 2, outline=ACCENT, width=3)
                cv.create_oval(x1 - 20, y1 - 20, x1 - 5, y1 - 5, fill=ACCENT, outline="#1b1408")
                cv.create_line(x1 - 17, y1 - 12, x1 - 13, y1 - 9, x1 - 8, y1 - 16, fill="#1b1408", width=2)
        if self.pressed in self.boxes and self.pressed not in self.flash:
            x0, y0, x1, y1 = again(self.pressed, ((255, 255, 255), 0.20, 0.30))   # held down: lights up
            cv.create_rectangle(x0 - 2, y0 - 2, x1 + 2, y1 + 2, outline="#ffffff", width=3)
        for key, (color, label) in self.flash.items():
            if key in self.boxes:
                x0, y0, x1, y1 = again(key, (hexrgb(color), 0.30, 0.92))
                cv.create_rectangle(x0 - 3, y0 - 3, x1 + 3, y1 + 3, outline=color, width=4)
                if label:
                    w = self.f_bold.measure(label) + 22
                    cx, cy = (x0 + x1) // 2, (y0 + y1) // 2 + HEAD_H // 2
                    cv.create_rectangle(cx - w // 2, cy - 13, cx + w // 2, cy + 13, fill=color, outline="")
                    cv.create_text(cx, cy, text=label, fill="#101a14", font=self.f_bold)
        for item in cv.find_all():
            if item > last:
                cv.addtag_withtag("mark", item)
        self.draw_play()

    # ---- audition -----------------------------------------------------------------------
    @staticmethod
    def can_play(clip: Clip) -> bool:
        return clip.kind == "audio" and bool(clip.sample)

    def play_at(self, event) -> str | None:
        """The card whose play button is under the pointer."""
        key = self.key_at(event)
        clip = self.clips.get(key) if key else None
        if clip is None or not self.can_play(clip):
            return None
        x0, y0 = self.boxes[key][:2]
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        return key if x <= x0 + PLAY_W and y <= y0 + HEAD_H else None

    def draw_play(self) -> None:
        """The play button under the pointer, and the stop button and play head of the card being heard."""
        cv = self.canvas
        cv.delete("play")
        for key, on in ((self.play_hover, False), (self.playing, True)):
            if key not in self.boxes or (not on and key == self.playing):
                continue
            x0, y0, x1, y1 = self.boxes[key]
            cy = y0 + HEAD_H // 2
            cv.create_rectangle(x0 + 1, y0 + 1, x0 + PLAY_W - 1, y0 + HEAD_H - 1, outline="",
                                fill="#14191c" if on else "#e6ecef", tags="play")
            if on:
                cv.create_rectangle(x0 + 6, cy - 4, x0 + 14, cy + 4, fill=ACCENT, outline="", tags="play")
                x = x0 + (x1 - x0) * self.player.fraction
                cv.create_line(x, y0 + HEAD_H, x, y1, fill="#ffffff", tags=("play", "head"))
            else:
                cv.create_polygon(x0 + 7, cy - 4, x0 + 14, cy, x0 + 7, cy + 4, fill="#1b2227", outline="",
                                  tags="play")

    def seek_at(self, event):
        """(card, fraction) when the pointer is on the waveform of a sample that can be heard."""
        key = self.key_at(event)
        clip = self.clips.get(key) if key else None
        if clip is None or not self.can_play(clip):
            return None
        x0, y0, x1, y1 = self.boxes[key]
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        if y <= y0 + HEAD_H or x1 <= x0:
            return None
        return key, min(max((x - x0) / (x1 - x0), 0.0), 0.999)

    def toggle_play(self, key: str) -> None:
        """Start the card's sample, or stop it when it is the one being heard."""
        if key == self.playing:
            self.stop_play()
            self.say("试听已停止。")
            return
        self.start_play(key)

    def start_play(self, key: str, at: float = 0.0) -> None:
        """Hear the card's sample from the fraction at (0..1) of its length."""
        clip = self.clips[key]
        if not self.can_play(clip):
            if clip.kind == "audio":
                self.say(f"{clip.name}：找不到采样文件，没法试听。", "bad")
            else:
                self.say("只有采样可以试听。")
            return
        told = self.play_told and key == self.playing       # a jump inside the same sample: say nothing new
        self.stop_play()
        self.playing, self.play_told = key, told
        self.player.start(clip.sample, at)
        self.draw_play()
        self.play_tick()

    def stop_play(self) -> None:
        self.player.stop()
        self.playing = None
        if self.play_job is not None:
            self.root.tk.call("after", "cancel", self.play_job)
            self.play_job = None
        self.draw_play()

    def play_tick(self) -> None:
        self.play_job = None
        if self.playing is None:
            return
        clip = self.clips.get(self.playing)
        state = self.player.poll()
        if clip is None or state == "idle":                # played to the end
            self.stop_play()
            return
        if state == "error":
            text = self.player.error
            self.stop_play()
            self.say(f"{clip.name}：{text}", "bad")
            return
        if state == "playing":
            if not self.play_told:
                self.play_told = True
                more = "这个采样很长，从点的位置起最多连续播放两分钟。" if self.player.cut else ""
                self.say(f"正在试听：{clip.name}（{os.path.basename(clip.sample)}）。点波形上别的位置可以跳到那里，"
                         f"点播放钮或按空格停止。\n听到的是原始文件，不带通道里的音高、裁剪、反向这些设置。{more}",
                         "busy")
            if self.playing in self.boxes and self.canvas.find_withtag("head"):
                x0, y0, x1, y1 = self.boxes[self.playing]
                x = x0 + (x1 - x0) * self.player.fraction
                self.canvas.coords("head", x, y0 + HEAD_H, x, y1)
        self.play_job = self.root.after(30, self.play_tick)

    def typing(self) -> bool:
        """True when the keyboard belongs to a text field or a button, not to the cards."""
        focus = self.root.focus_get()
        try:
            widget = focus.winfo_class() if focus is not None else ""
        except tk.TclError:
            return False
        return widget in ("Entry", "TEntry", "Combobox", "TCombobox", "Text", "Spinbox",
                          "TSpinbox", "Button", "TButton")

    def space(self, event=None):
        if self.sending:
            return "break"                  # one send at a time: the space bar must not start another
        if self.typing():
            return None
        if self.playing:
            self.stop_play()
            self.say("试听已停止。")
        elif len(self.selected) == 1:
            self.toggle_play(self.selected[0])
        elif self.hover in self.boxes:
            self.toggle_play(self.hover)
        else:
            self.say("先点选一个采样，再按空格试听。")
        return "break"

    def flash_cards(self, keys: list[str], color: str, label: str, ms: int = 1400) -> None:
        """Light the given cards up for a moment: the visible answer to a send or a drop."""
        for key in keys:
            self.flash[key] = (color, label)
        self.draw_marks()

        def clear():
            for key in keys:
                if self.flash.get(key) == (color, label):
                    del self.flash[key]
            self.draw_marks()
        try:
            job = self.root.after(ms, clear)
        except tk.TclError:                  # the window is going away
            return
        jobs = getattr(self, "_flash_jobs", None)
        if jobs is not None:
            jobs.append(job)

    def clear_flash(self) -> None:
        """Turn the cards back to normal now, and cancel any timer still waiting to do it later."""
        jobs = getattr(self, "_flash_jobs", None)
        for job in jobs or ():
            try:
                self.root.after_cancel(job)
            except (tk.TclError, ValueError):
                pass
        if jobs is not None:
            jobs.clear()
        self.flash.clear()

    # ---- pointer ------------------------------------------------------------------------
    def key_at(self, event) -> str | None:
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        for key, (x0, y0, x1, y1) in self.boxes.items():
            if x0 <= x <= x1 and y0 <= y <= y1:
                return key
        return None

    def set_hover(self, key: str | None) -> None:
        if key != self.hover:
            self.hover = key
            self.canvas.configure(cursor="hand2" if key else "")
            self.draw_marks()

    def leave(self, event=None) -> None:
        self.play_hover = None
        self.draw_play()
        self.set_hover(None)

    def motion(self, event) -> None:
        over = self.play_at(event)
        if over != self.play_hover:
            self.play_hover = over
            if self.key_at(event) == self.hover:
                self.draw_play()
        self.set_hover(self.key_at(event))

    def select(self, keys: list[str]) -> None:
        self.selected = [key for key in keys if key in self.boxes and key in self.clips and self.clips[key].enabled]
        self.draw_marks()

    def select_all(self, event=None):
        if self.view != "clips":
            return None
        if isinstance(self.root.focus_get(), (ttk.Entry, tk.Entry)):
            return None
        self.select([k for k in self.boxes if self.clips[k].enabled])
        return "break"

    def click(self, event) -> None:
        self.canvas.focus_set()
        self.seek = None
        key = self.key_at(event)
        if key and key.startswith("proj:"):
            self.press, self.carry, self.pressed = None, [], None
            self.open(key[5:])
            return
        if key and key.startswith("fav:"):
            self.press, self.carry, self.pressed = None, [], None
            self.open_favorite(key[4:])
            return
        star = self.stars.get(key) if key else None
        if star:
            x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
            if star[0] <= x <= star[2] and star[1] <= y <= star[3]:
                self.press, self.carry, self.pressed = None, [], None
                self.toggle_favorite(key)
                return
        play = self.play_at(event)
        if play:                                         # the play button: hear it, nothing else
            self.press, self.carry, self.pressed = (event.x_root, event.y_root, None), [], None
            self.toggle_play(play)
            return
        self.press = (event.x_root, event.y_root, self.key_at(event))
        self.carry = []
        self.pressed = self.press[2] if self.press[2] and self.clips[self.press[2]].enabled else None
        self.draw_marks()
        key = self.key_at(event)
        if key is None:
            self.select([])
            return
        clip = self.clips[key]
        if not clip.enabled:
            self.say(f"{clip.name}：{clip.why_not}")
            return
        if event.state & 0x0001 and self.selected:                       # Shift: range
            keys = list(self.boxes)
            a, b = sorted((keys.index(self.selected[-1]), keys.index(key)))
            picked = [k for k in keys[a:b + 1] if self.clips[k].enabled]
            self.select([k for k in self.selected if k not in picked] + picked)
        elif event.state & TOGGLE_MODIFIER:
            self.select([k for k in self.selected if k != key] + ([] if key in self.selected else [key]))
        elif key not in self.selected:
            self.select([key])
        self.describe()
        if not event.state & MULTI_MODIFIERS:           # a plain click on a waveform also plays from there,
            self.seek = self.seek_at(event)              # once the button is let go without a drag

    def describe(self) -> None:
        if len(self.selected) == 1:
            clip = self.clips[self.selected[0]]
            if clip.kind == "pattern":
                names = "、".join(n for _, n in clip.channels)
                self.say(f"{clip.name} · {len(clip.notes)} 个音符 · {names}\n"
                         + self.pattern_mode_text())
            elif clip.kind == "audio":
                where = clip.sample or f"找不到文件（工程里记的是 {clip.sample_name}）"
                self.say(f"{clip.name}：{clip.detail}\n{where}")
            else:
                self.say(f"{clip.name}：{clip.detail}")
        elif self.selected:
            self.say(f"已选中 {len(self.selected)} 项")

    def pattern_mode_text(self) -> str:
        if self.midi_only.get():
            return "仅导入选中的 Pattern，每个有音符的原通道用一个空采样器承接。"
        return "导入 Pattern 时会复制它用到的音源，包括 Layer 及其子通道。"

    def describe_pattern_mode(self) -> None:
        self.say(self.pattern_mode_text())

    def double_click(self, event) -> None:
        if self.view != "clips":
            return                                       # a project card opens on the first click
        if self.play_at(event) or self.seek_at(event) or event.state & MULTI_MODIFIERS:
            self.click(event)                            # two quick clicks on the play button or on a waveform
            return                                       # are two clicks: listening must never send by accident
        key = self.key_at(event)
        if key and self.clips[key].enabled:
            self.select([key])
            self.send()

    # ---- out of the window --------------------------------------------------------------
    def chosen(self) -> list[str]:
        keys = [k for k in self.boxes if k in self.selected]             # in display order
        if not keys:
            self.say(f"先点选要传的 Pattern 或采样（{SELECT_LABEL} 点击可多选）。")
        return keys

    def mode(self) -> str:
        return SAMPLE if self.raw_audio.get() else PRESET

    def dragged_keys(self, key: str | None) -> list[str]:
        if key not in self.boxes or not self.clips[key].enabled:
            return []
        return [k for k in self.boxes if k in self.selected] if key in self.selected else [key]

    def drag_init(self, event):
        """Carry items needing target channel numbers until the user drops them over FL."""
        if self.sending:
            return ("refuse_drop",)
        x = self.canvas.winfo_pointerx() - self.canvas.winfo_rootx()
        y = self.canvas.winfo_pointery() - self.canvas.winfo_rooty()
        key = self.press[2] if self.press else self.key_at(type("Point", (), {"x": x, "y": y}))
        self.seek = None                                 # the card is being dragged out, not listened to
        keys = self.dragged_keys(key)
        if not keys:
            return ("refuse_drop",)
        if self.source.needs_target(keys):
            self.carry_start(keys)
            return ("refuse_drop",)
        try:
            files = [str(f) for k in keys for f in self.source.files_for(k, self.mode())]
        except (FLPError, OSError) as exc:
            self.say(str(exc))
            return ("refuse_drop",)
        self.say("正在拖出：" + "、".join(os.path.basename(f) for f in files) + "。在 FL 里松开。", "busy")
        self.root.update_idletasks()
        return (COPY, DND_FILES, tuple(files))

    # Patterns and Layers are numbered only after the drop identifies the receiving project.
    def carry_start(self, keys: list[str]) -> None:
        if self.carry:
            return
        pats = [k for k in keys if k.startswith("p")]
        if self.midi_only.get() and pats:
            keys = pats
        self.carry = keys
        self.canvas.configure(cursor="fleur")
        names = "、".join(self.clips[k].name for k in keys[:3]) + (" 等" if len(keys) > 3 else "")
        self.say(f"把 {names} 拖到 FL 窗口上，再松开。", "busy")
        self.ghost_show(keys)

    def carry_move(self, event) -> None:
        if self.sending:
            return
        if self.carry:
            self.ghost_move(event.x_root, event.y_root)
            return
        if not self.press:
            return
        x, y, key = self.press
        if abs(event.x_root - x) + abs(event.y_root - y) < 8:
            return
        keys = self.dragged_keys(key)
        if keys and self.source.needs_target(keys):
            self.carry_start(keys)
            self.ghost_move(event.x_root, event.y_root)

    def carry_drop(self, event) -> None:
        seek, self.seek, press = self.seek, None, self.press
        keys, self.carry, self.press = self.carry, [], None
        self.pressed = None
        self.draw_marks()
        if not keys:
            if seek and press and seek[0] in self.boxes and \
                    abs(event.x_root - press[0]) + abs(event.y_root - press[1]) < 8:
                self.start_play(*seek)
            return
        self.canvas.configure(cursor="")
        self.ghost_hide()
        self.select(keys)
        self.send(drop_pid=live.pointer_fl_pid() or 0)

    # The chip that follows the pointer while a card is carried.  It says what is being dragged
    # and turns orange as soon as letting go would send it.
    def ghost_show(self, keys: list[str]) -> None:
        self.ghost_hide()
        g = tk.Toplevel(self.root)
        g.overrideredirect(True)
        g.attributes("-topmost", True)
        try:
            g.attributes("-alpha", 0.94)
        except tk.TclError:
            pass
        frame = tk.Frame(g, background=LINE, padx=2, pady=2)
        frame.pack()
        inner = tk.Frame(frame, background=PANEL, padx=12, pady=7)
        inner.pack()
        first = self.clips[keys[0]]
        title = first.name + (f"  等 {len(keys)} 个" if len(keys) > 1 else "")
        pats = [int(k[1:]) for k in keys if k.startswith("p")]
        sub = first.detail if len(keys) == 1 and first.layer_children else f"{len(keys)} 个通道"
        if pats:
            sub = f"{len(pats)} 个 Pattern"
            midi_only = self.midi_only.get()
            try:
                count = len(self.source.channels_for_patterns(pats, midi_only=midi_only))
            except FLPError:
                pass  # The send path reports the invalid source references.
            else:
                kind = "空采样器" if midi_only else "通道"
                sub += f" + {count} 个{kind}"
        g.title_label = tk.Label(inner, text="♪  " + self.fit(title, self.f_bold, 260), background=PANEL,
                                 foreground=TEXT, font=self.f_bold, anchor="w")
        g.title_label.pack(fill="x")
        g.sub_label = tk.Label(inner, text=sub, background=PANEL, foreground=DIM, font=self.f_small, anchor="w")
        g.sub_label.pack(fill="x")
        g.hint_label = tk.Label(inner, text="", background=PANEL, foreground=DIM, font=self.f_small, anchor="w")
        g.hint_label.pack(fill="x", pady=(3, 0))
        g.frame, g.inner = frame, inner
        self.ghost, self.ghost_over = g, None
        self.ghost_tone(False)

    def ghost_tone(self, over: bool) -> None:
        g = self.ghost
        if g is None or over == self.ghost_over:
            return
        self.ghost_over = over
        edge = ACCENT if over else LINE
        fill = rgb(mix(hexrgb(PANEL), hexrgb(ACCENT), 0.30)) if over else PANEL
        g.frame.configure(background=edge)
        for w in (g.inner, g.title_label, g.sub_label, g.hint_label):
            w.configure(background=fill)
        g.title_label.configure(foreground="#ffffff" if over else TEXT)
        g.sub_label.configure(foreground=TEXT if over else DIM)
        g.hint_label.configure(text="松开：加进这个 FL 工程" if over else "拖到 FL 窗口上再松开",
                               foreground=ACCENT if over else DIM)

    def ghost_move(self, x: int, y: int) -> None:
        if self.ghost is None:
            return
        self.ghost.geometry(f"+{x + 18}+{y + 20}")
        self.ghost_tone(live.pointer_over_fl())

    def ghost_hide(self) -> None:
        if self.ghost is not None:
            self.ghost.destroy()
        self.ghost = None

    def drag_end(self, event) -> None:
        """A channel card was dragged out as a file. If it ended over FL, FL may have a new channel."""
        self.press = None
        self.pressed = None
        self.draw_marks()
        if event.action != COPY:
            return
        pid = live.pointer_fl_pid()
        if pid:
            live.mark_unsure(pid)
            self.say("已拖进 FL。", "ok")

    def dropped(self, event):
        self.open_documents(*self.root.tk.splitlist(event.data))

    def may_save(self, target: live.TargetFile) -> bool:
        """Confirm saving the target before sending a numbered preset."""
        if self.save_first.get():
            return True
        answer = messagebox.askyesnocancel(
            f"先让 FL 保存 {target.name}？", parent=self.root, message=(
                f"将保存 FL 里当前打开的工程，并读取这份文件的通道数。\n{target.path}\n\n"
                "“是”和“否”都会保存并发送，区别只在下次还问不问：\n"
                "选“是”保存并发送，以后不再询问。\n"
                "选“否”这次也保存并发送，下次仍然询问。\n"
                "选“取消”什么都不做，放弃本次发送。\n\n"
                "FL 每次保存都会照常在工程的 Backup 文件夹里留一份 overwritten 备份。"))
        if answer:
            self.save_first.set(True)
            live.set_setting("save_first", True)
        return answer is not None

    def choose_target_file(self, name: str, folder: str | None = None) -> str:
        path = filedialog.askopenfilename(
            parent=self.root, title=f"请选择 FL 当前打开的 {name}，请核对所在文件夹",
            initialfile=name, initialdir=folder, filetypes=[("FL Studio 工程", ("*.flp", "*.zip"))])
        if not path:
            raise live.LiveError("已取消选择目标工程。")
        if os.path.basename(path).casefold() != name.casefold():
            raise live.LiveError(f"FL 当前打开的是 {name}，请重新发送并选择对应文件。")
        return path

    def find_target(self, *, for_pattern: bool, drop_pid: int | None = None) -> live.TargetFile:
        """Locate the file first for Pattern and Layer transfers, which require a fresh save."""
        known = [self.source.path] + list(self.combo.cget("values") or ())
        if not for_pattern:
            return live.find_target(known=known)
        if MACOS and not macos.accessibility(prompt=True):
            raise live.LiveError(macos.ACCESS_MESSAGE)
        hwnd, pid, _ = live.pattern_window(drop_pid)
        try:
            return live.locate_target(known=known, pid=pid, hwnd=hwnd)
        except live.TargetUnknown as exc:
            if not exc.name:
                raise
            self.say(str(exc), "busy")
            return live.locate_target(path=self.choose_target_file(exc.name), pid=pid, hwnd=hwnd)

    def pump_ui(self) -> None:
        """Keep the window painted while something else blocks, without feeding input back into us.

        update_idletasks() redraws but never dispatches button clicks or key presses, so a send in
        progress cannot be re-entered, and nothing runs a second copy of send_cards inside the wait.
        """
        for text, tone in getattr(self, "_pending", ()):
            self.say(text, tone)
        if getattr(self, "_pending", None):
            self._pending.clear()
        if getattr(self, "_bell", False):
            self._bell = False
            self.root.bell()
        self.root.update_idletasks()
        if not self.root.winfo_exists():
            raise tk.TclError("FL Transfer window closed")

    def blocking(self, work):
        """Run work() off the main thread so the window keeps painting, then hand its result back.

        The work itself (waiting on FL, hashing a saved project) never touches Tk; anything it wants
        to say goes through say(), which queues the text for pump_ui() to show on the main thread.
        """
        if threading.current_thread() is not threading.main_thread():
            return work()
        box: dict[str, object] = {}

        def run() -> None:
            try:
                box["value"] = work()
            except BaseException as exc:     # noqa: BLE001 - re-raised unchanged on the main thread
                box["error"] = exc

        helper = threading.Thread(target=run, name="fltransfer-send", daemon=True)
        helper.start()
        while helper.is_alive():
            try:
                self.pump_ui()
            except tk.TclError:
                raise                        # the window is gone: nothing is left to show
            except Exception:                # noqa: BLE001 - a Tk that is not inside mainloop
                pass                         # (tests, or a nested update) refuses to be pumped
            time.sleep(0.04)
        helper.join()
        if "error" in box:
            raise box["error"]               # type: ignore[misc]
        return box.get("value")

    def bell(self) -> None:
        """Ringing is harmless, but only the main thread may ask Tk to do it."""
        if threading.current_thread() is not threading.main_thread():
            self._bell = True
            return
        self.root.bell()

    def copy_save_log(self, report=None) -> None:
        report = report or self.say
        entry = live.copyable_log()
        if not entry:
            report("还没有日志。这里会记录打开工程时的错误和发送结果。", "bad")
            return
        try:
            self.root.clipboard_clear()
            self.root.clipboard_append(entry)
        except tk.TclError:
            report("剪贴板暂不可用，请再点一次。", "bad")
            return
        report("已复制本次日志，可直接粘贴。", "ok")

    def save_target(self, target: live.TargetFile) -> live.Target:
        self.say(f"正在等待 FL 保存目标工程。若 FL 没有响应，可以在 FL 里手动保存。\n{target.path}", "busy")
        self.pump_ui()

        def notice(text: str) -> None:               # FL is waiting for the user: say so while we wait
            self.say(text, "bad")
            self.bell()

        timeout = 45 if target.name.casefold().endswith(".zip") else 15
        try:
            return self.blocking(lambda: live.find_target(
                path=target.path, pid=target.pid, hwnd=target.hwnd, save=True,
                notice=notice, timeout=timeout, continue_log=True))
        except live.SaveUnconfirmed as exc:
            if not SaveTimeoutDialog(self, str(exc)).result:
                raise live.LiveError("已取消发送。") from None
        path = self.choose_target_file(target.name, os.path.dirname(target.path))
        live.record_send_log(f"用户选择已保存的目标工程 = {path}")
        return live.find_target(path=path, pid=target.pid, hwnd=target.hwnd,
                                confirmed_saved=True, continue_log=True)

    def fl_executable(self, pid: int | None) -> str:
        exe = live.find_fl(pid)
        if exe:
            return exe
        prompt = macos.FL_APP_PROMPT if MACOS else "请选择 FL Studio 安装目录里的 FL64.exe 或 FL.exe"
        types = "*.app" if MACOS else live.EXE_NAMES
        path = filedialog.askopenfilename(parent=self.root, title=prompt, filetypes=[("FL Studio 程序", types)])
        if not path:
            raise live.LiveError("已取消选择 FL Studio 程序。")
        if not live.is_fl_exe(path):
            raise live.LiveError(prompt)
        path = os.path.normpath(path)
        live.set_setting("fl_exe", path)
        return path

    def send(self, event=None, *, drop_pid: int | None = None) -> None:
        if self.sending or not self.source:
            return
        keys = self.chosen()
        if not keys:
            return
        kind = ("Pattern" if any(k.startswith("p") for k in keys)
                else "Layer" if any(self.source.is_layer(k) for k in keys) else "通道")
        method = ("拖入 " if drop_pid is not None else "发送 ") + kind
        live.start_send_log(self.source.path, method, len(keys))
        self.sending = True
        try:
            self.send_cards(keys, drop_pid=drop_pid)
        finally:
            self.sending = False

    def send_cards(self, keys: list[str], *, drop_pid: int | None = None) -> None:
        with_pattern = any(k.startswith("p") for k in keys)
        needs_target = self.source.needs_target(keys)
        midi_only = with_pattern and self.midi_only.get()
        if midi_only:
            keys = [k for k in keys if k.startswith("p")]
        channel_kind = "空采样器" if midi_only else "通道"
        if with_pattern:
            live.record_send_log(f"Pattern 模式 = {'仅导入 MIDI' if midi_only else '保留音源'}")
        done: list[str] = []
        current_file = None
        target = None
        self.flash_cards(keys, ACCENT, "发送中…", 60000)
        self.say("正在发送…", "busy")
        first_channel = first_pattern = 0
        try:
            if drop_pid == 0:
                raise live.LiveError("松开时鼠标没有在 FL 窗口上。请拖到目标 FL 窗口再松开。")
            if live.pending():
                raise live.LiveError("上一笔发送仍在等待 FL。请先在 FL 查看它是否已导入。")
            running = live.fl_running()
            if not running:
                raise live.LiveError(live.FL_NOT_RUNNING)
            self.pump_ui()
            try:
                if needs_target or running == 1:
                    target = self.find_target(for_pattern=needs_target, drop_pid=drop_pid)
            except live.LiveError:
                if needs_target:
                    raise
            if target:
                live.record_send_log(f"目标工程 = {target.path}\n目标 FL PID = {target.pid}")
            exe = self.fl_executable(target.pid if target else None)
            live.record_send_log(f"FL 程序 = {exe}")
            if needs_target:
                # Both notes and Layer child links must address the freshly saved rack.
                if not self.may_save(target):
                    raise live.LiveError("已取消保存和发送。")
                target = self.save_target(target)
            if target:
                first_channel, first_pattern = target.next_channel, target.next_pattern
            for path, channels, patterns in self.source.send_plan(keys, target, midi_only=midi_only):
                current_file = path.name
                indexed = needs_target and not done
                if needs_target and not indexed:
                    live.check_send_target(target)
                live.record_send_log(f"准备交给 FL = {path.name}（{channels} 个通道，{patterns} 个 Pattern）")
                self.say(f"正在等待 FL 接收{channel_kind}…", "busy")
                self.blocking(lambda p=path, t=indexed: live.send(
                    p, exe=exe, wait=True,
                    pattern_target=target if t else None,
                    on_exit=lambda code: live.record_send_log(f"FL 传送进程退出码 = {code}")))
                done.append(f"{patterns} 个 Pattern + {channels} 个{channel_kind}" if patterns else
                            f"Layer 和子通道（共 {channels} 个通道）" if indexed else path.stem)
                delivery = "已提交给 FL" if MACOS else "已完成发送"
                live.record_send_log(f"{delivery} = {path.name}（{done[-1]}）")
                if target and not MACOS:
                    target.sent(channels, patterns)
        except (FLPError, OSError, live.LiveError) as exc:
            uncertain = isinstance(exc, live.DeliveryUnconfirmed)
            label = "发送结果待确认" if uncertain else "没有发送"
            if uncertain:
                live.mark_unsure(target.pid if target else None)
            detail = str(exc).replace("\n", " / ")
            if done:
                detail = f"已发送 {'、'.join(done)} / {current_file} {label} / {detail}"
                label = "部分已发送"
            live.record_send_log(f"发送结果 = {label} / {detail}")
            self.clear_flash()
            self.flash_cards(keys, BAD, label)
            self.say(f"{label}：{detail}" if done else f"{label}：{exc}", "bad")
            return
        except Exception as exc:
            live.record_send_log(f"发送中断 = {type(exc).__name__} / {exc}")
            raise
        if MACOS:
            self.clear_flash()
            self.flash_cards(keys, ACCENT, "已提交给 FL")
            position = f"请在 FL 选择 Pattern #{first_pattern} 核对。" if with_pattern else "请在 FL 核对通道。"
            live.record_send_log(f"发送结果 = 已提交给 FL\n{position}")
            self.say(f"已提交给 FL。{position}", "busy")
            return
        if with_pattern:
            # FL stays on whatever pattern it was showing, where the new instrument's row is empty.
            # Once it has finished loading, switch it to the new pattern so the notes are in view.
            shown = self.show_in_fl(first_pattern, target)
            count = sum(1 for k in keys if k.startswith("p"))
            numbers = f"#{first_pattern}" if count == 1 else f"#{first_pattern}–#{first_pattern + count - 1}"
            live.record_send_log(f"导入位置 = Pattern {numbers}（第 {first_channel + 1} 个通道起）")
            switch = "已请求切换" if shown else "请在 FL 的 Pattern 选择器中手动选择"
            live.record_send_log(f"Pattern #{first_pattern} = {switch}")
        if running > 1:
            live.record_send_log("同时开着多个 FL 窗口，接收窗口由 FL 决定。")
        self.clear_flash()
        self.flash_cards(keys, GOOD, "导入成功 ✓")
        live.record_send_log("发送结果 = 导入成功")
        self.say("导入成功", "ok")

    def show_in_fl(self, number: int, target: live.Target) -> bool:
        """Request the selection in the same FL window after the handoff."""
        return self.blocking(lambda: live.show_pattern(number, target))

    def reveal(self, event=None) -> None:
        if not self.source:
            return
        keys = self.chosen()
        if not keys:
            return
        try:
            path = self.source.files_for(keys[0], self.mode())[0]
        except (FLPError, OSError) as exc:
            self.say(str(exc))
            return
        self.say(f"文件在：{path}")
        if MACOS:
            macos.reveal(path)
        elif sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(path)])

    def merge(self) -> None:
        if self.sending or not self.source:
            return
        keys = self.chosen()
        if not keys:
            return
        target = filedialog.askopenfilename(title="合并进哪个工程？（会生成一份新副本，原文件不动）",
                                            filetypes=[("FL Studio 工程", "*.flp")])
        if target:
            self.merge_into(target, keys)

    def merge_into(self, target: str, keys: list[str]) -> None:
        try:
            out, report = self.source.merge_into(target, keys, midi_only=self.midi_only.get())
        except (FLPError, OSError) as exc:
            self.say(f"没有写入任何文件。\n{exc}")
            return
        self.say(f"已生成：{out}\n" + "；".join(report.lines()))
        if MACOS:
            macos.reveal(out)
        elif sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(out)])


def resource(name: str) -> str | None:
    """A file shipped with the program: next to the packaged app, or in packaging/ when run from source."""
    here = os.path.dirname(os.path.abspath(__file__))
    for folder in (getattr(sys, "_MEIPASS", None), os.path.join(here, "..", "..", "packaging")):
        if folder and os.path.isfile(os.path.join(folder, name)):
            return os.path.join(folder, name)
    return None


def error_log() -> str:
    folder = os.path.join(tempfile.gettempdir(), "FLTransfer")
    os.makedirs(folder, exist_ok=True)
    return os.path.join(folder, "error.log")


def log_error(text: str) -> str:
    """Append to the error log (the packaged app has no console). Returns the log's path."""
    path = error_log()
    try:
        with open(path, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%d %H:%M:%S") + f"  FL Transfer {__version__}\n{text}\n\n")
    except OSError:
        pass
    return path


def main(initial: str | None = None) -> int:
    root = create_root()
    icon = resource("icon.ico")
    if icon and sys.platform == "win32":
        try:
            root.iconbitmap(default=icon)
        except tk.TclError:
            pass
    app = App(root, initial)

    def report(kind, value, trace):                 # an error inside a button or mouse handler
        import traceback
        path = log_error("".join(traceback.format_exception(kind, value, trace)))
        try:
            app.flash.clear()
            app.draw_marks()
            app.say(f"出错了：{value}\n详细记录在 {path}", "bad")
        except Exception:
            pass

    root.report_callback_exception = report
    root.mainloop()
    app.player.stop()
    app.wave_pool.shutdown(wait=False, cancel_futures=True)   # let the window close while a WAV is read
    return 0


def create_root() -> tk.Tk:
    if not HAVE_DND:
        return tk.Tk()

    class Root(tk.Tk, TkinterDnD.DnDWrapper):
        pass

    root = Root()
    try:
        root.TkdndVersion = TkinterDnD.require(root)
    except RuntimeError as exc:
        log_error(str(exc))
    return root
