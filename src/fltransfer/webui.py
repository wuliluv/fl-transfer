"""The web window: the same transfer engine, drawn by a browser page.

The page lives in ``webui/`` (React + TypeScript); ``webui/dist`` is
built once and shipped inside the package. pywebview puts it in a native window and
:class:`Api` is the only bridge — every method returns plain JSON, so the page keeps
no rules of its own about what can be sent.
"""

from __future__ import annotations

import ctypes
import functools
import http.server
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from ctypes import wintypes
from pathlib import Path

from . import export, favorites, flp, live, mac_transfer, macos, mixer, model, native_drag, peaks, presets, routing
from .flp import FLPError
from .favorites import Favorite
from .favorites import load as load_favorites
from .transfer import TransferError, write_new

HERE = Path(__file__).resolve().parent

DRAG_THRESHOLD = 8          # how far the pointer has to travel before a press counts as a drag
GA_ROOT = 2
OPENED_PROJECTS_SETTING = "web_opened_projects"


def _follow_pointer(stop: threading.Event) -> tuple[tuple[int, int] | None, bool]:
    """Follow the held mouse button until it is released.

    Returns ``(None, False)`` when it was a plain click (no travel), otherwise the point it
    was released at and whether that point sits on an FL Studio window.

    The button state is read asynchronously and an injected press can be missed for the first
    few milliseconds, so a pointer that has travelled and then stopped moving counts as let go.
    """
    if sys.platform == "darwin":
        from . import macos
        return macos.follow_pointer(stop, DRAG_THRESHOLD)
    if sys.platform != "win32":
        return None, False
    import ctypes
    from ctypes import wintypes

    user32 = ctypes.windll.user32
    point = wintypes.POINT()
    user32.GetCursorPos(ctypes.byref(point))
    start = (point.x, point.y)
    last, moving = start, time.monotonic()
    travelled = held = False
    while not stop.is_set():
        time.sleep(0.03)
        user32.GetCursorPos(ctypes.byref(point))
        spot = (point.x, point.y)
        now = time.monotonic()
        if abs(spot[0] - last[0]) + abs(spot[1] - last[1]) > 3:
            last, moving = spot, now
            if abs(spot[0] - start[0]) + abs(spot[1] - start[1]) > DRAG_THRESHOLD:
                travelled = True
        if user32.GetAsyncKeyState(0x01) & 0x8000:
            held = True
            continue
        if not (held or (travelled and now - moving > 0.25)):   # still waiting for the press
            continue
        if not travelled:
            return None, False
        over = _over_fl(user32, point)
        if not over and _over_self(user32, point):
            return None, False               # let go inside the window: a cancel, not an error
        if not (held or over):               # a pause in mid-air is not a release
            continue
        return spot, over
    return None, False


def _root_at(user32, point) -> int:
    """The top-level window under a screen point, or 0 when there is none."""
    hwnd = user32.WindowFromPoint(point)
    if not hwnd:
        return 0
    return user32.GetAncestor(hwnd, GA_ROOT) or hwnd


def _over_fl(user32, point) -> bool:
    """Whether a screen point falls anywhere inside an FL Studio main window."""
    root = _root_at(user32, point)
    if not root:
        return False
    try:
        return any(window[0] == root for window in live.fl_windows())
    except Exception:
        return False


def _over_self(user32, point) -> bool:
    """Whether the point is over this program's own window: letting go there is a cancel."""
    root = _root_at(user32, point)
    if not root:
        return False
    owner = wintypes.DWORD()
    user32.GetWindowThreadProcessId(root, ctypes.byref(owner))
    return owner.value == os.getpid()


def dist_dir() -> Path:
    """Where the built page lives: next to the package, or inside the frozen app."""
    frozen = getattr(sys, "_MEIPASS", None)
    if frozen:
        return Path(frozen) / "webui"
    return HERE.parent.parent / "webui" / "dist"


def _readable(path: str, exc: Exception) -> str:
    """Turn the usual read failures into something worth showing under the cards."""
    name = os.path.basename(path)
    if isinstance(exc, FileNotFoundError):
        return f"找不到 {name}：它可能被移动或删掉了。"
    if isinstance(exc, PermissionError):
        return f"没有权限读 {name}。"
    if isinstance(exc, FLPError):
        text = str(exc)
        if "missing FLhd" in text:
            return (f"{name} 里没有 .flp 工程数据。FL 的「保存为 ZIP」工程包里会带一份 .flp；"
                    "只有音频的压缩包读不了。")
        return text
    if isinstance(exc, zipfile.BadZipFile):
        return f"{name} 不是完整的 ZIP（可能没下完或者损坏了）。"
    return f"读不了 {name}：{exc}"


