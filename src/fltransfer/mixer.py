"""Read the mixer: which inserts exist, what is on them, who feeds them.

The mixer section of an FLP starts at event 100 and is a flat run of insert
blocks. 149 is the optional color of the following track. 42 is absent in older files.

    [149 color] [42] [95 icon] [204 name] 236  [201 plugin 212 [203 shown] 155 128 41 213] 98 ...
    [235] [165 166 49] 154 147

The second integer in 212 is the slot index, so a plugin's position on the insert can be
read without guessing.  Insert 0 is the Master.  Projects that never touched
the mixer still carry the blocks, just without `204` names.

Only the track-local settings are needed to export an .fst. Project-specific
routing and device assignments are separate.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass

from . import flp

MIXER = 100              # mixer section starts here
INSERT = 42              # one block per mixer insert
INSERT_FLAGS = flp.INSERT_FLAGS     # 236, 12 bytes
INSERT_NAME = flp.INSERT_NAME       # 204, utf-16 name
INSERT_VOLUME = 235      # insert settings, one byte in a project block
PLUGIN_INTERNAL = flp.PLUGIN_INTERNAL   # 201, internal name
PLUGIN_SHOWN = flp.PLUGIN_NAME          # 203, the name the user typed
PLUGIN_SLOT = 212        # first two ints: ? and slot index
MIXER_TAIL = 225         # packed block at the very end
INSERTS_USED = 103       # how many inserts the mixer has

# The project has a global parameter followed by 12-byte parameter records.
# The usual 32 per insert can be interleaved with extra send records.
TAIL_HEADER = 12
TAIL_RECORD = 384

INSERT_COLOR = 149
INSERT_ICON = 95

_HEAD = (29, 39, 40, 31, 38)


@dataclass(frozen=True)
class Slot:
    """One effect on a mixer insert."""

    index: int
    plugin: str
    shown: str = ""

    @property
    def label(self) -> str:
        return self.shown or self.plugin


@dataclass(frozen=True)
class Insert:
    number: int
    name: str
    slots: tuple[Slot, ...] = ()
    channels: int = 0
    color: tuple[int, int, int] | None = None

    @property
    def label(self) -> str:
        if self.number == 0 and not self.name:
            return "Master"
        return self.name or f"Insert {self.number}"

    @property
    def detail(self) -> str:
        if not self.slots:
            return "没有效果器"
        return f"{len(self.slots)} 个效果器 · " + " → ".join(s.label for s in self.slots)


def _text(data: bytes) -> str:
    try:
        return data.decode("utf-16-le").split("\0")[0]
    except UnicodeDecodeError:
        return ""


def _start(events: list[flp.Event]) -> int | None:
    for i, e in enumerate(events):
        if e.id != MIXER:
            continue
        if any(x.id in _HEAD for x in events[i + 1 : i + 7]):
            return i
    return None


def _slots(block: list[flp.Event]) -> tuple[Slot, ...]:
    out: list[Slot] = []
    plugin = shown = ""
    index = None
    for e in block:
        if e.id in (PLUGIN_INTERNAL, 98):
            if plugin and index is not None:
                out.append(Slot(index, plugin, shown))
            plugin = shown = ""
            index = None
        if e.id == PLUGIN_INTERNAL:
            plugin, shown = _text(e.data), ""
        elif e.id == PLUGIN_SHOWN:
            shown = _text(e.data)
        elif e.id == PLUGIN_SLOT and plugin:
            index = struct.unpack_from("<ii", e.data, 0)[1] if len(e.data) >= 8 else 0
    if plugin and index is not None:
        out.append(Slot(index, plugin, shown))
    return tuple(out)


def section(project: flp.Project) -> tuple[int, int] | None:
    """Where the insert blocks sit: (index of the first one, index of the packed block)."""
    events = project.events
    start = _start(events)
    if start is None:
        return None
    first = next((i for i in range(start, len(events)) if events[i].id == INSERT), None)
    tail = next((i for i in range(start, len(events)) if events[i].id == MIXER_TAIL), None)
    if first is None or tail is None:
        return None
    return first, tail


def settings(project: flp.Project, number: int) -> bytes:
    """Find the insert's own slot, fader, pan and EQ parameters, excluding project sends."""
    tail = next((e.data for e in project.events if e.id == MIXER_TAIL), b"")
    # FL 20–26: each group starts with the enable parameter of slot 0. The
    # high bits of the address depend on the FL version. Locate the groups
    # from those markers instead of assuming every strip occupies 384 bytes.
    track = -1
    for pos in range(TAIL_HEADER, len(tail) - 11, 12):
        if tail[pos + 4:pos + 6] != b"\x00\x1f" or tail[pos + 6] & 63:
            continue
        track += 1
        if track == number:
            end = pos + TAIL_RECORD
            if end > len(tail):
                raise flp.FLPError(f"混音台轨道 {number} 的参数不完整。")
            return tail[pos:end]
    if track >= 0:
        raise flp.FLPError(f"找不到混音台轨道 {number} 的参数。")
    # Unlabelled legacy data.
    start = TAIL_HEADER + TAIL_RECORD * number
    if len(tail) >= start + TAIL_RECORD:
        return tail[start : start + TAIL_RECORD]
    return bytes(TAIL_RECORD)            # older project: FL fills the defaults back in


def tracks(project: flp.Project) -> list[list[flp.Event]]:
    """Whole tracks including color before 42. Older FL versions omit 42 entirely."""
    events = project.events
    start = _start(events)
    if start is None:
        return []

    out: list[list[flp.Event]] = []
    cur: list[flp.Event] = []
    for e in events[start + 1 :]:
        if e.id == MIXER_TAIL:
            break
        if e.id in (*_HEAD, INSERTS_USED) and not cur:
            continue
        if e.id == INSERT and any(x.id == INSERT_FLAGS for x in cur):
            out.append(cur)
            cur = []
        cur.append(e)
        if e.id == 147:
            if any(x.id == INSERT_FLAGS for x in cur):
                out.append(cur)
            cur = []
    if any(x.id == INSERT_FLAGS for x in cur):
        out.append(cur)
    return out


def blocks(project: flp.Project) -> list[list[flp.Event]]:
    """Insert bodies without the leading marker used by Transfer.add_insert."""
    return [[e for e in track if e.id not in (INSERT_COLOR, INSERT)] for track in tracks(project)]


def read(project: flp.Project, channels: dict[int, dict] | None = None) -> tuple[Insert, ...]:
    """Every insert of the mixer, in mixer order.  Empty when there is no mixer section."""
    events = project.events
    start = _start(events)
    if start is None:
        return ()

    used: dict[int, int] = {}
    for channel in (channels or {}).values():
        number = channel.get("insert")
        if isinstance(number, int):
            used[number] = used.get(number, 0) + 1

    inserts = []
    for number, block in enumerate(tracks(project)):
        name = next((_text(e.data) for e in block if e.id == INSERT_NAME), "")
        color = next(((e.data[0], e.data[1], e.data[2]) for e in block
                      if e.id == INSERT_COLOR and len(e.data) == 4), None)
        inserts.append(Insert(number, name, _slots(block), used.get(number, 0), color))
    return tuple(inserts)
