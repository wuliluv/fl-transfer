"""Prepare native Mac drag files without relying on a window under the cursor."""
from __future__ import annotations

import os
import struct
from pathlib import Path

from . import export, flp, live, macos, model
from .transfer import TransferError


def _vlq(value: int) -> bytes:
    if not 0 <= value <= 0x0fffffff:
        raise TransferError("音符间隔超出 MIDI 文件范围，请使用「合并到工程」。")
    data = bytearray([value & 127])
    while value > 127:
        value >>= 7
        data.insert(0, 128 | (value & 127))
    return bytes(data)


def _midi(source: model.Source, number: int) -> Path:
    """When no destination is known, keep separate MIDI tracks for a multi-channel Pattern."""
    if not 0 < source.project.ppq <= 0x7fff:
        raise TransferError("这个工程的时间分辨率不适用于 MIDI，请使用「合并到工程」。")
    a, b = source.layout.notes[number]
    tracks = {}
    for event in source.project.events[a:b]:
        if event.id != flp.PAT_NOTES:
            continue
        for note in flp.NOTE_STRUCT.iter_unpack(event.data):
            start, _, iid, length, key = note[:5]
            if key > 127:
                raise TransferError("部分音符超出 MIDI 音域，请关联目标工程再拖动。")
            velocity = max(1, min(127, note[11]))
            events = tracks.setdefault(iid, [])
            events.append((start, 0x90, key, velocity))
            events.append((start + max(1, length), 0x80, key, 0))
    if not tracks:
        raise TransferError("这个 Pattern 没有可拖出的音符。")
    raw = bytearray(struct.pack(">4sIHHH", b"MThd", 6, 1, len(tracks) + 1, source.project.ppq))
    raw += b"MTrk\0\0\0\4\0\xff\x2f\0"
    for index, (iid, events) in enumerate(sorted(tracks.items())):
        title = source._cname(iid).encode("utf-8")
        chunk = bytearray(b"\0\xff\3" + _vlq(len(title)) + title)
        last = 0
        for tick, status, key, velocity in sorted(events):
            chunk += _vlq(tick - last) + bytes((status | (index % 16), key, velocity))
            last = tick
        chunk += b"\0\xff\x2f\0"
        raw += struct.pack(">4sI", b"MTrk", len(chunk)) + chunk
    name = export.safe_name(source.patterns[number]["name"] or "", f"Pattern {number}")
    return export._write_drag_file(source.path, name + ".mid", bytes(raw))


def saved_target(path: str) -> live.Target:
    """Read the exact saved file named by the user. Do not assume FL has a particular window."""
    if Path(path).suffix.lower() not in (".flp", ".zip"):
        raise TransferError("请选择已保存的 FL Studio 工程。")
    project, stamp = live._read_target_project(path)
    channels, last, ppq = live._routing(project)
    return live.Target(Path(path).name, path, 0, stamp[0] / 1e9, ppq, channels, last, stamp=stamp)


def clip_file(source: model.Source, key: str, target: live.Target | None, sample: bool = False) -> Path:
    if not isinstance(key, str) or not key.startswith(("p", "c")) or not key[1:].isdecimal():
        raise TransferError("请选择一个通道或 Pattern。")
    number = int(key[1:])
    if key.startswith("c"):
        if number not in source.channels:
            raise TransferError("找不到这个通道。")
        if not source.is_layer(key):
            return source.drag_file(key, model.SAMPLE if sample else model.PRESET)
        if target is None:
            raise TransferError("拖动 Layer 前，请在 FL 按 ⌘S 保存工程，再点「关联目标」选择该工程。")
    else:
        pattern = source.patterns.get(number)
        if not pattern or not pattern["notes"] or pattern["legacy"]:
            raise TransferError("这个 Pattern 没有可拖出的音符。")
        if target is None:
            return source.drag_file(key) if len(pattern["channels"]) == 1 else _midi(source, number)
    if target.unsure or not target.stamp:
        raise TransferError("请在 FL 中按 ⌘S 保存目标工程，再拖动 Layer 或带音源的 Pattern。")
    path = source.send_plan([key], target)[0][0]
    if live._file_stamp(target.path) != target.stamp:
        raise TransferError("目标工程正在保存，请稍后重试。")
    return path


def check_link(target: live.Target) -> None:
    """A known, different open document must never receive a preset numbered for this target."""
    windows = live.fl_windows()
    if len(windows) > 1:
        raise live.LiveError(live.MULTIPLE_FL)
    if not windows:
        return  # Exporting to Finder also works with FL closed.
    window = windows[0]
    doc = macos.document_path(window[1])
    title = live.title_project(window[2])
    if doc or (title and os.path.isabs(title)):
        if not os.path.samefile(doc or title, target.path):
            raise live.LiveError("FL 当前打开的是另一份工程，请重新关联目标工程。")
    elif title and Path(title).name.casefold() != target.name.casefold():
        raise live.LiveError("FL 当前打开的是另一份工程，请重新关联目标工程。")