class Api:
    """Everything the page can ask for. Return values must survive ``json.dumps``."""

    def __init__(self) -> None:
        self._source: model.Source | None = None
        self._project_lock = threading.Lock()
        self._session_projects: dict[str, str] = {}
        self._initial_error = ""
        self._window = None
        self._insert_lock = threading.Lock()
        self._favorite_lock = threading.Lock()
        self._mac_link = ""
        self._mac_detected = ""
        self._mac_used: dict[str, tuple[int, int]] = {}

    # ---------------------------------------------------------------- projects
    def _known(self) -> tuple[str, ...]:
        """Paths the page has seen, so a bare file name in FL's title can be matched."""
        paths: list[str] = []
        if self._source is not None:
            paths.append(self._source.path)
        for fav in load_favorites():
            paths.append(fav.path)
        paths.extend(model.recent_projects(60))
        paths.extend(live.setting("known_projects", []) or [])   # picked by hand, once per project
        return tuple(dict.fromkeys(paths))

    def pin_project(self, path: str) -> dict:
        """Remember which file FL has open, so its channel count can be read before a send."""
        windows = live.fl_windows()
        if not windows:
            return {"ok": False, "error": "FL Studio 没有在运行。先在 FL 里打开工程，再拖过去。"}
        name = live.title_project(windows[0][2]) or ""
        if not os.path.isfile(path):
            return {"ok": False, "error": f"找不到 {path}"}
        if name and os.path.basename(path).lower() != name.lower():
            return {"ok": False, "error": f"{os.path.basename(path)} 不是 FL 里开着的那份（{name}）。"}
        known = list(live.setting("known_projects", []) or [])
        if path not in known:
            known.append(path)
            live.set_setting("known_projects", known)
        return {"ok": True, "path": path, "name": os.path.basename(path)}

    def open_file(self) -> dict:
        """Pick a project file with the system dialog."""
        if self._window is None:
            return {"ok": False, "error": "窗口还没准备好"}
        try:
            import webview

            choice = {"allow_multiple": False,
                      "file_types": ("FL Studio 工程 (*.flp;*.zip)", "所有文件 (*.*)")}
            if self._source is not None:          # pywebview chokes on directory=None
                choice["directory"] = str(Path(self._source.path).parent)
            chosen = self._window.create_file_dialog(webview.OPEN_DIALOG, **choice)
        except Exception as exc:                  # noqa: BLE001 - the dialog lives in the GUI layer
            return {"ok": False, "error": f"打不开文件选择框：{exc}"}
        if not chosen:
            return {"ok": False}
        return self.open(str(chosen[0] if isinstance(chosen, (list, tuple)) else chosen))

    def pick_project(self) -> dict:
        """Ask for the file FL has open, for when its title names a project we have never seen."""
        if self._window is None:
            return {"ok": False, "error": "窗口还没准备好"}
        windows = live.fl_windows()
        if not windows:
            return {"ok": False, "error": "FL Studio 没有在运行。先在 FL 里打开工程，再拖过去。"}
        name = live.title_project(windows[0][2]) or ""
        import webview

        chosen = self._window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=False,
            file_types=("FL Studio 工程 (*.flp;*.zip)", "所有文件 (*.*)"))
        if not chosen:
            return {"ok": False}
        path = str(chosen[0] if isinstance(chosen, (list, tuple)) else chosen)
        if name and os.path.basename(path).lower() != name.lower():
            return {"ok": False, "error": f"选的不是 FL 里开着的那份（{name}）"}
        known = list(live.setting("known_projects", []) or [])
        if path not in known:
            known.append(path)
            live.set_setting("known_projects", known)
        return {"ok": True, "path": path, "name": os.path.basename(path)}

    def projects(self) -> list[dict]:
        """List projects opened through FL Transfer's web window and projects with favorites."""
        with self._project_lock:
            open_path = self._source.path if self._source else ""
            paths = _saved_opened_projects()
            paths.update(self._session_projects)
        stars = load_favorites()
        for fav in stars:
            paths.setdefault(_project_key(fav.path), fav.path)
        out = [_project(path, stars, open_path) for path in paths.values()]
        out.sort(key=lambda p: (-p["mtime"], p["name"].casefold()))
        return out

    def favorites(self) -> list[dict]:
        out = []
        for fav in load_favorites():
            out.append({"path": fav.path, "key": fav.key, "name": fav.name, "kind": fav.kind,
                        "project": fav.project, "isPattern": fav.is_pattern, "label": fav.label,
                        "saved": bool(fav.saved and fav.saved.is_file()),
                        "savedKey": fav.saved_key,
                        "exists": bool((fav.saved and fav.saved.is_file()) or
                                       (fav.kind not in ("mixer", "routes") and os.path.isfile(fav.path)))})
        return out

    # ------------------------------------------------------------------- project
    def current(self) -> dict:
        """What is already open on this side (``fltransfer web some.flp`` opens one early)."""
        source = self._source
        if source is None:
            return {"ok": False, "error": self._initial_error} if self._initial_error else {"ok": False}
        try:
            return self._opened(source)
        except (TransferError, OSError) as exc:
            return {"ok": False, "error": str(exc)}

    def open(self, path: str) -> dict:
        try:
            full = os.path.abspath(path)
            current = self._source
            # Re-check the actual file even for an existing library entry. Never cache a song copy.
            if current and _project_key(current.path) == _project_key(full) and os.path.isfile(full) and not current.changed_on_disk():
                source = current
            else:
                source = model.Source(full)
            opened = self._opened(source)
        except (TransferError, FLPError, OSError, zipfile.BadZipFile) as exc:
            return {"ok": False, "error": _readable(path, exc)}
        with self._project_lock:
            saved = _saved_opened_projects()
            self._session_projects[_project_key(source.path)] = source.path
            history = {**saved, **self._session_projects}
            if history != saved:
                live.set_setting(OPENED_PROJECTS_SETTING, list(history.values()))
            self._source = source
        return opened

    def _opened(self, src: model.Source) -> dict:
        clips = src.clips()
        stars = load_favorites()
        ready = presets.prepared(src)
        # Old favorites were references. Upgrade them when the corresponding source is
        # already loaded, without scanning unrelated projects or retaining whole songs.
        for old in stars:
            if old.asset or old.kind not in ("channel", "pattern") or _project_key(old.path) != _project_key(src.path):
                continue
            try:
                with self._favorite_lock:
                    existing = favorites.find(old.path, old.key)
                    if existing and not existing.asset and any(clip.key == old.key and clip.name == old.name for clip in clips):
                        raw, local_key = presets.clip_snapshot(src, old.key)
                        favorites.store_copy(old.path, old.key, old.name, old.kind, raw, local_key)
            except (FLPError, OSError, ValueError):
                pass  # keep the working reference if the source can't be copied
        marked = {f.key for f in stars if _project_key(f.path) == _project_key(src.path)}
        auto = {f"c{iid}" for iid, c in src.channels.items() if c["type"] == model.AUTOMATION}
        return {"ok": True, "path": src.path, "name": os.path.basename(src.path),
                "summary": src.summary(), "channelCount": len(src.channels),
                "patternCount": len(src.patterns),
                "clips": [_clip(c, stars, src.path, c.key in auto) for c in clips],
                "mixer": [{**_insert(i), "starred": f"i{i.number}" in marked,
                           "routeKey": ready.members.get(i.number, "")} for i in src.mixer],
                "routes": [bundle.view(key in marked) for key, bundle in ready.groups.items()],
                "savedBranches": [k for k in marked if k.startswith("b")],
                "routingWarning": ready.warning}

    def wave(self, sample: str) -> dict | None:
        wave = peaks.read(sample, 320) if sample else None
        if wave is None:
            return None
        flat: list[float] = []
        for low, high in wave.columns:
            flat.append(round(low, 4))
            flat.append(round(high, 4))
        return {"columns": flat, "seconds": wave.seconds}

    # ------------------------------------------------------------------ favorites
    def star(self, key: str, source_path: str = "") -> bool:
        src = self._source
        if not src or (source_path and src.path != source_path):
            raise TransferError("来源工程已切换，请重试。")
        with self._favorite_lock:
            snapshot = getattr(src, "_opened_favorite", None)
            if snapshot and snapshot.saved_key == key:
                if favorites.remove(snapshot.path, snapshot.key):
                    return False
                favorites.store_copy(snapshot.path, snapshot.key, snapshot.name, snapshot.kind,
                                     src.project.dump(), snapshot.saved_key)
                return True
            return presets.toggle(src, key)

    def unstar(self, path: str, key: str) -> bool:
        with self._favorite_lock:
            return favorites.remove(path, key)

    def open_favorite(self, path: str, key: str) -> dict:
        item = favorites.find(path, key)
        if not item or item.kind not in ("pattern", "channel"):
            return {"ok": False, "error": "找不到这份收藏。"}
        if not item.saved or not item.saved.is_file():
            return self.open(path)
        try:
            src = model.Source(item.saved)
            opened = self._opened(src)
            opened["focusKey"] = item.saved_key
            opened["fromFavorite"] = True
            for clip in opened["clips"]:
                if clip["key"] == item.saved_key:
                    clip["starred"] = True
            src._opened_favorite = item
            opened["name"] = item.name + " · 收藏"
            with self._project_lock:
                self._source = src
            return opened
        except (OSError, FLPError) as exc:
            return {"ok": False, "error": str(exc)}

    def drag_favorite(self, path: str, key: str) -> dict:
        if not self._insert_lock.acquire(blocking=False):
            return {"ok": False, "error": "请先结束上一次拖放。"}
        try:
            host = getattr(self._window, "_fl_drag", None) if sys.platform == "darwin" else None
            press = host.press if host is not None else None
            target = presets.favorite_asset(path, key, "mixer")
            accepted = host.drag(target, press) if host is not None else native_drag.drag_file(self._window, target)
            if not accepted:
                return {"ok": False, "cancelled": True}
            return {"ok": True, "files": [target.name]}
        except Exception as exc:
            return {"ok": False, "error": f"预设拖放未完成。{exc}"}
        finally:
            self._insert_lock.release()

    def _route_asset(self, path: str, key: str, saved: bool) -> tuple[bytes, str]:
        if saved:
            asset = presets.favorite_asset(path, key, "routes")
            return asset.read_bytes(), asset.stem.rsplit(" - ", 1)[0]
        src = self._source
        if not src or src.path != path:
            raise TransferError("来源工程已切换，请重试。")
        return presets.prepared(src).materialize(key)

    def _choose_flp(self, *, filename: str = "", directory: str = "", title: str = "") -> Path | None:
        if sys.platform == "darwin":
            from .macos_drag import project_dialog
            return project_dialog(self._window, filename=filename, title=title)
        import webview

        options = {"file_types": ("FL Studio 工程 (*.flp)",)}
        if filename:
            options["save_filename"] = filename
        if directory:
            options.update(directory=directory, file_types=("FL Studio 工程 (*.flp)", "所有文件 (*.*)"))
        result = self._window.create_file_dialog(
            webview.SAVE_DIALOG if filename else webview.OPEN_DIALOG, allow_multiple=False, **options)
        if not result:
            return None
        return Path(result[0] if isinstance(result, (list, tuple)) else result)

    def use_routes(self, path: str, key: str, saved: bool, merge: bool) -> dict:
        """Write a connected group into a standalone FLP or a fresh copy of a target."""
        try:
            raw, name = self._route_asset(path, key, saved)
            filename = "" if merge else export.safe_name(name, "Mixer") + " (routes).flp"
            chosen = self._choose_flp(filename=filename, title="选择要追加路由的目标工程，将另存副本。" if merge
                                      else "保存已接好线的独立 FL Studio 工程。")
            if not chosen:
                return {"ok": False, "cancelled": True}
            if merge:
                if chosen.suffix.lower() != ".flp":
                    raise TransferError("请选择 .flp 格式的目标工程。")
                out, mapping = routing.apply(raw, chosen)
                count = len(mapping)
                first = min(mapping.values())
            else:
                if chosen.suffix.lower() != ".flp":
                    chosen = chosen.with_name(chosen.name + ".flp")
                if chosen.exists():
                    raise TransferError("已有同名工程，请换个名字保存。")
                count = routing.Graph(flp.Project.parse(raw)).count - 2
                first = 1
                out = write_new(chosen, raw)
            return self._project_result(out, count=count, first=first)
        except (OSError, FLPError, ValueError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}

    def _project_result(self, out: Path, **details) -> dict:
        result = {"ok": True, "path": str(out), **details}
        if sys.platform == "darwin":
            # Show the actual output. Loading it into FL is a separate, explicit user action.
            try:
                macos.reveal(out)
            except OSError:
                pass
        return result

    def link_target(self, clear: bool = False) -> dict:
        """Explicitly select a saved Mac project for full Pattern drag. Never persist this choice."""
        if sys.platform != "darwin":
            return {"ok": False, "error": "此选项仅用于 Mac 拖放。"}
        if clear:
            self._mac_link = ""
            return {"ok": True}
        try:
            from .macos_drag import project_dialog
            chosen = project_dialog(self._window, allow_zip=True, title="先在 FL 按 ⌘S，再选择刚保存的目标工程。")
            if not chosen:
                return {"ok": False, "cancelled": True}
            target = mac_transfer.saved_target(str(chosen))
            mac_transfer.check_link(target)
            self._mac_link = target.path
            return {"ok": True, "name": target.name}
        except (live.LiveError, OSError, FLPError, ValueError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}

    def _drag_target(self, path: str) -> live.Target:
        if self._mac_link:
            if self._mac_link != path:
                raise TransferError("关联工程已切换，请重新拖动。")
            target = mac_transfer.saved_target(path)
            mac_transfer.check_link(target)
        else:
            target = live.find_target(known=self._known())
            if target.path != path or macos.document_path(target.pid) != path:
                raise TransferError("FL 当前工程已切换，请重新关联目标工程。")
            live.check_send_target(target)
        if self._mac_used.get(path) == target.stamp:
            raise TransferError("上次拖放后，请先在 FL 按 ⌘S 保存目标工程，再拖入带音源的 Pattern。")
        return target

    def drag_asset(self, path: str, key: str, target_path: str = "", alternate: bool = False,
                   saved: bool = False) -> dict:
        """Native file drag only. Never follow the pointer, send a shortcut or open a project."""
        host = getattr(self._window, "_fl_drag", None) if sys.platform == "darwin" else None
        if host is None:
            return {"ok": False, "error": "macOS 拖放尚未就绪。"}
        if not self._insert_lock.acquire(blocking=False):
            return {"ok": False, "error": "请先结束上一次拖放。"}
        try:
            press, src = host.press, self._source
            target = None
            if key.startswith(("r", "b")):
                raw, label = self._route_asset(path, key, saved)
                filename = export.safe_name(label, "Mixer") + " (routes).flp"
                file = export._write_drag_file(path, filename, raw)
            else:
                if saved or src is None or src.path != path:
                    raise TransferError("来源工程已切换，请重试。")
                if key.startswith("p") and target_path and not alternate:
                    target = self._drag_target(target_path)
                file = mac_transfer.clip_file(src, key, target, alternate)
            if (not saved and src is not self._source) or not host.drag(file, press):
                return {"ok": False, "cancelled": True}
            if target:
                self._mac_used[target.path] = target.stamp
            elif file.suffix.lower() != ".flp" and target_path and target_path in (self._mac_link, self._mac_detected):
                # A channel drop might append or replace a channel. Only a save can settle that.
                try:
                    self._mac_used[target_path] = live._file_stamp(target_path)
                except OSError:
                    pass
            return {"ok": True, "files": [file.name], "native": True,
                    "notesOnly": file.suffix.lower() in (".fsc", ".mid")}
        except Exception as exc:
            return {"ok": False, "error": f"拖放未完成。{exc}"}
        finally:
            self._insert_lock.release()

    # -------------------------------------------------------------------- sending
    @staticmethod
    def _is_pattern(key: str) -> bool:
        return key.startswith("p")

    def target(self) -> dict:
        if sys.platform == "darwin" and self._mac_link:
            path = self._mac_link
            try:
                needs_save = self._mac_used.get(path) == live._file_stamp(path)
                return {"running": bool(live.fl_running()), "target": None,
                        "patternPath": path, "linked": True, "needsSave": needs_save}
            except OSError:
                return {"running": False, "target": None, "linked": True, "patternPath": path,
                        "error": "目标文件已移动，请重新关联。"}
        try:
            target = live.find_target(known=self._known())
        except live.TargetUnknown as exc:
            return {"running": True, "target": None, "error": str(exc), "needPath": exc.name or ""}
        except live.LiveError as exc:
            return {"running": bool(live.fl_running()), "target": None, "error": str(exc)}
        extra = {}
        if sys.platform == "darwin" and macos.document_path(target.pid) == target.path:
            self._mac_detected = target.path
            extra = {"patternPath": target.path, "needsSave": bool(target.unsure or
                     self._mac_used.get(target.path) == target.stamp)}
        return {"running": True, **extra, "target": {"name": target.name, "channels": target.channels,
                                            "nextChannel": target.next_channel,
                                            "nextPattern": target.next_pattern,
                                            "pid": target.pid}}

    def send(self, keys: list[str], midi_only: bool = False, save_first: bool = False) -> dict:
        return self._deliver(keys, midi_only=midi_only, save_first=save_first)

    def _deliver(self, keys: list[str], midi_only: bool = False, save_first: bool = False) -> dict:
        if self._source is None:
            return {"ok": False, "error": "先选一个工程"}
        # A command-line send has no drop coordinates and may replace Master.
        if any(k.startswith("i") for k in keys):
            return {"ok": False, "error": "请把混音台预设直接拖到 FL 的目标轨道。"}
        # A Pattern's notes carry the channel numbers FL will give the new channels, so the count
        # has to come from the file on disk: saving FL first is the only way to know it.
        wants_pattern = any(self._is_pattern(k) for k in keys)
        try:
            if sys.platform == "darwin":
                if not wants_pattern and not save_first:
                    # A channel preset carries no destination indices. Unsaved and unnamed FL
                    # documents can receive it, and no Accessibility access is needed.
                    files = []
                    for file, _, _ in self._source.send_plan(keys):
                        live.send(file, wait=True)
                        files.append(file.name)
                    if self._mac_link:
                        try:
                            self._mac_used[self._mac_link] = live._file_stamp(self._mac_link)
                        except OSError:
                            pass  # the channel has already been handed to FL
                    return {"ok": True, "files": files}
                if not macos.accessibility(prompt=True):
                    raise live.LiveError("自动保存需要辅助功能权限。也可在 FL 按 ⌘S，点「关联目标」后拖入 Pattern。")
            if sys.platform == "darwin" and self._mac_link:
                mac_transfer.check_link(mac_transfer.saved_target(self._mac_link))
                target = live.find_target(path=self._mac_link, save=True)
            else:
                target = live.find_target(known=self._known(), save=wants_pattern or save_first)
            if target.unsure:
                return {"ok": False, "error": "FL 里这个工程的通道数不确定（有东西进了 FL 但没被记录）。"
                                               "先在 FL 里保存一次，再发送 Pattern。"}
            plan = self._source.send_plan(keys, target, midi_only=midi_only)
            lines = []
            for path, channels, patterns in plan:
                live.record_send_log(f"准备交给 FL = {path.name}（{channels} 个通道，{patterns} 个 Pattern）")
                if sys.platform == "darwin" and patterns:
                    live.send(path, wait=True, pattern_target=target)
                    self._mac_used[target.path] = target.stamp
                else:
                    live.send(path, wait=True)
                target.sent(channels, patterns)
                lines.append(path.name)
            return {"ok": True, "files": lines, "channels": target.channels,
                    "nextChannel": target.next_channel, "nextPattern": target.next_pattern}
        except live.TargetUnknown as exc:
            return {"ok": False, "error": str(exc), "needPath": exc.name or ""}
        except (FLPError, live.LiveError, OSError, RuntimeError) as exc:
            return {"ok": False, "error": str(exc)}

    # ---------------------------------------------------------------- dragging onto FL
    def drag_insert(self, number: int, source_path: str) -> dict:
        """One request per gesture. Only the OS drop target decides where an insert lands."""
        src = self._source
        if src is None or src.path != source_path:
            return {"ok": False, "error": "来源工程已切换，请重新拖动。"}
        if type(number) is not int or not 0 <= number < len(src.mixer):
            return {"ok": False, "error": "找不到这条混音台轨道。"}
        if not self._insert_lock.acquire(blocking=False):
            return {"ok": False, "error": "请先结束上一次拖放。"}
        try:
            host = getattr(self._window, "_fl_drag", None) if sys.platform == "darwin" else None
            press = host.press if host is not None else None
            path = src.drag_file(f"i{number}")
            if src is not self._source:
                return {"ok": False, "cancelled": True}
            accepted = host.drag(path, press) if host is not None else native_drag.drag_file(self._window, path)
            if not accepted:
                return {"ok": False, "cancelled": True}
            return {"ok": True, "files": [path.name]}
        except Exception as exc:  # .NET also raises platform-specific exceptions through pythonnet
            return {"ok": False, "error": f"拖放未完成，请用文件夹图标定位 .fst。{exc}"}
        finally:
            self._insert_lock.release()

    def drag_begin(self, key: str) -> dict:
        """Watch a channel or pattern gesture for a release over FL."""
        if self._source is None:
            return {"ok": False, "error": "先选一个工程"}
        if sys.platform == "darwin":
            return {"ok": False, "error": "Mac 素材请使用系统文件拖放。"}
        if key.startswith("i"):
            return {"ok": False, "error": "混音台预设需要使用系统文件拖放。"}
        self._drag_cancel()
        self._drop = {}
        stop = threading.Event()
        self._drag = (key, stop)
        worker = self._watch_drop
        threading.Thread(target=worker, args=(key, stop), daemon=True,
                         name="fltransfer-drop").start()
        return {"ok": True, "key": key}

    def drag_cancel(self) -> None:
        """The pointer was released inside the window: nothing was dropped."""
        self._drag_cancel()

    def drag_result(self) -> dict:
        """What became of the last drag, empty while it is still in flight."""
        return dict(getattr(self, "_drop", {}) or {})

    def _drag_cancel(self) -> None:
        drag = getattr(self, "_drag", None)
        if drag is not None:
            drag[1].set()
            self._drag = None

    def _watch_drop(self, key: str, stop: threading.Event) -> None:
        try:
            point, over_fl = _follow_pointer(stop)
        except Exception as exc:
            if not stop.is_set():
                self._drop = {"ok": False, "error": f"无法确认落点：{exc}"}
            return
        if stop.is_set():
            return
        if point is None:
            self._drop = {"ok": False, "cancelled": True}
            return
        if not over_fl:
            self._drop = {"ok": False, "error": "松开的地方不是 FL Studio 窗口，这次没有发送。"}
            return
        try:
            self._drop = self._deliver([key])
        except Exception as exc:                   # never leave the page waiting on an empty dict
            import traceback

            traceback.print_exc()
            self._drop = {"ok": False, "error": f"发送没有完成：{exc}"}

    def export_inserts(self) -> dict:
        """Write each insert to its own .fst in the project export folder."""
        if self._source is None:
            return {"ok": False, "error": "先选一个工程"}
        try:
            where, written, failures, reused = export.export_inserts(
                self._source.project, self._source.path)
        except (TransferError, OSError, flp.FLPError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": bool(written), "folder": str(where), "count": len(written),
                "reused": reused, "failures": list(failures),
                "error": "" if written else "没有可导出的混音台轨道"}

    def reveal_insert(self, number: int) -> dict:
        """Reveal only this insert, even after partial or stale batch exports."""
        src = self._source
        if src is None:
            return {"ok": False, "error": "先选一个工程"}
        try:
            target = export.write_insert(src.project, src.path, number)
            if sys.platform == "darwin":
                from . import macos
                macos.reveal(target)
            else:
                subprocess.Popen(["explorer", "/select,", str(target)])
        except (TransferError, OSError, flp.FLPError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True, "path": str(target), "name": target.name}

    def reveal(self, path: str) -> dict:
        """Show an export folder in Finder or Explorer."""
        try:
            if sys.platform == "darwin":
                folder = Path(path).resolve(strict=True)
                if not folder.is_dir():
                    return {"ok": False, "error": "找不到导出文件夹。"}
                subprocess.Popen(["/usr/bin/open", str(folder)], close_fds=True)
            else:
                os.startfile(path)                # noqa: S606 - the user asked to see this folder
        except (OSError, AttributeError) as exc:
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    def merge(self, keys: list[str], midi_only: bool = False) -> dict:
        if self._source is None:
            return {"ok": False, "error": "先选一个工程"}
        try:
            source = self._source
            destination = self._choose_flp(directory=str(Path(source.path).parent),
                                           title="选择要加入素材的目标工程，将另存副本。")
            if not destination:
                return {"ok": False, "cancelled": True}
            if source is not self._source:
                raise TransferError("来源工程已切换，请重试。")
            out, report = source.merge_into(str(destination), keys, midi_only=midi_only)
            return self._project_result(out, channels=len(report.channels), patterns=len(report.patterns),
                                        missing=list(report.missing_samples))
        except (FLPError, OSError, RuntimeError, ValueError) as exc:
            return {"ok": False, "error": str(exc)}

    # ------------------------------------------------------------------ the window
    def appearance(self, theme: int | None = None) -> int:
        with self._project_lock:
            if type(theme) is int and theme in (0, 1, 2):
                live.set_setting("web_appearance", theme)
                return theme
            saved = live.setting("web_appearance", 0)
            return saved if type(saved) is int and saved in (0, 1, 2) else 0

    def window_minimize(self) -> None:
        if self._window is not None:
            self._window.minimize()

    @staticmethod
    def _work_area() -> tuple[int, int, int, int]:
        """The part of the screen the taskbar leaves free, in window pixels; zeros if unknown."""
        try:
            import ctypes
            from ctypes import wintypes

            rect = wintypes.RECT()
            if ctypes.windll.user32.SystemParametersInfoW(0x0030, 0, ctypes.byref(rect), 0):
                return rect.left, rect.top, rect.right - rect.left, rect.bottom - rect.top
        except Exception:
            pass
        return 0, 0, 0, 0

    def window_toggle_maximize(self) -> str:
        """Fill the work area (a frameless window would otherwise cover the taskbar)."""
        window = self._window
        if window is None:
            return "normal"
        if getattr(self, "_maxed", False):
            if self._restore_to is None:
                window.restore()
            else:
                left, top, width, height = self._restore_to
                window.move(left, top)
                window.resize(width, height)
            self._maxed = False
            return "normal"
        area = self._work_area()
        if not area[2] or not area[3]:
            self._restore_to = None
            window.maximize()          # macOS and anything without a work area
            self._maxed = True
            return "maximized"
        self._restore_to = (window.x, window.y, window.width, window.height)
        left, top, width, height = area
        window.move(left, top)
        window.resize(width, height)
        self._maxed = True
        return "maximized"

    def window_close(self) -> None:
        if self._window is not None:
            self._window.destroy()


