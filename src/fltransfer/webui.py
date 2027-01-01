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
import secrets
import subprocess
import sys
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from . import (diagnostics, export, favorites, flp, live, mac_transfer, macos, mixer, model, native_drag, presets,
               route_bridge, route_session, routing, samples, updates)
from .flp import FLPError
from .favorites import Favorite
from .favorites import load as load_favorites
from .transfer import TransferError, write_new

HERE = Path(__file__).resolve().parent

DRAG_THRESHOLD = 8          # how far the pointer has to travel before a press counts as a drag
OPENED_PROJECTS_SETTING = "web_opened_projects"


def _follow_pointer(stop: threading.Event) -> tuple[tuple[int, int] | None, int | None]:
    """WebView2 calls this only once the drag threshold has already been crossed.

    A quick drop can finish before the first Python call. Inspect the release immediately,
    even when no sample caught the button down. Only the owning FL process can receive it.
    """
    if sys.platform == "darwin":
        from . import macos
        return macos.follow_pointer(stop, DRAG_THRESHOLD)
    if sys.platform != "win32":
        return None, None
    from ctypes import wintypes

    u = ctypes.WinDLL("user32", use_last_error=True)
    u.GetCursorPos.argtypes = [ctypes.POINTER(wintypes.POINT)]
    u.GetAsyncKeyState.argtypes = [ctypes.c_int]
    u.GetAsyncKeyState.restype = wintypes.SHORT
    u.WindowFromPoint.argtypes = [wintypes.POINT]
    u.WindowFromPoint.restype = wintypes.HWND
    u.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
    u.GetAncestor.restype = wintypes.HWND
    u.GetWindowThreadProcessId.argtypes = [wintypes.HWND, wintypes.LPDWORD]
    return _windows_release(u, stop)


