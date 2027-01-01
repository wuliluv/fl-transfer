"""AppKit receives complete files, including presets, scores and standalone routing projects."""
from __future__ import annotations

import threading
from pathlib import Path

import AppKit as kit
import objc
from Foundation import NSObject, NSURL
from PyObjCTools import AppHelper


class FLTransferDragSource(NSObject, protocols=[objc.protocolNamed("NSDraggingSource")]):
    """AppKit retains the session. The host keeps its source alive until completion."""

    def draggingSession_sourceOperationMaskForDraggingContext_(self, session, context):
        if context == kit.NSDraggingContextWithinApplication:
            return kit.NSDragOperationNone
        return kit.NSDragOperationCopy

    def draggingSession_endedAtPoint_operation_(self, session, point, operation):
        self.completion(bool(operation))


def file_item(path: Path, point):
    url = NSURL.fileURLWithPath_(str(path.resolve(strict=True)))
    item = kit.NSDraggingItem.alloc().initWithPasteboardWriter_(url)
    icon = kit.NSWorkspace.sharedWorkspace().iconForFile_(str(url.path()))
    item.setDraggingFrame_contents_(kit.NSMakeRect(point.x - 16, point.y - 16, 32, 32), icon)
    return item


class DragHost:
    """Remember the initiating drag event across the asynchronous WKWebView bridge."""

    def __init__(self, window):
        self.window = window
        self.event = None
        self.press = 0
        self.source = None
        mask = (kit.NSEventMaskLeftMouseDown | kit.NSEventMaskLeftMouseDragged
                | kit.NSEventMaskLeftMouseUp | kit.NSEventMaskKeyDown)
        self.monitor = kit.NSEvent.addLocalMonitorForEventsMatchingMask_handler_(mask, self.observe)

    def observe(self, event):
        kind = event.type()
        if kind in (kit.NSEventTypeLeftMouseDown, kit.NSEventTypeLeftMouseUp) or (
                kind == kit.NSEventTypeKeyDown and event.keyCode() == 53):  # Esc
            self.press += 1
            self.event = None
        elif kind == kit.NSEventTypeLeftMouseDragged and event.window() == self.window:
            self.event = event
        return event

    def close(self):
        if self.monitor is not None:
            kit.NSEvent.removeMonitor_(self.monitor)
            self.monitor = self.event = None
        if self.source is not None:
            self.source.completion(False)

    def drag(self, path: Path, press: int) -> bool:
        """Called on a pywebview worker. AppKit operations stay on the main thread."""
        done = threading.Event()
        result = False
        error = None

        def finish(accepted):
            nonlocal result
            self.source = None
            result = accepted
            done.set()

        def begin():
            nonlocal error
            if done.is_set():
                return
            try:
                event = self.event
                if (event is None or press != self.press or self.source is not None
                        or not kit.NSEvent.pressedMouseButtons() & 1):
                    done.set()
                    return
                view = self.window.contentView()
                point = view.convertPoint_fromView_(event.locationInWindow(), None)
                item = file_item(path, point)
                self.event = None
                self.source = FLTransferDragSource.alloc().init()
                self.source.completion = finish
                session = view.beginDraggingSessionWithItems_event_source_([item], event, self.source)
                if session is None:
                    finish(False)
            except Exception as exc:
                error = exc
                finish(False)

        AppHelper.callAfter(begin)
        if not done.wait(120):
            done.set()
            return False
        if error is not None:
            raise error
        return result


def project_panel(*, saving: bool, filename: str = "", allow_zip: bool = False):
    """Create a Cocoa panel on the main thread. Read modern file URLs rather than legacy names."""
    from UniformTypeIdentifiers import UTType

    if saving:
        panel = kit.NSSavePanel.savePanel()
        panel.setNameFieldStringValue_(filename)
        panel.setCanCreateDirectories_(True)
        panel.setExtensionHidden_(False)
    else:
        panel = kit.NSOpenPanel.openPanel()
        panel.setCanChooseDirectories_(False)
        panel.setCanChooseFiles_(True)
        panel.setAllowsMultipleSelection_(False)
    extensions = ("flp", "zip") if allow_zip and not saving else ("flp",)
    if saving and filename.lower().endswith(".txt"):
        extensions = ("txt",)
    types = [UTType.typeWithFilenameExtension_(ext) for ext in extensions]
    if all(types):
        panel.setAllowedContentTypes_(types)
    return panel


def project_dialog(window, *, filename: str = "", allow_zip: bool = False, title: str = "") -> Path | None:
    """Run as a sheet on the real app window. Always wake the bridge if Cocoa raises."""
    done = threading.Event()
    result = None
    error = None

    def show():
        nonlocal error
        try:
            panel = project_panel(saving=bool(filename), filename=filename, allow_zip=allow_zip)
            if title:
                panel.setMessage_(title)

            def completed(response):
                nonlocal result, error
                try:
                    if response == kit.NSModalResponseOK:
                        url = panel.URL()
                        if not url or not url.isFileURL():
                            raise ValueError("请选择已下载到本机的工程文件。")
                        result = Path(str(url.path()))
                except Exception as exc:
                    error = exc
                finally:
                    done.set()

            panel.beginSheetModalForWindow_completionHandler_(window.native, completed)
        except Exception as exc:
            error = exc
            done.set()

    AppHelper.callAfter(show)
    done.wait()
    if error is not None:
        raise RuntimeError(f"无法选择工程文件。{error}") from error
    return result


def install(window):
    # pywebview invokes before_show synchronously after constructing the NSWindow.
    window._fl_drag = DragHost(window.native)


def uninstall(window):
    host = getattr(window, "_fl_drag", None)
    if host is not None:
        host.close()
        window._fl_drag = None
