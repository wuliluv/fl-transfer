"""Entry point for the standalone WKWebView app and its packaged smoke test."""
from __future__ import annotations

import json
import platform
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

from fltransfer import __version__, flp, macos, presets, routing, storage, webui


def inspect_native(window, preset: Path, screenshot: Path) -> dict:
    """On the UI thread, exercise the same file URL and NSDraggingSource as a real drag."""
    import AppKit as kit
    from Foundation import NSURL
    from PyObjCTools import AppHelper
    from fltransfer import macos_drag

    done = threading.Event()
    state = {}

    def snapshot(image, error):
        try:
            if error:
                raise RuntimeError(str(error))
            rep = kit.NSBitmapImageRep.imageRepWithData_(image.TIFFRepresentation())
            png = rep.representationUsingType_properties_(kit.NSBitmapImageFileTypePNG, {})
            screenshot.write_bytes(bytes(png))
            state["screenshot"] = [int(rep.pixelsWide()), int(rep.pixelsHigh())]
        except Exception:
            state["snapshot_error"] = traceback.format_exc()
        finally:
            done.set()

    def inspect():
        try:
            host = window._fl_drag
            view = window.native.contentView()
            item = macos_drag.file_item(preset, kit.NSMakePoint(30, 30))
            board = kit.NSPasteboard.pasteboardWithUniqueName()
            try:
                board.clearContents()
                if not board.writeObjects_([item.item()]):
                    raise RuntimeError("AppKit refused the preset URL")
                files = board.readObjectsForClasses_options_([NSURL], {kit.NSPasteboardURLReadingFileURLsOnlyKey: True})
                state["file_url"] = len(files) == 1 and Path(files[0].path()).samefile(preset)
            finally:
                board.releaseGlobally()
            source = macos_drag.FLTransferDragSource.alloc().init()
            mask = source.draggingSession_sourceOperationMaskForDraggingContext_
            state["native_drag"] = bool(host.monitor is not None
                and hasattr(view, "beginDraggingSessionWithItems_event_source_")
                and mask(None, kit.NSDraggingContextOutsideApplication) == kit.NSDragOperationCopy
                and mask(None, kit.NSDraggingContextWithinApplication) == kit.NSDragOperationNone)
            state["native_controls"] = not window.native.standardWindowButton_(kit.NSWindowCloseButton).isHidden()
            view.takeSnapshotWithConfiguration_completionHandler_(None, snapshot)
        except Exception:
            state["native_error"] = traceback.format_exc()
            done.set()

    AppHelper.callAfter(inspect)
    if not done.wait(15):
        raise TimeoutError("Cocoa window inspection timed out")
    return state