def _project_key(path: str) -> str:
    return os.path.normcase(os.path.abspath(path))


def _saved_opened_projects() -> dict[str, str]:
    paths = live.setting(OPENED_PROJECTS_SETTING, [])
    if not isinstance(paths, list):
        return {}
    return {_project_key(path): path for path in paths if isinstance(path, str) and os.path.isabs(path)}


def _project(path: str, stars: list[Favorite], open_path: str) -> dict:
    key = _project_key(path)
    entry = {"path": path, "name": os.path.basename(path), "folder": os.path.dirname(path),
             "size": 0, "mtime": 0.0, "missing": False, "stars": 0,
             "open": bool(open_path) and _project_key(open_path) == key}
    try:
        st = os.stat(path)
        entry["size"] = st.st_size
        entry["mtime"] = st.st_mtime
    except OSError:
        entry["missing"] = True
    entry["stars"] = sum(1 for fav in stars if _project_key(fav.path) == key)
    return entry


def _insert(insert: mixer.Insert) -> dict:
    return {"number": insert.number, "name": insert.name, "label": insert.label,
            "color": list(insert.color) if insert.color else None,
            "channels": insert.channels, "detail": insert.detail,
            "slots": [{"index": s.index, "label": s.label, "plugin": s.plugin} for s in insert.slots]}


