"""Drag a real preset file out of an existing pywebview Windows window."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path


def _held() -> bool:
    user = ctypes.windll.user32
    return bool(user.GetAsyncKeyState(1) & 0x8000) and not user.GetAsyncKeyState(0x1B) & 0x8000


def over_mixer(pid: int) -> bool:
    """Accept docked or detached FL mixers, never the playlist or a different FL."""
    from ctypes import wintypes

    user = ctypes.WinDLL("user32")
    point = wintypes.POINT()
    if not user.GetCursorPos(ctypes.byref(point)):
        return False
    user.WindowFromPoint.argtypes = (wintypes.POINT,)
    user.WindowFromPoint.restype = wintypes.HWND
    user.GetParent.argtypes = (wintypes.HWND,)
    user.GetParent.restype = wintypes.HWND
    hwnd = user.WindowFromPoint(point)
    name = ctypes.create_unicode_buffer(128)
    owner = wintypes.DWORD()
    while hwnd:
        user.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value != pid:
            return False
        if user.GetClassNameW(wintypes.HWND(hwnd), name, len(name)) and name.value == "TFXForm":
            return True
        hwnd = user.GetParent(hwnd)
    return False


def drag_file(window, path: Path, *, allow_drop=None) -> bool:
    """Run OLE on the window's STA while the original mouse gesture is still held.

    pywebview dispatches API calls on Python workers. Starting a second drag loop on
    a worker loses the browser's mouse gesture. The WinForms host already has a
    message pump, a window handle and OLE initialized on the correct thread.
    """
    form = getattr(window, "native", None)
    if sys.platform != "win32" or form is None or not hasattr(form, "DoDragDrop"):
        raise RuntimeError("当前窗口不支持系统拖放，请点文件夹图标定位 .fst。")

    # pythonnet and WinForms are loaded by pywebview only on Windows.
    from System import Action
    from System.Collections.Specialized import StringCollection
    from System.Windows.Forms import DataObject, DragDropEffects

    accepted = False

    def start() -> None:
        nonlocal accepted
        files = StringCollection()
        files.Add(str(path.resolve(strict=True)))
        data = DataObject()
        data.SetFileDropList(files)
        if not _held():
            return  # Released or cancelled while preparing a large preset.
        def guard(_sender, event):
            if not event.EscapePressed and not (event.KeyState & 1):
                from System.Windows.Forms import DragAction
                event.Action = DragAction.Drop if allow_drop() else DragAction.Cancel

        if allow_drop is not None:
            form.QueryContinueDrag += guard
        try:
            effect = form.DoDragDrop(data, DragDropEffects.Copy | DragDropEffects.Link)
            accepted = int(effect) != 0
        finally:
            if allow_drop is not None:
                form.QueryContinueDrag -= guard

    form.Invoke(Action(start))
    return accepted
