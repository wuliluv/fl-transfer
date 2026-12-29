"""Copy a connected FL mixer without copying the song or overwriting a destination insert."""
from __future__ import annotations

import struct
from dataclasses import dataclass
from pathlib import Path

from . import flp, mixer
from .flp import Event, Project
from .transfer import TransferError, default_output, write_new

PARAM = struct.Struct("<IHHi")
LOCAL = 32
STRIDE = 64
CAPACITY = 500
ROUTING = 235
SEND = 0x2000
OLD_SEND = 0x1F40
SLOT_ENABLED = 0x1F00


def _u16(value):
    return struct.pack("<H", value)


def _text(value):
    return (value + "\0").encode("utf-16-le")


@dataclass(frozen=True)
class Group:
    numbers: tuple[int, ...]
    name: str
    links: tuple[tuple[int, int, int | None], ...]

    @property
    def key(self):
        return f"r{self.numbers[0]}"


class Graph:
    """FL stores the cable switches and the send knobs in different parts of a project."""

    def __init__(self, project: Project):
        self.project = project
        self.blocks = mixer.tracks(project)
        self.count = len(self.blocks)
        self.current = self.count - 1  # last block is Current, not a routable insert
        start = mixer._start(project.events)
        if start is None or self.count < 2:
            raise TransferError("没有可复用的混音台路由。")
        by_identity = {id(e): i for i, e in enumerate(project.events)}
        self.first = by_identity[id(self.blocks[0][0])]
        self.tail = next((i for i in range(self.first, len(project.events))
                          if project.events[i].id == mixer.MIXER_TAIL), -1)
        if self.tail < 0:
            raise TransferError("混音台缺少参数数据。")
        self.size = next((i for i in range(start, self.first)
                          if project.events[i].id == mixer.INSERTS_USED), None)
        if self.size is not None and project.events[self.size].value != self.count:
            raise TransferError("混音台轨道数与工程记录不符，请在 FL 中重新保存。")
        data = project.events[self.tail].data
        if len(data) % PARAM.size or len(data) < (1 + self.count * LOCAL) * PARAM.size:
            raise TransferError("混音台参数不完整，未生成路由组合。")
        records = list(PARAM.iter_unpack(data))
        offsets = [i for i, (_, kind, address, _) in enumerate(records)
                   if kind == SLOT_ENABLED and not address % STRIDE]
        if len(offsets) != self.count or not offsets[0]:
            raise TransferError("无法确认混音台参数边界，请在 FL 中重新保存。")
        self.base = records[offsets[0]][2]
        offsets.append(len(records))
        self.params = [records[a:b] for a, b in zip(offsets, offsets[1:])]
        self.edges: list[dict[int, int | None]] = []
        for n, (block, params) in enumerate(zip(self.blocks, self.params)):
            # Expandable FL mixers reserve physical address 501 for Current, regardless of the count.
            physical = CAPACITY + 1 if n == self.current and self.size is not None else n
            if len(params) < LOCAL or any(address // STRIDE != self.base // STRIDE + physical
                                          for _, _, address, _ in params):
                raise TransferError(f"轨道 {n} 的参数地址无法确认。")
            flags = next((e.data for e in block if e.id == ROUTING), b"")
            active = {target for target, enabled in enumerate(flags) if enabled}
            if any(target >= self.current or target == n for target in active):
                raise TransferError(f"轨道 {n} 的发送目标无效。")
            levels = {}
            local, sends = [], []
            # Identify sends by parameter id even if FL interleaves a knob with the local rows.
            # Preserve the on-disk order of all fader, EQ, pan and slot parameters.
            for row in params:
                _, kind, _, value = row
                # FL 20–24: 0x1f40 + destination. Expandable mixers use 0x2000 + destination.
                if OLD_SEND <= kind <= OLD_SEND + 126:
                    levels[kind - OLD_SEND] = value
                elif SEND <= kind <= SEND + CAPACITY:
                    levels[kind - SEND] = value
                else:
                    local.append(row)
                    continue
                sends.append(row)
            if len(local) != LOCAL:
                raise TransferError(f"轨道 {n} 的参数布局未识别。请在 FL 中另存一份 .flp 后重新打开。")
            self.params[n] = local + sends
            # A missing knob means FL's default. Explicit zero is an active sidechain.
            self.edges.append({target: levels.get(target) for target in sorted(active)})

    def downstream(self, root: int) -> tuple[int, ...]:
        """Follow sends in one direction, without collecting unrelated inputs of a shared bus."""
        if type(root) is not int or not 0 < root < self.current:
            raise TransferError("请选择普通混音台轨道。")
        pending, found = [root], set()
        while pending:
            current = pending.pop()
            if current not in found:
                found.add(current)
                pending.extend(dest for dest in self.edges[current] if dest and dest not in found)
        return tuple(sorted(found))

    def groups(self, inserts: tuple[mixer.Insert, ...]) -> list[Group]:
        # A shared return or bus appears once. Never connect all tracks via Master.
        neighbors = {i: set() for i in range(1, self.current)}
        for n in neighbors:
            for target in self.edges[n]:
                if target:
                    neighbors[n].add(target)
                    neighbors[target].add(n)
        groups = []
        visited = set()
        for root, connected in neighbors.items():
            if not connected or root in visited:
                continue
            pending, members = [root], set()
            while pending:
                n = pending.pop()
                if n in members:
                    continue
                members.add(n)
                pending.extend(neighbors[n] - members)
            visited.update(members)
            numbers = tuple(sorted(members))
            links = tuple((n, target, value) for n in numbers for target, value in self.edges[n].items())
            incoming = {n: 0 for n in numbers}
            for _, target, _ in links:
                if target:
                    incoming[target] += 1
            bus = max(numbers, key=lambda i: (incoming[i], not any(self.edges[i]), bool(inserts[i].name), i))
            groups.append(Group(numbers, inserts[bus].label, links))
        return groups

    def _strip(self, n: int, mapping: dict[int, int], base: int):
        """Relocate plugin owners, slot parameters, faders, cables and explicit send levels."""
        new = mapping[n]
        block = []
        for e in self.blocks[n]:
            if e.id in (ROUTING, 165, 166, 49, 154, 147):
                break
            data = e.data
            if e.id == mixer.PLUGIN_SLOT:
                if len(data) < 8:
                    raise TransferError("效果器槽位信息不完整。")
                data = struct.pack("<I", new) + data[4:]
            block.append(Event(e.id, data))
        if not any(e.id == mixer.INSERT for e in block):
            block.insert(int(bool(block) and block[0].id == mixer.INSERT_COLOR), Event(mixer.INSERT, b"\0"))
        if any(target not in mapping for target in self.edges[n]):
            raise TransferError(f"轨道 {n} 缺少关联的目标轨道。")
        links = {mapping[t]: amount for t, amount in self.edges[n].items()}
        mask = bytearray(max(links, default=0) + 1)
        for target in links:
            mask[target] = 1
        block.append(Event(ROUTING, bytes(mask)))
        # Keep delay / track options, but don't bind another sound card's I/O.
        for kind, default in ((165, 3), (166, 1), (49, 0)):
            block.append(next((Event(e.id, e.data) for e in self.blocks[n] if e.id == kind),
                              Event(kind, default.to_bytes(1 if kind == 49 else 4, "little"))))
        block.extend((Event(154, b"\xff" * 4), Event(147, b"\xff" * 4)))
        address = base + new * STRIDE
        packed = bytearray()
        for unused, kind, old, value in self.params[n][:LOCAL]:
            packed += PARAM.pack(unused, kind, address + old % STRIDE, value)
        for target, level in sorted(links.items()):
            if level is not None:
                packed += PARAM.pack(0, SEND + target, address, level)
        return block, packed

    def build(self, numbers: tuple[int, ...], destination: Project | None = None) -> tuple[Project, dict[int, int]]:
        """Append after the last numbered insert, before the fixed-address Current strip."""
        if not numbers or len(set(numbers)) != len(numbers) or any(
                type(n) is not int or n <= 0 or n >= self.current for n in numbers):
            raise TransferError("请选择普通混音台轨道。")
        if destination is None:
            destination = _blank(self.project)
        target = Graph(destination)
        if target.size is None or target.base != 0x7000 or destination.format or destination.sanity():
            raise TransferError("目标工程需要可扩展混音台，请用 FL Studio 25 或更新版另存为 .flp。")
        if flp._version_tuple(self.project.version.encode())[:2] > flp._version_tuple(destination.version.encode())[:2]:
            raise TransferError("来源工程版本更高，请在新版 FL 中保存目标工程后再试。")
        if target.current - 1 + len(numbers) > CAPACITY:
            raise TransferError("目标工程的混音轨数量将超过 500。")
        if any(target.current in sends for sends in target.edges):
            raise TransferError("目标工程有指向 Current 的特殊路由，未修改文件。")
        offset = target.current
        mapping = {0: 0, **{n: offset + i for i, n in enumerate(numbers)}}
        out = [Event(e.id, e.data) for e in destination.events]
        old_current = target.blocks[-1]
        pos = target.tail - len(old_current)
        if any(a is not b for a, b in zip(old_current, destination.events[pos:target.tail])):
            raise TransferError("无法确认目标混音台的末尾。")
        rows = []
        data = bytearray(out[target.tail].data[:-len(target.params[-1]) * PARAM.size])
        for n in numbers:
            block, packed = self._strip(n, mapping, target.base)
            rows.extend(block)
            data += packed
        data += out[target.tail].data[-len(target.params[-1]) * PARAM.size:]
        out[target.size].data = _u16(target.count + len(numbers))
        out[target.tail].data = bytes(data)
        out[pos:pos] = rows
        result = Project(0, destination.n_channels, destination.ppq, out)
        self.check(result, mapping, target)
        return result, {n: mapping[n] for n in numbers}

    def check(self, result: Project, mapping: dict[int, int], target: Graph):
        parsed = Project.parse(result.dump())
        if parsed.sanity():
            raise TransferError("输出工程未通过结构检查。")
        again = Graph(parsed)
        if again.edges[:target.current] != target.edges[:target.current]:
            raise TransferError("原工程的连线发生变化。")
        for n, new in mapping.items():
            if not n:
                continue
            if again.edges[new] != {mapping[t]: v for t, v in self.edges[n].items()}:
                raise TransferError("混音台连线回读失败。")
            if [e.data for e in self.blocks[n] if e.id == 213] != [e.data for e in again.blocks[new] if e.id == 213]:
                raise TransferError("效果器状态回读失败。")


