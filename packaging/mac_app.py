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

from fltransfer import (__version__, diagnostics, flp, macos, macos_midi, presets, route_bridge,
                        routing, storage, webui)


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
            state["floating"] = window.native.level() > kit.NSNormalWindowLevel
            view.takeSnapshotWithConfiguration_completionHandler_(None, snapshot)
        except Exception:
            state["native_error"] = traceback.format_exc()
            done.set()

    AppHelper.callAfter(inspect)
    if not done.wait(15):
        raise TimeoutError("Cocoa window inspection timed out")
    return state


def exercise_routes(api, window, root: Path, fixture: Path, info: dict):
    """Click both real WKWebView actions, cancel native sheets, then test chosen file paths."""
    from PyObjCTools import AppHelper
    from fltransfer import macos_drag

    def wait_for(test, message):
        for _ in range(100):
            if test():
                return
            time.sleep(.1)
        raise RuntimeError(message + " · " + str(window.evaluate_js("document.querySelector('footer')?.innerText")))

    def click(index):
        selector = f".route-actions button:nth-child({index})"
        wait_for(lambda: window.evaluate_js(f"!!document.querySelector('{selector}:enabled')"), "按钮不可用")
        window.run_js(f"document.querySelector('{selector}').click()")

    original_panel = macos_drag.project_panel
    original_dialog = macos_drag.project_dialog
    original_reveal = macos.reveal
    original_drag = window._fl_drag.drag
    panels, selected, revealed = [], [], []
    files = []

    def auto_cancel(**kwargs):
        panel = original_panel(**kwargs)
        def dismiss():
            try:
                panels.append((kwargs["saving"], bool(panel.isVisible() and panel.sheetParent() == window.native)))
            finally:
                panel.cancel_(None)
        AppHelper.callLater(.6, dismiss)
        return panel

    def choose(_window, **kwargs):
        selected.append(bool(kwargs.get("filename")))
        return root / "路由 工程.flp" if kwargs.get("filename") else fixture

    def collect(file, _press):
        files.append(file)
        return True

    try:
        macos_drag.project_panel = auto_cancel
        for index in (1, 2):
            click(index)
            wait_for(lambda: len(panels) == index, "没有显示文件选择窗口")
        info["sheets"] = panels
        info["native_panels"] = panels == [(True, True), (False, True)]
        macos_drag.project_dialog = choose
        macos.reveal = revealed.append
        original = fixture.read_bytes()
        for index in (1, 2):
            click(index)
            wait_for(lambda: len(revealed) == index, "没有生成路由工程")
        standalone, merged = [routing.Graph(flp.Project.load(file)) for file in revealed]
        base = routing.Graph(flp.Project.load(fixture)).current
        info["route_buttons"] = (selected == [True, False] and fixture.read_bytes() == original
                                 and standalone.edges[1] == {2: 0, 3: None}
                                 and merged.edges[base] == {base + 1: 0, base + 2: None})
        window._fl_drag.drag = collect
        src = api._source
        for key in ("c0", "p1", "p2", "b1"):
            if not api.drag_asset(src.path, key)["ok"]:
                raise RuntimeError("Mac drag did not prepare " + key)
        api._mac_link = str(fixture)
        preset = api.drag_asset(src.path, "p2", str(fixture))
        if not preset["ok"]:
            raise RuntimeError(str(preset))
        info["drag_types"] = [file.suffix for file in files]
        info["asset_drags"] = (info["drag_types"] == [".fst", ".fsc", ".mid", ".flp", ".fst"]
                               and flp.Project.load(files[0]).format == 32
                               and flp.Project.load(files[1]).format == 16
                               and files[2].read_bytes().startswith(b"MThd")
                               and routing.Graph(flp.Project.load(files[3])).edges[1] == {2: 0, 3: None}
                               and flp.Project.load(files[4]).format == 32)
        # Layer links must address the saved destination and never silently reuse a stale count.
        target = root / "Layer destination.flp"
        target.write_bytes(original)
        api._mac_link = str(target)
        unlinked = api.drag_asset(src.path, "c9")
        layer = api.drag_asset(src.path, "c9", str(target))
        if not layer.get("ok"):
            raise RuntimeError(str(layer))
        payload = flp.Project.load(files[-1])
        offset = flp.Project.load(target).n_channels
        stale = api.drag_asset(src.path, "c9", str(target))
        info["layer_drag"] = (not unlinked["ok"] and "⌘S" in stale.get("error", "")
                              and not payload.patterns() and payload.format == 32
                              and [c["name"] for c in payload.channels()] == ["Bass", "Keys", "Keys Layer"]
                              and payload.channels()[-1]["children"] == [offset + 1, offset])
        automation = api.drag_asset(src.path, "c10")
        info["automation_drag"] = automation["ok"] and flp.Project.load(files[-1]).channels()[0]["type"] == 5
        info["drag_url_count"] = check_file_urls(files)
        # Exercise the new drag call from WKWebView itself, with no active mouse press.
        # It must cancel without trying any alternate handoff.
        window._fl_drag.drag = original_drag
        window.run_js("""window._flDragResult = null;
            window.pywebview.api.drag_asset(document.querySelector('.title-project').title, 'p1', '', false, false)
                .then(value => { window._flDragResult = value; });""")
        wait_for(lambda: window.evaluate_js("!!window._flDragResult"), "素材拖放接口未返回")
        info["web_drag_cancel"] = bool(window.evaluate_js("window._flDragResult.cancelled"))
        if not info["web_drag_cancel"]:
            raise RuntimeError(str(window.evaluate_js("window._flDragResult")))
    finally:
        window._fl_drag.drag = original_drag
        macos_drag.project_panel = original_panel
        macos_drag.project_dialog = original_dialog
        macos.reveal = original_reveal


