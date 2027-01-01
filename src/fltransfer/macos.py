"""macOS integration with FL Studio and Finder."""
from __future__ import annotations

import importlib
import os
import plistlib
import re
import subprocess
from pathlib import Path


FL_BUNDLE_ID = "com.image-line.flstudio"
FL_APP_PROMPT = "请选择 FL Studio 的 .app 应用。"
ACCESS_MESSAGE = ("在「系统设置 → 隐私与安全性 → 辅助功能」中允许 FL Transfer，"
                  "然后回到这里重试。这样才能识别当前工程并让 FL 保存。")
PYOBJC_HINT = ("配合 FL Studio.app 工作需要 pyobjc：python3 -m pip install "
               "pyobjc-framework-Cocoa pyobjc-framework-Quartz")


def _pyobjc(module: str, *names):
    """Import a pyobjc module, or explain what is missing instead of raising a bare ImportError."""
    try:
        mod = importlib.import_module(module)
    except ImportError as exc:
        raise RuntimeError(PYOBJC_HINT) from exc
    if not names:
        return mod
    return tuple(getattr(mod, name) for name in names)


def is_fl_app(path) -> bool:
    if not isinstance(path, (str, os.PathLike)):
        return False
    app = Path(path)
    if not app.is_absolute() or app.suffix.casefold() != ".app":
        return False
    try:
        with (app / "Contents" / "Info.plist").open("rb") as info:
            info = plistlib.load(info)
        bundle = info["CFBundleIdentifier"].casefold()
        exe = info["CFBundleExecutable"]
        return (bundle.startswith(FL_BUNDLE_ID) and Path(exe).name == exe
                and (app / "Contents" / "MacOS" / exe).is_file())
    except (OSError, ValueError, TypeError, KeyError, AttributeError):
        return False


def _app_path(app) -> str | None:
    if app is None or app.isTerminated():
        return None
    bundle = app.bundleIdentifier()
    url = app.bundleURL()
    if bundle and bundle.casefold().startswith(FL_BUNDLE_ID) and url:
        return str(url.path())
    return None


def running_fl() -> dict[int, str]:
    NSWorkspace = _pyobjc("AppKit", "NSWorkspace")[0]

    found = {}
    for app in NSWorkspace.sharedWorkspace().runningApplications():
        path = _app_path(app)
        if path:
            found[app.processIdentifier()] = path
    return found


def find_fl(pid: int | None, remembered) -> str | None:
    running = running_fl()
    if pid:
        return running.get(pid)
    if running:
        return next(iter(running.values()))
    if is_fl_app(remembered):
        return remembered
    NSWorkspace = _pyobjc("AppKit", "NSWorkspace")[0]
    url = NSWorkspace.sharedWorkspace().URLForApplicationWithBundleIdentifier_(FL_BUNDLE_ID)
    if url and is_fl_app(url.path()):
        return str(url.path())
    for folder in (Path("/Applications"), Path.home() / "Applications"):
        for app in sorted(folder.glob("FL Studio*.app"), reverse=True):
            if is_fl_app(app):
                return str(app)
    return None


def data_roots(app: str | None) -> tuple[str | None, str]:
    factory = Path(app) / "Contents" / "Resources" / "FL" if app else None
    user = Path.home() / "Documents" / "Image-Line" / "FL Studio"
    return str(factory) if factory and factory.is_dir() else None, str(user)


def accessibility(*, prompt: bool = False) -> bool:
    import ApplicationServices as ax

    if prompt:
        return ax.AXIsProcessTrustedWithOptions({ax.kAXTrustedCheckOptionPrompt: True})
    return ax.AXIsProcessTrusted()


def _attribute(element, name):
    import ApplicationServices as ax

    status, value = ax.AXUIElementCopyAttributeValue(element, name, None)
    return value if status == ax.kAXErrorSuccess else None


def _window(pid: int):
    import ApplicationServices as ax

    app = ax.AXUIElementCreateApplication(pid)
    ax.AXUIElementSetMessagingTimeout(app, 0.25)
    window = _attribute(app, ax.kAXMainWindowAttribute)
    return window if window is not None else _attribute(app, ax.kAXFocusedWindowAttribute)


def _document_path(window) -> str | None:
    NSURL = _pyobjc("Foundation", "NSURL")[0]

    if window is None:
        return None
    value = _attribute(window, "AXDocument")
    if isinstance(value, NSURL) and value.isFileURL():
        value = value.path()
    if not value or not isinstance(value, str):
        return None
    if value.startswith("file:"):
        url = NSURL.URLWithString_(value)
        value = url.path() if url and url.isFileURL() else None
    if value and Path(value).is_absolute() and Path(value).suffix.casefold() in (".flp", ".zip"):
        return str(value)
    return None


