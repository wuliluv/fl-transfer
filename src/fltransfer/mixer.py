"""Read the mixer: which inserts exist, what is on them, who feeds them.

The mixer section of an FLP starts at event 100 and is a flat run of insert
blocks, each introduced by event 42:

    42 [204 name] 236  [201 plugin [203 shown] 212 155 128 41 213] ... 98 98
    235 165 166 154 147 149

`212` starts with the slot index, so a plugin's position on the insert can be
read without guessing.  Insert 0 is the Master.  Projects that never touched
the mixer still carry the blocks, just without `204` names.

Only reading is implemented: writing an insert back into another project means
carrying `235`/`165`/`166`/`154`/`147`/`149` along with the slot payloads, and
that is not decoded yet.
"""
from __future__ import annotations

import struct
from dataclasses import dataclass, field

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

# An insert preset carries its settings in a private packed block: 12 bytes of header and then
# one fixed 384-byte record per insert, which is exactly how a project packs them too.
TAIL_HEADER = 12
TAIL_RECORD = 384

# Bytes a preset opens with that a project block does not have.  Taken from a mixer preset saved
# by FL 25.1.5 (`Presets/Mixer presets/*.fst`): 149 holds a session id FL does not read back,
# 95 is the preset kind (2 bytes) and 149/95 are re-emitted by FL unchanged on save.
PRESET_LEAD = 149
PRESET_KIND = 95
PRESET_LEAD_VALUE = bytes.fromhex("a2894200")
PRESET_KIND_VALUE = bytes.fromhex("7500")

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
    for e in block:
        if e.id == PLUGIN_INTERNAL:
            plugin, shown = _text(e.data), ""
        elif e.id == PLUGIN_SHOWN:
            shown = _text(e.data)
        elif e.id == PLUGIN_SLOT and plugin:
            index = struct.unpack_from("<ii", e.data, 0)[1] if len(e.data) >= 8 else 0
            out.append(Slot(index, plugin, shown))
            plugin = shown = ""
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
    """The 384-byte settings record of one insert, out of the packed block at the end."""
    tail = next((e.data for e in project.events if e.id == MIXER_TAIL), b"")
    start = TAIL_HEADER + TAIL_RECORD * number
    if len(tail) >= start + TAIL_RECORD:
        return tail[start : start + TAIL_RECORD]
    return bytes(TAIL_RECORD)            # older project: FL fills the defaults back in


def blocks(project: flp.Project) -> list[list[flp.Event]]:
    """Every insert's events in mixer order, insert 0 first.

    The block runs from the `42` that introduces it to the `147` that closes it, so a block
    carries the insert's own settings (`235`, `165`, `166`, `49`, `154`, `147`) as well as the
    effect slots.  An insert whose `236` is missing is not an insert at all and is skipped.
    """
    events = project.events
    start = _start(events)
    if start is None:
        return []

    out: list[list[flp.Event]] = []
    cur: list[flp.Event] = []
    for e in events[start + 1 :]:
        if e.id == MIXER_TAIL:
            break
        if e.id == INSERT:
            if any(x.id == INSERT_FLAGS for x in cur):
                out.append(cur)
            cur = []
            continue
        if e.id in _HEAD and not cur:
            continue                      # mixer-wide flags before the first insert
        cur.append(e)
    if any(x.id == INSERT_FLAGS for x in cur):
        out.append(cur)
    return out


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
    for number, block in enumerate(blocks(project)):
        name = next((_text(e.data) for e in block if e.id == INSERT_NAME), "")
        inserts.append(Insert(number, name, _slots(block), used.get(number, 0)))
    return tuple(inserts)