def check_file_urls(paths: list[Path]) -> int:
    import AppKit as kit
    from Foundation import NSURL
    from PyObjCTools import AppHelper
    from fltransfer import macos_drag

    verified = []
    done = threading.Event()

    def check():
        board = kit.NSPasteboard.pasteboardWithUniqueName()
        try:
            for path in paths:
                item = macos_drag.file_item(path, kit.NSMakePoint(20, 20))
                board.clearContents()
                board.writeObjects_([item.item()])
                urls = board.readObjectsForClasses_options_([NSURL], {kit.NSPasteboardURLReadingFileURLsOnlyKey: True})
                if len(urls) == 1 and Path(urls[0].path()).samefile(path):
                    verified.append(path)
        finally:
            board.releaseGlobally()
            done.set()

    AppHelper.callAfter(check)
    if not done.wait(12) or verified != paths:
        raise RuntimeError("AppKit did not retain all file URLs")
    return len(verified)


def selftest(report: Path, project: Path) -> int:
    info = {"version": __version__, "arch": platform.machine(), "ok": False,
            "frozen": bool(getattr(sys, "frozen", False))}
    profile = tempfile.TemporaryDirectory(prefix="fltransfer-smoke-")
    # Never touch a real user's library, even when running this diagnostic locally.
    normal_directory = storage.directory
    storage.directory = lambda: Path(profile.name)
    diagnostics.start()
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
            info["layer_card"] = bool(window.evaluate_js("""(() => {
                const card = document.querySelector('[data-key="c9"]');
                const auto = document.querySelector('[data-key="c10"]');
                return card?.innerText.includes('2 个子通道') && card?.innerText.includes('Keys')
                  && !card.querySelector('.clip-select').disabled && auto?.innerText.includes('3 个控制点');
            })()"""))
            window.run_js("document.querySelector('.log-toggle')?.click()")
            for _ in range(60):
                if window.evaluate_js("!!document.querySelector('dialog[open] .log-entry')"):
                    info["logs"] = True
                    break
                time.sleep(.1)
            window.run_js("document.querySelector('.log-head button:last-child')?.click()")
            window.run_js("document.querySelector('.pin-toggle')?.click()")
            for _ in range(60):
                if window.evaluate_js("document.querySelector('.pin-toggle')?.getAttribute('aria-pressed') === 'true'"):
                    info["pinned"] = True
                    break
                time.sleep(.1)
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
            window.run_js("document.querySelector('.pin-toggle')?.click()")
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
            info["live_button"] = window.evaluate_js("!!document.querySelector('.route-card .mac-route-drop')")
            exercise_routes(api, window, Path(profile.name), fixture_copy, info)
            checks = ("native_panels", "route_buttons", "asset_drags", "drag_url_count",
                      "layer_card", "layer_drag", "automation_drag", "logs", "pinned", "floating",
                      "route_helper", "coremidi", "live_button", "web_drag_cancel",
                      "frozen", "mac", "bridge", "icon", "wallpaper", "native_drag", "native_controls",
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
        controller = route_bridge.controller_source(storage.directory())
        compile(controller, route_bridge.DEVICE, "exec")
        info["route_helper"] = controller.startswith(route_bridge.SIGNATURE)
        port = macos_midi.MidiPort()
        try:
            info["coremidi"] = port.open() == "available" and port.visible()
        finally:
            port.close()
        info["coremidi"] = info["coremidi"] and not port.source.value and not port.client.value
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