def document_path(pid: int) -> str | None:
    return _document_path(_window(pid)) if accessibility() else None


def _project_title(title: str) -> str:
    # A localized window can use an em dash, reverse the app and document names
    # or add a document-edited marker. Keep full paths and dashes within file names.
    name = re.sub(r"^FL Studio(?:\s+\d+(?:\.\d+)*)?\s*[-–—:]\s*", "", title.strip(), flags=re.I)
    name = re.sub(r"\s*[-–—]\s*FL Studio(?:\s.*)?$", "", name, flags=re.I)
    name = name.strip(" *•")
    if name.lower().endswith((".flp", ".zip")):
        return f"{name} - FL Studio"
    return title


def fl_windows() -> list[tuple[int, int, str]]:
    # FL has one main document per process. Detached plugin windows are not targets.
    trusted = accessibility()
    result = []
    for pid, path in running_fl().items():
        window = _window(pid) if trusted else None
        document = _document_path(window)
        if document:
            title = f"{Path(document).name} - FL Studio"
        else:
            title = (_attribute(window, "AXTitle") if window is not None else None) or Path(path).stem
        result.append((pid, pid, _project_title(str(title))))
    return result


def route_window(pid: int | None = None, hwnd: int | None = None) -> tuple[int, int, str]:
    """Keep a controller drag bound to one FL process, even without an AX document."""
    found = fl_windows()
    if not found:
        raise RuntimeError("请先打开 FL Studio。")
    if len(found) != 1:
        raise RuntimeError("请只保留接收路由的 FL Studio 实例。")
    current = found[0]
    if (pid and pid != current[1]) or (hwnd and hwnd != current[0]) or fl_blocked(current[1]):
        raise RuntimeError("FL 窗口已切换或正在显示对话框，请回到目标工程重试。")
    return current


def follow_pointer(stop, threshold: int):
    """Observe an existing press without stealing focus or synthesizing mouse events."""
    event = _pyobjc("AppKit", "NSEvent")[0]
    start = event.mouseLocation()
    if not event.pressedMouseButtons() & 1:
        return None, False
    travelled = False
    while not stop.wait(0.02):
        point = event.mouseLocation()
        travelled |= abs(point.x - start.x) + abs(point.y - start.y) > threshold
        if not event.pressedMouseButtons() & 1:
            if not travelled:
                return None, False
            return (round(point.x), round(point.y)), bool(pointer_fl_pid())
    return None, False


def pointer_fl_pid() -> int | None:
    NSRunningApplication = _pyobjc("AppKit", "NSRunningApplication")[0]
    cg = _pyobjc("Quartz")

    event = cg.CGEventCreate(None)
    if event is None:
        return None
    point = cg.CGEventGetLocation(event)
    flags = cg.kCGWindowListOptionOnScreenOnly | cg.kCGWindowListExcludeDesktopElements
    for window in cg.CGWindowListCopyWindowInfo(flags, cg.kCGNullWindowID) or ():
        bounds = window.get(cg.kCGWindowBounds)
        if not bounds or window.get(cg.kCGWindowAlpha, 1) <= 0:
            continue
        valid, rect = cg.CGRectMakeWithDictionaryRepresentation(bounds, None)
        if valid and cg.CGRectContainsPoint(rect, point):
            pid = window.get(cg.kCGWindowOwnerPID)
            if pid and _app_path(NSRunningApplication.runningApplicationWithProcessIdentifier_(pid)):
                return pid
            return None
    return None


def fl_blocked(pid: int) -> bool:
    window = _window(pid) if accessibility() else None
    return bool(window is not None and (_attribute(window, "AXModal") or _attribute(window, "AXSheets")))


def press_save(pid: int) -> bool:
    import Quartz as cg

    if not accessibility() or pid not in running_fl() or fl_blocked(pid):
        return False
    keys = [cg.CGEventCreateKeyboardEvent(None, 1, down) for down in (True, False)]  # ANSI S
    if any(event is None for event in keys):
        return False
    for event in keys:
        cg.CGEventSetFlags(event, cg.kCGEventFlagMaskCommand)
        cg.CGEventPostToPid(pid, event)
    return True


def reveal(path) -> None:
    subprocess.Popen(["/usr/bin/open", "-R", os.path.abspath(path)], close_fds=True)