def _clip(clip: model.Clip, stars: list[Favorite], project: str, automation: bool = False) -> dict:
    flat: list[int] = []
    for start, length, key, _iid in clip.notes:
        flat.extend((int(start), int(length), int(key)))
    project_key = _project_key(project)
    starred = any(fav.key == clip.key and _project_key(fav.path) == project_key for fav in stars)
    return {"key": clip.key, "kind": clip.kind, "name": clip.name, "detail": clip.detail,
            "color": list(clip.color) if clip.color else None, "enabled": clip.enabled,
            "whyNot": clip.why_not, "notes": flat, "length": clip.length, "automation": automation,
            "sample": clip.sample, "sampleName": clip.sample_name, "starred": starred,
            "noteChannels": len(clip.channels)}


def serve(directory: Path) -> tuple[http.server.ThreadingHTTPServer, str]:
    """Serve the built page on 127.0.0.1 so ES modules load (file:// would be blocked)."""
    class StaticPage(http.server.SimpleHTTPRequestHandler):
        def log_message(self, *args):
            pass

    handler = functools.partial(StaticPage, directory=str(directory))
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_address[1]}/index.html"


def _enable_file_drop(window) -> None:
    """Receive native file paths from WebView2 or WKWebView."""
    def dropped(event):
        files = event.get("dataTransfer", {}).get("files", [])
        if len(files) == 1:
            path = files[0].get("pywebviewFullPath", "")
            if (path and Path(path).suffix.lower() in {".flp", ".zip"} and
                    not (export._session_root and Path(path).is_relative_to(export._session_root))):
                window.run_js("window.dispatchEvent(new CustomEvent('project-drop', "
                              "{detail: " + json.dumps(path) + "}))")

    window.dom.document.on("drop", dropped)