def _windows_release(user32, stop):
    from ctypes import wintypes

    until = time.monotonic() + 120
    while not stop.is_set() and time.monotonic() < until:
        if user32.GetAsyncKeyState(0x1B) & 0x8000:
            return None, None
        if user32.GetAsyncKeyState(1) & 0x8000:
            stop.wait(.012)
            continue
        point = wintypes.POINT()
        if not user32.GetCursorPos(ctypes.byref(point)):
            raise OSError("读取鼠标位置失败。")
        window = user32.WindowFromPoint(point)
        # WebView2 has a child process of its own. Check both that window and its root.
        owners = set()
        if window:
            for handle in {window, user32.GetAncestor(window, 2)}:
                if handle:
                    owner = wintypes.DWORD()
                    user32.GetWindowThreadProcessId(handle, ctypes.byref(owner))
                    owners.add(owner.value)
        if os.getpid() in owners:
            return None, None
        # Channel Rack, Playlist and Mixer can be detached top-level windows.
        pid = next((pid for _, pid, _ in live.fl_windows() if pid in owners), None)
        if not pid:
            diagnostics.write("落点", f"松手位置未匹配 FL 窗口 · PID {sorted(owners)}", "warn")
        return (point.x, point.y), pid
    return None, None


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
        self._updater = updates.Updater()
        self._update_result = ""
        self._window = None
        self._insert_lock = threading.Lock()
        self._routes: route_session.RouteSession | None = None
        self._send_lock = threading.Lock()
        self._drag: tuple[str, threading.Event] | None = None
        self._pinned: tuple[tuple[int, int, str], str] | None = None
        self._favorite_lock = threading.Lock()
        self._target_snapshot = None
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

    @diagnostics.action("目标", "指定当前工程")
    def pin_project(self, path: str) -> dict:
        """Keep an explicit choice scoped to the FL process, window and document title."""
        try:
            window = live.pattern_window()
            named = live.title_project(window[2])
            if not named:
                return {"ok": False, "error": "请先在 FL 中保存目标工程，再选择文件。"}
            path = os.path.abspath(path)
            live.pattern_window(window[1], window[0], os.path.basename(path), path)
            live._read_target_project(path)
        except (live.LiveError, FLPError, OSError) as exc:
            return {"ok": False, "error": str(exc)}
        self._pinned = (window, path)
        known = list(live.setting("known_projects", []) or [])
        if path not in known:
            known.append(path)
            live.set_setting("known_projects", known)
        return {"ok": True, "path": path, "name": os.path.basename(path)}

    def _find_target(self, *, save=False, pid=None):
        path = None
        if self._pinned is not None:
            window, chosen = self._pinned
            if (pid is None or window[1] == pid) and live.fl_windows() == [window] and os.path.isfile(chosen):
                path, pid = chosen, window[1]
            else:
                self._pinned = None
        return live.find_target(path=path, known=self._known(), save=save, pid=pid, continue_log=save)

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
        if len(windows) != 1:
            return {"ok": False, "error": live.MULTIPLE_FL}
        import webview

        chosen = self._window.create_file_dialog(
            webview.OPEN_DIALOG, allow_multiple=False,
            file_types=("FL Studio 工程 (*.flp;*.zip)", "所有文件 (*.*)"))
        if not chosen:
            return {"ok": False, "cancelled": True}
        if live.fl_windows() != windows:
            return {"ok": False, "error": "FL 当前工程已经切换，请重新选择。"}
        return self.pin_project(str(chosen[0] if isinstance(chosen, (list, tuple)) else chosen))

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
                        "routeCount": route_bridge.saved_count(fav.saved) if fav.kind == "routes" and fav.saved else None,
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

    @diagnostics.action("工程", "打开来源工程")
    def open(self, path: str) -> dict:
        try:
            full = os.path.abspath(path)
            diagnostics.write("工程", f"正在读取 {os.path.basename(full)}")
            current = self._source
            # Re-check the actual file even for an existing library entry. Never cache a song copy.
            if current and _project_key(current.path) == _project_key(full) and os.path.isfile(full) and not current.changed_on_disk():
                source = current
                # The user may have restored a missing sample without changing the FLP.
                export.clear_sample_index(os.path.dirname(full))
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
        clips = src.clips(web=True)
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

    def _audio(self, url: str) -> samples.Audio | None:
        source = self._source
        return source.previews.urls.get(url) if source and source.previews else None

    def wave(self, sample: str) -> dict | None:
        audio = self._audio(sample)
        wave = audio.waveform() if audio else None
        if wave is None:
            return None
        flat: list[float] = []
        for low, high in wave.columns:
            flat.append(round(low, 4))
            flat.append(round(high, 4))
        return {"columns": flat, "seconds": wave.seconds}

    # ------------------------------------------------------------------ favorites
    @diagnostics.action("收藏", "添加收藏")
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

    @diagnostics.action("收藏", "移除收藏")
    def unstar(self, path: str, key: str) -> bool:
        with self._favorite_lock:
            return favorites.remove(path, key)

    @diagnostics.action("收藏", "打开收藏")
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

    @diagnostics.action("收藏", "拖出混音台收藏")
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

    def route_status(self) -> dict:
        """The normal WebView reads the worker snapshot. Standalone API callers can still probe."""
        if self._routes:
            return self._routes.status()
        installed = False
        try:
            folders = route_bridge.installed()
            installed = bool(folders)
            if not installed:
                return {"installed": False, "connected": False}
            if route_bridge.upgrade_available(folders):
                return {"installed": True, "connected": False, "upgrade": True}
            with self._insert_lock:
                _, pid, _ = live.pattern_window()
                return {"installed": True, "connected": route_bridge.connected(pid)}
        except (OSError, live.LiveError, FLPError) as exc:
            return {"installed": installed, "connected": False, "error": str(exc)}

    @diagnostics.action("路由", "准备虚拟 MIDI 输入")
    def install_route_driver(self) -> dict:
        if sys.platform != "win32" or self._routes is None:
            return {"ok": False, "error": "请在 Windows 桌面版中操作。"}
        return self._routes.install_driver()

    @diagnostics.action("路由", "重新连接路由助手")
    def install_route_helper(self) -> dict:
        if self._routes:
            self._routes.retry()
            return {"ok": True}
        if sys.platform != "win32":
            return {"ok": False, "error": "路由直拖目前支持 Windows。"}
        try:
            with self._insert_lock:
                path = route_bridge.install()
            return {"ok": True, "path": str(path)}
        except (OSError, FLPError) as exc:
            return {"ok": False, "error": str(exc)}

    @diagnostics.action("路由", "拖入 FL 混音台")
    def drag_routes(self, path: str, key: str, saved: bool) -> dict:
        if sys.platform == "darwin":
            if self._routes is None or not getattr(self._window, "_fl_drag", None):
                return {"ok": False, "error": "Mac 路由助手尚未就绪。"}
        elif sys.platform != "win32":
            return {"ok": False, "error": "请在 Windows 或 macOS 桌面版中操作。"}
        if not self._insert_lock.acquire(blocking=False):
            return {"ok": False, "error": "请先结束上一次拖放。"}
        try:
            if not self._send_lock.acquire(blocking=False):
                return {"ok": False, "error": "请先等待 FL 完成本次发送。"}
            try:
                if not self._routes:
                    return self._drag_routes(path, key, saved)
                # A periodic legacy probe must never be mistaken for another drag.
                with self._routes.gate:
                    return self._drag_routes(path, key, saved)
            finally:
                self._send_lock.release()
        except Exception as exc:
            return {"ok": False, "error": str(exc)}
        finally:
            self._insert_lock.release()

    def _drag_routes(self, path: str, key: str, saved: bool) -> dict:
        # Native file drops and the FL controller do not need Accessibility or a shortcut.
        window = macos.route_window if sys.platform == "darwin" else live.pattern_window
        host = self._window._fl_drag if sys.platform == "darwin" else None
        press = host.press if host else None
        hwnd, pid, _ = window()
        peer = self._routes.require(pid) if self._routes else None
        raw, name = self._route_asset(path, key, saved)
        token = secrets.token_hex(6)
        payload, tracks = route_bridge.bundle(raw, token)
        diagnostics.write("路由", f"{name} · {len(tracks)} 轨 · {'收藏' if saved else key} · FL {pid}")
        with route_bridge.request(pid, token, tracks, folder=peer) as finish:
            window(pid, hwnd)
            if not saved and (self._source is None or self._source.path != path):
                return {"ok": False, "cancelled": True}
            # Only FL's actual mixer drop target may receive a bundle. In particular,
            # passing this file to FL64.exe would replace Master, even on a saved song.
            target = export._write_drag_file(path, f"FT{token}-1.fst", payload)
            # Some FL versions accept the file but return DROPEFFECT_NONE.
            # Remember a real button release over this mixer, never an Esc/cancel.
            released = False

            def allow_drop():
                nonlocal released
                released = native_drag.over_mixer(pid)
                return released

            try:
                accepted = host.drag(target, press) if host else native_drag.drag_file(
                    self._window, target, allow_drop=allow_drop)
                if not (accepted or released):
                    return {"ok": False, "cancelled": True, "route": True}
                window(pid, hwnd)
                reply = finish()
            finally:
                try:
                    target.unlink(missing_ok=True)
                    target.parent.rmdir()
                except OSError:
                    pass  # A locked file is removed with the other session exports.
            if not reply:
                raise TransferError("FL 未确认整组落点。请检查是否仍在加载插件或缺少连续空轨，若只导入了部分轨道，请先撤销。")
            if not host:
                live.mark_unsure()
            diagnostics.write("路由", f"已确认轨道 {reply['first']} 起 · {reply['count']} 轨 · "
                              f"{reply['links']} 条跨轨连线 · {reply['sidechains']} 条侧链")
            return {k: reply[k] for k in ("ok", "first", "count", "links", "sidechains")} | {"route": True}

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

    @diagnostics.action("路由", "复用路由组合")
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
            raise TransferError("上次拖放后，请先在 FL 按 ⌘S 保存目标工程，再拖入 Layer 或带音源的 Pattern。")
        return target

    @diagnostics.action("拖放", "拖出 Mac 素材")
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
                if target_path and (src.is_layer(key) or (key.startswith("p") and not alternate)):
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
                    **({"layerCount": 1} if target and key.startswith("c") else {}),
                    "notesOnly": file.suffix.lower() in (".fsc", ".mid")}
        except Exception as exc:
            return {"ok": False, "error": f"拖放未完成。{exc}"}
        finally:
            self._insert_lock.release()

    # -------------------------------------------------------------------- sending
    def logs(self) -> dict:
        return diagnostics.recent()

    def open_log_folder(self) -> dict:
        folder = diagnostics.recent(0)["folder"]
        if not folder or not os.path.isdir(folder):
            return {"ok": False, "error": "日志目录不可用，请复制当前日志。"}
        return self.reveal(folder)

    def export_logs(self, text: str) -> dict:
        """Save the user's filtered selection as human-readable UTF-8."""
        if self._window is None or not text or len(text) > 2_000_000:
            return {"ok": False, "error": "请重新选择要导出的日志。"}
        filename = time.strftime("FL-Transfer-%Y%m%d-%H%M%S.txt")
        if sys.platform == "darwin":
            from .macos_drag import project_dialog
            chosen = project_dialog(self._window, filename=filename, title="导出当前筛选的日志。")
        else:
            import webview
            chosen = self._window.create_file_dialog(
                webview.SAVE_DIALOG, allow_multiple=False, file_types=("文本文件 (*.txt)",),
                save_filename=filename)
        if not chosen:
            return {"ok": False, "cancelled": True}
        path = Path(chosen[0] if isinstance(chosen, (list, tuple)) else chosen)
        if path.suffix.lower() != ".txt":
            path = Path(str(path) + ".txt")
        try:
            with path.open("x", encoding="utf-8-sig") as file:
                file.write(text)
            return {"ok": True, "path": str(path)}
        except FileExistsError:
            return {"ok": False, "error": "已有同名文件，请换个文件名。"}
        except OSError as exc:
            return {"ok": False, "error": str(exc)}

    def log_ui_error(self, message: str) -> None:
        diagnostics.write("界面", message[:2000], "error")

    def target(self) -> dict:
        status = self._target_status()
        if status != self._target_snapshot:
            self._target_snapshot = status
            target = status.get("target")
            if target:
                diagnostics.write("目标", f"{target['name']} · PID {target['pid']} · "
                                  f"{target['channels']} 个通道 · 下一个 Pattern {target['nextPattern']}")
            elif status.get("error"):
                diagnostics.write("目标", status["error"], "warn" if status["running"] else "info")
        return status

    def _target_status(self) -> dict:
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
            target = self._find_target()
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

    @diagnostics.action("发送", "发送到 FL")
    def send(self, keys: list[str], midi_only: bool = False, save_first: bool = False) -> dict:
        if not self._send_lock.acquire(blocking=False):
            return {"ok": False, "error": "上次发送还未完成，请稍候。"}
        try:
            return self._deliver(keys, midi_only=midi_only, save_first=save_first)
        finally:
            self._send_lock.release()

    def _deliver(self, keys: list[str], midi_only: bool = False, save_first: bool = False, *,
                 pid: int | None = None, source: model.Source | None = None) -> dict:
        src = source or self._source
        if src is None or not keys:
            return {"ok": False, "error": "请先选择工程和素材。"}
        if src is not self._source:
            return {"ok": False, "error": "来源工程已切换，请重新选择素材。"}
        if any(k.startswith("i") for k in keys):
            return {"ok": False, "error": "请把混音台预设直接拖到 FL 的目标轨道。"}
        needs_target = src.needs_target(keys)
        try:
            if sys.platform == "win32":
                live.start_send_log(src.path, "拖放" if pid else "发送", len(keys))
                live.record_send_log("素材 = " + ", ".join(keys))
            # Plain channel presets have no destination indices, even for an unsaved project.
            if not needs_target and not save_first:
                files = []
                for file, _, _ in src.send_plan(keys):
                    if sys.platform == "win32":
                        live.pattern_window(pid)
                        live.record_send_log(f"通道预设 = {file.name}（无需定位工程）")
                    live.send(file, wait=True)
                    files.append(file.name)
                    if sys.platform == "win32":
                        live.mark_unsure(pid)
                if self._mac_link:
                    try:
                        self._mac_used[self._mac_link] = live._file_stamp(self._mac_link)
                    except OSError:
                        pass  # the channel has already been handed to FL
                return {"ok": True, "files": files}
            if sys.platform == "darwin" and not macos.accessibility(prompt=True):
                raise live.LiveError("自动保存需要辅助功能权限。也可在 FL 按 ⌘S，点「关联目标」后拖入 Pattern 或 Layer。")
            if sys.platform == "darwin" and self._mac_link:
                mac_transfer.check_link(mac_transfer.saved_target(self._mac_link))
                target = live.find_target(path=self._mac_link, save=True)
            else:
                target = self._find_target(save=True, pid=pid)
            if target.unsure:
                return {"ok": False, "error": "请先在 FL 保存工程，确认通道数后再发送 Pattern 或 Layer。"}
            # The first preset in an indexed plan contains all notes and Layer links.
            plan = src.send_plan(keys, target, midi_only=midi_only)
            lines = []
            for path, channels, patterns in plan:
                if src is not self._source:
                    raise live.LiveError("来源工程已切换，请重新选择素材。")
                live.record_send_log(f"准备交给 FL = {path.name}（{channels} 个通道，{patterns} 个 Pattern）")
                if needs_target and not lines:
                    live.send(path, wait=True, pattern_target=target)
                    if sys.platform == "darwin":
                        self._mac_used[target.path] = target.stamp
                else:
                    live.send(path, wait=True)
                target.sent(channels, patterns)
                lines.append(path.name)
            result = {"ok": True, "files": lines, "channels": target.channels,
                      "nextChannel": target.next_channel, "nextPattern": target.next_pattern}
            # The filename must match the first child for FL, but it is misleading in the UI.
            layers = sum(src.is_layer(k) for k in set(keys))
            if layers and not (midi_only and any(k.startswith("p") for k in keys)):
                result.update(layerCount=layers, addedChannels=sum(c for _, c, _ in plan),
                              patterns=sum(p for _, _, p in plan))
            return result
        except live.TargetUnknown as exc:
            return {"ok": False, "error": str(exc), "needPath": exc.name or ""}
        except (FLPError, live.LiveError, OSError, RuntimeError, ValueError, KeyError) as exc:
            return {"ok": False, "error": str(exc)}

    # ---------------------------------------------------------------- dragging onto FL
    @diagnostics.action("拖放", "拖出自动化")
    def drag_automation(self, key: str, source_path: str) -> dict:
        """An automation channel is a standalone preset. FL handles the actual OLE drop."""
        src = self._source
        if sys.platform != "win32" or src is None or src.path != source_path:
            return {"ok": False, "error": "来源工程已切换，请重新拖动。"}
        if not (key.startswith("c") and key[1:].isdecimal() and
                src.channels.get(int(key[1:]), {}).get("type") == model.AUTOMATION):
            return {"ok": False, "error": "找不到这条自动化。"}
        if not self._insert_lock.acquire(blocking=False):
            return {"ok": False, "error": "请先结束上一次拖放。"}
        try:
            diagnostics.write("拖放", f"{os.path.basename(src.path)} · {key} · 生成自动化预设")
            path = src.drag_file(key)
            if src is not self._source:
                return {"ok": False, "cancelled": True}
            diagnostics.write("拖放", f"{key} · {path.name} · Windows 文件拖放")
            if not native_drag.drag_file(self._window, path):
                return {"ok": False, "cancelled": True, "native": True}
            live.mark_unsure()
            return {"ok": True, "native": True, "files": [path.name]}
        except Exception as exc:
            return {"ok": False, "error": f"自动化拖放未完成。{exc}"}
        finally:
            self._insert_lock.release()

    @diagnostics.action("拖放", "拖出混音台预设")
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

    @diagnostics.action("拖放", "拖动素材")
    def drag_begin(self, key: str, source_path: str = "", token: str = "") -> dict:
        """Each WebView worker returns the outcome of just its own gesture."""
        src = self._source
        if src is None or (source_path and src.path != source_path):
            return {"ok": False, "error": "来源工程已切换，请重新拖动。"}
        if sys.platform != "win32" or key.startswith("i"):
            return {"ok": False, "error": "请使用系统文件拖放。"}
        if not (key[1:].isdecimal() and ((key.startswith("p") and int(key[1:]) in src.patterns)
                or (key.startswith("c") and int(key[1:]) in src.channels))):
            return {"ok": False, "error": "找不到所选素材，请重新打开来源工程。"}
        if not self._send_lock.acquire(blocking=False):
            return {"ok": False, "error": "上次发送还未完成，请稍候。"}
        stop = threading.Event()
        self._drag = (token, stop)
        try:
            diagnostics.write("拖放", f"{os.path.basename(src.path)} · {key} · 等待松开鼠标")
            point, pid = _follow_pointer(stop)
            if stop.is_set() or point is None:
                return {"ok": False, "cancelled": True}
            if not pid:
                return {"ok": False, "error": "请在 FL Studio 窗口内松手，这次没有发送。"}
            diagnostics.write("落点", f"FL Studio · PID {pid}")
            return self._deliver([key], pid=pid, source=src)
        except OSError as exc:
            return {"ok": False, "error": f"无法确认落点。{exc}"}
        finally:
            self._drag = None
            self._send_lock.release()

    def drag_cancel(self, token: str) -> None:
        self._drag_cancel(token)

    def _drag_cancel(self, token: str | None = None) -> None:
        drag = self._drag
        if drag and (token is None or drag[0] == token):
            drag[1].set()

    @diagnostics.action("导出", "导出混音台预设")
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

    @diagnostics.action("工程", "合并到工程")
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
    @staticmethod
    def _save_preference(name: str, value: int | bool) -> None:
        if not live.set_setting(name, value):
            raise OSError("无法保存窗口设置，请检查 Data/settings.json 是否可写。")

    def appearance(self, theme: int | None = None) -> int:
        with self._project_lock:
            if type(theme) is int and theme in (0, 1, 2):
                self._save_preference("web_appearance", theme)
                return theme
            saved = live.setting("web_appearance", 0)
            return saved if type(saved) is int and saved in (0, 1, 2) else 0

    def sidebar_compact(self, compact: bool | None = None) -> bool:
        if type(compact) is bool:
            self._save_preference("web_compact", compact)
            return compact
        return live.setting("web_compact", False) is True

    def check_update(self) -> dict:
        # pywebview runs this bridge call on a worker, independently of FL.
        result = updates.check_mac() if sys.platform == "darwin" else updates.check()
        if self._update_result:
            result["installed"] = self._update_result
            self._update_result = ""
        return result

    def install_update(self, tag: str) -> dict:
        if not self._window or self._insert_lock.locked() or self._send_lock.locked():
            return {"ok": False, "error": "请先完成当前传输，再更新 FL Transfer。"}
        src = self._source
        source = src.path if src and not getattr(src, "_opened_favorite", None) else ""
        return self._updater.install(tag, source, self.window_close)

    def update_progress(self) -> dict:
        return self._updater.progress.copy()

    def cancel_update(self) -> bool:
        return self._updater.cancel()

    def open_release(self, tag: str) -> bool:
        return updates.open_release(tag)

    def window_topmost(self, enabled: bool | None = None) -> bool:
        with self._project_lock:
            if self._window is None:
                return False
            if type(enabled) is bool:
                previous = self._window.on_top
                try:
                    self._set_topmost(enabled)
                    self._save_preference("topmost", enabled)
                except Exception:
                    self._set_topmost(previous)
                    raise
            return bool(self._window.on_top)

    def _set_topmost(self, enabled: bool) -> None:
        # On Windows pywebview sets Form.TopMost directly. Calling it from
        # a bridge worker can deadlock the WebView2 callback on the UI thread.
        window = self._window
        form = getattr(window, "native", None)
        if sys.platform == "win32" and getattr(form, "InvokeRequired", False) is True:
            from System import Action
            form.Invoke(Action(lambda: setattr(window, "on_top", enabled)))
        else:
            window.on_top = enabled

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
            "sample": clip.sample, "sampleName": clip.sample_name, "sampleReason": clip.sample_reason,
            "sampleOriginal": clip.sample_original,
            **({"layerChildren": list(clip.layer_children)} if clip.layer_children else {}),
            **({"curve": clip.curve, "pointCount": clip.point_count} if clip.curve else {}),
            "starred": starred,
            "noteChannels": len(clip.channels)}