def selftest(report: Path, project: Path) -> int:
    info = {"version": __version__, "arch": platform.machine(), "ok": False,
            "frozen": bool(getattr(sys, "frozen", False))}
    profile = tempfile.TemporaryDirectory(prefix="fltransfer-smoke-")
    # Never touch a real user's library, even when running this diagnostic locally.
    normal_directory = storage.directory
    storage.directory = lambda: Path(profile.name)
    api = webui.Api()

    def inspect(window):
        try:
            if not window.events.loaded.wait(30):
                raise TimeoutError("WKWebView did not load")
            for _ in range(150):
                view = window.evaluate_js("""(() => ({
                    name: document.querySelector('.title-project')?.textContent || '',
                    cards: document.querySelectorAll('.clip').length,
                    mac: !document.querySelector('.window-buttons') &&
                        !!document.querySelector('.open-btn kbd')?.textContent.includes('⌘'),
                    bridge: typeof window.pywebview?.api?.drag_insert === 'function',
                    icon: !!document.querySelector('.brand-icon')?.naturalWidth,
                    wallpaper: getComputedStyle(document.querySelector('.wallpaper') || document.body)
                        .backgroundImage.includes('tide.png'),
                    engine: navigator.userAgent,
                    message: document.body.innerText.slice(0, 160)
                }))()""")
                if view and view["cards"] and view["icon"]:
                    break
                time.sleep(.1)
            info.update(view or {})
            window.run_js("""document.querySelector('button[title="混音台"]')?.click()""")
            for _ in range(60):
                if window.evaluate_js("document.querySelectorAll('.insert').length"):
                    break
                time.sleep(.1)
            time.sleep(.7)
            info["inserts"] = window.evaluate_js("document.querySelectorAll('.insert').length")
            info["slots"] = window.evaluate_js("document.querySelectorAll('.slot').length")
            info["tracks"] = len(api._source.mixer)
            preset = api._source.drag_file("i1")
            info["format"] = flp.Project.load(preset).format
            info["no_press_cancelled"] = api.drag_insert(1, api._source.path).get("cancelled", False)
            info.update(inspect_native(window, preset, report.with_suffix(".png")))
            src = api._source
            prepared = presets.prepared(src)
            info["route_groups"] = len(prepared.groups)
            info["route_branches"] = sum(len(b.group.numbers) for b in prepared.groups.values())
            api.star("i1", src.path)
            api.star("r1", src.path)
            api.star("c0", src.path)
            info["saved"] = sorted(r["kind"] for r in webui.Api().favorites() if r["saved"])
            info["favorite_cancelled"] = api.drag_favorite(src.path, "i1").get("cancelled", False)
            saved = presets.favorite_asset(src.path, "r1", "routes")
            fixture_copy = Path(profile.name) / "Destination.flp"
            fixture_copy.write_bytes(src.project.dump())
            output, mapping = routing.apply(saved.read_bytes(), fixture_copy)
            again = routing.Graph(flp.Project.load(output))
            info["routing"] = bool(again.edges[mapping[1]] == {mapping[7]: 0, mapping[9]: None}
                                   and again.edges[mapping[3]] == {mapping[7]: 3200, mapping[8]: 5100})
            window.run_js("document.querySelector('.route-chip')?.click()")
            for _ in range(60):
                if window.evaluate_js("document.querySelectorAll('.route-line').length"):
                    break
                time.sleep(.1)
            info["route_rows"] = window.evaluate_js("document.querySelectorAll('.route-line').length")
            checks = ("frozen", "mac", "bridge", "icon", "wallpaper", "native_drag", "native_controls",
                      "file_url", "no_press_cancelled", "screenshot", "cards", "inserts", "slots",
                      "routing", "route_groups", "route_rows", "favorite_cancelled")
            info["ok"] = bool(all(info.get(k) for k in checks) and info["name"] == project.name
                              and "AppleWebKit" in info["engine"] and info["format"] == 64
                              and info["inserts"] == info["tracks"] - 1
                              and info["saved"] == ["channel", "mixer", "routes"])
        except Exception:
            info["error"] = traceback.format_exc()
        finally:
            report.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
            window.destroy()

    try:
        opened = api.open(str(project.resolve(strict=True)))
        if not opened.get("ok"):
            raise RuntimeError(opened.get("error"))
        macos.find_fl(None, None)
        macos.fl_windows()
        webui.run_window(api, check=inspect)
    except Exception:
        info.update(ok=False, error=traceback.format_exc())
    finally:
        storage.directory = normal_directory
        profile.cleanup()
    report.write_text(json.dumps(info, ensure_ascii=False, indent=2), encoding="utf-8")
    return 0 if info["ok"] else 1


def main() -> int:
    args = sys.argv[1:]
    if len(args) == 3 and args[0] == "--selftest":
        return selftest(Path(args[1]), Path(args[2]))
    path = next((p for p in args if Path(p).suffix.lower() in (".flp", ".zip") and Path(p).is_file()), "")
    try:
        return webui.main(path)
    except Exception:
        from AppKit import NSAlert
        log = Path.home() / "Library" / "Logs" / "FL Transfer.log"
        log.parent.mkdir(parents=True, exist_ok=True)
        log.write_text(traceback.format_exc(), encoding="utf-8")
        alert = NSAlert.alloc().init()
        alert.setMessageText_("FL Transfer 启动失败")
        alert.setInformativeText_(f"详细记录已保存到 {log}")
        alert.runModal()
        return 1


if __name__ == "__main__":
    sys.exit(main())
