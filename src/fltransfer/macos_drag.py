"""File promises are unnecessary here. Give AppKit a real, complete .fst file URL."""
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


def install(window):
    # pywebview invokes before_show synchronously after constructing the NSWindow.
    window._fl_drag = DragHost(window.native)


def uninstall(window):
    host = getattr(window, "_fl_drag", None)
    if host is not None:
        host.close()
        window._fl_drag = None
