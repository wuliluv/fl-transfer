"""Entry point of the packaged FL Transfer (see packaging/build.py).

  "FL Transfer.exe" [project.flp | project.zip]
  "FL Transfer.exe" --classic [project.flp]    open the traditional Tk window
  "FL Transfer.exe" --selftest <report.json> [project.flp]     check the package, write what was found, exit
"""
import json
import os
import sys
import traceback
from pathlib import Path


if sys.platform == "darwin":
    source_dir = Path(__file__).resolve().parents[1] / "src"
    if (source_dir / "fltransfer").is_dir():
        sys.path.insert(0, str(source_dir))


def selftest(report: str, project: str | None) -> int:
    from fltransfer import __version__, gui, live
    icon = "icon.png" if sys.platform == "darwin" else "icon.ico"
    info = {"version": __version__, "frozen": bool(getattr(sys, "frozen", False)), "python": sys.version.split()[0],
            "icon": gui.resource(icon), "fl": live.find_fl(),
            "fl_windows": [w[2] for w in live.fl_windows()]}
    try:                                            # the sound output, with a moment of silence: nothing is heard
        import time
        from fltransfer import audition
        out = audition._open_wave(audition.Pcm(44100, 2, bytes(4 * 4410), 0.1, 0.1))
        end = time.monotonic() + 2
        while not out.done() and time.monotonic() < end:
            time.sleep(0.02)
        info["audition"] = "ok" if out.done() else "the output never finished"
        out.close()
    except Exception as exc:  # noqa: BLE001 - a machine without a sound card still gets the rest checked
        info["audition"] = f"failed: {exc}"
    try:
        root = gui.create_root()
        info["tk"] = root.tk.call("info", "patchlevel")
        info["drag_and_drop"] = bool(getattr(root, "TkdndVersion", None))
        if info["drag_and_drop"]:
            info["tkdnd"] = root.tk.call("package", "require", "tkdnd")
        app = gui.App(root, project)
        root.update()
        info["project"] = project
        info["cards"] = len(app.clips)
        info["patterns"] = sum(1 for k in app.clips if k.startswith("p"))
        info["status"] = app.log_text
        root.destroy()
        info["ok"] = True
    except Exception:
        info["ok"] = False
        info["error"] = traceback.format_exc()
    with open(report, "w", encoding="utf-8") as f:
        json.dump(info, f, ensure_ascii=False, indent=1)
    return 0 if info["ok"] else 1


def web_selftest(report: str, project: str | None) -> int:
    """Exercise the packaged WebView2, Python bridge, resources and file-drop host."""
    import time
    import tempfile
    from fltransfer import __version__, diagnostics, model, route_bridge, storage, webui

    info = {"ok": False, "version": __version__, "frozen": bool(getattr(sys, "frozen", False))}

    def inspect_window(window):
        try:
            if not window.events.loaded.wait(20):
                raise RuntimeError("WebView2 did not load")
            for _ in range(100):
                view = window.evaluate_js("""(() => ({
                    ready: !!document.querySelector(".welcome, .workspace"),
                    name: document.querySelector(".title-project")?.textContent || "",
                    bridge: typeof window.pywebview?.api?.drag_insert === "function",
                    pattern_drag: window.pywebview?.api?.drag_begin?.length === 3,
                    route_drag: window.pywebview?.api?.drag_routes?.length === 3 &&
                        typeof window.pywebview?.api?.install_route_helper === "function",
                    automation_drag: window.pywebview?.api?.drag_automation?.length === 2,
                    cards: document.querySelectorAll(".clip").length,
                    engine: navigator.userAgent,
                    icon: !!document.querySelector(".brand-icon")?.naturalWidth,
                    wallpaper: getComputedStyle(document.querySelector(".wallpaper") || document.body)
                        .backgroundImage.includes("tide.png"),
                    error: document.querySelector("pre")?.textContent || ""
                }))()""")
                if view and view["ready"] and view["icon"]:
                    break
                time.sleep(.1)
            info.update(view or {})
            info["native_drag"] = hasattr(window.native, "DoDragDrop")
            info["update_check"] = window.evaluate_js(
                'typeof window.pywebview.api.check_update === "function" && !!document.querySelector(".release-btn")')
            for pinned in (True, False, True, False):
                for _ in range(40):
                    if window.evaluate_js('!document.querySelector(".pin-toggle")?.disabled'):
                        break
                    time.sleep(.05)
                window.evaluate_js('document.querySelector(".pin-toggle")?.click()')
                for _ in range(40):
                    state = window.evaluate_js('document.querySelector(".pin-toggle")?.getAttribute("aria-pressed")')
                    if str(pinned).lower() == state and bool(window.native.TopMost) == pinned:
                        break
                    time.sleep(.05)
                else:
                    raise RuntimeError("Native pin state does not match the title bar")
            info["topmost"] = True
            source = route_bridge.controller_source(storage.directory())
            compile(source, route_bridge.DEVICE, "exec")
            info["route_helper"] = source.startswith(route_bridge.SIGNATURE)
            window.evaluate_js('document.querySelector(".log-toggle")?.click()')
            for _ in range(50):
                if window.evaluate_js('!!document.querySelector("dialog[open] .log-entry")'):
                    info["logs"] = True
                    break
                time.sleep(.1)
            info["ok"] = (all(info.get(k) for k in ("ready", "icon", "bridge", "wallpaper", "native_drag",
                                                    "pattern_drag", "automation_drag", "route_drag", "route_helper", "logs",
                                                    "topmost", "update_check"))
                          and "Edg/" in info.get("engine", "") and not info.get("error")
                          and (not project or info.get("name") == Path(project).name))
        except Exception:
            info["error"] = traceback.format_exc()
        finally:
            window.destroy()

    # Self-tests must not write to a user's project history, favorites or diagnostic log.
    original_directory = storage.directory
    try:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
            storage.directory = lambda: Path(folder)
            (Path(folder) / "settings.json").write_text("{}", encoding="utf-8")
            (Path(folder) / "favorites.json").write_text("[]", encoding="utf-8")
            diagnostics.start()
            api = webui.Api()
            if project:
                api._source = model.Source(os.path.abspath(project))
                info["tracks"] = len(api._source.mixer)
            webui.run_window(api, check=inspect_window)
    except Exception:
        info["error"] = traceback.format_exc()
    finally:
        storage.directory = original_directory
    Path(report).write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if info["ok"] else 1


def main() -> int:
    args = sys.argv[1:]
    project = next((a for a in args if a.lower().endswith((".flp", ".zip")) and os.path.isfile(a)), None)
    if args[:1] == ["--selftest"] and len(args) > 1:
        if sys.platform == "win32" and "--classic" not in args:
            return web_selftest(args[1], project)
        return selftest(args[1], project)
    try:
        if sys.platform == "win32" and "--classic" not in args:
            from fltransfer import webui
            token = next((a.split("=", 1)[1] for a in args if a.startswith("--finish-update=")), "")
            return webui.main(project or "", update_token=token)
        from fltransfer import gui
        return gui.main(project)
    except Exception:
        from fltransfer import gui
        path = gui.log_error(traceback.format_exc())
        try:
            from tkinter import messagebox
            messagebox.showerror("FL Transfer", f"FL Transfer 启动失败，请检查 Microsoft Edge WebView2 运行时。\n详细记录在：\n{path}")
        except Exception:
            pass
        return 1


if __name__ == "__main__":
    sys.exit(main())
