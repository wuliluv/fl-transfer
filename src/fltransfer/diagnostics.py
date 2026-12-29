"""A bounded local activity log shared by the Windows desktop host and its WebView."""
from __future__ import annotations

import functools
import inspect
import itertools
import json
import os
import threading
import time
import traceback
from collections import deque
from contextvars import ContextVar
from datetime import datetime
from pathlib import Path

from . import __version__, storage

MAX_BYTES = 1_048_576
FILES = 4
_lock = threading.RLock()
_operation = ContextVar("fl_transfer_operation", default="")
_sequence = itertools.count(1)
_session = f"{os.getpid()}-{time.time_ns() % 1000000:06d}"
_folder: Path | None = None
_unsaved: deque[dict] = deque(maxlen=300)


def start(folder: Path | None = None) -> None:
    global _folder
    with _lock:
        _folder = folder or storage.directory() / "Logs"
        _unsaved.clear()
        write("程序", f"FL Transfer {__version__} 已启动 · PID {os.getpid()}")


def _path(index: int) -> Path:
    return _folder / ("FL-Transfer.log" if not index else f"FL-Transfer.{index}.log")


def write(category: str, message: str, level: str = "info") -> None:
    """Log a diagnostic without copying any preset, project or sample contents."""
    if _folder is None:
        return
    with _lock:
        entry = {"time": datetime.now().astimezone().isoformat(timespec="milliseconds"),
                 "level": level, "category": category, "text": str(message).strip()[:4096],
                 "session": _session, "action": _operation.get()}
        try:
            _folder.mkdir(parents=True, exist_ok=True)
            body = (json.dumps(entry, ensure_ascii=False, separators=(",", ":")) + "\n").encode("utf-8", "replace")
            path = _path(0)
            if path.exists() and path.stat().st_size + len(body) > MAX_BYTES:
                for i in range(FILES - 2, -1, -1):
                    old = _path(i)
                    if old.exists():
                        old.replace(_path(i + 1))
            with path.open("ab") as log:
                log.write(body)
        except OSError:
            # A read-only or disconnected drive must not prevent a drop.
            _unsaved.append(entry)


def recent(limit: int = 300) -> dict:
    with _lock:
        rows = list(reversed(_unsaved))
        if _folder is not None:
            for i in range(FILES):
                if len(rows) >= limit:
                    break
                try:
                    with _path(i).open("rb") as log:
                        log.seek(max(0, log.seek(0, os.SEEK_END) - MAX_BYTES))
                        lines = log.read().splitlines()
                except OSError:
                    continue
                for line in reversed(lines):
                    try:
                        entry = json.loads(line)
                        if isinstance(entry, dict) and all(isinstance(entry.get(k), str)
                                for k in ("time", "level", "category", "text", "session", "action")):
                            rows.append(entry)
                    except (ValueError, UnicodeError, RecursionError):
                        continue  # ignore a truncated final line after an unexpected shutdown
                    if len(rows) >= limit:
                        break
        return {"rows": rows[:limit], "folder": str(_folder or ""), "session": _session,
                "version": __version__, "volatile": bool(_unsaved)}


def action(category: str, label: str):
    """Group messages from one bridge call, including save activity, under a short id."""
    def decorate(fn):
        @functools.wraps(fn)
        def traced(*args, **kwargs):
            if _folder is None:
                return fn(*args, **kwargs)
            token = _operation.set(str(next(_sequence)))
            started = time.monotonic()
            write(category, label)
            try:
                result = fn(*args, **kwargs)
                level, outcome = "info", "完成"
                if isinstance(result, dict):
                    if result.get("error"):
                        level, outcome = "error", result["error"]
                    elif result.get("failures") or result.get("missing") or result.get("routingWarning"):
                        level = "warn" if result.get("ok") else "error"
                        details = result.get("failures") or result.get("missing") or []
                        outcome = result.get("routingWarning") or "未处理 " + "、".join(map(str, details[:8]))
                    elif result.get("cancelled") and result.get("native"):
                        level, outcome = "warn", "系统未确认接收，可能已取消或目标不接受此文件"
                    elif result.get("cancelled") or result.get("ok") is False:
                        outcome = "已取消"
                    elif result.get("files"):
                        outcome = "已交付 " + "、".join(map(str, result["files"][:8]))
                    elif result.get("name") or result.get("path"):
                        outcome = str(result.get("name") or result["path"])
                elapsed = round((time.monotonic() - started) * 1000)
                write(category, f"{label} · {outcome}（{elapsed} ms）", level)
                return result
            except Exception:
                write(category, f"{label}\n{traceback.format_exc(limit=8)}", "error")
                raise
            finally:
                _operation.reset(token)

        # pywebview uses getfullargspec to generate its JavaScript bindings.
        traced.__signature__ = inspect.signature(fn)
        return traced
    return decorate