def run_window(api: Api, *, check=None) -> int:
    """Launch the same window for normal startup and the packaged build smoke test."""
    import webview

    dist = dist_dir()
    if not (dist / "index.html").is_file():
        raise FileNotFoundError(f"没有找到页面：{dist}。请在 webui 目录运行 pnpm install 和 pnpm run build。")
    served, url = serve(dist)
    scratch = tempfile.TemporaryDirectory(prefix="FLTransfer-drag-", ignore_cleanup_errors=True)
    export._session_root = Path(scratch.name)
    try:
        api._window = webview.create_window(
            "FL Transfer", url, js_api=api, width=1180, height=790, min_size=(680, 500),
            background_color="#081b40", text_select=False, frameless=sys.platform != "darwin", easy_drag=False,
            hidden=check is not None and sys.platform != "darwin")
        if sys.platform == "darwin":
            from . import macos_drag
            api._window.events.before_show += lambda: macos_drag.install(api._window)
        api._window.events.loaded += lambda: _enable_file_drop(api._window)
        icon = dist.parent / "icon.ico" if getattr(sys, "frozen", False) else HERE.parents[1] / "packaging" / "icon.ico"
        webview.start(func=check, args=(api._window,) if check else None,
                      gui={"win32": "edgechromium", "darwin": "cocoa"}.get(sys.platform),
                      icon=str(icon) if sys.platform == "win32" and icon.is_file() else None,
                      debug=bool(os.environ.get("FLTRANSFER_WEB_DEBUG")))
    finally:
        api._drag_cancel()
        if sys.platform == "darwin" and api._window is not None:
            from . import macos_drag
            macos_drag.uninstall(api._window)
        served.shutdown()
        served.server_close()
        export._session_root = None
        scratch.cleanup()
    return 0


def main(initial: str = "") -> int:
    api = Api()
    if initial:
        api._initial_error = api.open(initial).get("error", "")
    try:
        return run_window(api)
    except (ImportError, FileNotFoundError) as exc:
        if getattr(sys, "frozen", False):
            raise
        print("网页窗口需要 pywebview：pip install pywebview" if isinstance(exc, ImportError) else str(exc))
        return 1
