"""Drag a real preset file out of an existing pywebview Windows window."""
from __future__ import annotations

import ctypes
import sys
from pathlib import Path


def _held() -> bool:
    user = ctypes.windll.user32
    return bool(user.GetAsyncKeyState(1) & 0x8000) and not user.GetAsyncKeyState(0x1B) & 0x8000


def drag_file(window, path: Path) -> bool:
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
        effect = form.DoDragDrop(data, DragDropEffects.Copy | DragDropEffects.Link)
        accepted = int(effect) != 0

    form.Invoke(Action(start))
    return accepted