def serve(directory: Path, api: Api | None = None) -> tuple[http.server.ThreadingHTTPServer, str]:
    """Serve the built page on 127.0.0.1 so ES modules load (file:// would be blocked)."""
    class StaticPage(http.server.SimpleHTTPRequestHandler):
        def do_GET(self):
            if self.path.startswith(samples.PREFIX):
                samples.serve_audio(self, api._audio(self.path) if api else None)
            else:
                super().do_GET()

        def do_HEAD(self):
            if self.path.startswith(samples.PREFIX):
                samples.serve_audio(self, api._audio(self.path) if api else None)
            else:
                super().do_HEAD()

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
    served, url = serve(dist, api)
    scratch = tempfile.TemporaryDirectory(prefix="FLTransfer-drag-", ignore_cleanup_errors=True)
    export._session_root = Path(scratch.name)
    try:
        if sys.platform in ("win32", "darwin") and check is None:
            api._routes = route_session.RouteSession()
            api._routes.start()
        api._window = webview.create_window(
            "FL Transfer", url, js_api=api, width=1180, height=790, min_size=(680, 500),
            on_top=live.setting("topmost", False) is True,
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
        api._updater.cancel()
        if api._routes:
            api._routes.close()
        if sys.platform == "darwin" and api._window is not None:
            from . import macos_drag
            macos_drag.uninstall(api._window)
        served.shutdown()
        served.server_close()
        export._session_root = None
        scratch.cleanup()
    return 0


def main(initial: str = "", *, update_token: str = "") -> int:
    if sys.platform in ("win32", "darwin"):
        diagnostics.start()
    try:
        return _launch(initial, update_token)
    except Exception:
        import traceback
        diagnostics.write("程序", traceback.format_exc(limit=10), "error")
        raise
    finally:
        diagnostics.write("程序", "窗口已关闭")


def _launch(initial: str, update_token: str = "") -> int:
    api = Api()
    if update_token:
        initial, api._update_result = updates.resume(update_token)
    if initial:
        api._initial_error = api.open(initial).get("error", "")
    try:
        return run_window(api)
    except (ImportError, FileNotFoundError) as exc:
        if getattr(sys, "frozen", False):
            raise
        print("网页窗口需要 pywebview：pip install pywebview" if isinstance(exc, ImportError) else str(exc))
        return 1