def _blank(source: Project) -> Project:
    """A silent, independent FLP with an empty sampler, Master and Current."""
    version = source.version if flp._version_tuple(source.version.encode()) >= (24, 2, 99) else "24.2.99.4720"
    parts = flp._version_tuple(version.encode())
    events = [
        Event(199, version.encode("ascii") + b"\0"), Event(159, struct.pack("<I", parts[3] if len(parts) > 3 else 0)),
        Event(28, b"\x01"), Event(flp.FL_VERSION_BANNER, _text("FL Studio " + version)), Event(37, b"\x01"),
        Event(156, struct.pack("<I", 130000)), Event(67, _u16(1)), Event(17, b"\x04"), Event(18, b"\x04"),
        Event(231, _text("Unsorted")), Event(226, bytes(20)), Event(64, _u16(0)), Event(21, b"\0"),
        Event(203, _text("Sampler")), Event(0, b"\x01"), Event(104, _u16(0)), Event(145, bytes(4)),
        Event(99, _u16(0)), Event(241, _text("Arrangement")), Event(233, b""),
        Event(100, _u16(0)), Event(29, b"\x01"), Event(39, b"\x01"), Event(40, b"\0"),
        Event(31, b"\0"), Event(38, b"\x01"), Event(103, _u16(2))]
    if parts < (25, 2):
        events = [e for e in events if e.id != flp.FL_VERSION_BANNER]
    data = bytearray(PARAM.pack(0, 0, 0x4000, 12800))
    for n in range(2):
        events.extend((Event(42, b"\0"), Event(236, struct.pack("<III", 0, 12, 0))))
        address = 0x7000 + n * (CAPACITY + 1) * STRIDE
        for slot in range(10):
            events.append(Event(98, _u16(slot)))
            data += PARAM.pack(0, SLOT_ENABLED, address + slot, 1)
            data += PARAM.pack(0, SLOT_ENABLED + 1, address + slot, 12800)
        for kind, value in zip((192, 193, 194, 208, 209, 210, 216, 217, 218, 224, 225, 226),
                               (12800, 0, 0, 0, 0, 0, 5777, 33145, 55825, 17500, 17500, 17500)):
            data += PARAM.pack(0, 0x1F00 + kind, address, value)
        events.extend((Event(235, b"\0"), Event(165, struct.pack("<I", 3)),
                       Event(166, struct.pack("<I", 1)), Event(49, b"\0"), Event(154, b"\xff" * 4),
                       Event(147, bytes(4) if n == 0 else b"\xff" * 4)))
    events.append(Event(225, bytes(data)))
    return Project(0, 1, source.ppq, events)


def apply(raw: bytes, target: Path) -> tuple[Path, dict[int, int]]:
    """Insert a saved group into a new copy, leaving the original path untouched."""
    src = Graph(Project.parse(raw))
    before = target.stat()
    dst = Project.load(target)
    result, mapping = src.build(tuple(range(1, src.current)), dst)
    after = target.stat()
    if (before.st_size, before.st_mtime_ns) != (after.st_size, after.st_mtime_ns):
        raise TransferError("目标工程正在保存，请稍后重试。")
    return write_new(default_output(target), result.dump()), mapping
